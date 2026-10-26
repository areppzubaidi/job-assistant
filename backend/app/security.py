import uuid

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.config import settings

_hasher = PasswordHasher()
_serializer = URLSafeTimedSerializer(settings.secret_key, salt="session")

COOKIE_NAME = "session"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def make_session_token(user_id: uuid.UUID) -> str:
    return _serializer.dumps(str(user_id))


def read_session_token(token: str) -> uuid.UUID | None:
    try:
        value = _serializer.loads(token, max_age=settings.session_max_age)
        return uuid.UUID(value)
    except (BadSignature, SignatureExpired, ValueError):
        return None
