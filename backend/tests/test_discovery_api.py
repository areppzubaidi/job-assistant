import pytest

from app.config import settings
from app.db import SessionLocal
from app.discovery_api import get_fetcher, optional_provider
from app.main import app
from app.models import (
    DiscoveredJob,
    JobSource,
    Notification,
    SearchProfile,
    UserSettings,
)
from app.ratelimit import limiter
from app.safe_fetch import FetchError
from tests.conftest import register
from tests.feedutil import LONG, rss

URL = "https://example.com/jobs.xml"
FEED = rss(("g1", "DevOps Engineer", LONG, None), ("g2", "Barista", "Coffee", None))


@pytest.fixture
def feed(monkeypatch):
    state = {"data": FEED, "error": None}

    def fetch(url):
        if state["error"]:
            raise state["error"]
        return state["data"]

    app.dependency_overrides[get_fetcher] = lambda: fetch
    app.dependency_overrides[optional_provider] = lambda: None
    return state


def add_source(client, url=URL, name="Example jobs"):
    return client.post("/sources", json={"name": name, "url": url})


def add_profile(client, **kw):
    body = {"name": "DevOps", "include_any": ["DevOps", "SRE"], **kw}
    return client.post("/search-profiles", json=body)


def test_requires_auth(client):
    for method, path in [("get", "/sources"), ("get", "/search-profiles"), ("get", "/discovered"),
                         ("get", "/notifications"), ("post", "/discovery/poll")]:
        assert getattr(client, method)(path).status_code == 401


def test_source_crud_and_validation(client, feed):
    register(client)
    r = add_source(client)
    assert r.status_code == 201
    sid = r.json()["id"]
    assert add_source(client).status_code == 409  # duplicate url
    assert client.get("/sources").json()[0]["name"] == "Example jobs"

    r = client.patch(f"/sources/{sid}", json={"enabled": False, "name": "Renamed"})
    assert r.json()["enabled"] is False and r.json()["name"] == "Renamed"
    assert client.delete(f"/sources/{sid}").status_code == 204
    assert client.get("/sources").json() == []


@pytest.mark.parametrize("url", ["http://169.254.169.254/latest", "http://localhost/feed", "file:///etc/passwd",
                                 "https://user:pw@example.com/feed", "http://example.com:8080/feed"])
def test_unsafe_source_urls_are_rejected(client, url):
    register(client)
    r = add_source(client, url)
    assert r.status_code == 422


def test_source_limit(client, monkeypatch):
    register(client)
    monkeypatch.setattr(settings, "max_sources_per_user", 1)
    assert add_source(client).status_code == 201
    assert add_source(client, "https://example.org/other.xml").status_code == 409


def test_search_profile_crud_and_validation(client):
    register(client)
    r = add_profile(client, exclude_any=["  Intern ", "intern", ""], notify="daily")
    assert r.status_code == 201
    body = r.json()
    assert body["include_any"] == ["devops", "sre"] and body["exclude_any"] == ["intern"]

    assert add_profile(client, auto_analyse=True).status_code == 422  # needs a threshold
    assert add_profile(client, max_age_days=0).status_code == 422
    assert add_profile(client, notify="shout").status_code == 422
    assert add_profile(client, min_score=120).status_code == 422
    assert add_profile(client, auto_analyse=True, min_score=60).status_code == 201

    pid = body["id"]
    r = client.put(f"/search-profiles/{pid}", json={"name": "Renamed", "include_any": ["platform"], "notify": "off"})
    assert r.status_code == 200 and r.json()["include_any"] == ["platform"]
    assert client.delete(f"/search-profiles/{pid}").status_code == 204
    assert len(client.get("/search-profiles").json()) == 1


def test_poll_discover_notify_dismiss(client, feed):
    register(client)
    sid = add_source(client).json()["id"]
    add_profile(client)

    r = client.post(f"/sources/{sid}/poll")
    assert r.status_code == 200
    assert r.json() == {"sources": 1, "new_items": 2, "matched": 1, "errors": []}
    assert client.post(f"/sources/{sid}/poll").json()["new_items"] == 0

    src = client.get("/sources").json()[0]
    assert src["last_status"] == "ok" and src["new_count"] == 2

    items = client.get("/discovered").json()
    assert {i["title"] for i in items} == {"DevOps Engineer", "Barista"}
    assert [i["title"] for i in client.get("/discovered?matched_only=true").json()] == ["DevOps Engineer"]

    notes = client.get("/notifications").json()
    assert len(notes) == 1 and notes[0]["title"] == "New match: DevOps Engineer" and notes[0]["read"] is False
    assert client.get("/notifications/unread-count").json() == {"count": 1}
    assert client.post(f"/notifications/{notes[0]['id']}/read").json()["read"] is True
    assert client.get("/notifications/unread-count").json() == {"count": 0}
    assert client.get("/notifications?unread_only=true").json() == []

    barista = next(i for i in items if i["title"] == "Barista")
    assert client.post(f"/discovered/{barista['id']}/dismiss").json()["status"] == "dismissed"
    assert len(client.get("/discovered").json()) == 1
    assert len(client.get("/discovered?status_filter=all").json()) == 2


def test_poll_errors_are_reported(client, feed):
    register(client)
    sid = add_source(client).json()["id"]
    feed["error"] = FetchError("The server answered HTTP 503")
    r = client.post(f"/sources/{sid}/poll")
    assert r.status_code == 200 and r.json()["errors"] == ["The server answered HTTP 503"]
    src = client.get("/sources").json()[0]
    assert src["last_status"] == "error" and src["consecutive_failures"] == 1


def test_poll_all_enabled_sources(client, feed):
    register(client)
    add_source(client)
    other = add_source(client, "https://example.org/b.xml", "B").json()["id"]
    client.patch(f"/sources/{other}", json={"enabled": False})
    r = client.post("/discovery/poll").json()
    assert r["sources"] == 1 and r["new_items"] == 2


def test_import_requires_enough_text_then_creates_a_job(client, feed, fake_llm):
    register(client)
    sid = add_source(client).json()["id"]
    client.post(f"/sources/{sid}/poll")
    items = {i["title"]: i for i in client.get("/discovered").json()}

    short = client.post(f"/discovered/{items['Barista']['id']}/import")
    assert short.status_code == 422 and "paste the full description" in short.json()["detail"]

    ok = client.post(f"/discovered/{items['DevOps Engineer']['id']}/import")
    assert ok.status_code == 200
    job = client.get(f"/jobs/{ok.json()['job_id']}").json()
    assert job["status"] == "extracted" and job["source_type"] == "feed"
    assert job["source_url"] == "https://example.com/j/g1"

    imported = client.get("/discovered?status_filter=imported").json()
    assert [i["job_id"] for i in imported] == [job["id"]]

    pasted = client.post(f"/discovered/{items['Barista']['id']}/import", json={"raw_text": "Barista role. " * 20})
    assert pasted.status_code == 200

    assert client.delete(f"/jobs/{job['id']}").status_code == 204
    again = client.get("/discovered?status_filter=dismissed").json()
    assert [i["title"] for i in again] == ["DevOps Engineer"] and again[0]["job_id"] is None


def test_deleting_a_source_removes_its_items(client, feed):
    register(client)
    sid = add_source(client).json()["id"]
    client.post(f"/sources/{sid}/poll")
    assert client.delete(f"/sources/{sid}").status_code == 204
    assert client.get("/discovered?status_filter=all").json() == []


def test_notification_settings(client):
    register(client)
    assert client.get("/notification-settings").json() == {"email_alerts": False, "email_configured": False}
    assert client.put("/notification-settings", json={"email_alerts": True}).json()["email_alerts"] is True
    assert client.get("/notification-settings").json()["email_alerts"] is True


def test_read_all(client, feed):
    register(client)
    sid = add_source(client).json()["id"]
    add_profile(client)
    client.post(f"/sources/{sid}/poll")
    assert client.post("/notifications/read-all").status_code == 204
    assert client.get("/notifications/unread-count").json() == {"count": 0}


def test_isolation_between_users(client, make_client, feed, fake_llm):
    register(client)
    sid = add_source(client).json()["id"]
    pid = add_profile(client).json()["id"]
    client.post(f"/sources/{sid}/poll")
    item = client.get("/discovered").json()[0]
    note = client.get("/notifications").json()[0]

    other = make_client()
    register(other, "b@example.com")
    assert other.get("/sources").json() == [] and other.get("/discovered").json() == []
    assert other.get("/notifications").json() == [] and other.get("/search-profiles").json() == []
    assert other.post(f"/sources/{sid}/poll").status_code == 404
    assert other.patch(f"/sources/{sid}", json={"enabled": False}).status_code == 404
    assert other.delete(f"/sources/{sid}").status_code == 404
    assert other.put(f"/search-profiles/{pid}", json={"name": "x"}).status_code == 404
    assert other.delete(f"/search-profiles/{pid}").status_code == 404
    assert other.post(f"/discovered/{item['id']}/dismiss").status_code == 404
    assert other.post(f"/discovered/{item['id']}/import").status_code == 404
    assert other.post(f"/notifications/{note['id']}/read").status_code == 404
    assert other.get("/notification-settings").json()["email_alerts"] is False


def test_manual_polls_are_rate_limited(client, feed, monkeypatch):
    register(client)
    sid = add_source(client).json()["id"]
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "rate_limit_poll_per_hour", 2)
    limiter.reset()
    codes = [client.post(f"/sources/{sid}/poll").status_code for _ in range(3)]
    limiter.reset()
    assert codes == [200, 200, 429]


def test_account_deletion_removes_discovery_data(client, feed):
    register(client)
    sid = add_source(client).json()["id"]
    add_profile(client)
    client.post(f"/sources/{sid}/poll")
    client.put("/notification-settings", json={"email_alerts": True})
    with SessionLocal() as db:
        for model in (JobSource, SearchProfile, DiscoveredJob, Notification, UserSettings):
            assert db.query(model).count() >= 1, model
    assert client.post("/account/delete", json={"password": "a-long-enough-password"}).status_code == 204
    with SessionLocal() as db:
        for model in (JobSource, SearchProfile, DiscoveredJob, Notification, UserSettings):
            assert db.query(model).count() == 0, model
