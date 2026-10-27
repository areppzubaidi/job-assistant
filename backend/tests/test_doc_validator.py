from app.doc_validator import validate_document
from app.profile_schema import ProfileData
from tests.conftest import DEFAULT_LETTER, SAMPLE_PROFILE

PROFILE = ProfileData.model_validate(SAMPLE_PROFILE)
JOB = "DevOps Engineer Acme Kuala Lumpur Malaysia"


def check(text, kind="cover_letter", years=None, profile=PROFILE):
    return validate_document(text, profile, kind=kind, job_context=JOB, professional_years=years)


def codes(v):
    return {i.code for i in v.issues}


def test_an_honest_letter_passes():
    v = check(DEFAULT_LETTER)
    assert v.passed and v.issues == [] and v.warnings == []


def test_fabricated_claims_are_all_caught():
    v = check("I led a team of 12 engineers using Terraform and Kafka at Globex.")
    assert {"leadership_claim", "new_number", "new_entity"} <= codes(v)
    msgs = " ".join(i.message for i in v.issues)
    assert "Kafka" in msgs and "Globex" in msgs and "12" in msgs


def test_unknown_technology_is_caught():
    assert "new_technology" in codes(check("I use Docker every day."))


def test_quantity_words_are_caught():
    assert "new_metric" in codes(check("I have managed dozens of servers."))


def test_computed_years_of_experience_are_allowed_but_not_inflated():
    assert check("I have 5 years of experience in systems administration.", years=5.4).passed
    assert "new_number" in codes(check("I have 6 years of experience.", years=5.4))
    assert "new_number" in codes(check("I have 5 years of experience."))  # not computed, so unsupported


def test_numbers_from_the_profile_are_allowed():
    assert check("I have worked at Example Sdn Bhd since 2019.").passed


def test_homelab_or_training_skills_described_as_production_get_a_warning():
    v = check("I use Terraform in production.")
    assert v.passed and any("Terraform" in w for w in v.warnings)


def test_professionally_used_skills_do_not_get_that_warning():
    v = check("I run Linux servers in production.")
    assert v.warnings == []


def test_not_demonstrated_items_are_not_treated_as_evidence():
    p = ProfileData.model_validate(
        {**SAMPLE_PROFILE, "skills": SAMPLE_PROFILE["skills"] + [{"name": "Kafka", "evidence_type": "not_demonstrated"}]}
    )
    assert "new_entity" in codes(check("I enjoy working with Kafka.", profile=p))


def test_job_context_terms_are_allowed():
    assert check("I would be glad to work in Kuala Lumpur for Acme.").passed
    assert "new_entity" in codes(check("I would be glad to work in Singapore."))


def test_length_warnings_depend_on_the_kind():
    long = "I administer Linux servers. " * 120
    assert any("450" in w for w in check(long, "cover_letter").warnings)
    assert not any("Longer" in w for w in check("I administer Linux servers.", "cover_letter").warnings)
    assert any("150" in w for w in check("word " * 200, "recruiter_message").warnings)
    assert not any("Longer" in w for w in check("I administer Linux servers.", "recruiter_message").warnings)
