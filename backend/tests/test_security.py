import json
import logging

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, production_problems, settings
from app.logging_config import JsonFormatter
from app.main import create_app
from tests.conftest import register

CREDS = {"email": "user@example.com", "password": "a-long-enough-password"}


def test_security_headers(client):
    r = client.get("/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["cache-control"] == "no-store"
    assert len(r.headers["x-request-id"]) == 16
    assert "strict-transport-security" not in r.headers


def test_hsts_when_serving_over_https(client, monkeypatch):
    monkeypatch.setattr(settings, "cookie_secure", True)
    assert "max-age" in client.get("/health").headers["strict-transport-security"]


def test_cross_origin_state_changes_are_blocked(client):
    register(client)
    evil = {"Origin": "https://evil.example"}
    assert client.post("/auth/logout", headers=evil).status_code == 403
    assert client.get("/auth/me", headers=evil).status_code == 200  # reads are not state changing
    assert client.post("/auth/login", json=CREDS, headers={"Origin": "http://localhost:3000"}).status_code == 200
    assert client.post("/auth/logout").status_code == 204  # no Origin header: allowed


def test_blocked_requests_still_get_security_headers(client):
    r = client.post("/auth/logout", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and r.headers["x-frame-options"] == "DENY"


def test_docs_can_be_disabled(monkeypatch):
    monkeypatch.setattr(settings, "enable_docs", False)
    c = TestClient(create_app())
    assert c.get("/docs").status_code == 404
    assert c.get("/openapi.json").status_code == 404
    monkeypatch.setattr(settings, "enable_docs", True)
    assert TestClient(create_app()).get("/docs").status_code == 200


def test_production_settings_check():
    good = Settings(
        secret_key="x" * 40, cookie_secure=True, enable_docs=False, rate_limit_enabled=True,
        database_url="postgresql+psycopg://u:p@db/app",
    )
    assert production_problems(good) == []
    bad = Settings(secret_key="short", cookie_secure=False, database_url="sqlite:///x.db")
    problems = " ".join(production_problems(bad))
    for needle in ("SECRET_KEY", "COOKIE_SECURE", "DATABASE_URL", "ENABLE_DOCS"):
        assert needle in problems


def test_app_refuses_to_start_in_production_with_unsafe_settings(monkeypatch):
    monkeypatch.setattr(settings, "environment", "production")
    with pytest.raises(RuntimeError, match="Unsafe production configuration"):
        with TestClient(create_app()):
            pass


def test_login_does_not_reveal_which_emails_exist(client, monkeypatch):
    register(client, "real@example.com")
    client.post("/auth/logout")
    calls = []
    import app.auth as auth_module

    real = auth_module.verify_password
    monkeypatch.setattr(auth_module, "verify_password", lambda p, h: calls.append(1) or real(p, h))
    wrong = client.post("/auth/login", json={"email": "real@example.com", "password": "wrong-password-123"})
    unknown = client.post("/auth/login", json={"email": "ghost@example.com", "password": "wrong-password-123"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert len(calls) == 2  # a password hash is checked in both cases


def test_json_log_format_has_no_content():
    record = logging.LogRecord("app.access", logging.INFO, __file__, 1, "request", None, None)
    record.method, record.path, record.status, record.duration_ms, record.request_id = "GET", "/x", 200, 1.5, "abc"
    data = json.loads(JsonFormatter().format(record))
    assert data["message"] == "request" and data["status"] == 200 and data["path"] == "/x"
    assert {"ts", "level", "logger"} <= set(data)


def test_access_log_never_contains_request_bodies(client, caplog):
    caplog.set_level(logging.INFO, logger="app.access")
    client.post("/auth/login", json={"email": "secret-person@example.com", "password": "super-secret-password-123"})
    records = [r for r in caplog.records if r.name == "app.access"]
    assert records and records[-1].status == 401 and records[-1].path == "/auth/login"
    assert "super-secret-password-123" not in caplog.text
    assert "secret-person@example.com" not in caplog.text
