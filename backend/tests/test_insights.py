import copy
from datetime import date

from app.db import SessionLocal
from app.insights import _KB, guidance, week_starts, weekly_counts
from app.models import LearningItem
from app.skills import normalize_skill
from tests.conftest import JD_TEXT, SAMPLE_PROFILE, register

PASSWORD = "a-long-enough-password"


def req(text, kind="mandatory", category="skill", skill=None):
    if skill is None and category == "skill":
        skill = text.lower()
    return {"text": text, "kind": kind, "category": category, "normalized_skill": skill}


def make_job(client, n, reqs=None):
    jid = client.post("/jobs", json={"raw_text": f"{JD_TEXT} Variant {n}."}).json()["id"]
    if reqs is not None:
        assert client.put(f"/jobs/{jid}/requirements", json={"requirements": reqs}).status_code == 200
    return jid


def setup_roadmap(client, profile=SAMPLE_PROFILE):
    register(client)
    client.post("/profile/versions", json={"profile": profile})
    make_job(client, 1, [req("Terraform"), req("Kubernetes"), req("Linux")])
    make_job(client, 2, [req("Terraform", "preferred"), req("Kubernetes"), req("Docker")])
    make_job(client, 3, [req("Kubernetes", "preferred"), req("Kafka", "preferred")])


def test_requires_auth(client):
    for path in ("/insights/roadmap", "/insights/overview", "/learning"):
        assert client.get(path).status_code == 401
    assert client.put("/learning/docker", json={"status": "todo"}).status_code == 401


def test_roadmap_ranks_gaps_by_demand_and_evidence(client, fake_llm):
    setup_roadmap(client)
    r = client.get("/insights/roadmap").json()
    assert r["jobs_analysed"] == 3 and r["profile_required"] is False
    assert r["demand"][0] == {"skill": "kubernetes", "jobs": 3, "mandatory_jobs": 2, "preferred_jobs": 1}

    assert [i["skill"] for i in r["items"]] == ["kubernetes", "terraform", "docker", "kafka"]
    k8s, tf, _, kafka = r["items"]
    assert k8s["status"] == "gap" and k8s["priority"] == 5.0 and k8s["evidence_type"] is None
    assert k8s["demand"] == {"jobs": 3, "mandatory_jobs": 2, "preferred_jobs": 1}
    assert k8s["effort_hours"] == [40, 80]
    assert any("CKA" in c for c in k8s["certifications"])
    assert "homelab" in k8s["next_step"] and "professional experience" in k8s["next_step"]
    assert tf["status"] == "gap" and tf["evidence_type"] == "training" and tf["credit"] == 0.21
    assert tf["priority"] == 2.37
    assert kafka["certifications"] == [] and "kafka" in kafka["lab"] and kafka["effort_hours"] == [15, 40]

    assert [d["skill"] for d in r["demonstrated"]] == ["linux"]
    assert r["readiness_percent"] == 20.2
    assert "rough estimates" in r["disclaimer"]


def test_listed_only_skill_is_partial_with_the_right_advice(client, fake_llm):
    p = copy.deepcopy(SAMPLE_PROFILE)
    p["skills"].append({"name": "Docker", "evidence_type": "professional"})
    setup_roadmap(client, p)
    items = {i["skill"]: i for i in client.get("/insights/roadmap").json()["items"]}
    assert items["docker"]["status"] == "partial" and items["docker"]["credit"] == 0.6
    assert "little supporting evidence" in items["docker"]["next_step"]


def test_empty_and_no_profile_states(client, fake_llm):
    register(client)
    r = client.get("/insights/roadmap").json()
    assert r["jobs_analysed"] == 0 and r["items"] == [] and r["demand"] == [] and r["profile_required"] is True

    make_job(client, 1, [req("Terraform")])
    r = client.get("/insights/roadmap").json()
    assert r["profile_required"] is True and r["items"] == [] and r["readiness_percent"] is None
    assert r["demand"][0]["skill"] == "terraform"


def test_failed_jobs_are_not_counted(client, failing_llm):
    register(client)
    client.post("/jobs", json={"raw_text": JD_TEXT})
    assert client.get("/insights/roadmap").json()["jobs_analysed"] == 0


def test_learning_status_never_changes_the_profile(client, fake_llm):
    setup_roadmap(client)
    r = client.put("/learning/K8s", json={"status": "in_progress", "notes": "CKA course"})
    assert r.json() == {"skill": "kubernetes", "status": "in_progress", "notes": "CKA course", "reminder": None}
    item = client.get("/insights/roadmap").json()["items"][0]
    assert item["skill"] == "kubernetes" and item["learning"] == {"status": "in_progress", "notes": "CKA course"}

    done = client.put("/learning/kubernetes", json={"status": "done"}).json()
    assert "does not change your profile" in done["reminder"]
    after = client.get("/insights/roadmap").json()
    assert after["items"][0]["skill"] == "kubernetes" and after["items"][0]["status"] == "gap"
    assert client.get("/profile/versions").json() and len(client.get("/profile/versions").json()) == 1
    assert client.get("/learning").json() == [{"skill": "kubernetes", "status": "done", "notes": None, "reminder": None}]


def test_learning_validation_delete_and_slash_names(client):
    register(client)
    assert client.put("/learning/docker", json={"status": "mastered"}).status_code == 422
    assert client.put("/learning/ci/cd", json={"status": "todo"}).json()["skill"] == "ci/cd"
    assert client.delete("/learning/ci/cd").status_code == 204
    assert client.delete("/learning/ci/cd").status_code == 404


def test_overview_analytics(client, fake_llm):
    register(client)
    client.post("/profile/versions", json={"profile": SAMPLE_PROFILE})
    j1 = make_job(client, 1)  # default extraction: Terraform, Kubernetes, Linux, AWS certification
    j2 = make_job(client, 2, [req("Kubernetes")])
    j3 = make_job(client, 3, [req("Docker")])
    client.post(f"/jobs/{j1}/match")

    client.post("/applications", json={"job_id": j1, "stage": "applied"})
    a2 = client.post("/applications", json={"job_id": j2}).json()["id"]
    client.patch(f"/applications/{a2}", json={"stage": "interview"})
    client.post("/applications", json={"job_id": j3})

    o = client.get("/insights/overview").json()
    assert o["jobs_total"] == 3
    weeks = o["jobs_per_week"]
    assert len(weeks) == 12 and weeks[-1]["count"] == 3 and sum(w["count"] for w in weeks[:-1]) == 0
    assert all(date.fromisoformat(w["week_start"]).weekday() == 0 for w in weeks)

    assert o["matches"]["jobs_scored"] == 1 and sum(o["matches"]["by_band"].values()) == 1
    assert o["missing_qualifications"] == [{"text": "AWS Certified Solutions Architect", "jobs": 1}]

    a = o["applications"]
    assert (a["total"], a["applied"], a["interviews"], a["offers"]) == (3, 2, 1, 0)
    assert a["interview_rate"] == 0.5
    assert a["by_stage"] == {"applied": 1, "interview": 1, "saved": 1}
    assert a["applied_per_week"][-1]["count"] == 1

    assert o["top_skills"][0] == {"skill": "kubernetes", "jobs": 2, "mandatory_jobs": 2}
    (title,) = o["by_title"]
    assert title["name"] == "devops engineer" and (title["applications"], title["applied"], title["interviews"]) == (3, 2, 1)
    (source,) = o["by_source"]
    assert source["name"] == "manual_paste" and source["applications"] == 3


def test_empty_overview(client):
    register(client)
    o = client.get("/insights/overview").json()
    assert o["jobs_total"] == 0 and len(o["jobs_per_week"]) == 12
    assert o["matches"] == {"jobs_scored": 0, "by_band": {}}
    assert o["applications"]["interview_rate"] is None and o["applications"]["total"] == 0
    assert o["top_skills"] == [] and o["by_title"] == [] and o["missing_qualifications"] == []


def test_offers_count_as_interviews(client, fake_llm):
    register(client)
    j = make_job(client, 1)
    a = client.post("/applications", json={"job_id": j, "stage": "applied"}).json()["id"]
    client.patch(f"/applications/{a}", json={"stage": "offer"})
    ap = client.get("/insights/overview").json()["applications"]
    assert (ap["applied"], ap["interviews"], ap["offers"], ap["interview_rate"]) == (1, 1, 1, 1.0)


def test_isolation_and_account_deletion(client, make_client, fake_llm):
    setup_roadmap(client)
    client.put("/learning/kubernetes", json={"status": "todo"})
    other = make_client()
    register(other, "b@example.com")
    assert other.get("/learning").json() == []
    assert other.get("/insights/roadmap").json()["jobs_analysed"] == 0
    assert other.get("/insights/overview").json()["jobs_total"] == 0
    assert other.delete("/learning/kubernetes").status_code == 404

    with SessionLocal() as db:
        assert db.query(LearningItem).count() == 1
    assert client.post("/account/delete", json={"password": PASSWORD}).status_code == 204
    with SessionLocal() as db:
        assert db.query(LearningItem).count() == 0


def test_week_helpers():
    starts = week_starts(date(2026, 10, 28), 3)
    assert starts == [date(2026, 10, 12), date(2026, 10, 19), date(2026, 10, 26)]
    days = [date(2026, 10, 25), date(2026, 10, 26), date(2026, 10, 26), date(2026, 1, 1)]
    assert weekly_counts(days, date(2026, 10, 28), 2) == [
        {"week_start": "2026-10-19", "count": 1},
        {"week_start": "2026-10-26", "count": 2},
    ]


def test_knowledge_base_is_well_formed():
    for skill, (hours, lab, project, certs) in _KB.items():
        assert normalize_skill(skill) == skill, skill  # keys must match normalised demand keys
        assert 0 < hours[0] < hours[1] and lab.strip() and project.strip(), skill
        assert all(isinstance(c, str) and c for c in certs)
    assert guidance("kubernetes")["effort_hours"] == [40, 80]
    assert guidance("zig")["certifications"] == []
