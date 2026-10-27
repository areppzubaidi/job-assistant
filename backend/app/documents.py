import io
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Mm, Pt
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.auth import get_current_user
from app.db import get_db
from app.doc_validator import validate_document
from app.docx_export import BODY_PT, _style_font
from app.exports import get_pdf_converter, make_filename
from app.interview import build_prep
from app.jobs import get_owned_job
from app.limits import limit_llm
from app.llm import LLMProvider, provider_dep
from app.matching import build_report
from app.models import ApplicationDoc, Job, MatchReport, ProfileVersion, User
from app.parse_docs import job_context, run_generate
from app.pdf import PdfConversionError, PdfUnavailable
from app.profile import _get_version
from app.profile_schema import ProfileData
from app.scoring import MatchResult, professional_years

router = APIRouter(tags=["documents"])
DocKind = Literal["cover_letter", "recruiter_message"]
MEDIA = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
}


class DocCreate(BaseModel):
    kind: DocKind


class DocEdit(BaseModel):
    text: str = Field(min_length=1, max_length=6000)
    asserted_evidence: str | None = Field(default=None, min_length=10, max_length=500)


class IssueOut(BaseModel):
    code: str
    message: str


class DocOut(BaseModel):
    id: str
    job_id: str
    kind: str
    status: str
    text: str | None
    issues: list[IssueOut]
    warnings: list[str]
    asserted_evidence: str | None
    user_asserted: bool
    profile_version: int
    error: str | None
    created_at: datetime
    updated_at: datetime
    approved_at: datetime | None


def _out(d: ApplicationDoc) -> DocOut:
    return DocOut(
        id=str(d.id), job_id=str(d.job_id), kind=d.kind, status=d.status, text=d.text,
        issues=[IssueOut(**i) for i in d.issues], warnings=d.warnings,
        asserted_evidence=d.asserted_evidence, user_asserted=bool(d.asserted_evidence),
        profile_version=d.profile_version_number, error=d.error, created_at=d.created_at,
        updated_at=d.updated_at, approved_at=d.approved_at,
    )


def _get_doc(db: Session, user: User, doc_id: uuid.UUID) -> ApplicationDoc:
    doc = db.scalar(select(ApplicationDoc).where(ApplicationDoc.id == doc_id, ApplicationDoc.user_id == user.id))
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return doc


def _latest_report(db: Session, user: User, job: Job) -> MatchReport | None:
    return db.scalars(
        select(MatchReport)
        .where(MatchReport.job_id == job.id, MatchReport.user_id == user.id)
        .order_by(MatchReport.created_at.desc())
    ).first()


@router.post(
    "/jobs/{job_id}/documents", response_model=DocOut, status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(limit_llm)],
)
def create_document(
    job_id: uuid.UUID,
    body: DocCreate,
    background: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    provider: LLMProvider = Depends(provider_dep),
) -> DocOut:
    job = get_owned_job(db, user, job_id)
    if job.status != "extracted":
        raise HTTPException(status.HTTP_409_CONFLICT, "The job description has not been analysed successfully")
    try:
        pv = _get_version(db, user, None)
    except HTTPException as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Confirm a master profile first") from exc
    if _latest_report(db, user, job) is None:
        build_report(db, user, job, pv)
    doc = ApplicationDoc(
        user_id=user.id, job_id=job.id, profile_version_id=pv.id, profile_version_number=pv.version,
        kind=body.kind, status="generating", issues=[], warnings=[],
    )
    db.add(doc)
    db.commit()
    background.add_task(run_generate, doc.id, provider)
    return _out(doc)


@router.get("/jobs/{job_id}/documents", response_model=list[DocOut])
def list_documents(job_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    job = get_owned_job(db, user, job_id)
    rows = db.scalars(
        select(ApplicationDoc)
        .where(ApplicationDoc.job_id == job.id, ApplicationDoc.user_id == user.id)
        .order_by(ApplicationDoc.created_at.desc())
    )
    return [_out(r) for r in rows]


@router.get("/documents/{doc_id}", response_model=DocOut)
def get_document(doc_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _out(_get_doc(db, user, doc_id))


@router.put("/documents/{doc_id}", response_model=DocOut)
def edit_document(
    doc_id: uuid.UUID, body: DocEdit, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> DocOut:
    doc = _get_doc(db, user, doc_id)
    if doc.status != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only a draft can be edited. Reopen it first if it is approved.")
    pv = db.get(ProfileVersion, doc.profile_version_id)
    job = db.get(Job, doc.job_id)
    assert pv is not None and job is not None
    profile = ProfileData.model_validate(pv.snapshot_json)
    years, _ = professional_years(profile, datetime.now(UTC).date())
    verdict = validate_document(
        body.text.strip(), profile, kind=doc.kind, job_context=job_context(job), professional_years=years
    )
    if not verdict.passed and not body.asserted_evidence:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {
                "message": "This text adds claims that are not in your profile or the job. Remove them, or say what supports them.",
                "issues": [i.model_dump() for i in verdict.issues],
            },
        )
    doc.text = body.text.strip()
    doc.issues = [i.model_dump() for i in verdict.issues]
    doc.warnings = verdict.warnings
    doc.asserted_evidence = None if verdict.passed else body.asserted_evidence
    doc.updated_at = datetime.now(UTC)
    db.commit()
    return _out(doc)


@router.post("/documents/{doc_id}/approve", response_model=DocOut)
def approve_document(doc_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    doc = _get_doc(db, user, doc_id)
    if doc.status != "draft" or not doc.text:
        raise HTTPException(status.HTTP_409_CONFLICT, "Only a finished draft can be approved")
    if doc.issues and not doc.asserted_evidence:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This draft still contains claims that are not in your profile. Edit it, or state what supports them.",
        )
    doc.status = "approved"
    doc.approved_at = datetime.now(UTC)
    audit.record(db, user.id, "document_approved", "application_doc", str(doc.id), {"kind": doc.kind})
    db.commit()
    return _out(doc)


@router.post("/documents/{doc_id}/reopen", response_model=DocOut)
def reopen_document(doc_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    doc = _get_doc(db, user, doc_id)
    if doc.status != "approved":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only an approved document can be reopened")
    doc.status, doc.approved_at = "draft", None
    db.commit()
    return _out(doc)


@router.delete("/documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(doc_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> None:
    db.delete(_get_doc(db, user, doc_id))
    db.commit()


def render_letter_docx(name: str | None, contact_line: str, text: str) -> bytes:
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(section, side, Inches(1))
    normal = doc.styles["Normal"]
    _style_font(normal, BODY_PT + 0.5)
    normal.paragraph_format.space_after = Pt(8)
    if name:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(name)
        run.bold = True
        run.font.size = Pt(14)
        doc.core_properties.author = name
    if contact_line:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.add_run(contact_line)
    for block in [b for b in text.replace("\r", "").split("\n\n") if b.strip()]:
        p = doc.add_paragraph()
        for i, line in enumerate(block.split("\n")):
            run = p.add_run(line)
            if i < len(block.split("\n")) - 1:
                run.add_break()
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@router.get("/documents/{doc_id}/download")
def download_document(
    doc_id: uuid.UUID,
    format: Literal["docx", "pdf"] = "docx",
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    convert: Callable[[bytes], bytes] = Depends(get_pdf_converter),
) -> Response:
    doc = _get_doc(db, user, doc_id)
    if doc.status != "approved" or not doc.text:
        raise HTTPException(status.HTTP_409_CONFLICT, "Approve the document before downloading it")
    pv = db.get(ProfileVersion, doc.profile_version_id)
    job = db.get(Job, doc.job_id)
    profile = ProfileData.model_validate(pv.snapshot_json) if pv else ProfileData()
    c = profile.contact
    data = render_letter_docx(c.name, " | ".join(filter(None, [c.location, c.phone, c.email])), doc.text)
    if format == "pdf":
        try:
            data = convert(data)
        except PdfUnavailable as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "PDF export is not available on this server") from exc
        except PdfConversionError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, "PDF conversion failed") from exc
    stem = make_filename(c.name, f"{doc.kind}_{job.company or job.title or ''}" if job else doc.kind, format)
    return Response(content=data, media_type=MEDIA[format], headers={"Content-Disposition": f'attachment; filename="{stem}"'})


@router.get("/jobs/{job_id}/interview-prep")
def interview_prep(
    job_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    job = get_owned_job(db, user, job_id)
    if job.status != "extracted":
        raise HTTPException(status.HTTP_409_CONFLICT, "The job description has not been analysed successfully")
    report = _latest_report(db, user, job)
    if report is None:
        try:
            pv = _get_version(db, user, None)
        except HTTPException as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Confirm a master profile first") from exc
        report = build_report(db, user, job, pv)
        db.commit()
    # A separate name, not a reassignment: `pv` above is typed ProfileVersion from _get_version, and
    # assigning `ProfileVersion | None` from db.get() into it is a type error at the assignment —
    # before the assert below could ever narrow it.
    pv_row = db.get(ProfileVersion, report.profile_version_id)
    assert pv_row is not None
    prep = build_prep(
        ProfileData.model_validate(pv_row.snapshot_json),
        {"title": job.title, "company": job.company},
        MatchResult.model_validate(report.result_json),
    )
    prep["match_id"] = str(report.id)
    prep["profile_version"] = report.profile_version_number
    return prep
