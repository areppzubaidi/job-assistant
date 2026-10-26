import hashlib
import os
import uuid
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit, storage
from app.auth import get_current_user
from app.config import settings
from app.db import get_db
from app.extract import ExtractionError, detect_kind
from app.limits import limit_llm
from app.llm import LLMProvider, provider_dep
from app.models import ResumeUpload, User
from app.parse_resume import run_parse
from app.profile_schema import ProfileData

router = APIRouter(prefix="/resumes", tags=["resumes"])


class UploadOut(BaseModel):
    id: str
    filename: str
    status: str
    size_bytes: int
    created_at: datetime
    error: str | None = None
    parsed: ProfileData | None = None


def _out(upload: ResumeUpload) -> UploadOut:
    parsed = ProfileData.model_validate(upload.parsed_json) if upload.parsed_json else None
    return UploadOut(
        id=str(upload.id),
        filename=upload.original_filename,
        status=upload.status,
        size_bytes=upload.size_bytes,
        created_at=upload.created_at,
        error=upload.error,
        parsed=parsed,
    )


def get_owned_upload(db: Session, user: User, upload_id: uuid.UUID) -> ResumeUpload:
    upload = db.scalar(
        select(ResumeUpload).where(ResumeUpload.id == upload_id, ResumeUpload.user_id == user.id)
    )
    if upload is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Resume not found")
    return upload


@router.post(
    "",
    response_model=UploadOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(limit_llm)],
)
async def upload_resume(
    file: UploadFile,
    background: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    provider: LLMProvider = Depends(provider_dep),
) -> UploadOut:
    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File too large")

    filename = os.path.basename(file.filename or "resume")[:255]
    ext = os.path.splitext(filename)[1].lower().lstrip(".")
    if ext not in ("pdf", "docx"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Only .pdf and .docx files are accepted")
    try:
        kind = detect_kind(data)
    except ExtractionError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    if kind != ext:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "File content does not match its extension")

    upload = ResumeUpload(
        user_id=user.id,
        storage_key=storage.save(data),
        original_filename=filename,
        kind=kind,
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        status="uploaded",
    )
    db.add(upload)
    db.commit()
    background.add_task(run_parse, upload.id, provider)
    return _out(upload)


@router.get("", response_model=list[UploadOut])
def list_resumes(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(ResumeUpload)
        .where(ResumeUpload.user_id == user.id)
        .order_by(ResumeUpload.created_at.desc())
    )
    return [_out(r) for r in rows]


@router.get("/{upload_id}", response_model=UploadOut)
def get_resume(
    upload_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> UploadOut:
    return _out(get_owned_upload(db, user, upload_id))


@router.delete("/{upload_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_resume(
    upload_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> None:
    upload = get_owned_upload(db, user, upload_id)
    storage.delete(upload.storage_key)
    audit.record(db, user.id, "resume_deleted", "resume_upload", str(upload.id))
    db.delete(upload)
    db.commit()
