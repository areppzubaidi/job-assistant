from fastapi import HTTPException

from app.config import settings
from app.llm.base import LLMError, LLMProvider


def get_llm_provider() -> LLMProvider:
    """The provider named by LLM_PROVIDER, or a clear error.

    Two are supported. Anthropic was the first; DeepSeek is here because the family
    running this app already pays for it, and because the provider seam is a Protocol
    rather than a base class -- so adding one is a file and a branch, not a rewrite.

    The error messages name the MISSING VARIABLE and nothing else. They are returned to
    the browser through `provider_dep`, so they must never carry a key, a prompt or any
    part of a document.
    """
    if settings.llm_provider == "anthropic":
        if not settings.anthropic_api_key:
            raise LLMError("ANTHROPIC_API_KEY is not set")
        from app.llm.anthropic_provider import AnthropicProvider

        return AnthropicProvider(settings.anthropic_api_key, settings.llm_model)

    if settings.llm_provider == "deepseek":
        if not settings.deepseek_api_key:
            raise LLMError("DEEPSEEK_API_KEY is not set")
        from app.llm.deepseek_provider import DeepSeekProvider

        return DeepSeekProvider(
            settings.deepseek_api_key,
            settings.llm_model,
            base_url=settings.deepseek_base_url,
        )

    raise LLMError(f"Unknown LLM provider: {settings.llm_provider}")


def provider_dep() -> LLMProvider:
    try:
        return get_llm_provider()
    except LLMError as exc:
        raise HTTPException(503, "LLM provider is not configured") from exc


__all__ = ["LLMError", "LLMProvider", "get_llm_provider", "provider_dep"]
