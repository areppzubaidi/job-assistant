"""Retention policy: delete original uploaded resume files after N days.

The structured, user-confirmed profile is kept; only the uploaded document is purged.
Run at API startup when UPLOAD_RETENTION_DAYS > 0, or from cron: `python -m app.retention`.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import audit, storage
from app.models import ProfileVersion, ResumeUpload


def purge_expired(db: Session, days: int, now: datetime | None = None) -> int:
    if days <= 0:
        return 0
    cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
    rows = list(db.scalars(select(ResumeUpload).where(ResumeUpload.created_at < cutoff)))
    if not rows:
        return 0
    keys: list[str] = []
    for row in rows:
        db.execute(
            update(ProfileVersion)
            .where(ProfileVersion.source_upload_id == row.id)
            .values(source_upload_id=None)
        )
        keys.append(row.storage_key)
        db.delete(row)
    audit.record(db, None, "uploads_purged", details={"count": len(rows), "retention_days": days})
    db.commit()
    for key in keys:
        storage.delete(key)
    return len(rows)


if __name__ == "__main__":
    from app.config import settings
    from app.db import SessionLocal

    with SessionLocal() as session:
        print(f"purged {purge_expired(session, settings.upload_retention_days)} upload(s)")
