import copy

from tests.conftest import RESUME_TEXT, SAMPLE_PROFILE, make_docx, register, upload


def test_full_flow_upload_review_confirm(client, fake_llm):
    register(client)
    rid = upload(client, make_docx(RESUME_TEXT)).json()["id"]
    draft = client.get(f"/resumes/{rid}").json()["parsed"]

    r = client.post("/profile/versions", json={"profile": draft, "source_upload_id": rid})
    assert r.status_code == 201
    assert r.json()["version"] == 1
    assert client.get("/profile/current").json()["profile"] == draft


def test_versions_increment_and_old_versions_are_unchanged(client):
    register(client)
    v1 = client.post("/profile/versions", json={"profile": SAMPLE_PROFILE}).json()

    edited = copy.deepcopy(v1["profile"])
    edited["skills"][1]["evidence_type"] = "homelab_project"
    v2 = client.post("/profile/versions", json={"profile": edited}).json()

    assert v2["version"] == 2
    assert client.get("/profile/current").json()["version"] == 2
    assert client.get("/profile/versions/1").json()["profile"] == v1["profile"]
    assert [v["version"] for v in client.get("/profile/versions").json()] == [2, 1]


def test_missing_evidence_type_rejected(client):
    register(client)
    bad = copy.deepcopy(SAMPLE_PROFILE)
    bad["skills"][0]["evidence_type"] = None
    r = client.post("/profile/versions", json={"profile": bad})
    assert r.status_code == 422
    assert any("Linux" in m for m in r.json()["detail"]["missing"])


def test_duplicate_ids_rejected(client):
    register(client)
    bad = copy.deepcopy(SAMPLE_PROFILE)
    bad["skills"][0]["id"] = "same"
    bad["skills"][1]["id"] = "same"
    assert client.post("/profile/versions", json={"profile": bad}).status_code == 422


def test_profile_is_per_user(client, make_client):
    register(client, "a@example.com")
    client.post("/profile/versions", json={"profile": SAMPLE_PROFILE})
    other = make_client()
    register(other, "b@example.com")
    assert other.get("/profile/current").status_code == 404
    assert other.get("/profile/versions/1").status_code == 404


def test_source_upload_must_be_owned(client, make_client, fake_llm):
    register(client, "a@example.com")
    rid = upload(client, make_docx(RESUME_TEXT)).json()["id"]
    other = make_client()
    register(other, "b@example.com")
    r = other.post("/profile/versions", json={"profile": SAMPLE_PROFILE, "source_upload_id": rid})
    assert r.status_code == 404
