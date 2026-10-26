"""Application tracking. The app never submits applications or contacts anyone: it only
records what the user does."""

import uuid
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.db import get_db
from app.jobs import get_owned_job
from app.models import Application, ApplicationEvent, Job, MatchReport, TailoredResume, User

router = APIRouter(prefix="/applications", tags=["applications"])


class Stage(StrEnum):
    discovered = "discovered"
    reviewing = "reviewing"
    saved = "saved"
    resume_tailored = "resume_tailored"
    ready_to_apply = "ready_to_apply"
    applied = "applied"
    recruiter_contacted = "recruiter_contacted"
    interview = "interview"
    offer = "offer"
    rejected = "rejected"
    withdrawn = "withdrawn"


STAGES = [s.value for s in Stage]
TERMINAL = {Stage.offer.value, Stage.rejected.value, Stage.withdrawn.value}


class ApplicationCreate(BaseModel):
    job_id: uuid.UUID
    stage: Stage = Stage.saved
    tailored_resume_id: uuid.UUID | None = None
    applied_at: date | None = None
    contact_name: str | None = Field(default=None, max_length=200)
    contact_email: EmailStr | None = None
    notes: str | None = Field(default=None, max_length=5000)
    follow_up_at: date | None = None
    outcome: str | None = Field(default=None, max_length=200)


class ApplicationUpdate(BaseModel):
    stage: Stage | None = None
    stage_note: str | None = Field(default=None, max_length=500)
    tailored_resume_id: uuid.UUID | None = None
    applied_at: date | None = None
    contact_name: str | None = Field(default=None, max_length=200)
    contact_email: EmailStr | None = None
    notes: str | None = Field(default=None, max_length=5000)
    follow_up_at: date | None = None
    outcome: str | None = Field(default=None, max_length=200)


class JobBrief(BaseModel):
    id: str
    title: str | None
    company: str | None
    location: str | None
    country: str | None
    source_url: str | None
    imported_at: datetime


class MatchBrief(BaseModel):
    id: str
    overall_score: float | None
    band: str
    created_at: datetime


class EventOut(BaseModel):
    from_stage: str | None
    to_stage: str
    note: str | None
    at: datetime


class ApplicationOut(BaseModel):
    id: str
    job: JobBrief
    stage: str
    tailored_resume_id: str | None
    tailored_status: str | None
    applied_at: date | None
    contact_name: str | None
    contact_email: str | None
    notes: str | None
    follow_up_at: date | None
    outcome: str | None
    created_at: datetime
    updated_at: datetime
    latest_match: MatchBrief | None
    events: list[EventOut] | None = None


class ReminderOut(BaseModel):
    id: str
    job_title: str | None
    company: str | None
    stage: str
    follow_up_at: date
    days_until: int
    overdue: bool


class SummaryOut(BaseModel):
    total: int
    active: int
    by_stage: dict[str, int]


def _today() -> date:
    return datetime.now(UTC).date()


def _get_owned(db: Session, user: User, application_id: uuid.UUID) -> Application:
    row = db.scalar(
        select(Application).where(Application.id == application_id, Application.user_id == user.id)
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Application not found")
    return row


def _events(db: Session, row: Application) -> list[ApplicationEvent]:
    return list(
        db.scalars(
            select(ApplicationEvent)
            .where(ApplicationEvent.application_id == row.id)
            .order_by(ApplicationEvent.at)
        )
    )


def _out(db: Session, row: Application, detail: bool = False) -> ApplicationOut:
    job = db.get(Job, row.job_id)
    assert job is not None
    match = db.scalars(
        select(MatchReport)
        .where(MatchReport.job_id == job.id)
        .order_by(MatchReport.created_at.desc())
    ).first()
    tailored = db.get(TailoredResume, row.tailored_resume_id) if row.tailored_resume_id else None
    return ApplicationOut(
        id=str(row.id),
        job=JobBrief(
            id=str(job.id),
            title=job.title,
            company=job.company,
            location=job.location,
            country=job.country,
            source_url=job.source_url,
            imported_at=job.imported_at,
        ),
        stage=row.stage,
        tailored_resume_id=str(row.tailored_resume_id) if row.tailored_resume_id else None,
        tailored_status=tailored.status if tailored else None,
        applied_at=row.applied_at,
        contact_name=row.contact_name,
        contact_email=row.contact_email,
        notes=row.notes,
        follow_up_at=row.follow_up_at,
        outcome=row.outcome,
        created_at=row.created_at,
        updated_at=row.updated_at,
        latest_match=(
            MatchBrief(
                id=str(match.id),
                overall_score=match.overall_score,
                band=match.band,
                created_at=match.created_at,
            )
            if match
            else None
        ),
        events=(
            [
                EventOut(from_stage=e.from_stage, to_stage=e.to_stage, note=e.note, at=e.at)
                for e in _events(db, row)
            ]
            if detail
            else None
        ),
    )


def _linked_tailored(
    db: Session, user: User, job: Job, tailored_id: uuid.UUID | None
) -> TailoredResume | None:
    if tailored_id is None:
        return None
    tr = db.scalar(
        select(TailoredResume).where(
            TailoredResume.id == tailored_id, TailoredResume.user_id == user.id
        )
    )
    if tr is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tailored resume not found")
    if tr.job_id != job.id:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "That tailored resume belongs to a different job"
        )
    return tr


def _check_stage(stage: str, tr: TailoredResume | None) -> None:
    if stage == Stage.resume_tailored.value and tr is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Link a tailored resume before moving to 'resume_tailored'",
        )
    if stage == Stage.ready_to_apply.value and (tr is None or tr.status != "approved"):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "'ready_to_apply' needs an approved tailored resume linked to this application",
        )


@router.post("", response_model=ApplicationOut, status_code=status.HTTP_201_CREATED)
def create_application(
    body: ApplicationCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> ApplicationOut:
    job = get_owned_job(db, user, body.job_id)
    if db.scalar(
        select(Application).where(Application.user_id == user.id, Application.job_id == job.id)
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "This job is already being tracked")
    tr = _linked_tailored(db, user, job, body.tailored_resume_id)
    _check_stage(body.stage.value, tr)
    row = Application(
        user_id=user.id,
        job_id=job.id,
        stage=body.stage.value,
        tailored_resume_id=tr.id if tr else None,
        applied_at=body.applied_at
        or (_today() if body.stage == Stage.applied else None),
        contact_name=body.contact_name,
        contact_email=body.contact_email,
        notes=body.notes,
        follow_up_at=body.follow_up_at,
        outcome=body.outcome,
    )
    db.add(row)
    db.flush()
    db.add(ApplicationEvent(application_id=row.id, from_stage=None, to_stage=row.stage))
    db.commit()
    return _out(db, row, detail=True)


@router.get("", response_model=list[ApplicationOut])
def list_applications(
    stage: Stage | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = select(Application).where(Application.user_id == user.id)
    if stage:
        query = query.where(Application.stage == stage.value)
    rows = db.scalars(query.order_by(Application.updated_at.desc()))
    return [_out(db, r) for r in rows]


@router.get("/summary", response_model=SummaryOut)
def summary(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> SummaryOut:
    by_stage = dict.fromkeys(STAGES, 0)
    for stage in db.scalars(select(Application.stage).where(Application.user_id == user.id)):
        by_stage[stage] = by_stage.get(stage, 0) + 1
    total = sum(by_stage.values())
    active = sum(n for s, n in by_stage.items() if s not in TERMINAL)
    return SummaryOut(total=total, active=active, by_stage=by_stage)


@router.get("/reminders", response_model=list[ReminderOut])
def reminders(
    within_days: int = 7,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Follow-ups that are overdue or due within N days, excluding finished applications."""
    within_days = max(0, min(within_days, 365))
    today = _today()
    limit = today + timedelta(days=within_days)
    rows = db.scalars(
        select(Application)
        .where(
            Application.user_id == user.id,
            Application.follow_up_at.is_not(None),
            Application.follow_up_at <= limit,
            Application.stage.not_in(list(TERMINAL)),
        )
        .order_by(Application.follow_up_at)
    )
    out = []
    for r in rows:
        job = db.get(Job, r.job_id)
        assert r.follow_up_at is not None
        days = (r.follow_up_at - today).days
        out.append(
            ReminderOut(
                id=str(r.id),
                job_title=job.title if job else None,
                company=job.company if job else None,
                stage=r.stage,
                follow_up_at=r.follow_up_at,
                days_until=days,
                overdue=days < 0,
            )
        )
    return out


@router.get("/{application_id}", response_model=ApplicationOut)
def get_application(
    application_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> ApplicationOut:
    return _out(db, _get_owned(db, user, application_id), detail=True)


@router.patch("/{application_id}", response_model=ApplicationOut)
def update_application(
    application_id: uuid.UUID,
    body: ApplicationUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ApplicationOut:
    row = _get_owned(db, user, application_id)
    job = db.get(Job, row.job_id)
    assert job is not None
    data = body.model_dump(exclude_unset=True)
    if "stage" in data and data["stage"] is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "stage cannot be null")
    stage_note = data.pop("stage_note", None)

    tailored_id = data["tailored_resume_id"] if "tailored_resume_id" in data else row.tailored_resume_id
    tr = _linked_tailored(db, user, job, tailored_id)
    new_stage = data["stage"].value if "stage" in data else row.stage
    _check_stage(new_stage, tr)

    for field in ("contact_name", "contact_email", "notes", "follow_up_at", "outcome", "applied_at"):
        if field in data:
            setattr(row, field, data[field])
    row.tailored_resume_id = tr.id if tr else None
    if new_stage != row.stage:
        db.add(
            ApplicationEvent(
                application_id=row.id, from_stage=row.stage, to_stage=new_stage, note=stage_note
            )
        )
        row.stage = new_stage
        if new_stage == Stage.applied.value and row.applied_at is None:
            row.applied_at = _today()
    row.updated_at = datetime.now(UTC)
    db.commit()
    return _out(db, row, detail=True)


@router.delete("/{application_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_application(
    application_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> None:
    row = _get_owned(db, user, application_id)
    for event in _events(db, row):
        db.delete(event)
    db.flush()
    db.delete(row)
    db.commit()
