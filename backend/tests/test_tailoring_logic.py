from app.profile_schema import Bullet, Contact, Entry, ProfileData, Skill
from app.tailoring_logic import build_final, sanitize_ordering, verify_final


def prof():
    entry = Entry(
        id="e1", kind="experience", title="Admin", organization="Acme", start_date="2019",
        evidence_type="professional",
        bullets=[Bullet(id=f"b{i}", text=f"Text {i}.", evidence_type="professional") for i in (1, 2, 3)],
    )
    return ProfileData(
        contact=Contact(name="T"), summary="S", entries=[entry],
        skills=[Skill(id="s1", name="Linux", evidence_type="professional"),
                Skill(id="s2", name="Docker", evidence_type="training")],
    )


def test_sanitize_drops_unknown_and_appends_missing():
    out = sanitize_ordering(prof(), {"e1": ["b3", "zzz", "b3", "b1"], "nope": ["b1"]}, ["s2", "x"])
    assert out == {"bullet_order": {"e1": ["b3", "b1", "b2"]}, "skill_order": ["s2", "s1"]}


def test_sanitize_noop_orders_are_empty():
    out = sanitize_ordering(prof(), {"e1": ["b1", "b2", "b3"]}, ["s1", "s2"])
    assert out == {"bullet_order": {}, "skill_order": []}


def test_build_final_applies_texts_and_order_without_touching_master():
    master = prof()
    ordering = {"bullet_order": {"e1": ["b3", "b1", "b2"]}, "skill_order": ["s2", "s1"]}
    final = build_final(master, {"b2": "Two revised."}, ordering)
    assert [b.id for b in final.entries[0].bullets] == ["b3", "b1", "b2"]
    assert final.entries[0].bullets[2].text == "Two revised."
    assert [s.id for s in final.skills] == ["s2", "s1"]
    assert master.entries[0].bullets[1].text == "Text 2."
    assert [b.id for b in master.entries[0].bullets] == ["b1", "b2", "b3"]


def test_build_final_can_skip_ordering():
    ordering = {"bullet_order": {"e1": ["b3", "b1", "b2"]}, "skill_order": ["s2", "s1"]}
    final = build_final(prof(), {}, ordering, apply_ordering=False)
    assert [b.id for b in final.entries[0].bullets] == ["b1", "b2", "b3"]
    assert [s.id for s in final.skills] == ["s1", "s2"]


def test_verify_accepts_approved_changes_and_reordering():
    master = prof()
    texts = {"b2": "Two revised."}
    ordering = {"bullet_order": {"e1": ["b3", "b1", "b2"]}, "skill_order": ["s2", "s1"]}
    assert verify_final(master, build_final(master, texts, ordering), texts) == []


def test_verify_rejects_unapproved_text_change():
    master = prof()
    final = build_final(master, {}, {})
    final.entries[0].bullets[0].text = "Sneaky."
    assert any("without an approved change" in p for p in verify_final(master, final, {}))


def test_verify_rejects_text_that_differs_from_the_approved_text():
    master = prof()
    final = build_final(master, {"b1": "Different."}, {})
    assert verify_final(master, final, {"b1": "Approved wording."})


def test_verify_rejects_changed_title_summary_contact_and_evidence_type():
    master = prof()
    for mutate in (
        lambda f: setattr(f.entries[0], "title", "Senior Admin"),
        lambda f: setattr(f, "summary", "New summary"),
        lambda f: setattr(f.contact, "name", "Other"),
        lambda f: setattr(f.entries[0].bullets[0], "evidence_type", "training"),
        lambda f: setattr(f.entries[0], "start_date", "2010"),
    ):
        final = build_final(master, {}, {})
        mutate(final)
        assert verify_final(master, final, {}), mutate


def test_verify_rejects_added_or_removed_items():
    master = prof()
    added_skill = build_final(master, {}, {})
    added_skill.skills.append(Skill(name="Terraform", evidence_type="professional"))
    assert verify_final(master, added_skill, {})

    removed_bullet = build_final(master, {}, {})
    removed_bullet.entries[0].bullets.pop()
    assert verify_final(master, removed_bullet, {})

    added_bullet = build_final(master, {}, {})
    added_bullet.entries[0].bullets.append(Bullet(text="Invented.", evidence_type="professional"))
    assert verify_final(master, added_bullet, {})

    removed_entry = build_final(master, {}, {})
    removed_entry.entries.clear()
    assert verify_final(master, removed_entry, {})
