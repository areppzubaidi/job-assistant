import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app import storage
from app.config import settings
from app.db import SessionLocal
from app.main import create_app
from app.models import AuditEvent, ResumeUpload
from app.retention import purge_expired
from tests.conftest import RESUME_TEXT, SAMPLE_PROFILE, make_docx, register, upload


def setup_two_uploads(client):
    register(client)
    old = upload(client, make_docx(RESUME_TEXT)).json()["id"]
    new = upload(client, make_docx(RESUME_TEXT + " Another version of the resume.")).json()["id"]
    client.post("/profile/versions", json={"profile": SAMPLE_PROFILE, "source_upload_id": old})
    with SessionLocal() as db:
        row = db.get(ResumeUpload, uuid.UUID(old))
        key = row.storage_key
        row.created_at = datetime.now(UTC) - timedelta(days=100)
        db.commit()
    return old, new, key


def test_purge_removes_only_expired_uploads_and_keeps_the_profile(client, fake_llm):
    old, new, key = setup_two_uploads(client)
    assert storage.exists(key)
    with SessionLocal() as db:
        assert purge_expired(db, 30) == 1
    assert not storage.exists(key)
    assert client.get(f"/resumes/{old}").status_code == 404
    assert client.get(f"/resumes/{new}").status_code == 200
    current = client.get("/profile/current").json()
    assert current["source_upload_id"] is None
    assert current["profile"]["entries"]  # structured profile survives
    with SessionLocal() as db:
        event = db.query(AuditEvent).filter_by(action="uploads_purged").one()
    assert event.details == {"count": 1, "retention_days": 30}


def test_zero_days_means_keep_forever(client, fake_llm):
    old, _, key = setup_two_uploads(client)
    with SessionLocal() as db:
        assert purge_expired(db, 0) == 0
    assert storage.exists(key)
    assert client.get(f"/resumes/{old}").status_code == 200


def test_nothing_to_purge(client, fake_llm):
    register(client)
    upload(client, make_docx(RESUME_TEXT))
    with SessionLocal() as db:
        assert purge_expired(db, 30) == 0


def test_purge_runs_at_startup_when_configured(client, fake_llm, monkeypatch):
    old, _, key = setup_two_uploads(client)
    monkeypatch.setattr(settings, "upload_retention_days", 30)
    with TestClient(create_app()):
        pass
    assert not storage.exists(key)
    with SessionLocal() as db:
        assert db.get(ResumeUpload, uuid.UUID(old)) is None
