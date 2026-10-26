from datetime import date

import pytest
from pydantic import ValidationError

from app.job_schema import Requirement
from app.profile_schema import Bullet, Entry, ProfileData, Skill
from app.scoring import JobFacts, Preferences, ScoringConfig, score_match

AS_OF = date(2024, 1, 1)


def profile(skills=(), bullets=(), extra=()):
    role = Entry(
        kind="experience",
        title="SysAdmin",
        organization="Acme",
        start_date="Jan 2019",
        is_current=True,
        evidence_type="professional",
        bullets=[Bullet(text=t, evidence_type=et) for t, et in bullets],
    )
    return ProfileData(
        entries=[role, *extra],
        skills=[Skill(name=n, evidence_type=et) for n, et in skills],
    )


_n = 0


def req(text, kind="mandatory", category="skill", skill=None, years=None):
    global _n
    _n += 1
    return Requirement(
        id=f"r{_n}", text=text, kind=kind, category=category,
        normalized_skill=skill, min_years=years,
    )


def run(p, reqs, job=None, cfg=None):
    return score_match(p, job or JobFacts(), reqs, cfg or ScoringConfig(), AS_OF)


def by_text(result, text):
    return next(r for r in result.results if r.text == text)


def test_deterministic():
    p = profile([("Linux", "professional")], [("Administered Linux servers.", "professional")])
    reqs = [req("Linux", skill="linux"), req("Kubernetes", skill="kubernetes")]
    assert run(p, reqs).model_dump() == run(p, reqs).model_dump()


def test_corroborated_professional_skill_gets_full_credit():
    p = profile([("Linux", "professional")], [("Administered Linux servers daily.", "professional")])
    r = run(p, [req("Linux", skill="linux")])
    assert by_text(r, "Linux").credit == 1.0
    assert by_text(r, "Linux").status == "met"
    assert r.overall_score == 100.0
    assert r.band == "strong"


def test_keyword_listed_only_gets_reduced_credit():
    p = profile([("Ansible", "professional")], [("Managed servers.", "professional")])
    r = run(p, [req("Ansible", skill="ansible")])
    assert by_text(r, "Ansible").credit == 0.6
    assert by_text(r, "Ansible").status == "partial"
    assert r.overall_score == 60.0


def test_training_only_skill_is_a_gap():
    p = profile([("Terraform", "training")])
    r = run(p, [req("Terraform", skill="terraform")])
    assert by_text(r, "Terraform").credit == 0.21
    assert by_text(r, "Terraform").status == "missing"
    assert [g.text for g in r.flagged_gaps] == ["Terraform"]


def test_alias_in_homelab_bullet_gets_partial_credit():
    p = profile(bullets=[("Deployed workloads on K8s in my homelab.", "homelab_project")])
    r = run(p, [req("Kubernetes", skill="kubernetes")])
    assert by_text(r, "Kubernetes").credit == 0.6
    assert by_text(r, "Kubernetes").status == "partial"


def test_not_demonstrated_gets_no_credit():
    p = profile([("Kubernetes", "not_demonstrated")])
    r = run(p, [req("Kubernetes", skill="kubernetes")])
    assert by_text(r, "Kubernetes").credit == 0.0


def test_missing_mandatory_is_flagged_even_when_score_is_high():
    p = profile(
        [("Linux", "professional"), ("Docker", "professional"), ("Git", "professional")],
        [("Used Linux, Docker and Git daily for server administration.", "professional")],
    )
    reqs = [req("Linux", skill="linux"), req("Docker", skill="docker"),
            req("Git", skill="git"), req("Kubernetes", skill="kubernetes")]
    r = run(p, reqs)
    assert r.overall_score == 75.0
    assert r.band == "good"
    assert [g.text for g in r.flagged_gaps] == ["Kubernetes"]
    assert r.flagged_gaps[0].status == "missing"


def test_preferred_requirements_weigh_less():
    p = profile([("Linux", "professional")], [("Administered Linux servers.", "professional")])
    r = run(p, [req("Linux", skill="linux"), req("Kubernetes", "preferred", skill="kubernetes")])
    assert r.overall_score == 66.7


def test_empty_categories_are_excluded_and_weights_renormalized():
    p = profile([("Linux", "professional")], [("Administered Linux servers.", "professional")])
    r = run(p, [req("Linux", skill="linux")])
    included = [c.category for c in r.categories if c.included]
    assert included == ["skill"]
    assert all(c.reason for c in r.categories if not c.included)
    assert r.overall_score == 100.0


def test_seniority_uses_professional_years_and_synthesizes_job_requirement():
    p = profile()
    ok = run(p, [], JobFacts(years_required=3))
    assert ok.professional_years == 5.0
    assert ok.results[0].category == "seniority" and ok.results[0].credit == 1.0
    short = run(p, [], JobFacts(years_required=10))
    assert short.results[0].credit == 0.5
    assert short.results[0].status == "partial"
    assert short.overall_score == 50.0


def test_homelab_experience_does_not_count_as_professional_years():
    lab = Entry(kind="experience", title="Lab", start_date="2010", end_date="2020",
                evidence_type="homelab_project")
    p = ProfileData(entries=[lab])
    assert run(p, [], JobFacts(years_required=3)).professional_years == 0.0


def test_overlapping_roles_are_merged():
    a = Entry(kind="experience", start_date="Jan 2020", end_date="Dec 2021",
              evidence_type="professional")
    b = Entry(kind="experience", start_date="Jan 2021", end_date="Dec 2022",
              evidence_type="professional")
    r = run(ProfileData(entries=[a, b]), [], JobFacts(years_required=1))
    assert r.professional_years == 3.0


def test_unreadable_dates_are_not_guessed():
    a = Entry(kind="experience", start_date="sometime", evidence_type="professional")
    r = run(ProfileData(entries=[a]), [], JobFacts(years_required=3))
    assert r.professional_years is None
    assert r.results[0].status == "not_applicable"
    assert r.overall_score is None


def test_unscored_when_nothing_applicable():
    r = run(profile(), [])
    assert r.overall_score is None
    assert r.band == "unscored"


def test_practical_fit_from_preferences():
    cfg = ScoringConfig(preferences=Preferences(arrangements=["remote", "hybrid"],
                                                countries=["Malaysia"]))
    r = run(profile(), [], JobFacts(work_arrangement="onsite", country="Malaysia"), cfg)
    practical = next(c for c in r.categories if c.category == "practical")
    assert practical.score == 0.5
    assert r.overall_score == 50.0


def test_remote_jobs_skip_the_country_check():
    cfg = ScoringConfig(preferences=Preferences(arrangements=["remote"], countries=["Malaysia"]))
    r = run(profile(), [], JobFacts(work_arrangement="remote", country="Germany"), cfg)
    assert [x.requirement_id for x in r.results] == ["practical-arrangement"]


def test_certification_requirement():
    cert = Entry(kind="certification", title="AWS Certified Solutions Architect Associate",
                 evidence_type="training")
    q = req("AWS Certified Solutions Architect", "preferred", "qualification")
    assert by_text(run(profile(extra=[cert]), [q]), q.text).status == "met"
    assert by_text(run(profile(), [q]), q.text).status == "missing"


def test_responsibility_matches_on_shared_terms():
    p = profile(bullets=[("Automated server patching with Ansible and Bash scripts.", "professional")])
    q = req("Automate patching of servers using scripting", category="responsibility")
    res = by_text(run(p, [q]), q.text)
    assert res.status == "met" and res.credit == 1.0
    assert res.evidence[0].kind == "bullet"


def test_years_of_use_scale_credit():
    p = profile([("Linux", "professional")], [("Administered Linux servers.", "professional")])
    p.skills[0].years_used = 2
    res = by_text(run(p, [req("Linux", skill="linux", years=4)]), "Linux")
    assert res.credit == 0.5


def test_config_validation():
    with pytest.raises(ValidationError):
        ScoringConfig(weights={"skill": -1, "responsibility": 1, "seniority": 1,
                               "qualification": 1, "domain": 1, "practical": 1})
    with pytest.raises(ValidationError):
        ScoringConfig(weights={"skill": 1})
    with pytest.raises(ValidationError):
        ScoringConfig(met_threshold=0.2, partial_threshold=0.5)
