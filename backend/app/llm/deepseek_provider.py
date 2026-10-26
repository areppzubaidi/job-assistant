import json
from typing import Any

import httpx

from app.llm.base import LLMError, T, parse_json_response

# DeepSeek's chat-completions API.
#
# WHY THIS IS A SEPARATE PROVIDER rather than a flag inside AnthropicProvider: the
# two APIs differ in request shape (here the system prompt is a message, not a
# top-level field), in how JSON mode is asked for (`response_format` here, prompt-only
# there), in the SDK used, and in the error surface. Folding them together would make
# one class that is honest about neither. `base.LLMProvider` is a Protocol, so nothing
# outside this package knows or cares which implementation is in use.
#
# THE ONE RULE THIS FILE KEEPS: a model or transport error must never carry document
# content into a message. LLMError's docstring says the same. Status codes and counts
# only -- never a response body, never a prompt, never an extracted field.
#
# DeepSeek is OpenAI-compatible, which is why the payload below looks like the OpenAI
# chat-completions shape: same `messages` array, same `choices[0].message.content`,
# same `response_format: {"type": "json_object"}` for JSON mode.


class DeepSeekProvider:
    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str = "https://api.deepseek.com",
        retries: int = 1,
        timeout: float = 120.0,
    ) -> None:
        if not api_key:
            raise LLMError("DEEPSEEK_API_KEY is not set")
        self._api_key = api_key
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._retries = retries
        self._timeout = timeout

    def complete_json(self, *, system: str, user: str, schema: type[T]) -> T:
        schema_json = json.dumps(schema.model_json_schema())
        full_system = (
            f"{system}\n\nRespond with a single JSON object that matches this JSON Schema, "
            f"and nothing else (no prose, no code fences):\n{schema_json}"
        )
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": full_system},
                {"role": "user", "content": user},
            ],
            "max_tokens": 8000,
            # JSON mode. DeepSeek requires the word "json" to appear in the prompt, which
            # the system message above guarantees by naming the JSON Schema.
            "response_format": {"type": "json_object"},
            # Extraction, not writing. The same document must produce the same reading.
            "temperature": 0,
        }

        last_error: LLMError | None = None
        for _ in range(self._retries + 1):
            raw = self._post(payload)
            try:
                return parse_json_response(raw, schema)
            except LLMError as exc:
                # The model returned something that did not fit the schema. Retry once:
                # a malformed object is usually a one-off, and the alternative is a
                # failed extraction the parent has to redo by hand.
                last_error = exc
        raise last_error or LLMError("No response from model")

    def _post(self, payload: dict[str, Any]) -> str:
        """One request. Returns the assistant's text. Never leaks content in errors."""
        try:
            response = httpx.post(
                f"{self._base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=self._timeout,
            )
        except httpx.TimeoutException as exc:
            raise LLMError("The model did not answer in time") from exc
        except httpx.HTTPError as exc:
            # No response body here: a transport error has none worth quoting.
            raise LLMError("Could not reach the model provider") from exc

        if response.status_code != 200:
            # Status only. The body of a failed provider call can echo the prompt back,
            # and the prompt contains the document.
            raise LLMError(f"Model provider returned HTTP {response.status_code}")

        try:
            data = response.json()
            return data["choices"][0]["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            # A 200 that is not the shape we expect. Say what, never what was in it.
            raise LLMError("Model provider returned an unexpected response shape") from exc
