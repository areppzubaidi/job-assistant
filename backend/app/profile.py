import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.db import get_db
from app.models import ProfileVersion, ResumeProfile, User
from app.profile_schema import ProfileData
from app.resumes import get_owned_upload

router = APIRouter(prefix="/profile", tags=["profile"])


class VersionIn(BaseModel):
    profile: ProfileData
    source_upload_id: uuid.UUID | None = None


class VersionOut(BaseModel):
    version: int
    confirmed_at: datetime
    source_upload_id: str | None = None
    profile: ProfileData


class VersionSummary(BaseModel):
    version: int
    confirmed_at: datetime


def _out(pv: ProfileVersion) -> VersionOut:
    return VersionOut(
        version=pv.version,
        confirmed_at=pv.confirmed_at,
        source_upload_id=str(pv.source_upload_id) if pv.source_upload_id else None,
        profile=ProfileData.model_validate(pv.snapshot_json),
    )


def _get_version(db: Session, user: User, version: int | None) -> ProfileVersion:
    query = select(ProfileVersion).where(ProfileVersion.user_id == user.id)
    if version is None:
        query = query.order_by(ProfileVersion.version.desc())
    else:
        query = query.where(ProfileVersion.version == version)
    pv = db.scalars(query).first()
    if pv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Profile version not found")
    return pv


@router.post("/versions", response_model=VersionOut, status_code=status.HTTP_201_CREATED)
def create_version(
    body: VersionIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> VersionOut:
    missing = body.profile.missing_evidence_types()
    if missing:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            {"message": "Every entry, bullet and skill needs an evidence type", "missing": missing},
        )
    ids = body.profile.all_ids()
    if len(ids) != len(set(ids)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Duplicate item ids")
    if body.source_upload_id:
        get_owned_upload(db, user, body.source_upload_id)

    profile = db.scalar(select(ResumeProfile).where(ResumeProfile.user_id == user.id))
    if profile is None:
        profile = ResumeProfile(user_id=user.id, current_version=0)
        db.add(profile)
        db.flush()
    profile.current_version += 1
    pv = ProfileVersion(
        profile_id=profile.id,
        user_id=user.id,
        version=profile.current_version,
        snapshot_json=body.profile.model_dump(mode="json"),
        source_upload_id=body.source_upload_id,
    )
    db.add(pv)
    db.commit()
    return _out(pv)


@router.get("/current", response_model=VersionOut)
def current_version(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _out(_get_version(db, user, None))


@router.get("/versions", response_model=list[VersionSummary])
def list_versions(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(ProfileVersion)
        .where(ProfileVersion.user_id == user.id)
        .order_by(ProfileVersion.version.desc())
    )
    return [VersionSummary(version=r.version, confirmed_at=r.confirmed_at) for r in rows]


@router.get("/versions/{version}", response_model=VersionOut)
def get_version(
    version: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> VersionOut:
    return _out(_get_version(db, user, version))
