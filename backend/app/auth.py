from fastapi import APIRouter, Cookie, Depends, HTTPException, Response, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.config import settings
from app.db import get_db
from app.models import User
from app.ratelimit import enforce, limit_login, limit_register
from app.security import (
    COOKIE_NAME,
    hash_password,
    make_session_token,
    read_session_token,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])

# Verified against when the email is unknown, so response time does not reveal which emails exist.
_DUMMY_HASH = hash_password("timing-equalizer-not-a-real-password")


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=256)


class UserOut(BaseModel):
    id: str
    email: str


def _set_cookie(response: Response, user: User) -> None:
    response.set_cookie(
        COOKIE_NAME,
        make_session_token(user.id),
        max_age=settings.session_max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )


def _single_user_owner(db: Session) -> User:
    """The one account this deployment belongs to.

    Configured by email when SINGLE_USER_EMAIL is set. Otherwise it is inferred only when exactly
    one live account exists — deliberately not "the first by id", which would silently serve a
    different person's data if a second signup ever happened. Ambiguity must be an error.
    """
    if settings.single_user_email:
        user = db.scalar(select(User).where(User.email == settings.single_user_email))
        if user is None or user.deleted_at is not None:
            raise HTTPException(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "SINGLE_USER_EMAIL does not match a live account",
            )
        return user

    rows = list(db.scalars(select(User).where(User.deleted_at.is_(None)).limit(2)))
    if len(rows) != 1:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            f"single-user mode needs exactly one account; found {len(rows)}. "
            "Set SINGLE_USER_EMAIL to choose one.",
        )
    return rows[0]


def get_current_user(
    session: str | None = Cookie(default=None, alias=COOKIE_NAME),
    db: Session = Depends(get_db),
) -> User:
    # Every authenticated route in this app depends on this one function, which is why single-user
    # mode is a branch here rather than a change in 91 call sites.
    if settings.single_user_mode:
        return _single_user_owner(db)

    user_id = read_session_token(session) if session else None
    user = db.get(User, user_id) if user_id else None
    if user is None or user.deleted_at is not None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    return user


@router.post(
    "/register",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit_register)],
)
def register(body: Credentials, response: Response, db: Session = Depends(get_db)) -> UserOut:
    email = body.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
    user = User(email=email, password_hash=hash_password(body.password))
    db.add(user)
    db.flush()
    audit.record(db, user.id, "user_registered")
    db.commit()
    _set_cookie(response, user)
    return UserOut(id=str(user.id), email=user.email)


@router.post("/login", response_model=UserOut, dependencies=[Depends(limit_login)])
def login(body: Credentials, response: Response, db: Session = Depends(get_db)) -> UserOut:
    email = body.email.lower()
    enforce(f"login-email:{email}", settings.rate_limit_login_email_per_15min, 900)
    user = db.scalar(select(User).where(User.email == email))
    active = user is not None and user.deleted_at is None
    stored = user.password_hash if user is not None and active else _DUMMY_HASH
    password_ok = verify_password(body.password, stored)
    if user is None or not active or not password_ok:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    _set_cookie(response, user)
    return UserOut(id=str(user.id), email=user.email)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> UserOut:
    return UserOut(id=str(user.id), email=user.email)
