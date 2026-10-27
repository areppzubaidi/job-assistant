import json

from app.llm.base import LLMError, T, parse_json_response


class AnthropicProvider:
    def __init__(self, api_key: str, model: str, retries: int = 1) -> None:
        import anthropic

        self._client = anthropic.Anthropic(api_key=api_key)
        self._model = model
        self._retries = retries

    def complete_json(self, *, system: str, user: str, schema: type[T]) -> T:
        # Imported here rather than at module scope: anthropic is only needed when this provider is
        # actually selected, and isinstance() is the ONE way mypy can narrow the union to the block
        # that has `.text`. `getattr(b, "type", "") == "text"` worked at runtime but told the type
        # checker nothing, which is how this line reached main with an error against it.
        from anthropic.types import TextBlock

        schema_json = json.dumps(schema.model_json_schema())
        full_system = (
            f"{system}\n\nRespond with a single JSON object that matches this JSON Schema, "
            f"and nothing else (no prose, no code fences):\n{schema_json}"
        )
        last_error: LLMError | None = None
        for _ in range(self._retries + 1):
            message = self._client.messages.create(
                model=self._model,
                max_tokens=8000,
                system=full_system,
                messages=[{"role": "user", "content": user}],
            )
            raw = "".join(b.text for b in message.content if isinstance(b, TextBlock))
            try:
                return parse_json_response(raw, schema)
            except LLMError as exc:
                last_error = exc
        raise last_error or LLMError("No response from model")
