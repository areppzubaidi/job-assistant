import re

SKILL_ALIASES: dict[str, list[str]] = {
    "kubernetes": ["k8s"],
    "aws": ["amazon web services"],
    "azure": ["microsoft azure"],
    "google cloud": ["gcp", "google cloud platform"],
    "terraform": [],
    "ansible": [],
    "docker": [],
    "jenkins": [],
    "github actions": [],
    "gitlab ci": ["gitlab ci/cd"],
    "argo cd": ["argocd"],
    "prometheus": [],
    "grafana": [],
    "linux": [],
    "python": [],
    "bash": [],
    "git": [],
    "helm": [],
    "nginx": [],
    "ci/cd": ["cicd", "ci cd"],
    "postgresql": ["postgres"],
    "javascript": ["js"],
    "typescript": ["ts"],
    "golang": ["go lang"],
    "infrastructure as code": ["iac"],
}

_REVERSE: dict[str, str] = {}
for _canon, _aliases in SKILL_ALIASES.items():
    _REVERSE[_canon] = _canon
    for _a in _aliases:
        _REVERSE[_a] = _canon

_WORD = re.compile(r"[a-z0-9+#]+")
STOP = {
    "a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "with", "by", "as", "at",
    "is", "are", "be", "you", "we", "our", "your", "will", "must", "have", "has", "able",
    "ability", "experience", "experienced", "years", "year", "strong", "good", "knowledge",
    "understanding", "working", "work", "proven", "excellent", "skills", "skill", "including",
    "such", "etc", "plus", "preferred", "required", "using", "use", "familiarity", "hands",
    "from", "that", "this", "its", "other", "related", "relevant", "similar",
}


def normalize_skill(name: str) -> str:
    cleaned = re.sub(r"\s+", " ", name.strip().lower())
    return _REVERSE.get(cleaned, cleaned)


def surface_forms(canonical: str) -> list[str]:
    return [canonical, *SKILL_ALIASES.get(canonical, [])]


def contains_term(text_lower: str, term: str) -> bool:
    pattern = r"(?<![a-z0-9])" + re.escape(term.lower()) + r"(?![a-z0-9])"
    return re.search(pattern, text_lower) is not None


def stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            word = word[: -len(suffix)]
            break
    if word.endswith("e") and len(word) > 3:
        word = word[:-1]
    return word


def tokens(text: str) -> set[str]:
    return {stem(w) for w in _WORD.findall(text.lower()) if len(w) >= 2 and w not in STOP}
