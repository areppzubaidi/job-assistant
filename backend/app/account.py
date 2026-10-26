from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.db import get_db
from app.deletion import delete_user_data
from app.limits import limit_account
from app.models import AuditEvent, User
from app.security import COOKIE_NAME, verify_password

router = APIRouter(prefix="/account", tags=["account"])


class DeleteAccountIn(BaseModel):
    password: str = Field(min_length=1, max_length=256)


class AuditOut(BaseModel):
    action: str
    entity_type: str | None
    entity_id: str | None
    details: dict
    at: datetime


@router.post(
    "/delete", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(limit_account)]
)
def delete_account(
    body: DeleteAccountIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> Response:
    """Permanently deletes the account and all data, including uploaded and exported files."""
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Incorrect password")
    delete_user_data(db, user)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(COOKIE_NAME)
    return response


@router.get("/audit", response_model=list[AuditOut])
def my_audit_log(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(AuditEvent)
        .where(AuditEvent.user_id == user.id)
        .order_by(AuditEvent.at.desc())
        .limit(100)
    )
    return [
        AuditOut(
            action=r.action,
            entity_type=r.entity_type,
            entity_id=r.entity_id,
            details=r.details,
            at=r.at,
        )
        for r in rows
    ]
