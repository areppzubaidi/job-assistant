import uuid
from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.db import get_db
from app.job_schema import Category, Kind, Requirement
from app.jobs import get_owned_job, load_requirements
from app.models import MatchReport, ProfileVersion, ScoringConfigRow, User
from app.profile import _get_version
from app.profile_schema import ProfileData
from app.scoring import ALGORITHM_VERSION, JobFacts, MatchResult, ScoringConfig, score_match

router = APIRouter(tags=["matching"])


class MatchRequest(BaseModel):
    profile_version: int | None = None


class MatchOut(BaseModel):
    id: str
    job_id: str
    profile_version: int
    as_of: date
    created_at: datetime
    result: MatchResult


class MatchSummary(BaseModel):
    id: str
    profile_version: int
    overall_score: float | None
    band: str
    created_at: datetime


def load_config(db: Session, user: User) -> ScoringConfig:
    row = db.scalar(select(ScoringConfigRow).where(ScoringConfigRow.user_id == user.id))
    return ScoringConfig.model_validate(row.config_json) if row else ScoringConfig()


def _out(report: MatchReport) -> MatchOut:
    return MatchOut(
        id=str(report.id),
        job_id=str(report.job_id),
        profile_version=report.profile_version_number,
        as_of=report.as_of,
        created_at=report.created_at,
        result=MatchResult.model_validate(report.result_json),
    )


def _get_report(db: Session, user: User, match_id: uuid.UUID) -> MatchReport:
    report = db.scalar(
        select(MatchReport).where(MatchReport.id == match_id, MatchReport.user_id == user.id)
    )
    if report is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Match report not found")
    return report


def build_report(db: Session, user: User, job, pv: ProfileVersion) -> MatchReport:
    """Score a job against a profile version and add the report to the session (not committed)."""
    profile = ProfileData.model_validate(pv.snapshot_json)
    config = load_config(db, user)
    requirements = [
        Requirement(
            id=str(r.id),
            text=r.text,
            # The ORM column is a plain String; the schema wants the StrEnum. Constructing the enum
            # validates the stored value instead of casting past it — a bad row raises here rather
            # than silently becoming an untyped string downstream.
            kind=Kind(r.kind),
            category=Category(r.category),
            normalized_skill=r.normalized_skill,
            min_years=r.min_years,
        )
        for r in load_requirements(db, job)
    ]
    facts = JobFacts(
        years_required=job.years_required,
        work_arrangement=job.work_arrangement,
        country=job.country,
        location=job.location,
    )
    as_of = datetime.now(UTC).date()
    result = score_match(profile, facts, requirements, config, as_of)

    report = MatchReport(
        user_id=user.id,
        job_id=job.id,
        profile_version_id=pv.id,
        profile_version_number=pv.version,
        algorithm_version=ALGORITHM_VERSION,
        as_of=as_of,
        job_snapshot=facts.model_dump(mode="json"),
        requirements_snapshot=[r.model_dump(mode="json") for r in requirements],
        config_snapshot=config.model_dump(mode="json"),
        result_json=result.model_dump(mode="json"),
        overall_score=result.overall_score,
        band=result.band,
    )
    db.add(report)
    db.flush()
    return report


@router.get("/scoring-config", response_model=ScoringConfig)
def get_scoring_config(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return load_config(db, user)


@router.put("/scoring-config", response_model=ScoringConfig)
def put_scoring_config(
    body: ScoringConfig, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    row = db.scalar(select(ScoringConfigRow).where(ScoringConfigRow.user_id == user.id))
    payload = body.model_dump(mode="json")
    if row is None:
        db.add(ScoringConfigRow(user_id=user.id, config_json=payload))
    else:
        row.config_json = payload
    db.commit()
    return body


@router.post("/jobs/{job_id}/match", response_model=MatchOut, status_code=status.HTTP_201_CREATED)
def create_match(
    job_id: uuid.UUID,
    body: MatchRequest | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MatchOut:
    job = get_owned_job(db, user, job_id)
    if job.status != "extracted":
        raise HTTPException(
            status.HTTP_409_CONFLICT, "The job description has not been analysed successfully"
        )
    version_number = body.profile_version if body else None
    try:
        pv = _get_version(db, user, version_number)
    except HTTPException as exc:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Confirm a master profile before matching"
        ) from exc

    report = build_report(db, user, job, pv)
    db.commit()
    return _out(report)


@router.get("/jobs/{job_id}/matches", response_model=list[MatchSummary])
def list_matches(
    job_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    job = get_owned_job(db, user, job_id)
    rows = db.scalars(
        select(MatchReport)
        .where(MatchReport.job_id == job.id, MatchReport.user_id == user.id)
        .order_by(MatchReport.created_at.desc())
    )
    return [
        MatchSummary(
            id=str(r.id),
            profile_version=r.profile_version_number,
            overall_score=r.overall_score,
            band=r.band,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.get("/matches/{match_id}", response_model=MatchOut)
def get_match(
    match_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> MatchOut:
    return _out(_get_report(db, user, match_id))


@router.post("/matches/{match_id}/verify")
def verify_match(
    match_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, bool]:
    """Recompute from the stored snapshots and confirm the score is reproducible."""
    report = _get_report(db, user, match_id)
    pv = db.get(ProfileVersion, report.profile_version_id)
    if pv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Profile version no longer exists")
    result = score_match(
        ProfileData.model_validate(pv.snapshot_json),
        JobFacts.model_validate(report.job_snapshot),
        [Requirement.model_validate(r) for r in report.requirements_snapshot],
        ScoringConfig.model_validate(report.config_snapshot),
        report.as_of,
    )
    return {"reproduced": result.model_dump(mode="json") == report.result_json}
