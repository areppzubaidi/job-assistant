import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.config import settings
from app.db import SessionLocal
from app.discovery import build_digests, notify_followups, poll_source, run_cycle, source_is_due
from app.models import (
    Application,
    DiscoveredJob,
    Job,
    JobSource,
    Notification,
    ProfileVersion,
    ResumeProfile,
    SearchProfile,
    User,
    UserSettings,
)
from app.profile_schema import ProfileData
from app.safe_fetch import FetchError
from tests.conftest import SAMPLE_PROFILE, FakeLLM
from tests.feedutil import rss

NOW = datetime(2026, 10, 26, 3, 0, tzinfo=UTC)


@pytest.fixture
def db():
    with SessionLocal() as session:
        yield session


def make_user(db, email="u@example.com"):
    user = User(email=email, password_hash="x")
    db.add(user)
    db.commit()
    return user


def make_source(db, user, url="https://example.com/feed.xml", **kw):
    src = JobSource(user_id=user.id, name="Feed", url=url, enabled=True, consecutive_failures=0, **kw)
    db.add(src)
    db.commit()
    return src


def make_profile(db, user, **kw):
    data = dict(name="DevOps", include_any=["devops"], exclude_any=[], max_age_days=14,
                notify="instant", auto_analyse=False, min_score=None, enabled=True)
    data.update(kw)
    p = SearchProfile(user_id=user.id, **data)
    db.add(p)
    db.commit()
    return p


def notes(db, kind=None):
    q = db.query(Notification)
    return q.filter_by(kind=kind).all() if kind else q.all()


FEED = rss(("g1", "DevOps Engineer", "Kuala Lumpur, Terraform", NOW), ("g2", "Barista", "Coffee shop", NOW))


def test_matches_are_stored_and_notified_once(db):
    u = make_user(db)
    src = make_source(db, u)
    make_profile(db, u)
    r = poll_source(db, src, lambda url: FEED, None, NOW)
    assert (r.new_items, r.matched, r.error) == (2, 1, None)
    assert [n.title for n in notes(db)] == ["New match: DevOps Engineer"]
    barista = db.query(DiscoveredJob).filter_by(title="Barista").one()
    assert barista.matched_profile_ids == []

    again = poll_source(db, src, lambda url: FEED, None, NOW)
    assert again.new_items == 0 and len(notes(db)) == 1  # no duplicates


def test_exclude_keywords_and_age_filter(db):
    u = make_user(db)
    src = make_source(db, u)
    make_profile(db, u, name="Strict", exclude_any=["terraform"])
    r = poll_source(db, src, lambda url: FEED, None, NOW)
    assert r.new_items == 2 and r.matched == 0 and notes(db) == []  # "terraform" is excluded

    old = rss(("o1", "DevOps Engineer", "Old posting", NOW - timedelta(days=40)))
    r = poll_source(db, src, lambda url: old, None, NOW)
    assert r.new_items == 1 and r.matched == 0 and notes(db) == []  # stored, but too old to match

    fresh = rss(("f1", "DevOps Engineer", "Fresh posting", NOW - timedelta(days=2)))
    r = poll_source(db, src, lambda url: fresh, None, NOW)
    assert r.matched == 1 and len(notes(db)) == 1


def test_off_profiles_record_matches_without_notifying(db):
    u = make_user(db)
    src = make_source(db, u)
    make_profile(db, u, notify="off")
    r = poll_source(db, src, lambda url: FEED, None, NOW)
    assert r.matched == 1 and notes(db) == []


def test_daily_digest_is_one_notification_per_day(db):
    u = make_user(db)
    src = make_source(db, u)
    make_profile(db, u, notify="daily")
    poll_source(db, src, lambda url: FEED, None, NOW)
    assert notes(db) == []
    assert db.query(DiscoveredJob).filter_by(digest_pending=True).count() == 1

    assert build_digests(db, NOW) == 1
    (digest,) = notes(db, "digest")
    assert "DevOps Engineer" in digest.body and "1 new" in digest.title
    assert build_digests(db, NOW) == 0

    tomorrow = NOW + timedelta(days=1)
    poll_source(db, src, lambda url: rss(("g3", "DevOps Lead", "More", tomorrow)), None, tomorrow)
    assert build_digests(db, tomorrow) == 1
    assert len(notes(db, "digest")) == 2


def test_fetch_failures_are_recorded_and_recover(db):
    u = make_user(db)
    src = make_source(db, u)

    def too_big(url):
        raise FetchError("The feed is too large")

    r = poll_source(db, src, too_big, None, NOW)
    assert r.error == "The feed is too large"
    assert (src.last_status, src.consecutive_failures) == ("error", 1)

    def crash(url):
        raise ValueError("secret internal detail")

    r = poll_source(db, src, crash, None, NOW)
    assert r.error == "Unexpected error while reading the feed" and "secret" not in r.error
    assert src.consecutive_failures == 2

    assert "RSS or Atom" in poll_source(db, src, lambda url: b"<html/>", None, NOW).error
    ok = poll_source(db, src, lambda url: FEED, None, NOW)
    assert ok.error is None and (src.last_status, src.consecutive_failures) == ("ok", 0)


def test_source_due_logic_with_backoff():
    def src(**kw):
        base = dict(user_id=uuid.uuid4(), name="x", url="u", enabled=True, consecutive_failures=0, last_checked_at=None)
        base.update(kw)
        return JobSource(**base)

    assert source_is_due(src(), NOW)
    assert not source_is_due(src(last_checked_at=NOW - timedelta(minutes=10)), NOW)
    assert source_is_due(src(last_checked_at=NOW - timedelta(minutes=61)), NOW)
    assert not source_is_due(src(last_checked_at=NOW - timedelta(minutes=61), consecutive_failures=2), NOW)
    assert source_is_due(src(last_checked_at=NOW - timedelta(minutes=241), consecutive_failures=2), NOW)
    assert not source_is_due(src(enabled=False), NOW)
    naive = (NOW - timedelta(minutes=90)).replace(tzinfo=None)  # as read back from SQLite
    assert source_is_due(src(last_checked_at=naive), NOW)


def test_run_cycle_polls_only_due_sources_and_digests_at_the_right_hour(db):
    u = make_user(db)
    due = make_source(db, u, "https://example.com/a.xml")
    make_source(db, u, "https://example.com/b.xml", last_checked_at=NOW - timedelta(minutes=5))
    make_profile(db, u, notify="daily")
    out = run_cycle(db, lambda url: FEED, None, None, NOW)
    assert out["polled"] == 1 and out["new_items"] == 2 and out["digests"] == 0
    assert due.last_status == "ok"
    at_digest_hour = datetime(2026, 10, 26, settings.digest_hour_utc, 0, tzinfo=UTC)
    assert run_cycle(db, lambda url: FEED, None, None, at_digest_hour)["digests"] == 1


def test_followup_reminders_notify_once_and_skip_finished(db):
    u = make_user(db)
    job = Job(user_id=u.id, raw_text="x" * 120, content_hash="h1", status="extracted", title="DevOps Engineer")
    db.add(job)
    db.commit()
    app_row = Application(user_id=u.id, job_id=job.id, stage="applied", follow_up_at=NOW.date())
    db.add(app_row)
    db.commit()
    assert notify_followups(db, NOW) == 1
    assert notify_followups(db, NOW) == 0
    assert notes(db, "followup")[0].title == "Follow up: DevOps Engineer"
    app_row.follow_up_at = NOW.date() - timedelta(days=1)
    app_row.stage = "rejected"
    db.commit()
    assert notify_followups(db, NOW + timedelta(days=1)) == 0


def test_email_goes_only_to_opted_in_users_and_failures_are_contained(db):
    u = make_user(db)
    src = make_source(db, u)
    make_profile(db, u)
    sent = []
    poll_source(db, src, lambda url: FEED, None, NOW, sender=lambda *a: sent.append(a))
    assert sent == []

    db.add(UserSettings(user_id=u.id, email_alerts=True))
    db.commit()
    poll_source(db, src, lambda url: rss(("n1", "DevOps Engineer 2", "More", NOW)), None, NOW, sender=lambda *a: sent.append(a))
    assert len(sent) == 1 and sent[0][0] == "u@example.com" and "DevOps Engineer 2" in sent[0][1]

    def broken(*a):
        raise RuntimeError("smtp down")

    r = poll_source(db, src, lambda url: rss(("n2", "DevOps Engineer 3", "More", NOW)), None, NOW, sender=broken)
    assert r.error is None and len(notes(db)) == 3


def confirm_profile(db, user):
    rp = ResumeProfile(user_id=user.id, current_version=1)
    db.add(rp)
    db.flush()
    db.add(ProfileVersion(
        profile_id=rp.id, user_id=user.id, version=1,
        snapshot_json=ProfileData.model_validate(SAMPLE_PROFILE).model_dump(mode="json"),
    ))
    db.commit()


def long_feed(*guids):
    return rss(*[(g, f"DevOps Engineer {g}", "Kuala Lumpur using Terraform and Kubernetes. " * 4, NOW) for g in guids])


def test_auto_analysis_scores_and_notifies_above_threshold(db):
    u = make_user(db)
    confirm_profile(db, u)
    src = make_source(db, u)
    make_profile(db, u, auto_analyse=True, min_score=40.0)
    poll_source(db, src, lambda url: long_feed("a"), FakeLLM(), NOW)
    dj = db.query(DiscoveredJob).one()
    assert dj.status == "imported" and dj.job_id and dj.score is not None
    job = db.get(Job, dj.job_id)
    assert job.status == "extracted" and job.source_type == "feed"
    (note,) = notes(db)
    assert note.kind == "job_match" and "% match:" in note.title and note.link == f"/jobs/{job.id}"


def test_auto_analysis_stays_quiet_below_threshold(db):
    u = make_user(db)
    confirm_profile(db, u)
    src = make_source(db, u)
    make_profile(db, u, auto_analyse=True, min_score=99.0)
    poll_source(db, src, lambda url: long_feed("a"), FakeLLM(), NOW)
    assert db.query(DiscoveredJob).one().score is not None and notes(db) == []


def test_without_an_llm_the_keyword_match_still_notifies(db):
    u = make_user(db)
    src = make_source(db, u)
    make_profile(db, u, auto_analyse=True, min_score=40.0)
    poll_source(db, src, lambda url: long_feed("a"), None, NOW)
    assert [n.title for n in notes(db)] == ["New match: DevOps Engineer a"]


def test_auto_analysis_without_a_profile_does_not_crash(db):
    u = make_user(db)
    src = make_source(db, u)
    make_profile(db, u, auto_analyse=True, min_score=40.0)
    poll_source(db, src, lambda url: long_feed("a"), FakeLLM(), NOW)
    dj = db.query(DiscoveredJob).one()
    assert dj.score is None and dj.status == "imported" and notes(db) == []


def test_auto_analysis_is_capped_per_run(db, monkeypatch):
    monkeypatch.setattr(settings, "auto_analyse_max_per_run", 1)
    u = make_user(db)
    confirm_profile(db, u)
    src = make_source(db, u)
    make_profile(db, u, auto_analyse=True, min_score=0.0)
    poll_source(db, src, lambda url: long_feed("a", "b"), FakeLLM(), NOW)
    assert db.query(DiscoveredJob).filter_by(status="imported").count() == 1
    assert db.query(DiscoveredJob).filter_by(status="new").count() == 1
