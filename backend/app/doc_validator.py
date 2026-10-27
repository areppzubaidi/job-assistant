"""Truthfulness check for free-text documents (cover letters, recruiter messages).

Everything in the text must be traceable to the confirmed profile or to the job posting.
Hard issues (block approval until the user removes them or states their evidence): numbers,
quantity words, leadership words, technologies and named terms that appear in neither the
profile nor the job context. Warnings: non-professional skills described in professional
terms, and over-long text."""

import math
import re

from app.profile_schema import ProfileData
from app.skills import SKILL_ALIASES, contains_term, stem, surface_forms
from app.validator import (
    _ENT,
    _WORD,
    LEADERSHIP_WORDS,
    QUANT_WORDS,
    Issue,
    Validation,
    _entity_like,
    _numbers,
    _term_set,
)

COMMON = {"i", "a", "hiring", "manager", "team", "sincerely", "regards", "best", "kind", "dear", "thank", "thanks", "hello", "hi"}
PRODUCTION_WORDS = ("production", "professionally", "commercial", "enterprise", "at work", "years of")
MAX_WORDS = {"cover_letter": 450, "recruiter_message": 150}


def corpus_text(profile: ProfileData) -> str:
    c = profile.contact
    parts = [c.name or "", c.location or "", profile.summary or ""]
    for e in profile.entries:
        parts += [e.title or "", e.organization or "", e.location or "", e.start_date or "", e.end_date or ""]
        parts += [b.text for b in e.bullets if b.evidence_type is not None and b.evidence_type.value != "not_demonstrated"]
    parts += [s.name for s in profile.skills if s.evidence_type is not None and s.evidence_type.value != "not_demonstrated"]
    return "\n".join(p for p in parts if p)


def _professional_terms(profile: ProfileData) -> str:
    parts = []
    for e in profile.entries:
        if e.evidence_type is not None and e.evidence_type.value == "professional":
            parts += [e.title or "", e.organization or ""]
            parts += [b.text for b in e.bullets if b.evidence_type is not None and b.evidence_type.value == "professional"]
    return "\n".join(parts).lower()


def validate_document(
    text: str,
    profile: ProfileData,
    *,
    kind: str,
    job_context: str,
    professional_years: float | None = None,
) -> Validation:
    corpus = corpus_text(profile)
    base = f"{corpus}\n{job_context}"
    base_low = base.lower()
    low = text.lower()
    issues: list[Issue] = []
    warnings: list[str] = []
    flagged: set[str] = set()

    allowed_numbers = _numbers(base)
    if professional_years:
        allowed_numbers |= {str(math.floor(professional_years)), str(round(professional_years))}
    for n in sorted(_numbers(text) - allowed_numbers):
        issues.append(Issue(code="new_number", message=f"Contains a number that is not in your profile: {n}"))

    base_words = {w.lower() for w in _WORD.findall(base)}
    words = [w.lower() for w in _WORD.findall(text)]
    for w in sorted({w for w in words if w in QUANT_WORDS and w not in base_words}):
        issues.append(Issue(code="new_metric", message=f"Contains a quantity claim not in your profile: '{w}'"))
    for w in sorted({w for w in words if w in LEADERSHIP_WORDS and w not in base_words}):
        issues.append(Issue(code="leadership_claim", message=f"Contains a leadership or ownership claim not in your profile: '{w}'"))

    base_forms: set[str] = set()
    for canon in SKILL_ALIASES:
        forms = surface_forms(canon)
        if any(contains_term(base_low, f) for f in forms):
            base_forms.update(forms)
        elif any(contains_term(low, f) for f in forms):
            flagged.update(forms)
            issues.append(Issue(code="new_technology", message=f"Mentions a technology that is not in your profile: '{canon}'"))

    known = _term_set(base) | COMMON | {stem(c) for c in COMMON}
    seen: set[str] = set()
    for m in _ENT.finditer(text):
        word = m.group()
        w = word.lower()
        before = text[: m.start()].rstrip(" \t")
        start = before == "" or before[-1] in ".!?:;\n"
        if not _entity_like(word, start):
            continue
        if w in known or stem(w) in known or w in flagged or w in base_forms or w in seen:
            continue
        seen.add(w)
        issues.append(Issue(code="new_entity", message=f"Mentions a name or term that is not in your profile or the job: '{word}'"))

    pro = _professional_terms(profile)
    sentences = re.split(r"(?<=[.!?])\s+|\n+", low)
    for s in profile.skills:
        if s.evidence_type is None or s.evidence_type.value in ("professional", "not_demonstrated"):
            continue
        forms = surface_forms(s.name.lower())
        if any(contains_term(pro, f) for f in forms):
            continue  # also used professionally, so the wording is fine
        for sentence in sentences:
            if any(contains_term(sentence, f) for f in forms) and any(p in sentence for p in PRODUCTION_WORDS):
                warnings.append(
                    f"Check how you describe {s.name}: your evidence for it is "
                    f"{s.evidence_type.value.replace('_', ' ')} only, so avoid implying professional use."
                )
                break

    limit = MAX_WORDS.get(kind)
    if limit and len(text.split()) > limit:
        warnings.append(f"Longer than the usual {limit} words for this kind of document.")
    return Validation(passed=not issues, issues=issues, warnings=warnings)
