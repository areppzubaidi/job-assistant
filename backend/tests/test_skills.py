from app.skills import contains_term, normalize_skill, surface_forms, tokens


def test_aliases_normalize():
    assert normalize_skill("K8s") == "kubernetes"
    assert normalize_skill("  Amazon Web Services ") == "aws"
    assert normalize_skill("Rust") == "rust"


def test_contains_term_uses_word_boundaries():
    assert contains_term("deployed on k8s today", "k8s")
    assert not contains_term("used github daily", "git")
    assert contains_term("managed linux, docker and git", "docker")


def test_surface_forms_include_aliases():
    assert "k8s" in surface_forms("kubernetes")


def test_tokens_stem_consistently():
    assert tokens("Automate patching of servers") <= tokens("Automated server patching scripts")
