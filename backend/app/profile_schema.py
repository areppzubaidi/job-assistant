import uuid
from enum import StrEnum

from pydantic import BaseModel, Field


def new_id() -> str:
    return uuid.uuid4().hex


class EvidenceType(StrEnum):
    professional = "professional"
    training = "training"
    homelab_project = "homelab_project"
    transferable = "transferable"
    not_demonstrated = "not_demonstrated"


class EntryKind(StrEnum):
    experience = "experience"
    project = "project"
    education = "education"
    certification = "certification"


class Contact(BaseModel):
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    links: list[str] = Field(default_factory=list)


class Bullet(BaseModel):
    id: str = Field(default_factory=new_id)
    text: str = Field(min_length=1, max_length=1000)
    evidence_type: EvidenceType | None = None


class Entry(BaseModel):
    id: str = Field(default_factory=new_id)
    kind: EntryKind
    title: str | None = None
    organization: str | None = None
    location: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    is_current: bool = False
    evidence_type: EvidenceType | None = None
    bullets: list[Bullet] = Field(default_factory=list)


class Skill(BaseModel):
    id: str = Field(default_factory=new_id)
    name: str = Field(min_length=1, max_length=100)
    category: str | None = None
    evidence_type: EvidenceType | None = None
    years_used: float | None = Field(default=None, ge=0, le=60)
    last_used: str | None = None


class ProfileData(BaseModel):
    """Structured master profile. Evidence types may be suggested on a draft,
    but every one must be set (by the user) before a version can be confirmed."""

    contact: Contact = Field(default_factory=Contact)
    summary: str | None = None
    entries: list[Entry] = Field(default_factory=list)
    skills: list[Skill] = Field(default_factory=list)

    def missing_evidence_types(self) -> list[str]:
        missing: list[str] = []
        for i, entry in enumerate(self.entries):
            label = entry.title or entry.organization or entry.kind.value
            if entry.evidence_type is None:
                missing.append(f"entries[{i}] ({label})")
            for j, bullet in enumerate(entry.bullets):
                if bullet.evidence_type is None:
                    missing.append(f"entries[{i}].bullets[{j}]")
        for k, skill in enumerate(self.skills):
            if skill.evidence_type is None:
                missing.append(f"skills[{k}] ({skill.name})")
        return missing

    def all_ids(self) -> list[str]:
        ids = [e.id for e in self.entries]
        ids += [b.id for e in self.entries for b in e.bullets]
        ids += [s.id for s in self.skills]
        return ids


def assign_fresh_ids(profile: ProfileData) -> ProfileData:
    """Server-side IDs only. Never trust IDs produced by the LLM."""
    for entry in profile.entries:
        entry.id = new_id()
        for bullet in entry.bullets:
            bullet.id = new_id()
    for skill in profile.skills:
        skill.id = new_id()
    return profile
