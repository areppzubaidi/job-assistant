"""Feed discovery: poll sources, match against saved search profiles, notify, optionally
auto-analyse and score matches with the existing deterministic pipeline."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.feeds import FeedError, dedupe_hash, parse_feed
from app.jobs import content_hash
from app.llm.base import LLMProvider
from app.matching import build_report
from app.models import (
    Application,
    DiscoveredJob,
    Job,
    JobSource,
    SearchProfile,
    User,
)
from app.notify import EmailSender, notify
from app.parse_job import run_extract
from app.profile import _get_version
from app.safe_fetch import FetchError, UnsafeUrl
from app.skills import contains_term

logger = logging.getLogger(__name__)
Fetcher = Callable[[str], bytes]
TERMINAL = ("offer", "rejected", "withdrawn")


@dataclass
class PollResult:
    new_items: int = 0
    matched: int = 0
    error: str | None = None


def job_text(dj: DiscoveredJob) -> str:
    return "\n".join(filter(None, [dj.title, dj.company, dj.summary])).strip()


def matches_profile(
    title: str, summary: str, published: datetime | None, profile: SearchProfile, now: datetime
) -> bool:
    text = f"{title}\n{summary}".lower()
    include = [k.lower() for k in profile.include_any]
    exclude = [k.lower() for k in profile.exclude_any]
    if include and not any(contains_term(text, k) for k in include):
        return False
    if any(contains_term(text, k) for k in exclude):
        return False
    if published is not None and (now - published).days > profile.max_age_days:
        return False
    return True


def analyse_discovered(
    db: Session,
    user: User,
    dj: DiscoveredJob,
    profiles: list[SearchProfile],
    provider: LLMProvider,
    sender: EmailSender | None,
) -> None:
    """Create the job, extract its requirements, score it, and notify if it clears a threshold."""
    text = job_text(dj)
    if len(text) < 100:
        return
    digest = content_hash(text)
    job = db.scalar(select(Job).where(Job.user_id == user.id, Job.content_hash == digest))
    if job is None:
        job = Job(
            user_id=user.id, raw_text=text, content_hash=digest, source_url=dj.link,
            source_type="feed", status="uploaded",
        )
        db.add(job)
        db.commit()
        run_extract(job.id, provider)
        db.refresh(job)
    dj.job_id = job.id
    dj.status = "imported"
    if job.status != "extracted":
        db.commit()
        return
    try:
        pv = _get_version(db, user, None)
    except HTTPException:
        db.commit()
        return
    report = build_report(db, user, job, pv)
    dj.score = report.overall_score
    db.commit()
    if report.overall_score is None:
        return
    for profile in profiles:
        if profile.min_score is not None and report.overall_score >= profile.min_score:
            notify(
                db, user.id, "job_match",
                f"{report.overall_score:g}% match: {dj.title}",
                f"{dj.title}{' · ' + dj.company if dj.company else ''}\n"
                f"Matched search profile: {profile.name}\nBand: {report.band}\n"
                "This is an alignment estimate, not a hiring probability.",
                f"/jobs/{job.id}", f"scored:{dj.id}", sender,
            )
            break
    db.commit()


def poll_source(
    db: Session,
    source: JobSource,
    fetcher: Fetcher,
    provider: LLMProvider | None = None,
    now: datetime | None = None,
    sender: EmailSender | None = None,
) -> PollResult:
    now = now or datetime.now(UTC)
    source.last_checked_at = now
    try:
        items = parse_feed(fetcher(source.url), settings.max_feed_items)
    except (FeedError, FetchError, UnsafeUrl) as exc:
        return _fail(db, source, str(exc))
    except Exception as exc:
        logger.error("feed poll failed: %s", type(exc).__name__)
        return _fail(db, source, "Unexpected error while reading the feed")

    source.last_status, source.last_error, source.consecutive_failures = "ok", None, 0
    user = db.get(User, source.user_id)
    assert user is not None
    profiles = list(
        db.scalars(
            select(SearchProfile).where(SearchProfile.user_id == user.id, SearchProfile.enabled.is_(True))
        )
    )
    hashes = {dedupe_hash(i): i for i in items}
    known = set(
        db.scalars(
            select(DiscoveredJob.dedupe_hash).where(
                DiscoveredJob.user_id == user.id, DiscoveredJob.dedupe_hash.in_(list(hashes))
            )
        )
    )
    result = PollResult()
    analysed = 0
    for digest, item in hashes.items():
        if digest in known:
            continue
        dj = DiscoveredJob(
            user_id=user.id, source_id=source.id, dedupe_hash=digest, title=item.title,
            company=item.company, link=item.link, summary=item.summary, published_at=item.published,
            first_seen_at=now,
        )
        db.add(dj)
        db.flush()
        result.new_items += 1
        matched = [p for p in profiles if matches_profile(item.title, item.summary, item.published, p, now)]
        dj.matched_profile_ids = [str(p.id) for p in matched]
        if matched:
            result.matched += 1
        scoring = [
            p for p in matched
            if provider is not None and p.auto_analyse and p.min_score is not None and p.notify != "off"
        ]
        instant = [p for p in matched if p.notify == "instant" and p not in scoring]
        if any(p.notify == "daily" and p not in scoring for p in matched):
            dj.digest_pending = True
        if instant:
            notify(
                db, user.id, "job_match", f"New match: {item.title}",
                f"{item.title}{' · ' + item.company if item.company else ''}\n"
                f"Matched: {', '.join(p.name for p in instant)}\n{item.link or ''}",
                "/discover", f"job:{dj.id}", sender,
            )
        if scoring and analysed < settings.auto_analyse_max_per_run:
            analysed += 1
            try:
                analyse_discovered(db, user, dj, scoring, provider, sender)  # type: ignore[arg-type]
            except Exception as exc:
                db.rollback()
                logger.error("auto analysis failed: %s", type(exc).__name__)
    db.commit()
    return result


def _fail(db: Session, source: JobSource, message: str) -> PollResult:
    source.last_status = "error"
    source.last_error = message[:300]
    source.consecutive_failures += 1
    db.commit()
    return PollResult(error=source.last_error)


def source_is_due(source: JobSource, now: datetime) -> bool:
    if not source.enabled:
        return False
    if source.last_checked_at is None:
        return True
    last = source.last_checked_at
    if last.tzinfo is None:
        last = last.replace(tzinfo=UTC)
    backoff = min(2 ** source.consecutive_failures, 24)
    return now - last >= timedelta(minutes=settings.source_min_interval_minutes * backoff)


def build_digests(db: Session, now: datetime, sender: EmailSender | None = None) -> int:
    """One digest notification per user per day for matches that asked for a daily summary."""
    created = 0
    user_ids = set(
        db.scalars(
            select(DiscoveredJob.user_id).where(
                DiscoveredJob.digest_pending.is_(True), DiscoveredJob.status == "new"
            )
        )
    )
    for user_id in user_ids:
        rows = list(
            db.scalars(
                select(DiscoveredJob)
                .where(
                    DiscoveredJob.user_id == user_id,
                    DiscoveredJob.digest_pending.is_(True),
                    DiscoveredJob.status == "new",
                )
                .order_by(DiscoveredJob.first_seen_at.desc())
            )
        )
        if not rows:
            continue
        lines = [f"- {r.title}{' (' + r.company + ')' if r.company else ''}" for r in rows[:20]]
        if len(rows) > 20:
            lines.append(f"…and {len(rows) - 20} more")
        note = notify(
            db, user_id, "digest", f"Daily digest: {len(rows)} new match(es)", "\n".join(lines),
            "/discover", f"digest:{now.date().isoformat()}", sender,
        )
        if note is not None:
            for r in rows:
                r.digest_pending = False
            created += 1
    db.commit()
    return created


def notify_followups(db: Session, now: datetime, sender: EmailSender | None = None) -> int:
    today = now.date()
    created = 0
    rows = db.scalars(
        select(Application).where(
            Application.follow_up_at.is_not(None),
            Application.follow_up_at <= today,
            Application.stage.not_in(list(TERMINAL)),
        )
    )
    for app_row in list(rows):
        job = db.get(Job, app_row.job_id)
        title = job.title if job and job.title else "a job"
        note = notify(
            db, app_row.user_id, "followup", f"Follow up: {title}",
            f"Your follow-up date was {app_row.follow_up_at}. Stage: {app_row.stage}.",
            "/applications", f"followup:{app_row.id}:{app_row.follow_up_at}", sender,
        )
        created += 1 if note else 0
    db.commit()
    return created


def run_cycle(
    db: Session,
    fetcher: Fetcher,
    provider: LLMProvider | None = None,
    sender: EmailSender | None = None,
    now: datetime | None = None,
) -> dict[str, int]:
    now = now or datetime.now(UTC)
    polled = new = 0
    for source in list(db.scalars(select(JobSource).where(JobSource.enabled.is_(True)))):
        if not source_is_due(source, now):
            continue
        result = poll_source(db, source, fetcher, provider, now, sender)
        polled += 1
        new += result.new_items
    digests = build_digests(db, now, sender) if now.hour == settings.digest_hour_utc else 0
    followups = notify_followups(db, now, sender)
    return {"polled": polled, "new_items": new, "digests": digests, "followups": followups}


async def scheduler_loop() -> None:  # pragma: no cover - thin runtime wrapper
    import asyncio

    from app.db import SessionLocal
    from app.llm import get_llm_provider
    from app.llm.base import LLMError
    from app.notify import smtp_sender
    from app.safe_fetch import fetch_url

    def cycle() -> None:
        try:
            provider: LLMProvider | None = get_llm_provider()
        except LLMError:
            provider = None
        with SessionLocal() as db:
            summary = run_cycle(db, fetch_url, provider, smtp_sender())
        logger.info("discovery cycle %s", summary)

    while True:
        try:
            await asyncio.to_thread(cycle)
        except Exception as exc:
            logger.error("discovery cycle failed: %s", type(exc).__name__)
        await asyncio.sleep(settings.discovery_interval_minutes * 60)
