from enum import StrEnum

from pydantic import BaseModel, Field


class Kind(StrEnum):
    mandatory = "mandatory"
    preferred = "preferred"


class Category(StrEnum):
    skill = "skill"
    responsibility = "responsibility"
    seniority = "seniority"
    qualification = "qualification"
    domain = "domain"
    practical = "practical"


class WorkArrangement(StrEnum):
    remote = "remote"
    hybrid = "hybrid"
    onsite = "onsite"


class ExtractedRequirement(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    kind: Kind = Kind.mandatory
    category: Category
    normalized_skill: str | None = Field(default=None, max_length=100)
    min_years: float | None = Field(default=None, ge=0, le=40)


class JobExtraction(BaseModel):
    title: str | None = None
    company: str | None = None
    location: str | None = None
    country: str | None = None
    work_arrangement: WorkArrangement | None = None
    salary_min: int | None = Field(default=None, ge=0)
    salary_max: int | None = Field(default=None, ge=0)
    currency: str | None = None
    years_required: float | None = Field(default=None, ge=0, le=40)
    employment_type: str | None = None
    requirements: list[ExtractedRequirement] = Field(default_factory=list)


class Requirement(ExtractedRequirement):
    id: str
