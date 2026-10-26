import re
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    """Never include document content in the message."""


class LLMProvider(Protocol):
    def complete_json(self, *, system: str, user: str, schema: type[T]) -> T: ...


def parse_json_response(raw: str, schema: type[T]) -> T:
    text = raw.strip()
    match = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if match:
        text = match.group(1)
    try:
        return schema.model_validate_json(text)
    except ValidationError as exc:
        raise LLMError(f"Model output failed validation ({exc.error_count()} errors)") from exc
