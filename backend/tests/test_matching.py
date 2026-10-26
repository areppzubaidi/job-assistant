from tests.conftest import JD_TEXT, SAMPLE_PROFILE, register


def setup(client):
    register(client)
    client.post("/profile/versions", json={"profile": SAMPLE_PROFILE})
    return client.post("/jobs", json={"raw_text": JD_TEXT}).json()["id"]


def test_match_requires_auth(client, fake_llm):
    assert client.post("/jobs/00000000-0000-0000-0000-000000000000/match").status_code == 401


def test_match_requires_confirmed_profile(client, fake_llm):
    register(client)
    jid = client.post("/jobs", json={"raw_text": JD_TEXT}).json()["id"]
    r = client.post(f"/jobs/{jid}/match")
    assert r.status_code == 404
    assert "profile" in r.json()["detail"].lower()


def test_match_blocked_if_job_extraction_failed(client, failing_llm):
    register(client)
    client.post("/profile/versions", json={"profile": SAMPLE_PROFILE})
    jid = client.post("/jobs", json={"raw_text": JD_TEXT}).json()["id"]
    assert client.post(f"/jobs/{jid}/match").status_code == 409


def test_match_report_is_explainable_and_reproducible(client, fake_llm):
    jid = setup(client)
    r = client.post(f"/jobs/{jid}/match")
    assert r.status_code == 201
    body = r.json()
    res = body["result"]
    assert "not the probability" in res["disclaimer"]
    assert res["overall_score"] is not None
    assert body["profile_version"] == 1

    gaps = {g["text"] for g in res["flagged_gaps"]}
    assert {"Terraform", "Kubernetes"} <= gaps
    linux = next(x for x in res["results"] if x["text"] == "Linux administration")
    assert linux["status"] == "met"
    assert linux["evidence"] and linux["evidence"][0]["id"]

    assert client.post(f"/matches/{body['id']}/verify").json() == {"reproduced": True}
    assert client.get(f"/matches/{body['id']}").json()["result"] == res
    assert [m["id"] for m in client.get(f"/jobs/{jid}/matches").json()] == [body["id"]]


def test_old_reports_stay_reproducible_after_edits(client, fake_llm):
    jid = setup(client)
    first = client.post(f"/jobs/{jid}/match").json()

    reqs = client.get(f"/jobs/{jid}").json()["requirements"]
    linux = [q for q in reqs if q["text"] == "Linux administration"]
    client.put(f"/jobs/{jid}/requirements", json={"requirements": linux})
    edited_profile = {**SAMPLE_PROFILE, "summary": "changed"}
    client.post("/profile/versions", json={"profile": edited_profile})

    second = client.post(f"/jobs/{jid}/match").json()
    assert second["profile_version"] == 2
    assert second["result"]["overall_score"] != first["result"]["overall_score"]
    assert client.post(f"/matches/{first['id']}/verify").json() == {"reproduced": True}


def test_can_match_against_older_profile_version(client, fake_llm):
    jid = setup(client)
    client.post("/profile/versions", json={"profile": SAMPLE_PROFILE})
    r = client.post(f"/jobs/{jid}/match", json={"profile_version": 1})
    assert r.json()["profile_version"] == 1


def test_scoring_config_roundtrip_and_validation(client, fake_llm):
    register(client)
    cfg = client.get("/scoring-config").json()
    assert cfg["weights"]["skill"] == 35
    cfg["weights"]["skill"] = 50
    cfg["preferences"] = {"countries": ["Malaysia"], "arrangements": ["hybrid"]}
    assert client.put("/scoring-config", json=cfg).status_code == 200
    assert client.get("/scoring-config").json()["weights"]["skill"] == 50

    cfg["weights"] = {"skill": 1}
    assert client.put("/scoring-config", json=cfg).status_code == 422


def test_custom_config_is_used_and_snapshotted(client, fake_llm):
    jid = setup(client)
    cfg = client.get("/scoring-config").json()
    cfg["preferences"] = {"countries": ["Germany"], "arrangements": ["remote"]}
    client.put("/scoring-config", json=cfg)
    body = client.post(f"/jobs/{jid}/match").json()
    practical = next(c for c in body["result"]["categories"] if c["category"] == "practical")
    assert practical["included"] and practical["score"] == 0.0
    assert client.post(f"/matches/{body['id']}/verify").json() == {"reproduced": True}


def test_other_users_cannot_access_matches(client, make_client, fake_llm):
    jid = setup(client)
    mid = client.post(f"/jobs/{jid}/match").json()["id"]
    other = make_client()
    register(other, "b@example.com")
    assert other.get(f"/matches/{mid}").status_code == 404
    assert other.post(f"/matches/{mid}/verify").status_code == 404
    assert other.post(f"/jobs/{jid}/match").status_code == 404
    assert other.get(f"/jobs/{jid}/matches").status_code == 404
