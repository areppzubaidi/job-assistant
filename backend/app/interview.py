"""Interview preparation built from the user's own evidence. No LLM: every talking point is the
user's own bullet or skill, quoted with its evidence type. Gaps get an honest scaffold, never an
invented answer."""

from typing import Any

from app.insights import guidance
from app.profile_schema import ProfileData
from app.scoring import MatchResult, RequirementResult
from app.skills import normalize_skill

DISCLAIMER = (
    "These are prompts to prepare with. The examples are your own recorded experience. Add the real "
    "situation, what you did and what happened. Never invent an incident, a number or a result."
)

GENERAL = [
    "Tell me about yourself and why you are moving into this kind of role.",
    "Describe a technical problem you diagnosed and fixed. What was your process?",
    "Tell me about a time you automated something repetitive. What did it save, and how do you know?",
    "Describe a time you disagreed with a colleague or a decision. How was it resolved?",
    "How do you keep your skills current, and what are you learning right now?",
    "Why this company and this role?",
]
ASK_THEM = [
    "How is on-call organised, and what support does the team get?",
    "What does the delivery pipeline look like today, and what would you most like to improve?",
    "How are incidents reviewed and what changes as a result?",
    "What would success look like in the first six months?",
    "How does the team handle learning and certifications?",
]

STRENGTH_GUIDANCE = {
    "met": "Lead with these examples. Give the situation, what you did and the real outcome. Only say what actually happened.",
    "partial": "Be precise about scope. Say what you did and where it was (for example homelab or training), and do not imply more.",
}


def _question(res: RequirementResult) -> str | None:
    t = res.text
    return {
        "skill": f"Tell me about your hands-on experience with {t}.",
        "responsibility": f"Give an example of how you have handled this: {t}",
        "seniority": f"The role asks for {t}. How does your background compare?",
        "qualification": f"The role mentions {t}. Where do you stand on that?",
        "domain": f"What experience do you have with {t}?",
    }.get(res.category)


def _gap_script(res: RequirementResult) -> str:
    if res.category == "qualification":
        return (
            f"Say plainly that you do not hold {res.text} yet. Then explain what you have instead and "
            "your realistic plan to get it, without implying you already have it."
        )
    base = (
        f"Say plainly that you have not used {res.text} professionally. Then describe the closest thing you "
        "have actually done and how you are closing the gap"
    )
    if res.category == "skill":
        lab = guidance(normalize_skill(res.text))["lab"]
        return f"{base}, for example by completing a hands-on lab such as: {lab} (only claim what you have actually done)."
    return base + "."


def build_prep(profile: ProfileData, job: dict[str, Any], result: MatchResult) -> dict[str, Any]:
    bullets = {b.id: (e, b) for e in profile.entries for b in e.bullets}
    skills = {s.id: s for s in profile.skills}
    entries = {e.id: e for e in profile.entries}

    ordered = sorted(
        (r for r in result.results if r.status != "not_applicable" and r.category != "practical"),
        key=lambda r: 0 if r.kind == "mandatory" else 1,
    )
    questions = []
    for res in ordered[:15]:
        q = _question(res)
        if q is None:
            continue
        points = []
        for ev in res.evidence:
            if ev.kind == "bullet" and ev.id in bullets:
                entry, bullet = bullets[ev.id]
                et = bullet.evidence_type or entry.evidence_type
                points.append({"text": bullet.text, "evidence_type": et.value if et else None,
                               "context": " @ ".join(filter(None, [entry.title, entry.organization]))})
            elif ev.kind == "skill" and ev.id in skills:
                s = skills[ev.id]
                points.append({"text": f"You list {s.name} as a skill", "evidence_type": s.evidence_type.value if s.evidence_type else None, "context": "skills"})
            elif ev.kind == "entry" and ev.id in entries:
                e = entries[ev.id]
                points.append({"text": " @ ".join(filter(None, [e.title, e.organization])), "evidence_type": e.evidence_type.value if e.evidence_type else None, "context": e.kind.value})
        tips = STRENGTH_GUIDANCE.get(res.status) or _gap_script(res)
        questions.append(
            {
                "question": q,
                "requirement": res.text,
                "category": res.category,
                "kind": res.kind,
                "strength": res.status,
                "talking_points": points,
                "guidance": tips,
            }
        )
    return {
        "job": job,
        "questions": questions,
        "general": GENERAL,
        "ask_them": ASK_THEM,
        "disclaimer": DISCLAIMER,
    }
