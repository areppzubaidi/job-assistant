import hashlib
import re
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.auth import get_current_user
from app.db import get_db
from app.job_schema import Category, Kind, WorkArrangement
from app.limits import limit_llm
from app.llm import LLMProvider, provider_dep
from app.models import (
    Application,
    ApplicationDoc,
    ApplicationEvent,
    DiscoveredJob,
    Export,
    Job,
    JobRequirement,
    MatchReport,
    TailoredChange,
    TailoredResume,
    User,
)
from app.parse_job import MAX_REQUIREMENTS, run_extract
from app.skills import normalize_skill

router = APIRouter(prefix="/jobs", tags=["jobs"])


class JobCreate(BaseModel):
    raw_text: str = Field(min_length=100, max_length=30000)
    source_url: str | None = Field(default=None, max_length=2000)

    @field_validator("source_url")
    @classmethod
    def _http_only(cls, v: str | None) -> str | None:
        if v and not re.match(r"^https?://", v, re.IGNORECASE):
            raise ValueError("source_url must start with http:// or https://")
        return v


class JobUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    company: str | None = Field(default=None, max_length=200)
    location: str | None = Field(default=None, max_length=200)
    country: str | None = Field(default=None, max_length=100)
    work_arrangement: WorkArrangement | None = None
    salary_min: int | None = Field(default=None, ge=0)
    salary_max: int | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, max_length=10)
    years_required: float | None = Field(default=None, ge=0, le=40)
    employment_type: str | None = Field(default=None, max_length=50)
    source_url: str | None = Field(default=None, max_length=2000)


class RequirementIn(BaseModel):
    id: uuid.UUID | None = None
    text: str = Field(min_length=1, max_length=500)
    kind: Kind = Kind.mandatory
    category: Category
    normalized_skill: str | None = Field(default=None, max_length=100)
    min_years: float | None = Field(default=None, ge=0, le=40)


class RequirementsIn(BaseModel):
    requirements: list[RequirementIn] = Field(max_length=MAX_REQUIREMENTS)


class RequirementOut(BaseModel):
    id: str
    text: str
    kind: str
    category: str
    normalized_skill: str | None
    min_years: float | None


class JobOut(BaseModel):
    id: str
    status: str
    title: str | None
    company: str | None
    location: str | None
    country: str | None
    work_arrangement: str | None
    salary_min: int | None
    salary_max: int | None
    currency: str | None
    years_required: float | None
    employment_type: str | None
    source_type: str
    source_url: str | None
    imported_at: datetime
    last_verified_at: datetime
    error: str | None
    requirements: list[RequirementOut]


class JobDetail(JobOut):
    raw_text: str


def content_hash(text: str) -> str:
    normalized = re.sub(r"\s+", " ", text.strip().lower())
    return hashlib.sha256(normalized.encode()).hexdigest()


def get_owned_job(db: Session, user: User, job_id: uuid.UUID) -> Job:
    job = db.scalar(select(Job).where(Job.id == job_id, Job.user_id == user.id))
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return job


def load_requirements(db: Session, job: Job) -> list[JobRequirement]:
    return list(
        db.scalars(
            select(JobRequirement)
            .where(JobRequirement.job_id == job.id)
            .order_by(JobRequirement.position)
        )
    )


def _out(db: Session, job: Job, with_raw: bool = False) -> JobOut:
    # Annotated as dict[str, Any] on purpose: the keys are known here but `dict(...)` makes mypy infer
    # one big union of every value type, and that union then cannot be unpacked into two different
    # Pydantic models (JobDetail and JobOut) which expect narrower, different types per field.
    data: dict[str, Any] = dict(
        id=str(job.id),
        status=job.status,
        title=job.title,
        company=job.company,
        location=job.location,
        country=job.country,
        work_arrangement=job.work_arrangement,
        salary_min=job.salary_min,
        salary_max=job.salary_max,
        currency=job.currency,
        years_required=job.years_required,
        employment_type=job.employment_type,
        source_type=job.source_type,
        source_url=job.source_url,
        imported_at=job.imported_at,
        last_verified_at=job.last_verified_at,
        error=job.error,
        requirements=[
            RequirementOut(
                id=str(r.id),
                text=r.text,
                kind=r.kind,
                category=r.category,
                normalized_skill=r.normalized_skill,
                min_years=r.min_years,
            )
            for r in load_requirements(db, job)
        ],
    )
    return JobDetail(**data, raw_text=job.raw_text) if with_raw else JobOut(**data)


@router.post(
    "",
    response_model=JobOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(limit_llm)],
)
def create_job(
    body: JobCreate,
    response: Response,
    background: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    provider: LLMProvider = Depends(provider_dep),
) -> JobOut:
    digest = content_hash(body.raw_text)
    existing = db.scalar(select(Job).where(Job.user_id == user.id, Job.content_hash == digest))
    if existing:
        response.status_code = status.HTTP_200_OK
        return _out(db, existing)
    job = Job(
        user_id=user.id,
        raw_text=body.raw_text.strip(),
        content_hash=digest,
        source_url=body.source_url,
        source_type="manual_paste",
        status="uploaded",
    )
    db.add(job)
    db.commit()
    background.add_task(run_extract, job.id, provider)
    return _out(db, job)


@router.get("", response_model=list[JobOut])
def list_jobs(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(Job).where(Job.user_id == user.id).order_by(Job.imported_at.desc())
    )
    return [_out(db, j) for j in rows]


@router.get("/{job_id}", response_model=JobDetail)
def get_job(job_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _out(db, get_owned_job(db, user, job_id), with_raw=True)


@router.patch("/{job_id}", response_model=JobOut)
def update_job(
    job_id: uuid.UUID,
    body: JobUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JobOut:
    job = get_owned_job(db, user, job_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(job, field, value.value if hasattr(value, "value") else value)
    db.commit()
    return _out(db, job)


@router.put("/{job_id}/requirements", response_model=JobOut)
def replace_requirements(
    job_id: uuid.UUID,
    body: RequirementsIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JobOut:
    job = get_owned_job(db, user, job_id)
    existing = {r.id: r for r in load_requirements(db, job)}
    keep: set[uuid.UUID] = set()
    for position, item in enumerate(body.requirements):
        norm = normalize_skill(item.normalized_skill) if item.normalized_skill else None
        row = existing.get(item.id) if item.id else None
        if row is None:
            row = JobRequirement(
                job_id=job.id,
                text=item.text.strip(),
                kind=item.kind.value,
                category=item.category.value,
                normalized_skill=norm,
                min_years=item.min_years,
                position=position,
            )
            db.add(row)
            db.flush()
        else:
            row.text = item.text.strip()
            row.kind = item.kind.value
            row.category = item.category.value
            row.normalized_skill = norm
            row.min_years = item.min_years
            row.position = position
        keep.add(row.id)
    for rid, row in existing.items():
        if rid not in keep:
            db.delete(row)
    db.commit()
    return _out(db, job)


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_job(
    job_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> None:
    job = get_owned_job(db, user, job_id)
    for doc in list(db.scalars(select(ApplicationDoc).where(ApplicationDoc.job_id == job.id))):
        db.delete(doc)
    db.flush()
    for dj in db.scalars(select(DiscoveredJob).where(DiscoveredJob.job_id == job.id)):
        dj.job_id = None
        dj.status = "dismissed"
    db.flush()
    for app_row in list(db.scalars(select(Application).where(Application.job_id == job.id))):
        for ev in db.scalars(
            select(ApplicationEvent).where(ApplicationEvent.application_id == app_row.id)
        ):
            db.delete(ev)
        db.flush()
        db.delete(app_row)
    db.flush()
    for tr in list(db.scalars(select(TailoredResume).where(TailoredResume.job_id == job.id))):
        for ex in list(db.scalars(select(Export).where(Export.tailored_id == tr.id))):
            storage.delete(ex.storage_key)
            db.delete(ex)
        db.flush()
        for ch in db.scalars(select(TailoredChange).where(TailoredChange.tailored_id == tr.id)):
            db.delete(ch)
        db.flush()
        db.delete(tr)
    db.flush()
    for model in (MatchReport, JobRequirement):
        for row in db.scalars(select(model).where(model.job_id == job.id)):
            db.delete(row)
    db.flush()
    db.delete(job)
    db.commit()
