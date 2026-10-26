import re
import uuid
from pathlib import Path

from app.config import settings

_KEY = re.compile(r"[0-9a-f]{32}")


def _root() -> Path:
    root = Path(settings.storage_dir)
    root.mkdir(parents=True, exist_ok=True)
    return root


def _path(key: str) -> Path:
    if not _KEY.fullmatch(key):
        raise ValueError("invalid storage key")
    return _root() / key


def save(data: bytes) -> str:
    key = uuid.uuid4().hex
    _path(key).write_bytes(data)
    return key


def read(key: str) -> bytes:
    return _path(key).read_bytes()


def exists(key: str) -> bool:
    return _path(key).exists()


def delete(key: str) -> None:
    _path(key).unlink(missing_ok=True)
