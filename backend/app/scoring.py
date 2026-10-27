"""Deterministic match scoring. Pure Python: no LLM calls, no I/O, no clock.

Same (profile, job facts, requirements, config, as_of) always gives the same result.
The score estimates resume-to-job-description alignment. It is NOT a hiring probability.
"""

import re
from datetime import date

from pydantic import BaseModel, Field, model_validator

from app.job_schema import Category, Kind, Requirement
from app.profile_schema import EntryKind, EvidenceType, ProfileData
from app.skills import contains_term, normalize_skill, surface_forms, tokens

ALGORITHM_VERSION = "1.0.0"
DISCLAIMER = (
    "This score estimates how closely your resume aligns with the job description. "
    "It is not the probability of getting an interview or an offer, and keyword "
    "presence alone does not establish competence."
)
CATEGORIES = [c.value for c in Category]


class Band(BaseModel):
    min_score: float
    label: str


class Preferences(BaseModel):
    countries: list[str] = Field(default_factory=list)
    arrangements: list[str] = Field(default_factory=list)


class ScoringConfig(BaseModel):
    weights: dict[str, float] = Field(
        default_factory=lambda: {
            "skill": 35,
            "responsibility": 25,
            "seniority": 15,
            "qualification": 10,
            "domain": 10,
            "practical": 5,
        }
    )
    evidence_multipliers: dict[str, float] = Field(
        default_factory=lambda: {
            "professional": 1.0,
            "homelab_project": 0.6,
            "transferable": 0.4,
            "training": 0.35,
            "not_demonstrated": 0.0,
        }
    )
    listing_only_factor: float = 0.6
    requirement_weights: dict[str, float] = Field(
        default_factory=lambda: {"mandatory": 1.0, "preferred": 0.5}
    )
    met_threshold: float = 0.8
    partial_threshold: float = 0.25
    text_overlap_full: float = 0.6
    text_overlap_min: float = 0.2
    bands: list[Band] = Field(
        default_factory=lambda: [
            Band(min_score=85, label="strong"),
            Band(min_score=70, label="good"),
            Band(min_score=50, label="partial"),
            Band(min_score=0, label="low"),
        ]
    )
    preferences: Preferences = Field(default_factory=Preferences)

    @model_validator(mode="after")
    def _validate(self) -> "ScoringConfig":
        if set(self.weights) != set(CATEGORIES):
            raise ValueError(f"weights must define exactly: {', '.join(CATEGORIES)}")
        if any(w < 0 for w in self.weights.values()) or sum(self.weights.values()) <= 0:
            raise ValueError("weights must be non-negative and not all zero")
        if set(self.evidence_multipliers) != {e.value for e in EvidenceType}:
            raise ValueError("evidence_multipliers must cover every evidence type")
        if any(not 0 <= m <= 1 for m in self.evidence_multipliers.values()):
            raise ValueError("evidence multipliers must be between 0 and 1")
        if set(self.requirement_weights) != {k.value for k in Kind}:
            raise ValueError("requirement_weights must define mandatory and preferred")
        if any(w <= 0 for w in self.requirement_weights.values()):
            raise ValueError("requirement weights must be positive")
        if not 0 <= self.partial_threshold <= self.met_threshold <= 1:
            raise ValueError("need 0 <= partial_threshold <= met_threshold <= 1")
        if not 0 <= self.listing_only_factor <= 1:
            raise ValueError("listing_only_factor must be between 0 and 1")
        if not self.bands:
            raise ValueError("at least one band is required")
        return self


class JobFacts(BaseModel):
    years_required: float | None = None
    work_arrangement: str | None = None
    country: str | None = None
    location: str | None = None


class EvidenceRef(BaseModel):
    kind: str
    id: str
    label: str
    evidence_type: str | None = None


class RequirementResult(BaseModel):
    requirement_id: str
    text: str
    kind: str
    category: str
    status: str  # met | partial | missing | not_applicable
    credit: float
    explanation: str
    evidence: list[EvidenceRef] = Field(default_factory=list)


class CategoryScore(BaseModel):
    category: str
    weight: float
    included: bool
    score: float | None = None
    reason: str | None = None


class GapFlag(BaseModel):
    requirement_id: str
    text: str
    kind: str
    status: str


class MatchResult(BaseModel):
    algorithm_version: str
    overall_score: float | None
    band: str
    categories: list[CategoryScore]
    results: list[RequirementResult]
    flagged_gaps: list[GapFlag]
    professional_years: float | None
    notes: list[str]
    disclaimer: str = DISCLAIMER


# ---------------------------------------------------------------- helpers


def _mult(cfg: ScoringConfig, et: EvidenceType | None) -> float:
    return cfg.evidence_multipliers.get(et.value, 0.0) if et else 0.0


def _status(credit: float, cfg: ScoringConfig) -> str:
    if credit >= cfg.met_threshold:
        return "met"
    if credit >= cfg.partial_threshold:
        return "partial"
    return "missing"


def _result(
    req: Requirement,
    credit: float,
    explanation: str,
    cfg: ScoringConfig,
    evidence: list[EvidenceRef] | None = None,
    status: str | None = None,
) -> RequirementResult:
    credit = round(max(0.0, min(1.0, credit)), 4)
    return RequirementResult(
        requirement_id=req.id,
        text=req.text,
        kind=req.kind.value,
        category=req.category.value,
        status=status or _status(credit, cfg),
        credit=credit,
        explanation=explanation,
        evidence=evidence or [],
    )


def _na(req: Requirement, cfg: ScoringConfig, why: str) -> RequirementResult:
    return _result(req, 0.0, why, cfg, status="not_applicable")


def _label(text: str) -> str:
    return text if len(text) <= 80 else text[:77] + "..."


def _overlap(req_tokens: set[str], cand_tokens: set[str]) -> float:
    return len(req_tokens & cand_tokens) / len(req_tokens) if req_tokens else 0.0


# ---------------------------------------------------------------- dates / years

_MONTH = re.compile(
    r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b"
)
_MONTH_NUM = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
_PRESENT = re.compile(r"\b(present|current|now|today|ongoing)\b")


def _as_of_frac(as_of: date) -> float:
    return as_of.year + (as_of.month - 1) / 12


def _parse_date(value: str | None, as_of: date, is_end: bool) -> float | None:
    if not value:
        return None
    low = value.lower()
    if _PRESENT.search(low):
        return _as_of_frac(as_of)
    year_match = re.search(r"(?<!\d)((?:19|20)\d{2})(?!\d)", low)
    if not year_match:
        return None
    year = int(year_match.group(1))
    month: int | None = None
    name = _MONTH.search(low)
    if name:
        month = _MONTH_NUM[name.group(1)[:3]]
    else:
        num = re.search(r"(?:19|20)\d{2}[-/.](\d{1,2})(?!\d)", low) or re.search(
            r"(?<!\d)(\d{1,2})[-/.](?:19|20)\d{2}", low
        )
        if num and 1 <= int(num.group(1)) <= 12:
            month = int(num.group(1))
    if month is None:
        return float(year + 1) if is_end else float(year)
    return year + month / 12 if is_end else year + (month - 1) / 12


def professional_years(profile: ProfileData, as_of: date) -> tuple[float | None, int]:
    """Total years of professional experience (overlaps merged). Returns (years, unreadable)."""
    roles = [
        e
        for e in profile.entries
        if e.kind == EntryKind.experience and e.evidence_type == EvidenceType.professional
    ]
    if not roles:
        return 0.0, 0
    intervals: list[tuple[float, float]] = []
    unreadable = 0
    for e in roles:
        start = _parse_date(e.start_date, as_of, is_end=False)
        end = _as_of_frac(as_of) if e.is_current else _parse_date(e.end_date, as_of, is_end=True)
        if start is None or end is None or end < start:
            unreadable += 1
            continue
        intervals.append((start, end))
    if not intervals:
        return None, unreadable
    intervals.sort()
    total = 0.0
    cur_start, cur_end = intervals[0]
    # `e` is already bound to a role Entry in the loop above, so reusing it here for a float made
    # mypy reject the reassignment outright. Distinct names, distinct types.
    for next_start, next_end in intervals[1:]:
        if next_start <= cur_end:
            cur_end = max(cur_end, next_end)
        else:
            total += cur_end - cur_start
            cur_start, cur_end = next_start, next_end
    total += cur_end - cur_start
    return round(total, 2), unreadable


# ---------------------------------------------------------------- evaluators


def _eval_skill(req: Requirement, profile: ProfileData, cfg: ScoringConfig) -> RequirementResult:
    canon = normalize_skill(req.normalized_skill or "")
    forms = surface_forms(canon)
    skill_hits = [s for s in profile.skills if normalize_skill(s.name) == canon]
    bullet_hits = []
    for entry in profile.entries:
        for bullet in entry.bullets:
            low = bullet.text.lower()
            if any(contains_term(low, f) for f in forms):
                bullet_hits.append((entry, bullet))
    if not skill_hits and not bullet_hits:
        return _result(req, 0.0, f"No evidence of '{canon}' found in your profile.", cfg)

    skill_best = max((_mult(cfg, s.evidence_type) for s in skill_hits), default=0.0)
    bullet_best = max(
        (_mult(cfg, b.evidence_type or e.evidence_type) for e, b in bullet_hits), default=0.0
    )
    if bullet_best > 0:
        credit = max(bullet_best, skill_best)
        basis = f"'{canon}' is supported by {len(bullet_hits)} experience bullet(s)"
    else:
        credit = skill_best * cfg.listing_only_factor
        basis = (
            f"'{canon}' is only listed in skills, with no supporting bullet "
            f"(credit reduced to {cfg.listing_only_factor:.0%})"
        )
    note = ""
    if req.min_years:
        years = [s.years_used for s in skill_hits if s.years_used is not None]
        factor = min(1.0, max(years) / req.min_years) if years else 0.8
        credit *= factor
        note = f" Required {req.min_years:g}+ years; years of use factor {factor:.2f}."

    evidence = [
        EvidenceRef(
            kind="skill",
            id=s.id,
            label=s.name,
            evidence_type=s.evidence_type.value if s.evidence_type else None,
        )
        for s in skill_hits
    ]
    ranked = sorted(bullet_hits, key=lambda eb: -_mult(cfg, eb[1].evidence_type or eb[0].evidence_type))
    for e, b in ranked[:3]:
        et = b.evidence_type or e.evidence_type
        evidence.append(
            EvidenceRef(
                kind="bullet",
                id=b.id,
                label=_label(b.text),
                evidence_type=et.value if et else None,
            )
        )
    return _result(req, credit, basis + "." + note, cfg, evidence)


def _eval_text(req: Requirement, profile: ProfileData, cfg: ScoringConfig) -> RequirementResult:
    req_tokens = tokens(req.text)
    if not req_tokens:
        return _na(req, cfg, "No meaningful key terms to match against.")
    best_credit = 0.0
    best_ref: EvidenceRef | None = None
    best_overlap = 0.0
    for entry in profile.entries:
        context = tokens(" ".join(filter(None, [entry.title, entry.organization])))
        for bullet in entry.bullets:
            ov = _overlap(req_tokens, tokens(bullet.text) | context)
            if ov < cfg.text_overlap_min:
                continue
            et = bullet.evidence_type or entry.evidence_type
            credit = min(1.0, ov / cfg.text_overlap_full) * _mult(cfg, et)
            if credit > best_credit:
                best_credit, best_overlap = credit, ov
                best_ref = EvidenceRef(
                    kind="bullet",
                    id=bullet.id,
                    label=_label(bullet.text),
                    evidence_type=et.value if et else None,
                )
    for skill in profile.skills:
        ov = _overlap(req_tokens, tokens(skill.name))
        if ov < cfg.text_overlap_min:
            continue
        credit = (
            min(1.0, ov / cfg.text_overlap_full)
            * _mult(cfg, skill.evidence_type)
            * cfg.listing_only_factor
        )
        if credit > best_credit:
            best_credit, best_overlap = credit, ov
            best_ref = EvidenceRef(
                kind="skill",
                id=skill.id,
                label=skill.name,
                evidence_type=skill.evidence_type.value if skill.evidence_type else None,
            )
    if best_ref is None:
        return _result(req, 0.0, "No profile evidence shares key terms with this requirement.", cfg)
    return _result(
        req,
        best_credit,
        f"Closest evidence shares {best_overlap:.0%} of the requirement's key terms "
        f"(evidence type: {best_ref.evidence_type}). Lexical match: review manually.",
        cfg,
        [best_ref],
    )


def _eval_qualification(
    req: Requirement, profile: ProfileData, cfg: ScoringConfig
) -> RequirementResult:
    req_tokens = tokens(req.text)
    forms = surface_forms(normalize_skill(req.normalized_skill)) if req.normalized_skill else []
    if not req_tokens and not forms:
        return _na(req, cfg, "No meaningful key terms to match against.")
    best_credit = -1.0
    best_ref: EvidenceRef | None = None

    def hit(text: str) -> bool:
        low = text.lower()
        ov = _overlap(req_tokens, tokens(text)) if req_tokens else 0.0
        return ov >= 0.5 or any(contains_term(low, f) for f in forms)

    for e in profile.entries:
        if e.kind not in (EntryKind.certification, EntryKind.education):
            continue
        text = " ".join(filter(None, [e.title, e.organization]))
        if text and hit(text):
            held = e.evidence_type not in (None, EvidenceType.not_demonstrated)
            credit = 1.0 if held else 0.0
            if credit > best_credit:
                best_credit = credit
                best_ref = EvidenceRef(
                    kind="entry",
                    id=e.id,
                    label=_label(text),
                    evidence_type=e.evidence_type.value if e.evidence_type else None,
                )
    if best_ref is None:
        for s in profile.skills:
            if hit(s.name):
                credit = _mult(cfg, s.evidence_type) * cfg.listing_only_factor
                if credit > best_credit:
                    best_credit = credit
                    best_ref = EvidenceRef(
                        kind="skill",
                        id=s.id,
                        label=s.name,
                        evidence_type=s.evidence_type.value if s.evidence_type else None,
                    )
    if best_ref is None:
        return _result(req, 0.0, "No matching certification or education found.", cfg)
    return _result(
        req,
        best_credit,
        f"Matched '{best_ref.label}' ({best_ref.kind}). Lexical match: confirm it satisfies the requirement.",
        cfg,
        [best_ref],
    )


def _eval_seniority(
    req: Requirement, years: float | None, unreadable: int, cfg: ScoringConfig
) -> RequirementResult:
    if req.min_years is None:
        return _na(req, cfg, "No numeric years stated for this requirement.")
    if years is None:
        return _na(req, cfg, "Could not read your employment dates, so years were not assessed.")
    need = req.min_years
    credit = 1.0 if need <= 0 else min(1.0, years / need)
    note = f" {unreadable} role(s) with unreadable dates were excluded." if unreadable else ""
    return _result(
        req,
        credit,
        f"{years:g} years of professional experience found vs {need:g} required.{note}",
        cfg,
    )


def _practical(job: JobFacts, cfg: ScoringConfig) -> list[RequirementResult]:
    prefs = cfg.preferences
    out: list[RequirementResult] = []

    def synth(rid: str, text: str, ok: bool, why: str) -> RequirementResult:
        return RequirementResult(
            requirement_id=rid,
            text=text,
            kind=Kind.preferred.value,
            category=Category.practical.value,
            status="met" if ok else "missing",
            credit=1.0 if ok else 0.0,
            explanation=why,
        )

    arrangement = (job.work_arrangement or "").lower()
    if prefs.arrangements and arrangement:
        allowed = [a.lower() for a in prefs.arrangements]
        ok = arrangement in allowed
        out.append(
            synth(
                "practical-arrangement",
                f"Work arrangement: {arrangement}",
                ok,
                f"Your preferred arrangements: {', '.join(allowed)}.",
            )
        )
    if prefs.countries and job.country and arrangement != "remote":
        allowed = [c.lower() for c in prefs.countries]
        ok = job.country.lower() in allowed
        out.append(
            synth(
                "practical-country",
                f"Country: {job.country}",
                ok,
                f"Your preferred countries: {', '.join(prefs.countries)}.",
            )
        )
    return out


# ---------------------------------------------------------------- main


def score_match(
    profile: ProfileData,
    job: JobFacts,
    requirements: list[Requirement],
    config: ScoringConfig,
    as_of: date,
) -> MatchResult:
    years, unreadable = professional_years(profile, as_of)
    reqs = list(requirements)
    if job.years_required is not None and not any(
        r.category == Category.seniority and r.min_years is not None for r in reqs
    ):
        reqs.append(
            Requirement(
                id="job-years",
                text=f"{job.years_required:g}+ years of experience",
                kind=Kind.mandatory,
                category=Category.seniority,
                min_years=job.years_required,
            )
        )

    results: list[RequirementResult] = []
    for req in reqs:
        cat = req.category
        if cat == Category.skill:
            res = _eval_skill(req, profile, config) if req.normalized_skill else _eval_text(
                req, profile, config
            )
        elif cat in (Category.responsibility, Category.domain):
            res = _eval_text(req, profile, config)
        elif cat == Category.qualification:
            res = _eval_qualification(req, profile, config)
        elif cat == Category.seniority:
            res = _eval_seniority(req, years, unreadable, config)
        else:
            res = _na(req, config, "Practical fit is evaluated from your preferences, not your resume.")
        results.append(res)
    results.extend(_practical(job, config))

    categories: list[CategoryScore] = []
    for cat_name in CATEGORIES:
        weight = config.weights[cat_name]
        applicable = [r for r in results if r.category == cat_name and r.status != "not_applicable"]
        if not applicable:
            categories.append(
                CategoryScore(
                    category=cat_name,
                    weight=weight,
                    included=False,
                    reason="No applicable requirements; weight redistributed to other categories.",
                )
            )
            continue
        if weight <= 0:
            categories.append(
                CategoryScore(
                    category=cat_name, weight=weight, included=False, reason="Weight is set to 0."
                )
            )
            continue
        total_w = sum(config.requirement_weights[r.kind] for r in applicable)
        score = sum(r.credit * config.requirement_weights[r.kind] for r in applicable) / total_w
        categories.append(
            CategoryScore(category=cat_name, weight=weight, included=True, score=round(score, 4))
        )

    included = [c for c in categories if c.included and c.score is not None]
    if included:
        weight_sum = sum(c.weight for c in included)
        # `overall` is Optional because the else branch sets None. Comparing it inside a generator
        # needs a plain float, so the computed value is kept in its own non-optional name rather than
        # relying on narrowing that the closure hides.
        computed = round(
            sum((c.score or 0.0) * c.weight for c in included) / weight_sum * 100, 1
        )
        overall = computed
        band = next(
            (b.label for b in sorted(config.bands, key=lambda b: -b.min_score)
             if computed >= b.min_score),
            "unbanded",
        )
    else:
        overall, band = None, "unscored"

    flagged = [
        GapFlag(requirement_id=r.requirement_id, text=r.text, kind=r.kind, status=r.status)
        for r in results
        if r.kind == Kind.mandatory.value and r.status in ("missing", "partial")
    ]
    notes = [
        "Responsibility, domain and qualification matching is lexical (shared key terms), "
        "not semantic. Review those results manually.",
        "Missing mandatory requirements stay flagged regardless of the overall score.",
    ]
    return MatchResult(
        algorithm_version=ALGORITHM_VERSION,
        overall_score=overall,
        band=band,
        categories=categories,
        results=results,
        flagged_gaps=flagged,
        professional_years=years,
        notes=notes,
    )
