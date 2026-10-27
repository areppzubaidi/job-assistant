import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Literal, cast

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.db import get_db
from app.discovery import Fetcher, job_text, poll_source
from app.jobs import content_hash
from app.limits import limit_llm, limit_poll
from app.llm import LLMError, LLMProvider, get_llm_provider, provider_dep
from app.models import (
    DiscoveredJob,
    Job,
    JobSource,
    Notification,
    SearchProfile,
    User,
    UserSettings,
)
from app.notify import smtp_configured, smtp_sender
from app.parse_job import run_extract
from app.safe_fetch import UnsafeUrl, fetch_url, validate_url

router = APIRouter(tags=["discovery"])

# One name for the notify mode, used by the request model and the response conversion below. The
# database column is a plain String(10), so the ORM hands back `str` even though only these three
# values are ever written — this records that guarantee once instead of scattering `type: ignore`
# through every response builder.
NotifyMode = Literal["off", "instant", "daily"]


def get_fetcher() -> Fetcher:
    return fetch_url


def optional_provider() -> LLMProvider | None:
    try:
        return get_llm_provider()
    except LLMError:
        return None


def get_email_sender() -> Callable[[str, str, str], None] | None:
    return smtp_sender()


# ---------------------------------------------------------------- sources


class SourceIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    url: str = Field(min_length=8, max_length=2000)
    enabled: bool = True

    @field_validator("url")
    @classmethod
    def _safe(cls, v: str) -> str:
        try:
            return validate_url(v)
        except UnsafeUrl as exc:
            raise ValueError(str(exc)) from exc


class SourceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    enabled: bool | None = None


class SourceOut(BaseModel):
    id: str
    name: str
    url: str
    enabled: bool
    last_checked_at: datetime | None
    last_status: str | None
    last_error: str | None
    consecutive_failures: int
    new_count: int = 0


class PollOut(BaseModel):
    sources: int
    new_items: int
    matched: int
    errors: list[str]


def _source_out(db: Session, s: JobSource) -> SourceOut:
    count = db.scalar(
        select(func.count()).select_from(DiscoveredJob).where(
            DiscoveredJob.source_id == s.id, DiscoveredJob.status == "new"
        )
    )
    return SourceOut(
        id=str(s.id), name=s.name, url=s.url, enabled=s.enabled, last_checked_at=s.last_checked_at,
        last_status=s.last_status, last_error=s.last_error,
        consecutive_failures=s.consecutive_failures, new_count=count or 0,
    )


def _owned(db: Session, model, user: User, row_id: uuid.UUID, what: str):
    row = db.scalar(select(model).where(model.id == row_id, model.user_id == user.id))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{what} not found")
    return row


@router.post("/sources", response_model=SourceOut, status_code=status.HTTP_201_CREATED)
def create_source(body: SourceIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.config import settings

    count = db.scalar(select(func.count()).select_from(JobSource).where(JobSource.user_id == user.id)) or 0
    if count >= settings.max_sources_per_user:
        raise HTTPException(status.HTTP_409_CONFLICT, "Source limit reached")
    if db.scalar(select(JobSource).where(JobSource.user_id == user.id, JobSource.url == body.url)):
        raise HTTPException(status.HTTP_409_CONFLICT, "You already added this feed")
    row = JobSource(user_id=user.id, name=body.name.strip(), url=body.url, enabled=body.enabled)
    db.add(row)
    db.commit()
    return _source_out(db, row)


@router.get("/sources", response_model=list[SourceOut])
def list_sources(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(JobSource).where(JobSource.user_id == user.id).order_by(JobSource.created_at))
    return [_source_out(db, r) for r in rows]


@router.patch("/sources/{source_id}", response_model=SourceOut)
def update_source(
    source_id: uuid.UUID, body: SourceUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    row = _owned(db, JobSource, user, source_id, "Source")
    data = body.model_dump(exclude_unset=True)
    if data.get("name"):
        row.name = data["name"].strip()
    if data.get("enabled") is not None:
        row.enabled = data["enabled"]
    db.commit()
    return _source_out(db, row)


@router.delete("/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_source(source_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> None:
    row = _owned(db, JobSource, user, source_id, "Source")
    db.execute(delete(DiscoveredJob).where(DiscoveredJob.source_id == row.id))
    db.delete(row)
    db.commit()


@router.post("/sources/{source_id}/poll", response_model=PollOut, dependencies=[Depends(limit_poll)])
def poll_one(
    source_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    fetcher: Fetcher = Depends(get_fetcher),
    provider: LLMProvider | None = Depends(optional_provider),
    sender=Depends(get_email_sender),
) -> PollOut:
    row = _owned(db, JobSource, user, source_id, "Source")
    result = poll_source(db, row, fetcher, provider, sender=sender)
    return PollOut(
        sources=1, new_items=result.new_items, matched=result.matched,
        errors=[result.error] if result.error else [],
    )


@router.post("/discovery/poll", response_model=PollOut, dependencies=[Depends(limit_poll)])
def poll_all(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    fetcher: Fetcher = Depends(get_fetcher),
    provider: LLMProvider | None = Depends(optional_provider),
    sender=Depends(get_email_sender),
) -> PollOut:
    sources = list(db.scalars(select(JobSource).where(JobSource.user_id == user.id, JobSource.enabled.is_(True))))
    out = PollOut(sources=len(sources), new_items=0, matched=0, errors=[])
    for s in sources:
        r = poll_source(db, s, fetcher, provider, sender=sender)
        out.new_items += r.new_items
        out.matched += r.matched
        if r.error:
            out.errors.append(f"{s.name}: {r.error}")
    return out


# ---------------------------------------------------------------- search profiles


class ProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    include_any: list[str] = Field(default_factory=list, max_length=30)
    exclude_any: list[str] = Field(default_factory=list, max_length=30)
    max_age_days: int = Field(default=14, ge=1, le=90)
    notify: Literal["off", "instant", "daily"] = "instant"
    auto_analyse: bool = False
    min_score: float | None = Field(default=None, ge=0, le=100)
    enabled: bool = True

    @field_validator("include_any", "exclude_any")
    @classmethod
    def _clean(cls, v: list[str]) -> list[str]:
        out = []
        for k in v:
            k = " ".join(k.split()).lower()
            if k and len(k) <= 60 and k not in out:
                out.append(k)
        return out

    @model_validator(mode="after")
    def _auto_needs_threshold(self) -> "ProfileIn":
        if self.auto_analyse and self.min_score is None:
            raise ValueError("auto_analyse needs a min_score")
        return self


class ProfileOut(ProfileIn):
    id: str


def _profile_out(p: SearchProfile) -> ProfileOut:
    return ProfileOut(
        id=str(p.id), name=p.name, include_any=p.include_any, exclude_any=p.exclude_any,
        max_age_days=p.max_age_days, notify=cast(NotifyMode, p.notify), auto_analyse=p.auto_analyse,
        min_score=p.min_score, enabled=p.enabled,
    )


@router.post("/search-profiles", response_model=ProfileOut, status_code=status.HTTP_201_CREATED)
def create_profile(body: ProfileIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.config import settings

    count = db.scalar(select(func.count()).select_from(SearchProfile).where(SearchProfile.user_id == user.id)) or 0
    if count >= settings.max_profiles_per_user:
        raise HTTPException(status.HTTP_409_CONFLICT, "Search profile limit reached")
    row = SearchProfile(user_id=user.id, **body.model_dump())
    db.add(row)
    db.commit()
    return _profile_out(row)


@router.get("/search-profiles", response_model=list[ProfileOut])
def list_profiles(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(SearchProfile).where(SearchProfile.user_id == user.id).order_by(SearchProfile.created_at))
    return [_profile_out(r) for r in rows]


@router.put("/search-profiles/{profile_id}", response_model=ProfileOut)
def replace_profile(
    profile_id: uuid.UUID, body: ProfileIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    row = _owned(db, SearchProfile, user, profile_id, "Search profile")
    for k, v in body.model_dump().items():
        setattr(row, k, v)
    db.commit()
    return _profile_out(row)


@router.delete("/search-profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_profile(profile_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> None:
    row = _owned(db, SearchProfile, user, profile_id, "Search profile")
    db.delete(row)
    db.commit()


# ---------------------------------------------------------------- discovered inbox


class DiscoveredOut(BaseModel):
    id: str
    source_id: str
    title: str
    company: str | None
    link: str | None
    summary: str
    published_at: datetime | None
    first_seen_at: datetime
    status: str
    job_id: str | None
    matched_profile_ids: list[str]
    score: float | None


class ImportIn(BaseModel):
    raw_text: str | None = Field(default=None, max_length=30000)


def _dj_out(d: DiscoveredJob) -> DiscoveredOut:
    return DiscoveredOut(
        id=str(d.id), source_id=str(d.source_id), title=d.title, company=d.company, link=d.link,
        summary=d.summary[:600], published_at=d.published_at, first_seen_at=d.first_seen_at,
        status=d.status, job_id=str(d.job_id) if d.job_id else None,
        matched_profile_ids=d.matched_profile_ids, score=d.score,
    )


@router.get("/discovered", response_model=list[DiscoveredOut])
def list_discovered(
    status_filter: Literal["new", "dismissed", "imported", "all"] = "new",
    matched_only: bool = False,
    limit: int = 100,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = select(DiscoveredJob).where(DiscoveredJob.user_id == user.id)
    if status_filter != "all":
        query = query.where(DiscoveredJob.status == status_filter)
    rows = db.scalars(query.order_by(DiscoveredJob.first_seen_at.desc()).limit(max(1, min(limit, 300))))
    out = [_dj_out(r) for r in rows]
    return [o for o in out if o.matched_profile_ids] if matched_only else out


@router.post("/discovered/{item_id}/dismiss", response_model=DiscoveredOut)
def dismiss(item_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = _owned(db, DiscoveredJob, user, item_id, "Item")
    row.status = "dismissed"
    row.digest_pending = False
    db.commit()
    return _dj_out(row)


@router.post("/discovered/{item_id}/import", dependencies=[Depends(limit_llm)])
def import_discovered(
    item_id: uuid.UUID,
    background: BackgroundTasks,
    body: ImportIn | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    provider: LLMProvider = Depends(provider_dep),
) -> dict[str, str]:
    row = _owned(db, DiscoveredJob, user, item_id, "Item")
    text = ((body.raw_text if body and body.raw_text else None) or job_text(row)).strip()
    if len(text) < 100:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "This feed entry is too short to analyse. Open the posting and paste the full description.",
        )
    digest = content_hash(text)
    job = db.scalar(select(Job).where(Job.user_id == user.id, Job.content_hash == digest))
    if job is None:
        job = Job(
            user_id=user.id, raw_text=text, content_hash=digest, source_url=row.link,
            source_type="feed", status="uploaded",
        )
        db.add(job)
        db.commit()
        background.add_task(run_extract, job.id, provider)
    row.job_id = job.id
    row.status = "imported"
    row.digest_pending = False
    db.commit()
    return {"job_id": str(job.id)}


# ---------------------------------------------------------------- notifications


class NotificationOut(BaseModel):
    id: str
    kind: str
    title: str
    body: str
    link: str | None
    created_at: datetime
    read: bool


class SettingsOut(BaseModel):
    email_alerts: bool
    email_configured: bool


class SettingsIn(BaseModel):
    email_alerts: bool


def _note_out(n: Notification) -> NotificationOut:
    return NotificationOut(
        id=str(n.id), kind=n.kind, title=n.title, body=n.body, link=n.link,
        created_at=n.created_at, read=n.read_at is not None,
    )


@router.get("/notifications", response_model=list[NotificationOut])
def list_notifications(
    unread_only: bool = False, limit: int = 50, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    query = select(Notification).where(Notification.user_id == user.id)
    if unread_only:
        query = query.where(Notification.read_at.is_(None))
    rows = db.scalars(query.order_by(Notification.created_at.desc()).limit(max(1, min(limit, 200))))
    return [_note_out(r) for r in rows]


@router.get("/notifications/unread-count")
def unread_count(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, int]:
    n = db.scalar(
        select(func.count()).select_from(Notification).where(
            Notification.user_id == user.id, Notification.read_at.is_(None)
        )
    )
    return {"count": n or 0}


@router.post("/notifications/read-all", status_code=status.HTTP_204_NO_CONTENT)
def read_all(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> None:
    from datetime import UTC

    for n in db.scalars(select(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None))):
        n.read_at = datetime.now(UTC)
    db.commit()


@router.post("/notifications/{note_id}/read", response_model=NotificationOut)
def read_one(note_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from datetime import UTC

    row = _owned(db, Notification, user, note_id, "Notification")
    if row.read_at is None:
        row.read_at = datetime.now(UTC)
        db.commit()
    return _note_out(row)


@router.get("/notification-settings", response_model=SettingsOut)
def get_settings(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> SettingsOut:
    row = db.scalar(select(UserSettings).where(UserSettings.user_id == user.id))
    return SettingsOut(email_alerts=bool(row and row.email_alerts), email_configured=smtp_configured())


@router.put("/notification-settings", response_model=SettingsOut)
def put_settings(body: SettingsIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> SettingsOut:
    row = db.scalar(select(UserSettings).where(UserSettings.user_id == user.id))
    if row is None:
        row = UserSettings(user_id=user.id, email_alerts=body.email_alerts)
        db.add(row)
    else:
        row.email_alerts = body.email_alerts
    db.commit()
    return SettingsOut(email_alerts=row.email_alerts, email_configured=smtp_configured())
