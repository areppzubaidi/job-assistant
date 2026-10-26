from pydantic import BaseModel, Field


class ProposedChange(BaseModel):
    bullet_id: str
    revised_text: str = Field(min_length=1, max_length=1000)
    reason: str = Field(min_length=1, max_length=300)


class TailoringProposal(BaseModel):
    changes: list[ProposedChange] = Field(default_factory=list)
    bullet_order: dict[str, list[str]] = Field(default_factory=dict)
    skill_order: list[str] = Field(default_factory=list)
