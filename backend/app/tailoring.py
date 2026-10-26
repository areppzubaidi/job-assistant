import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.auth import get_current_user
from app.db import get_db
from app.jobs import get_owned_job, load_requirements
from app.limits import limit_llm
from app.llm import LLMProvider, provider_dep
from app.matching import build_report
from app.models import ProfileVersion, TailoredChange, TailoredResume, User
from app.parse_tailor import run_tailor
from app.profile import _get_version
from app.profile_schema import ProfileData
from app.skills import tokens
from app.tailoring_logic import build_final, verify_final
from app.validator import validate_change

router = APIRouter(tags=["tailoring"])


class TailorRequest(BaseModel):
    profile_version: int | None = None


class IssueOut(BaseModel):
    code: str
    message: str


class ChangeOut(BaseModel):
    id: str
    bullet_id: str
    entry_id: str
    original_text: str
    revised_text: str
    reason: str
    evidence: list[dict]
    validator_status: str
    issues: list[IssueOut]
    warnings: list[str]
    user_decision: str
    edited_text: str | None
    asserted_evidence: str | None
    user_asserted: bool
    final_text: str | None


class TailoredOut(BaseModel):
    id: str
    job_id: str
    match_id: str | None
    profile_version: int
    status: str
    error: str | None
    created_at: datetime
    approved_at: datetime | None
    pending: int
    changes: list[ChangeOut]


class TailoredSummary(BaseModel):
    id: str
    status: str
    profile_version: int
    created_at: datetime
    approved_at: datetime | None


class DecisionIn(BaseModel):
    decision: Literal["accepted", "rejected", "pending", "edited"]
    edited_text: str | None = Field(default=None, min_length=1, max_length=1000)
    asserted_evidence: str | None = Field(default=None, min_length=10, max_length=500)


class ApproveIn(BaseModel):
    apply_ordering: bool = True


class PreviewOut(BaseModel):
    approved: bool
    ordering_applied: bool
    profile: ProfileData


def _final_text(change: TailoredChange) -> str | None:
    if change.user_decision == "edited":
        return change.edited_text
    if change.user_decision == "accepted":
        return change.revised_text
    return None


def _changes(db: Session, tr: TailoredResume) -> list[TailoredChange]:
    return list(
        db.scalars(
            select(TailoredChange)
            .where(TailoredChange.tailored_id == tr.id)
            .order_by(TailoredChange.position)
        )
    )


def _out(db: Session, tr: TailoredResume) -> TailoredOut:
    rows = _changes(db, tr)
    return TailoredOut(
        id=str(tr.id),
        job_id=str(tr.job_id),
        match_id=str(tr.match_report_id) if tr.match_report_id else None,
        profile_version=tr.profile_version_number,
        status=tr.status,
        error=tr.error,
        created_at=tr.created_at,
        approved_at=tr.approved_at,
        pending=sum(1 for c in rows if c.user_decision == "pending"),
        changes=[
            ChangeOut(
                id=str(c.id),
                bullet_id=c.bullet_id,
                entry_id=c.entry_id,
                original_text=c.original_text,
                revised_text=c.revised_text,
                reason=c.reason,
                evidence=c.evidence_refs,
                validator_status=c.validator_status,
                issues=[IssueOut(**i) for i in c.validator_issues],
                warnings=c.validator_warnings,
                user_decision=c.user_decision,
                edited_text=c.edited_text,
                asserted_evidence=c.asserted_evidence,
                user_asserted=bool(c.asserted_evidence),
                final_text=_final_text(c),
            )
            for c in rows
        ],
    )


def _get_owned(db: Session, user: User, tid: uuid.UUID) -> TailoredResume:
    tr = db.scalar(
        select(TailoredResume).where(TailoredResume.id == tid, TailoredResume.user_id == user.id)
    )
    if tr is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tailored resume not found")
    return tr


def _master(db: Session, tr: TailoredResume) -> ProfileData:
    pv = db.get(ProfileVersion, tr.profile_version_id)
    if pv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Profile version no longer exists")
    return ProfileData.model_validate(pv.snapshot_json)


def _texts(rows: list[TailoredChange]) -> dict[str, str]:
    return {c.bullet_id: t for c in rows if (t := _final_text(c)) is not None}


@router.post(
    "/jobs/{job_id}/tailor",
    response_model=TailoredOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(limit_llm)],
)
def create_tailored(
    job_id: uuid.UUID,
    background: BackgroundTasks,
    body: TailorRequest | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    provider: LLMProvider = Depends(provider_dep),
) -> TailoredOut:
    job = get_owned_job(db, user, job_id)
    if job.status != "extracted":
        raise HTTPException(
            status.HTTP_409_CONFLICT, "The job description has not been analysed successfully"
        )
    try:
        pv = _get_version(db, user, body.profile_version if body else None)
    except HTTPException as exc:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Confirm a master profile before tailoring"
        ) from exc
    report = build_report(db, user, job, pv)
    tr = TailoredResume(
        user_id=user.id,
        job_id=job.id,
        match_report_id=report.id,
        profile_version_id=pv.id,
        profile_version_number=pv.version,
        status="generating",
    )
    db.add(tr)
    db.commit()
    background.add_task(run_tailor, tr.id, provider)
    return _out(db, tr)


@router.get("/jobs/{job_id}/tailored", response_model=list[TailoredSummary])
def list_tailored(
    job_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    job = get_owned_job(db, user, job_id)
    rows = db.scalars(
        select(TailoredResume)
        .where(TailoredResume.job_id == job.id, TailoredResume.user_id == user.id)
        .order_by(TailoredResume.created_at.desc())
    )
    return [
        TailoredSummary(
            id=str(r.id),
            status=r.status,
            profile_version=r.profile_version_number,
            created_at=r.created_at,
            approved_at=r.approved_at,
        )
        for r in rows
    ]


@router.get("/tailored/{tid}", response_model=TailoredOut)
def get_tailored(
    tid: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> TailoredOut:
    return _out(db, _get_owned(db, user, tid))


@router.patch("/tailored/{tid}/changes/{change_id}", response_model=TailoredOut)
def decide_change(
    tid: uuid.UUID,
    change_id: uuid.UUID,
    body: DecisionIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TailoredOut:
    tr = _get_owned(db, user, tid)
    if tr.status != "in_review":
        raise HTTPException(status.HTTP_409_CONFLICT, "This tailored resume is not open for review")
    change = db.scalar(
        select(TailoredChange).where(
            TailoredChange.id == change_id, TailoredChange.tailored_id == tr.id
        )
    )
    if change is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Change not found")
    blocked = change.validator_status == "rejected"

    if body.decision == "accepted":
        if blocked:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Blocked by the truthfulness validator. Edit it with your own wording instead.",
            )
        change.user_decision = "accepted"
        change.edited_text = change.asserted_evidence = None
    elif body.decision == "pending":
        if blocked:
            raise HTTPException(status.HTTP_409_CONFLICT, "Blocked changes cannot be reopened")
        change.user_decision = "pending"
        change.edited_text = change.asserted_evidence = None
    elif body.decision == "rejected":
        change.user_decision = "rejected"
        change.edited_text = change.asserted_evidence = None
    else:  # edited
        if not body.edited_text:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "edited_text is required")
        text = " ".join(body.edited_text.split())
        if text == " ".join(change.original_text.split()):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "Edited text equals the original. Reject the change instead.",
            )
        master = _master(db, tr)
        entry = next((e for e in master.entries if e.id == change.entry_id), None)
        context = " ".join(filter(None, [entry.title, entry.organization])) if entry else ""
        job_terms = tokens(" ".join(r.text for r in load_requirements(db, get_owned_job(db, user, tr.job_id))))
        verdict = validate_change(change.original_text, text, context=context, job_terms=job_terms)
        if not verdict.passed and not body.asserted_evidence:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                {
                    "message": (
                        "This text adds claims that are not in your master profile. Remove them, "
                        "or provide asserted_evidence describing what supports them."
                    ),
                    "issues": [i.model_dump() for i in verdict.issues],
                },
            )
        change.user_decision = "edited"
        change.edited_text = text
        change.asserted_evidence = None if verdict.passed else body.asserted_evidence
    db.commit()
    return _out(db, tr)


def _final_profile(
    db: Session, tr: TailoredResume, apply_ordering: bool
) -> tuple[ProfileData, ProfileData, dict[str, str]]:
    master = _master(db, tr)
    texts = _texts(_changes(db, tr))
    final = build_final(master, texts, tr.ordering_json or {}, apply_ordering)
    return master, final, texts


@router.get("/tailored/{tid}/preview", response_model=PreviewOut)
def preview(
    tid: uuid.UUID,
    apply_ordering: bool = True,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PreviewOut:
    """The resume as it would be if approved now (pending changes stay as the original)."""
    tr = _get_owned(db, user, tid)
    if tr.status == "approved" and tr.approved_snapshot:
        return PreviewOut(
            approved=True,
            ordering_applied=True,
            profile=ProfileData.model_validate(tr.approved_snapshot),
        )
    _, final, _ = _final_profile(db, tr, apply_ordering)
    return PreviewOut(approved=False, ordering_applied=apply_ordering, profile=final)


@router.post("/tailored/{tid}/approve", response_model=TailoredOut)
def approve(
    tid: uuid.UUID,
    body: ApproveIn | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TailoredOut:
    tr = _get_owned(db, user, tid)
    if tr.status != "in_review":
        raise HTTPException(status.HTTP_409_CONFLICT, "This tailored resume is not open for review")
    pending = sum(1 for c in _changes(db, tr) if c.user_decision == "pending")
    if pending:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{pending} suggested change(s) still need a decision (accept, edit or reject)",
        )
    apply_ordering = body.apply_ordering if body else True
    master, final, texts = _final_profile(db, tr, apply_ordering)
    problems = verify_final(master, final, texts)
    if problems:
        raise HTTPException(
            status.HTTP_409_CONFLICT, {"message": "Integrity check failed", "problems": problems}
        )
    tr.approved_snapshot = final.model_dump(mode="json")
    tr.status = "approved"
    tr.approved_at = datetime.now(UTC)
    audit.record(db, user.id, "tailored_approved", "tailored_resume", str(tr.id))
    db.commit()
    return _out(db, tr)


@router.get("/tailored/{tid}/final", response_model=ProfileData)
def final_profile(
    tid: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> ProfileData:
    tr = _get_owned(db, user, tid)
    if tr.status != "approved" or not tr.approved_snapshot:
        raise HTTPException(status.HTTP_409_CONFLICT, "Not approved yet")
    return ProfileData.model_validate(tr.approved_snapshot)
