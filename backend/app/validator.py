"""Truthfulness validator for tailored resume bullets. Pure Python, deterministic.

A proposed rewrite is REJECTED (blocked) if it introduces anything that is not present in
the original bullet or its entry context (title / organization): new numbers or metrics,
new technologies or named entities, leadership/ownership claims, or mostly new content.
Everything else that is new is reported as a warning for the user to confirm.
"""

import re

from pydantic import BaseModel, Field

from app.skills import SKILL_ALIASES, STOP, contains_term, stem, surface_forms

_NUM = re.compile(r"(?<![A-Za-z])\d[\d,]*(?:\.\d+)?")
_ENT = re.compile(r"[A-Za-z][A-Za-z0-9+#]*(?:[./\-][A-Za-z0-9+#]+)*")
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9+#]*")

QUANT_WORDS = {
    "dozen", "dozens", "hundred", "hundreds", "thousand", "thousands", "million", "millions",
    "billion", "billions", "double", "doubled", "triple", "tripled", "halved", "half", "twice",
    "tenfold", "zero",
}
LEADERSHIP_WORDS = {
    "led", "lead", "leads", "leading", "leader", "leaders", "leadership", "mentor", "mentors",
    "mentored", "mentoring", "supervise", "supervised", "supervising", "supervisor", "headed",
    "heading", "director", "directed", "spearhead", "spearheaded", "spearheading", "owned",
    "ownership", "senior", "principal", "architect", "architected", "founded", "founder",
    "oversaw", "overseeing", "overseen",
}
_SENTENCE_END = ".!?:;"


class Issue(BaseModel):
    code: str
    message: str


class Validation(BaseModel):
    passed: bool
    issues: list[Issue] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def _numbers(text: str) -> set[str]:
    return {m.group().replace(",", "") for m in _NUM.finditer(text)}


def _term_set(text: str) -> set[str]:
    out: set[str] = set()
    for m in _ENT.findall(text):
        low = m.lower()
        out.add(low)
        out.add(stem(low))
        for part in re.split(r"[./\-]", low):
            if part:
                out.add(part)
                out.add(stem(part))
    return out


def _entity_like(word: str, sentence_start: bool) -> bool:
    letters = re.sub(r"[^A-Za-z]", "", word)
    if len(letters) >= 2 and letters.isupper():
        return True
    if letters and any(c.isdigit() for c in word):
        return True
    if "+" in word or "#" in word:
        return True
    if re.search(r"[a-z][A-Z]", word):
        return True
    return word[0].isupper() and not sentence_start


def _sig_words(text: str) -> list[str]:
    return [w for w in _WORD.findall(text) if len(w) >= 3 and w.lower() not in STOP]


def validate_change(
    original: str,
    revised: str,
    *,
    context: str = "",
    job_terms: set[str] | None = None,
) -> Validation:
    base = f"{original} {context}".strip()
    base_low = base.lower()
    rev_low = revised.lower()
    issues: list[Issue] = []
    warnings: list[str] = []
    flagged: set[str] = set()

    # 1. numbers / metrics
    for num in sorted(_numbers(revised) - _numbers(base)):
        issues.append(Issue(code="new_number", message=f"Introduces a number not in the original: {num}"))
    orig_words = {w.lower() for w in _WORD.findall(base)}
    rev_words = [w.lower() for w in _WORD.findall(revised)]
    for w in sorted({w for w in rev_words if w in QUANT_WORDS and w not in orig_words}):
        issues.append(Issue(code="new_metric", message=f"Introduces a quantity claim not in the original: '{w}'"))

    # 2. leadership / ownership / seniority claims
    for w in sorted({w for w in rev_words if w in LEADERSHIP_WORDS and w not in orig_words}):
        issues.append(
            Issue(code="leadership_claim", message=f"Introduces a leadership or ownership claim: '{w}'")
        )

    # 3. known technologies (an alias of a technology already present is not new)
    base_forms: set[str] = set()
    for canon in SKILL_ALIASES:
        forms = surface_forms(canon)
        in_base = any(contains_term(base_low, f) for f in forms)
        if in_base:
            base_forms.update(forms)
        elif any(contains_term(rev_low, f) for f in forms):
            flagged.update(forms)
            issues.append(
                Issue(code="new_technology", message=f"Introduces a technology not in the original: '{canon}'")
            )

    # 4. other named entities / acronyms / capitalized terms
    known = _term_set(base)
    seen_entities: set[str] = set()
    for m in _ENT.finditer(revised):
        word = m.group()
        low = word.lower()
        before = revised[: m.start()].rstrip()
        start = before == "" or before[-1] in _SENTENCE_END
        if not _entity_like(word, start):
            continue
        if (
            low in known
            or stem(low) in known
            or low in flagged
            or low in base_forms
            or low in seen_entities
        ):
            continue
        seen_entities.add(low)
        issues.append(
            Issue(code="new_entity", message=f"Introduces a term not in the original: '{word}'")
        )

    # 5. length
    if len(revised) > 2 * len(original) + 40:
        issues.append(
            Issue(code="too_long", message="Much longer than the original, which suggests added claims")
        )

    # 6. novelty of ordinary words
    base_stems = {stem(w.lower()) for w in _sig_words(base)}
    rev_sig = _sig_words(revised)
    rev_stems = {stem(w.lower()) for w in rev_sig}
    new_surface: dict[str, str] = {}
    for w in rev_sig:
        s = stem(w.lower())
        if s not in base_stems and s not in new_surface:
            new_surface[s] = w
    if len(new_surface) >= 3 and len(new_surface) / max(1, len(rev_stems)) > 0.5:
        issues.append(
            Issue(code="mostly_new_content", message="Most of the wording is new, not a rewrite of the original")
        )
    elif new_surface:
        warnings.append(
            "Rewords with new terms: " + ", ".join(sorted(new_surface.values(), key=str.lower))
            + ". Confirm they accurately describe what you did."
        )
    if job_terms:
        jd_added = sorted((w for s, w in new_surface.items() if s in job_terms), key=str.lower)
        if jd_added:
            warnings.append(
                "Adds job-description terminology: " + ", ".join(jd_added)
                + ". Keep it only if it accurately describes your work."
            )
    return Validation(passed=not issues, issues=issues, warnings=warnings)
