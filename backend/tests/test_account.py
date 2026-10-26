import json

from app import storage
from app.db import SessionLocal
from app.models import (
    Application,
    ApplicationEvent,
    AuditEvent,
    Export,
    Job,
    JobRequirement,
    MatchReport,
    ProfileVersion,
    ResumeProfile,
    ResumeUpload,
    ScoringConfigRow,
    TailoredChange,
    TailoredResume,
    User,
)
from tests.conftest import JD_TEXT, RESUME_TEXT, SAMPLE_PROFILE, make_docx, register, upload
from tests.test_tailoring import LINUX, change, decide, start

PASSWORD = "a-long-enough-password"
OWNED = [
    ApplicationEvent, Application, Export, TailoredChange, TailoredResume, MatchReport,
    JobRequirement, Job, ScoringConfigRow, ProfileVersion, ResumeProfile, ResumeUpload, User,
]


def count(model):
    with SessionLocal() as db:
        return db.query(model).count()


def build_everything(client, fake_llm):
    jid, tid = start(client, fake_llm)
    t = client.get(f"/tailored/{tid}").json()
    decide(client, tid, change(t, LINUX)["id"], decision="accepted")
    assert client.post(f"/tailored/{tid}/approve").status_code == 200
    assert client.post(f"/tailored/{tid}/exports", json={"format": "docx"}).status_code == 201
    assert upload(client, make_docx(RESUME_TEXT)).status_code == 202
    assert client.post("/applications", json={"job_id": jid}).status_code == 201
    assert client.post(f"/jobs/{jid}/match").status_code == 201
    assert client.put("/scoring-config", json=client.get("/scoring-config").json()).status_code == 200
    with SessionLocal() as db:
        keys = [r.storage_key for r in db.query(ResumeUpload)] + [r.storage_key for r in db.query(Export)]
    return jid, tid, keys


def test_requires_auth_and_body(client):
    assert client.post("/account/delete", json={"password": PASSWORD}).status_code == 401
    register(client)
    assert client.post("/account/delete", json={}).status_code == 422


def test_wrong_password_deletes_nothing(client, fake_llm):
    build_everything(client, fake_llm)
    r = client.post("/account/delete", json={"password": "not-the-right-password"})
    assert r.status_code == 403
    assert count(Job) == 1 and count(User) == 1
    assert len(client.get("/jobs").json()) == 1


def test_delete_account_removes_all_data_and_files(client, fake_llm):
    _, _, keys = build_everything(client, fake_llm)
    assert len(keys) == 2 and all(storage.exists(k) for k in keys)
    assert all(count(m) >= 1 for m in OWNED)

    r = client.post("/account/delete", json={"password": PASSWORD})
    assert r.status_code == 204

    assert [m.__name__ for m in OWNED if count(m)] == []
    assert not any(storage.exists(k) for k in keys)
    assert client.get("/auth/me").status_code == 401
    assert client.post("/auth/login", json={"email": "user@example.com", "password": PASSWORD}).status_code == 401

    with SessionLocal() as db:
        events = db.query(AuditEvent).all()
    assert events and all(e.user_id is None for e in events)  # anonymised
    deleted = next(e for e in events if e.action == "account_deleted")
    assert deleted.details == {"resumes": 1, "exports": 1, "jobs": 1, "applications": 1}
    assert "example.com" not in json.dumps([e.details for e in events])

    register(client)  # the email can be used again
    assert client.get("/jobs").json() == []


def test_other_users_data_is_untouched(client, make_client, fake_llm):
    build_everything(client, fake_llm)
    other = make_client()
    register(other, "b@example.com")
    other.post("/profile/versions", json={"profile": SAMPLE_PROFILE})
    other.post("/jobs", json={"raw_text": JD_TEXT})
    reqs_before = count(JobRequirement)

    assert client.post("/account/delete", json={"password": PASSWORD}).status_code == 204
    assert count(User) == 1 and count(Job) == 1 and count(ProfileVersion) == 1
    assert 0 < count(JobRequirement) < reqs_before
    assert len(other.get("/jobs").json()) == 1
    assert other.get("/profile/current").status_code == 200


def test_audit_log_lists_own_events_without_content(client, make_client, fake_llm):
    build_everything(client, fake_llm)
    events = client.get("/account/audit").json()
    assert {"user_registered", "tailored_approved", "export_created"} <= {e["action"] for e in events}
    export_event = next(e for e in events if e["action"] == "export_created")
    assert export_event["details"] == {"format": "docx"}

    other = make_client()
    register(other, "b@example.com")
    assert [e["action"] for e in other.get("/account/audit").json()] == ["user_registered"]
    assert client.get("/account/audit").status_code == 200


def test_resume_deletion_is_audited(client, fake_llm):
    register(client)
    rid = upload(client, make_docx(RESUME_TEXT)).json()["id"]
    assert client.delete(f"/resumes/{rid}").status_code == 204
    actions = [e["action"] for e in client.get("/account/audit").json()]
    assert "resume_deleted" in actions
