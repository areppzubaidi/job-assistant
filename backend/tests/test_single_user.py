"""Single-user mode: the deployment trusts its owner instead of a session cookie.

The dangerous failure here is not "no login" — it is serving the WRONG account's data. These tests
exist to make ambiguity loud rather than silent.
"""
from app.config import settings
from tests.conftest import register

CREDS = {"email": "owner@example.com", "password": "a-long-enough-password"}


def test_off_by_default(client):
    assert settings.single_user_mode is False
    assert client.get("/auth/me").status_code == 401


def test_returns_the_owner_without_any_cookie(client, monkeypatch):
    register(client, "owner@example.com")
    client.post("/auth/logout")
    assert client.get("/auth/me").status_code == 401      # before the flag

    monkeypatch.setattr(settings, "single_user_mode", True)
    r = client.get("/auth/me")
    assert r.status_code == 200
    assert r.json()["email"] == "owner@example.com"


def test_two_accounts_without_an_email_is_an_error_not_a_guess(client, monkeypatch):
    register(client, "one@example.com")
    register(client, "two@example.com")
    monkeypatch.setattr(settings, "single_user_mode", True)
    monkeypatch.setattr(settings, "single_user_email", "")

    r = client.get("/auth/me")
    assert r.status_code == 500
    assert "exactly one account" in r.json()["detail"]


def test_the_configured_email_decides_when_there_are_several(client, monkeypatch):
    register(client, "one@example.com")
    register(client, "two@example.com")
    monkeypatch.setattr(settings, "single_user_mode", True)
    monkeypatch.setattr(settings, "single_user_email", "one@example.com")

    assert client.get("/auth/me").json()["email"] == "one@example.com"


def test_a_configured_email_that_matches_nothing_fails_loudly(client, monkeypatch):
    register(client, "one@example.com")
    monkeypatch.setattr(settings, "single_user_mode", True)
    monkeypatch.setattr(settings, "single_user_email", "ghost@example.com")

    r = client.get("/auth/me")
    assert r.status_code == 500
    assert "does not match a live account" in r.json()["detail"]


def test_no_accounts_at_all_fails_loudly(client, monkeypatch):
    monkeypatch.setattr(settings, "single_user_mode", True)
    monkeypatch.setattr(settings, "single_user_email", "")
    r = client.get("/auth/me")
    assert r.status_code == 500
