import uuid
from collections import Counter
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.db import get_db
from app.insights import SkillDemand, add_demand, build_roadmap, weekly_counts
from app.matching import load_config
from app.models import (
    Application,
    ApplicationEvent,
    Job,
    JobRequirement,
    LearningItem,
    MatchReport,
    ProfileVersion,
    User,
)
from app.profile_schema import ProfileData
from app.scoring import MatchResult
from app.skills import normalize_skill

router = APIRouter(tags=["insights"])

PRE_APPLIED = {"applied", "recruiter_contacted", "interview", "offer"}
INTERVIEWED = {"interview", "offer"}


def _extracted_jobs(db: Session, user: User) -> list[Job]:
    return list(db.scalars(select(Job).where(Job.user_id == user.id, Job.status == "extracted")))


def _demand(db: Session, jobs: list[Job]) -> dict[str, SkillDemand]:
    demand: dict[str, SkillDemand] = {}
    if not jobs:
        return demand
    ids = [j.id for j in jobs]
    rows = db.scalars(
        select(JobRequirement).where(
            JobRequirement.job_id.in_(ids),
            JobRequirement.category == "skill",
            JobRequirement.normalized_skill.is_not(None),
        )
    )
    for r in rows:
        skill = normalize_skill(r.normalized_skill or "")
        if skill:
            add_demand(demand, r.job_id, skill, r.kind)
    return demand


def _latest_profile(db: Session, user: User) -> ProfileData | None:
    pv = db.scalars(
        select(ProfileVersion).where(ProfileVersion.user_id == user.id).order_by(ProfileVersion.version.desc())
    ).first()
    return ProfileData.model_validate(pv.snapshot_json) if pv else None


@router.get("/insights/roadmap")
def roadmap(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    jobs = _extracted_jobs(db, user)
    learning = {
        r.skill: (r.status, r.notes) for r in db.scalars(select(LearningItem).where(LearningItem.user_id == user.id))
    }
    result = build_roadmap(_latest_profile(db, user), _demand(db, jobs), load_config(db, user), learning)
    result["jobs_analysed"] = len(jobs)
    return result


@router.get("/insights/overview")
def overview(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    today = datetime.now(UTC).date()
    jobs = list(db.scalars(select(Job).where(Job.user_id == user.id)))
    job_by_id = {j.id: j for j in jobs}

    # latest match per job
    latest: dict[uuid.UUID, MatchReport] = {}
    for m in db.scalars(select(MatchReport).where(MatchReport.user_id == user.id).order_by(MatchReport.created_at)):
        latest[m.job_id] = m
    bands = Counter(m.band for m in latest.values())
    missing_quals: Counter[str] = Counter()
    first_text: dict[str, str] = {}
    for m in latest.values():
        for r in MatchResult.model_validate(m.result_json).results:
            if r.category == "qualification" and r.status == "missing":
                key = r.text.strip().lower()
                missing_quals[key] += 1
                first_text.setdefault(key, r.text.strip())

    # applications
    apps = list(db.scalars(select(Application).where(Application.user_id == user.id)))
    reached: dict[uuid.UUID, set[str]] = {a.id: {a.stage} for a in apps}
    first_applied: dict[uuid.UUID, Any] = {}
    if apps:
        events = db.scalars(
            select(ApplicationEvent)
            .where(ApplicationEvent.application_id.in_([a.id for a in apps]))
            .order_by(ApplicationEvent.at)
        )
        for e in events:
            reached[e.application_id].add(e.to_stage)
            if e.to_stage == "applied":
                first_applied.setdefault(e.application_id, e.at.date())

    def applied(a: Application) -> bool:
        return a.applied_at is not None or bool(reached[a.id] & PRE_APPLIED)

    applied_days = []
    for a in apps:
        if applied(a):
            day = a.applied_at or first_applied.get(a.id)
            if day:
                applied_days.append(day)
    applied_apps = [a for a in apps if applied(a)]
    interviews = [a for a in applied_apps if reached[a.id] & INTERVIEWED]
    offers = [a for a in applied_apps if "offer" in reached[a.id]]

    def tally(key_fn) -> list[dict[str, Any]]:
        rows: dict[str, dict[str, Any]] = {}
        for a in apps:
            job = job_by_id.get(a.job_id)
            key = key_fn(job) or "unknown"
            row = rows.setdefault(key, {"name": key, "applications": 0, "applied": 0, "interviews": 0, "offers": 0, "rejected": 0})
            row["applications"] += 1
            row["applied"] += 1 if applied(a) else 0
            row["interviews"] += 1 if reached[a.id] & INTERVIEWED else 0
            row["offers"] += 1 if "offer" in reached[a.id] else 0
            row["rejected"] += 1 if "rejected" in reached[a.id] else 0
        return sorted(rows.values(), key=lambda r: (-r["applications"], r["name"]))[:10]

    demand = _demand(db, [j for j in jobs if j.status == "extracted"])
    top_skills = sorted(demand.values(), key=lambda d: (-len(d.job_ids), -d.weight, d.skill))[:15]
    stage_counts = Counter(a.stage for a in apps)

    return {
        "jobs_total": len(jobs),
        "jobs_per_week": weekly_counts([j.imported_at.date() for j in jobs], today),
        "matches": {"jobs_scored": len(latest), "by_band": dict(bands)},
        "applications": {
            "total": len(apps),
            "applied": len(applied_apps),
            "interviews": len(interviews),
            "offers": len(offers),
            "interview_rate": round(len(interviews) / len(applied_apps), 3) if applied_apps else None,
            "applied_per_week": weekly_counts(applied_days, today),
            "by_stage": dict(stage_counts),
        },
        "top_skills": [
            {"skill": d.skill, "jobs": len(d.job_ids), "mandatory_jobs": len(d.mandatory_job_ids)} for d in top_skills
        ],
        "missing_qualifications": [
            {"text": first_text[k], "jobs": n} for k, n in sorted(missing_quals.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
        ],
        "by_title": tally(lambda j: (j.title or "").strip().lower() if j else None),
        "by_source": tally(lambda j: j.source_type if j else None),
    }


class LearningIn(BaseModel):
    status: Literal["todo", "in_progress", "done"]
    notes: str | None = Field(default=None, max_length=1000)


class LearningOut(BaseModel):
    skill: str
    status: str
    notes: str | None
    reminder: str | None = None


DONE_REMINDER = (
    "Marking this done does not change your profile. To use it, add it under Resume as homelab/project "
    "or training evidence (professional only if you use it at work), then re-run your matches."
)


def _skill_key(raw: str) -> str:
    skill = normalize_skill(raw)
    if not skill or len(skill) > 100:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid skill name")
    return skill


@router.get("/learning", response_model=list[LearningOut])
def list_learning(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(LearningItem).where(LearningItem.user_id == user.id).order_by(LearningItem.skill))
    return [LearningOut(skill=r.skill, status=r.status, notes=r.notes) for r in rows]


@router.put("/learning/{skill:path}", response_model=LearningOut)
def put_learning(
    skill: str, body: LearningIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> LearningOut:
    key = _skill_key(skill)
    row = db.scalar(select(LearningItem).where(LearningItem.user_id == user.id, LearningItem.skill == key))
    if row is None:
        row = LearningItem(user_id=user.id, skill=key, status=body.status, notes=body.notes)
        db.add(row)
    else:
        row.status, row.notes = body.status, body.notes
        row.updated_at = datetime.now(UTC)
    db.commit()
    return LearningOut(
        skill=row.skill, status=row.status, notes=row.notes,
        reminder=DONE_REMINDER if row.status == "done" else None,
    )


@router.delete("/learning/{skill:path}", status_code=status.HTTP_204_NO_CONTENT)
def delete_learning(skill: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> None:
    key = _skill_key(skill)
    row = db.scalar(select(LearningItem).where(LearningItem.user_id == user.id, LearningItem.skill == key))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    db.delete(row)
    db.commit()
