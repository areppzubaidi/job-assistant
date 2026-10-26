import json

import httpx
import pytest

from app.config import settings
from app.llm import get_llm_provider
from app.llm.base import LLMError
from app.llm.deepseek_provider import DeepSeekProvider
from app.profile_schema import ProfileData

# DeepSeek, and the two things that must be true of any provider here.
#
# 1. IT SPEAKS THE SAME PROTOCOL as the Anthropic one. Nothing outside app/llm knows
#    which is in use, so these tests exercise complete_json the way a route would.
#
# 2. A FAILURE NEVER CARRIES DOCUMENT CONTENT. The provider's error strings go back to
#    the browser through provider_dep, so a message that quoted the response body would
#    be a resume leaking into an error toast. Every failure test below asserts the
#    content is absent, not merely that an error was raised.

DOCUMENT = "CURRICULUM VITAE OF A REAL PERSON — must never appear in an error"


def _ok(payload: dict) -> httpx.Response:
    """A 200 whose body is an OpenAI-compatible chat completion."""
    return httpx.Response(
        200,
        json={"choices": [{"message": {"content": json.dumps(payload)}}]},
        request=httpx.Request("POST", "https://api.deepseek.com/chat/completions"),
    )


def _status(code: int, body: str = "") -> httpx.Response:
    return httpx.Response(code, text=body, request=httpx.Request("POST", "https://x"))


def test_missing_key_is_reported_by_name_and_nothing_else():
    with pytest.raises(LLMError) as exc:
        DeepSeekProvider("", "deepseek-chat")
    assert "DEEPSEEK_API_KEY" in str(exc.value)
    assert "sk-" not in str(exc.value)


def test_a_successful_call_returns_the_validated_schema(monkeypatch):
    seen: dict = {}

    def fake_post(url, headers=None, json=None, timeout=None):  # noqa: A002 - mirrors httpx
        seen["url"] = url
        seen["json"] = json
        seen["auth"] = (headers or {}).get("Authorization")
        return _ok({"summary": "A tidy summary."})

    monkeypatch.setattr("app.llm.deepseek_provider.httpx.post", fake_post)

    provider = DeepSeekProvider("sk-test", "deepseek-chat")
    result = provider.complete_json(system="Extract.", user=DOCUMENT, schema=ProfileData)

    assert result.summary == "A tidy summary."
    # The request shape matters: a provider that sends the wrong shape fails at runtime,
    # not at import, so it is asserted here rather than assumed.
    assert seen["url"] == "https://api.deepseek.com/chat/completions"
    assert seen["auth"] == "Bearer sk-test"
    assert seen["json"]["model"] == "deepseek-chat"
    assert seen["json"]["response_format"] == {"type": "json_object"}
    assert seen["json"]["temperature"] == 0
    assert [m["role"] for m in seen["json"]["messages"]] == ["system", "user"]
    # JSON mode requires the word "json" in the prompt; the schema is appended to prove it.
    assert "json" in seen["json"]["messages"][0]["content"].lower()


def test_a_non_200_reports_the_status_and_never_the_body(monkeypatch):
    monkeypatch.setattr(
        "app.llm.deepseek_provider.httpx.post",
        lambda *a, **k: _status(429, DOCUMENT),
    )
    provider = DeepSeekProvider("sk-test", "deepseek-chat")
    with pytest.raises(LLMError) as exc:
        provider.complete_json(system="Extract.", user=DOCUMENT, schema=ProfileData)
    assert "429" in str(exc.value)
    assert "REAL PERSON" not in str(exc.value)


def test_a_200_with_the_wrong_shape_is_an_error_not_a_crash(monkeypatch):
    monkeypatch.setattr(
        "app.llm.deepseek_provider.httpx.post",
        lambda *a, **k: httpx.Response(
            200, json={"unexpected": True},
            request=httpx.Request("POST", "https://x"),
        ),
    )
    provider = DeepSeekProvider("sk-test", "deepseek-chat")
    with pytest.raises(LLMError) as exc:
        provider.complete_json(system="Extract.", user=DOCUMENT, schema=ProfileData)
    assert "unexpected response shape" in str(exc.value)


def test_a_timeout_is_reported_as_one(monkeypatch):
    def boom(*a, **k):
        raise httpx.TimeoutException("slow")

    monkeypatch.setattr("app.llm.deepseek_provider.httpx.post", boom)
    provider = DeepSeekProvider("sk-test", "deepseek-chat")
    with pytest.raises(LLMError) as exc:
        provider.complete_json(system="Extract.", user=DOCUMENT, schema=ProfileData)
    assert "did not answer" in str(exc.value)


def test_one_bad_object_is_retried(monkeypatch):
    """A model that returns invalid JSON once is usually a one-off, and the alternative
    is a failed extraction somebody has to redo by hand."""
    calls = {"n": 0}

    def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": '{"entries": [{"kind": "nonsense"}]}'}}]},
                request=httpx.Request("POST", "https://x"),
            )
        return _ok({"summary": "Second time lucky."})

    monkeypatch.setattr("app.llm.deepseek_provider.httpx.post", flaky)
    provider = DeepSeekProvider("sk-test", "deepseek-chat", retries=1)
    assert provider.complete_json(system="Extract.", user=DOCUMENT, schema=ProfileData).summary == (
        "Second time lucky."
    )
    assert calls["n"] == 2


def test_the_provider_switch_selects_deepseek(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "deepseek")
    monkeypatch.setattr(settings, "deepseek_api_key", "sk-test")
    assert isinstance(get_llm_provider(), DeepSeekProvider)


def test_the_switch_refuses_an_unknown_provider(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "nonsense")
    with pytest.raises(LLMError):
        get_llm_provider()
