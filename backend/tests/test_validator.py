from app.validator import validate_change


def v(orig, rev, **kw):
    return validate_change(orig, rev, **kw)


def codes(res):
    return {i.code for i in res.issues}


def test_benign_reword_passes_with_warning():
    r = v("Administered Linux servers.", "Administered and maintained Linux servers.")
    assert r.passed and not r.issues
    assert any("maintained" in w for w in r.warnings)


def test_case_only_change_is_clean():
    r = v("Administered Linux servers.", "administered linux servers.")
    assert r.passed and r.warnings == []


def test_new_number_is_rejected():
    assert codes(v("Administered Linux servers.", "Administered 200 Linux servers.")) == {"new_number"}


def test_existing_numbers_are_allowed_even_with_formatting_change():
    assert v("Reduced deploy time by 40%.", "Cut deployment time by 40%.").passed
    assert v("Handled 1,200 tickets.", "Handled 1200 tickets.").passed


def test_changed_number_is_rejected():
    assert "new_number" in codes(v("Reduced deploy time by 40%.", "Reduced deploy time by 60%."))


def test_new_technology_is_rejected():
    r = v("Administered Linux servers.", "Administered Linux servers using Terraform.")
    assert codes(r) == {"new_technology"}


def test_alias_counts_as_same_technology():
    assert v("Deployed apps on K8s.", "Deployed apps on Kubernetes.").passed
    assert v("Deployed apps on K8s.", "Deployed apps on K8s clusters.").passed


def test_unknown_capitalized_tool_is_rejected():
    assert codes(v("Administered Linux servers.", "Administered Linux servers with Kafka.")) == {"new_entity"}


def test_new_acronym_is_rejected():
    assert codes(v("Administered Linux servers.", "Administered Linux servers under SLA.")) == {"new_entity"}


def test_leadership_claim_is_rejected():
    r = v("Administered Linux servers.", "Led administration of Linux servers.")
    assert codes(r) == {"leadership_claim"}


def test_leadership_word_already_in_original_is_allowed():
    assert v("Led migration of Linux servers.", "Led the migration of Linux servers.").passed


def test_quantity_claim_is_rejected():
    assert codes(v("Administered Linux servers.", "Administered dozens of Linux servers.")) == {"new_metric"}


def test_much_longer_text_is_rejected():
    assert "too_long" in codes(v("Ran k3s.", "Ran k3s " + "and " * 30))


def test_mostly_new_content_is_rejected():
    r = v("Ran k3s at home.", "Operated cluster workloads home lab.")
    assert "mostly_new_content" in codes(r)


def test_entry_context_terms_are_allowed():
    r = v("Managed deployments.", "Managed Acme deployments.", context="SysAdmin Acme")
    assert r.passed and not r.issues


def test_job_description_terms_are_flagged_as_warning():
    r = v(
        "Wrote scripts to patch servers.",
        "Automated patching of servers via scripting.",
        job_terms={"automat"},
    )
    assert r.passed
    assert any("job-description" in w for w in r.warnings)


def test_each_issue_has_a_message():
    r = v("Administered Linux servers.", "Led 50 engineers on Terraform and Kafka.")
    assert not r.passed
    assert all(i.message for i in r.issues)
    assert {"new_number", "new_technology", "leadership_claim"} <= codes(r)
