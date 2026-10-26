import pytest

from app.config import settings
from app.ratelimit import SlidingWindowLimiter, limiter
from tests.conftest import JD_TEXT, register

BAD = {"email": "nobody@example.com", "password": "wrong-password-123"}


@pytest.fixture
def limits(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    limiter.reset()
    yield
    limiter.reset()


def test_sliding_window_unit():
    lim = SlidingWindowLimiter()
    assert lim.hit("k", 2, 60, now=0) == (True, 0)
    assert lim.hit("k", 2, 60, now=1) == (True, 0)
    allowed, retry = lim.hit("k", 2, 60, now=2)
    assert allowed is False and retry == 58
    assert lim.hit("k", 2, 60, now=60.5)[0] is True  # oldest hit expired
    assert lim.hit("other", 2, 60, now=2)[0] is True  # keys are independent


def test_disabled_by_default_in_tests(client):
    for _ in range(15):
        assert client.post("/auth/login", json=BAD).status_code == 401


def test_login_is_limited_per_ip(client, limits, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_login_per_15min", 3)
    for _ in range(3):
        assert client.post("/auth/login", json=BAD).status_code == 401
    r = client.post("/auth/login", json=BAD)
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) >= 1


def test_login_is_limited_per_email_even_across_ips(client, limits, monkeypatch):
    monkeypatch.setattr(settings, "trust_proxy_headers", True)
    monkeypatch.setattr(settings, "rate_limit_login_email_per_15min", 3)
    for i in range(3):
        r = client.post("/auth/login", json=BAD, headers={"X-Forwarded-For": f"10.0.0.{i}"})
        assert r.status_code == 401
    r = client.post("/auth/login", json=BAD, headers={"X-Forwarded-For": "10.0.0.99"})
    assert r.status_code == 429


def test_forwarded_header_is_ignored_unless_trusted(client, limits, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_login_per_15min", 3)
    for i in range(3):
        client.post("/auth/login", json=BAD, headers={"X-Forwarded-For": f"10.0.0.{i}"})
    r = client.post("/auth/login", json=BAD, headers={"X-Forwarded-For": "10.0.0.50"})
    assert r.status_code == 429


def test_registration_is_limited(client, limits, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_register_per_hour", 2)
    codes = [
        client.post("/auth/register", json={"email": f"u{i}@example.com", "password": "a-long-enough-password"}).status_code
        for i in range(3)
    ]
    assert codes == [201, 201, 429]


def test_llm_endpoints_are_limited_per_user(client, make_client, fake_llm, limits, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_llm_per_hour", 2)
    register(client)
    codes = [
        client.post("/jobs", json={"raw_text": JD_TEXT + suffix}).status_code
        for suffix in ("", " A", " B")
    ]
    assert codes == [202, 202, 429]
    assert client.get("/jobs").status_code == 200  # reads are not limited

    other = make_client()
    register(other, "b@example.com")
    assert other.post("/jobs", json={"raw_text": JD_TEXT}).status_code == 202
