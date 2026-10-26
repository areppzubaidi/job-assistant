from app.profile_schema import ProfileData


def sanitize_ordering(
    profile: ProfileData, bullet_order: dict[str, list[str]], skill_order: list[str]
) -> dict:
    """Keep only valid, complete permutations. Unknown ids are dropped, missing ids appended."""
    out_bullets: dict[str, list[str]] = {}
    for entry in profile.entries:
        proposed = bullet_order.get(entry.id)
        if not proposed:
            continue
        own = [b.id for b in entry.bullets]
        valid: list[str] = []
        for bid in proposed:
            if bid in own and bid not in valid:
                valid.append(bid)
        valid += [b for b in own if b not in valid]
        if valid != own:
            out_bullets[entry.id] = valid

    own_skills = [s.id for s in profile.skills]
    valid_skills: list[str] = []
    for sid in skill_order:
        if sid in own_skills and sid not in valid_skills:
            valid_skills.append(sid)
    valid_skills += [s for s in own_skills if s not in valid_skills]
    return {
        "bullet_order": out_bullets,
        "skill_order": valid_skills if valid_skills != own_skills else [],
    }


def build_final(
    profile: ProfileData, texts: dict[str, str], ordering: dict, apply_ordering: bool = True
) -> ProfileData:
    final = profile.model_copy(deep=True)
    bullet_order = ordering.get("bullet_order", {}) if apply_ordering else {}
    for entry in final.entries:
        for bullet in entry.bullets:
            if bullet.id in texts:
                bullet.text = texts[bullet.id]
        if entry.id in bullet_order:
            pos = {bid: i for i, bid in enumerate(bullet_order[entry.id])}
            entry.bullets.sort(key=lambda b: pos.get(b.id, len(pos)))
    skill_order = ordering.get("skill_order") if apply_ordering else None
    if skill_order:
        pos = {sid: i for i, sid in enumerate(skill_order)}
        final.skills.sort(key=lambda s: pos.get(s.id, len(pos)))
    return final


def verify_final(master: ProfileData, final: ProfileData, allowed: dict[str, str]) -> list[str]:
    """Defense in depth: the final resume may differ from the master ONLY by approved bullet
    texts and by ordering. Returns a list of problems (empty means OK)."""
    problems: list[str] = []
    if master.contact != final.contact:
        problems.append("contact details changed")
    if master.summary != final.summary:
        problems.append("summary changed")
    if [e.id for e in master.entries] != [e.id for e in final.entries]:
        problems.append("entries were added, removed or reordered")
        return problems
    for me, fe in zip(master.entries, final.entries, strict=True):
        if me.model_dump(exclude={"bullets"}) != fe.model_dump(exclude={"bullets"}):
            problems.append(f"entry {me.id} fields changed")
        mb = {b.id: b for b in me.bullets}
        fb = {b.id: b for b in fe.bullets}
        if set(mb) != set(fb):
            problems.append(f"entry {me.id} bullets were added or removed")
            continue
        for bid, bullet in fb.items():
            orig = mb[bid]
            if bullet.evidence_type != orig.evidence_type:
                problems.append(f"bullet {bid} evidence type changed")
            if bullet.text != orig.text and allowed.get(bid) != bullet.text:
                problems.append(f"bullet {bid} text changed without an approved change")
    if {s.id: s.model_dump() for s in master.skills} != {s.id: s.model_dump() for s in final.skills}:
        problems.append("skills were added, removed or modified")
    return problems
