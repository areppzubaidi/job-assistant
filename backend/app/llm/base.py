from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    """Never include document content in the message."""


class LLMProvider(Protocol):
    def complete_json(self, *, system: str, user: str, schema: type[T]) -> T: ...


def _strip_fence(text: str) -> str:
    r"""Remove a ```json ... ``` fence without a regex.

    The old pattern (^```(?:json)?\s*(.*?)\s*```$) had \s* on both sides of a lazy
    capture group that also matches whitespace, so a non-matching input backtracks
    super-linearly (SonarQube python:S8786).
    """
    if len(text) < 6 or not text.startswith("```") or not text.endswith("```"):
        return text
    inner = text[3:-3]
    first_line, sep, rest = inner.partition("\n")
    if sep and first_line.strip().lower() in ("", "json"):
        inner = rest
    return inner.strip()


def parse_json_response(raw: str, schema: type[T]) -> T:
    text = _strip_fence(raw.strip())
    try:
        return schema.model_validate_json(text)
    except ValidationError as exc:
        raise LLMError(f"Model output failed validation ({exc.error_count()} errors)") from exc
