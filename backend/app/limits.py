"""Per-user rate limits (kept apart from ratelimit.py to avoid an import cycle with auth)."""

from fastapi import Depends

from app.auth import get_current_user
from app.config import settings
from app.models import User
from app.ratelimit import enforce


def limit_llm(user: User = Depends(get_current_user)) -> None:
    enforce(f"llm:{user.id}", settings.rate_limit_llm_per_hour, 3600)


def limit_export(user: User = Depends(get_current_user)) -> None:
    enforce(f"export:{user.id}", settings.rate_limit_export_per_hour, 3600)


def limit_account(user: User = Depends(get_current_user)) -> None:
    enforce(f"account:{user.id}", settings.rate_limit_account_per_hour, 3600)


def limit_poll(user: User = Depends(get_current_user)) -> None:
    enforce(f"poll:{user.id}", settings.rate_limit_poll_per_hour, 3600)
