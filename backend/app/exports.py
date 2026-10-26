import hashlib
import re
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit, storage
from app.auth import get_current_user
from app.db import get_db
from app.docx_export import render_docx
from app.limits import limit_export
from app.models import Export, Job, User
from app.pdf import PdfConversionError, PdfUnavailable, docx_to_pdf
from app.profile_schema import ProfileData
from app.tailoring import _changes, _get_owned, _master, _texts
from app.tailoring_logic import verify_final

router = APIRouter(tags=["exports"])

MEDIA = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
}


def get_pdf_converter() -> Callable[[bytes], bytes]:
    return docx_to_pdf


class ExportIn(BaseModel):
    format: Literal["docx", "pdf"]


class ExportOut(BaseModel):
    id: str
    tailored_id: str
    format: str
    filename: str
    size_bytes: int
    sha256: str
    created_at: datetime


def make_filename(name: str | None, job_title: str | None, fmt: str) -> str:
    parts = [p for p in (name, job_title) if p] or ["resume"]
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", "_".join(parts))
    stem = re.sub(r"\.{2,}", ".", stem).strip("._-")[:80] or "resume"
    return f"{stem}.{fmt}"


def _out(row: Export) -> ExportOut:
    return ExportOut(
        id=str(row.id),
        tailored_id=str(row.tailored_id),
        format=row.format,
        filename=row.filename,
        size_bytes=row.size_bytes,
        sha256=row.sha256,
        created_at=row.created_at,
    )


def _get_export(db: Session, user: User, export_id: uuid.UUID) -> Export:
    row = db.scalar(select(Export).where(Export.id == export_id, Export.user_id == user.id))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Export not found")
    return row


@router.post(
    "/tailored/{tid}/exports",
    response_model=ExportOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit_export)],
)
def create_export(
    tid: uuid.UUID,
    body: ExportIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    convert: Callable[[bytes], bytes] = Depends(get_pdf_converter),
) -> ExportOut:
    tr = _get_owned(db, user, tid)
    if tr.status != "approved" or not tr.approved_snapshot:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Review and approve the tailored resume before exporting"
        )
    final = ProfileData.model_validate(tr.approved_snapshot)
    problems = verify_final(_master(db, tr), final, _texts(_changes(db, tr)))
    if problems:
        raise HTTPException(
            status.HTTP_409_CONFLICT, {"message": "Integrity check failed", "problems": problems}
        )

    data = render_docx(final)
    if body.format == "pdf":
        try:
            data = convert(data)
        except PdfUnavailable as exc:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, "PDF export is not available on this server"
            ) from exc
        except PdfConversionError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, "PDF conversion failed") from exc

    job = db.get(Job, tr.job_id)
    row = Export(
        user_id=user.id,
        tailored_id=tr.id,
        format=body.format,
        storage_key=storage.save(data),
        filename=make_filename(final.contact.name, job.title if job else None, body.format),
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
    )
    db.add(row)
    db.flush()
    audit.record(db, user.id, "export_created", "export", str(row.id), {"format": body.format})
    db.commit()
    return _out(row)


@router.get("/tailored/{tid}/exports", response_model=list[ExportOut])
def list_exports(
    tid: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    tr = _get_owned(db, user, tid)
    rows = db.scalars(
        select(Export).where(Export.tailored_id == tr.id).order_by(Export.created_at.desc())
    )
    return [_out(r) for r in rows]


@router.get("/exports/{export_id}/download")
def download_export(
    export_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> Response:
    row = _get_export(db, user, export_id)
    try:
        data = storage.read(row.storage_key)
    except FileNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File no longer available") from exc
    return Response(
        content=data,
        media_type=MEDIA[row.format],
        headers={"Content-Disposition": f'attachment; filename="{row.filename}"'},
    )


@router.delete("/exports/{export_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_export(
    export_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> None:
    row = _get_export(db, user, export_id)
    storage.delete(row.storage_key)
    audit.record(db, user.id, "export_deleted", "export", str(row.id))
    db.delete(row)
    db.commit()
