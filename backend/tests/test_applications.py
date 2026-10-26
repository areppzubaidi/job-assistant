import uuid
from datetime import UTC, datetime, timedelta

from app.db import SessionLocal
from app.models import Application, ApplicationEvent
from tests.conftest import JD_TEXT, register
from tests.test_tailoring import LINUX, change, decide, start

OTHER_JD = (
    "Site Reliability Engineer at Globex, Singapore (remote). Requires 5+ years of experience "
    "with Prometheus, Grafana and incident response. Terraform is a plus for this position."
)


def today():
    return datetime.now(UTC).date()


def track(client, jid, **extra):
    return client.post("/applications", json={"job_id": jid, **extra})


def approve_tailored(client, tid):
    t = client.get(f"/tailored/{tid}").json()
    decide(client, tid, change(t, LINUX)["id"], decision="accepted")
    assert client.post(f"/tailored/{tid}/approve").status_code == 200


def test_requires_auth(client):
    assert client.get("/applications").status_code == 401
    assert track(client, str(uuid.uuid4())).status_code == 401


def test_create_logs_first_event_and_blocks_duplicates(client, fake_llm):
    jid, _ = start(client, fake_llm)
    r = track(client, jid, notes="Referred by a friend", follow_up_at=str(today() + timedelta(days=3)))
    assert r.status_code == 201
    a = r.json()
    assert a["stage"] == "saved"
    assert a["job"]["title"] == "DevOps Engineer"
    assert a["events"] == [{"from_stage": None, "to_stage": "saved", "note": None, "at": a["events"][0]["at"]}]
    assert track(client, jid).status_code == 409


def test_invalid_input_rejected(client, fake_llm):
    jid, _ = start(client, fake_llm)
    assert track(client, jid, stage="dreaming").status_code == 422
    assert track(client, jid, contact_email="not-an-email").status_code == 422
    assert track(client, str(uuid.uuid4())).status_code == 404


def test_list_filter_and_latest_match(client, fake_llm):
    jid, _ = start(client, fake_llm)
    track(client, jid)
    match = client.post(f"/jobs/{jid}/match").json()
    rows = client.get("/applications").json()
    assert len(rows) == 1
    assert rows[0]["latest_match"]["overall_score"] == match["result"]["overall_score"]
    assert rows[0]["events"] is None
    assert len(client.get("/applications?stage=saved").json()) == 1
    assert client.get("/applications?stage=interview").json() == []
    assert client.get("/applications?stage=nonsense").status_code == 422


def test_stage_rules_and_event_history(client, fake_llm):
    jid, tid = start(client, fake_llm)
    aid = track(client, jid).json()["id"]

    r = client.patch(f"/applications/{aid}", json={"stage": "reviewing", "stage_note": "Reading the JD"})
    assert r.status_code == 200 and r.json()["stage"] == "reviewing"

    assert client.patch(f"/applications/{aid}", json={"stage": "resume_tailored"}).status_code == 422
    r = client.patch(
        f"/applications/{aid}", json={"stage": "resume_tailored", "tailored_resume_id": tid}
    )
    assert r.status_code == 200
    assert r.json()["tailored_status"] == "in_review"

    assert client.patch(f"/applications/{aid}", json={"stage": "ready_to_apply"}).status_code == 422
    approve_tailored(client, tid)
    assert client.patch(f"/applications/{aid}", json={"stage": "ready_to_apply"}).status_code == 200

    r = client.patch(f"/applications/{aid}", json={"stage": "applied"})
    assert r.json()["applied_at"] == str(today())

    events = r.json()["events"]
    assert [(e["from_stage"], e["to_stage"]) for e in events] == [
        (None, "saved"),
        ("saved", "reviewing"),
        ("reviewing", "resume_tailored"),
        ("resume_tailored", "ready_to_apply"),
        ("ready_to_apply", "applied"),
    ]
    assert events[1]["note"] == "Reading the JD"


def test_explicit_applied_date_is_kept(client, fake_llm):
    jid, _ = start(client, fake_llm)
    aid = track(client, jid).json()["id"]
    r = client.patch(f"/applications/{aid}", json={"stage": "applied", "applied_at": "2026-01-15"})
    assert r.json()["applied_at"] == "2026-01-15"


def test_same_stage_patch_logs_no_event(client, fake_llm):
    jid, _ = start(client, fake_llm)
    aid = track(client, jid).json()["id"]
    r = client.patch(f"/applications/{aid}", json={"stage": "saved", "notes": "Updated notes"})
    assert r.json()["notes"] == "Updated notes"
    assert len(r.json()["events"]) == 1


def test_unlinking_resume_blocks_ready_to_apply_state(client, fake_llm):
    jid, tid = start(client, fake_llm)
    approve_tailored(client, tid)
    aid = track(client, jid, stage="ready_to_apply", tailored_resume_id=tid).json()["id"]
    assert client.patch(f"/applications/{aid}", json={"tailored_resume_id": None}).status_code == 422


def test_fields_can_be_cleared_with_null(client, fake_llm):
    jid, _ = start(client, fake_llm)
    aid = track(client, jid, follow_up_at=str(today()), notes="x", contact_name="Sam").json()["id"]
    r = client.patch(f"/applications/{aid}", json={"follow_up_at": None, "notes": None})
    assert r.json()["follow_up_at"] is None and r.json()["notes"] is None
    assert r.json()["contact_name"] == "Sam"
    assert client.patch(f"/applications/{aid}", json={"stage": None}).status_code == 422


def test_tailored_resume_must_match_the_job(client, fake_llm):
    jid, tid = start(client, fake_llm)
    job2 = client.post("/jobs", json={"raw_text": OTHER_JD}).json()["id"]
    aid2 = track(client, job2).json()["id"]
    r = client.patch(f"/applications/{aid2}", json={"tailored_resume_id": tid})
    assert r.status_code == 422
    assert track(client, job2, tailored_resume_id=tid).status_code == 409  # already tracked


def test_reminders_overdue_due_soon_and_terminal_excluded(client, fake_llm):
    jid, _ = start(client, fake_llm)
    j2 = client.post("/jobs", json={"raw_text": OTHER_JD}).json()["id"]
    j3 = client.post("/jobs", json={"raw_text": OTHER_JD + " Third variant of this posting."}).json()["id"]
    j4 = client.post("/jobs", json={"raw_text": OTHER_JD + " Fourth variant of this posting."}).json()["id"]
    d = lambda n: str(today() + timedelta(days=n))  # noqa: E731
    track(client, jid, follow_up_at=d(-2))
    track(client, j2, follow_up_at=d(3))
    track(client, j3, follow_up_at=d(30))
    track(client, j4, follow_up_at=d(-5), stage="rejected")

    rows = client.get("/applications/reminders").json()
    assert [(r["days_until"], r["overdue"]) for r in rows] == [(-2, True), (3, False)]
    assert rows[0]["job_title"] == "DevOps Engineer"
    assert len(client.get("/applications/reminders?within_days=60").json()) == 3
    assert len(client.get("/applications/reminders?within_days=0").json()) == 1


def test_summary_counts(client, fake_llm):
    jid, _ = start(client, fake_llm)
    j2 = client.post("/jobs", json={"raw_text": OTHER_JD}).json()["id"]
    track(client, jid, stage="interview")
    track(client, j2, stage="rejected")
    s = client.get("/applications/summary").json()
    assert s["total"] == 2 and s["active"] == 1
    assert s["by_stage"]["interview"] == 1 and s["by_stage"]["offer"] == 0
    assert len(s["by_stage"]) == 11


def test_isolation_between_users(client, make_client, fake_llm):
    jid, tid = start(client, fake_llm)
    aid = track(client, jid).json()["id"]
    other = make_client()
    register(other, "b@example.com")
    assert other.get(f"/applications/{aid}").status_code == 404
    assert other.patch(f"/applications/{aid}", json={"notes": "x"}).status_code == 404
    assert other.delete(f"/applications/{aid}").status_code == 404
    assert other.get("/applications").json() == []
    assert track(other, jid).status_code == 404  # cannot track someone else's job
    assert other.get("/applications/summary").json()["total"] == 0


def test_delete_application_removes_events(client, fake_llm):
    jid, _ = start(client, fake_llm)
    aid = track(client, jid).json()["id"]
    client.patch(f"/applications/{aid}", json={"stage": "reviewing"})
    assert client.delete(f"/applications/{aid}").status_code == 204
    assert client.get(f"/applications/{aid}").status_code == 404
    with SessionLocal() as db:
        assert db.query(Application).count() == 0
        assert db.query(ApplicationEvent).count() == 0
    assert track(client, jid).status_code == 201  # can be tracked again


def test_deleting_a_job_removes_its_application(client, fake_llm):
    jid, tid = start(client, fake_llm)
    approve_tailored(client, tid)
    aid = track(client, jid, stage="ready_to_apply", tailored_resume_id=tid).json()["id"]
    assert client.delete(f"/jobs/{jid}").status_code == 204
    assert client.get(f"/applications/{aid}").status_code == 404
    with SessionLocal() as db:
        assert db.query(Application).count() == 0
        assert db.query(ApplicationEvent).count() == 0


def test_job_text_constant_is_unchanged():
    assert "DevOps Engineer" in JD_TEXT
