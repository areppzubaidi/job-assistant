from datetime import date

from app.insights import guidance
from app.interview import STRENGTH_GUIDANCE, build_prep
from app.job_schema import Requirement
from app.profile_schema import ProfileData
from app.scoring import JobFacts, ScoringConfig, score_match
from tests.conftest import JD_TEXT, SAMPLE_PROFILE, register

PROFILE = ProfileData.model_validate(
    {
        **SAMPLE_PROFILE,
        "skills": SAMPLE_PROFILE["skills"] + [{"name": "Docker", "evidence_type": "professional"}],
    }
)


def req(rid, text, kind, category, skill=None):
    return Requirement(id=rid, text=text, kind=kind, category=category, normalized_skill=skill)


def prep():
    reqs = [
        req("1", "Linux administration", "mandatory", "skill", "linux"),
        req("2", "Docker", "preferred", "skill", "docker"),
        req("3", "Kubernetes", "mandatory", "skill", "kubernetes"),
        req("4", "AWS Certified Solutions Architect", "preferred", "qualification"),
        req("5", "Visa sponsorship", "mandatory", "practical"),
    ]
    result = score_match(PROFILE, JobFacts(), reqs, ScoringConfig(), date(2026, 10, 28))
    return build_prep(PROFILE, {"title": "DevOps Engineer", "company": "Acme"}, result)


def by_req(p, text):
    return next(q for q in p["questions"] if q["requirement"] == text)


def test_questions_put_mandatory_first_and_skip_practical():
    p = prep()
    assert [q["requirement"] for q in p["questions"]] == [
        "Linux administration", "Kubernetes", "Docker", "AWS Certified Solutions Architect",
    ]
    assert p["general"] and p["ask_them"] and "Never invent" in p["disclaimer"]


def test_strong_answers_quote_the_users_own_bullets_with_their_evidence_type():
    q = by_req(prep(), "Linux administration")
    assert q["strength"] == "met" and q["question"].startswith("Tell me about your hands-on experience with")
    point = next(t for t in q["talking_points"] if t["text"] == "Administered Linux servers.")
    assert point["evidence_type"] == "professional" and point["context"] == "System Administrator @ Example Sdn Bhd"
    assert q["guidance"] == STRENGTH_GUIDANCE["met"]


def test_partial_evidence_is_flagged_as_such():
    q = by_req(prep(), "Docker")
    assert q["strength"] == "partial" and q["guidance"] == STRENGTH_GUIDANCE["partial"]
    assert q["talking_points"][0]["text"] == "You list Docker as a skill"


def test_gaps_get_an_honest_scaffold_and_no_invented_talking_points():
    q = by_req(prep(), "Kubernetes")
    assert q["strength"] == "missing" and q["talking_points"] == []
    assert "have not used Kubernetes professionally" in q["guidance"]
    assert guidance("kubernetes")["lab"] in q["guidance"]
    cert = by_req(prep(), "AWS Certified Solutions Architect")
    assert cert["strength"] == "missing" and "do not hold" in cert["guidance"]


def setup(client, fake_llm):
    register(client)
    client.post("/profile/versions", json={"profile": SAMPLE_PROFILE})
    return client.post("/jobs", json={"raw_text": JD_TEXT}).json()["id"]


def test_endpoint_builds_a_match_once_and_reuses_it(client, fake_llm):
    jid = setup(client, fake_llm)
    first = client.get(f"/jobs/{jid}/interview-prep")
    assert first.status_code == 200
    body = first.json()
    assert body["job"] == {"title": "DevOps Engineer", "company": "Acme"} and body["profile_version"] == 1
    assert any(q["requirement"] == "Linux administration" and q["strength"] == "met" for q in body["questions"])
    assert any(q["requirement"] == "3+ years of experience" for q in body["questions"])  # job-level requirement
    assert client.get(f"/jobs/{jid}/interview-prep").json()["match_id"] == body["match_id"]
    assert len(client.get(f"/jobs/{jid}/matches").json()) == 1


def test_endpoint_errors_and_isolation(client, make_client, fake_llm):
    register(client)
    jid = client.post("/jobs", json={"raw_text": JD_TEXT}).json()["id"]
    r = client.get(f"/jobs/{jid}/interview-prep")
    assert r.status_code == 404 and "profile" in r.json()["detail"].lower()
    client.post("/profile/versions", json={"profile": SAMPLE_PROFILE})
    assert client.get(f"/jobs/{jid}/interview-prep").status_code == 200
    other = make_client()
    register(other, "b@example.com")
    assert other.get(f"/jobs/{jid}/interview-prep").status_code == 404


def test_requires_auth_and_analysed_job(client, failing_llm):
    assert client.get("/jobs/00000000-0000-0000-0000-000000000000/interview-prep").status_code == 401
    register(client)
    jid = client.post("/jobs", json={"raw_text": JD_TEXT}).json()["id"]
    assert client.get(f"/jobs/{jid}/interview-prep").status_code == 409
