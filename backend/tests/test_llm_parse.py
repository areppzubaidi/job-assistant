import pytest

from app.llm.base import LLMError, parse_json_response
from app.profile_schema import ProfileData


def test_parses_plain_json():
    assert parse_json_response('{"summary": "hi"}', ProfileData).summary == "hi"


def test_parses_fenced_json():
    raw = '```json\n{"summary": "hi"}\n```'
    assert parse_json_response(raw, ProfileData).summary == "hi"


def test_invalid_output_raises_without_leaking_content():
    with pytest.raises(LLMError) as exc:
        parse_json_response('{"entries": [{"kind": "nonsense"}]}', ProfileData)
    assert "nonsense" not in str(exc.value)
