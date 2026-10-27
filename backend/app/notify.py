import logging
import smtplib
from collections.abc import Callable
from email.message import EmailMessage

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Notification, User, UserSettings

logger = logging.getLogger(__name__)
EmailSender = Callable[[str, str, str], None]  # (to, subject, body)


def smtp_configured() -> bool:
    return bool(settings.smtp_host and settings.smtp_from)


def smtp_sender() -> EmailSender | None:
    if not smtp_configured():
        return None

    def send(to: str, subject: str, body: str) -> None:
        msg = EmailMessage()
        msg["From"] = settings.smtp_from
        msg["To"] = to
        msg["Subject"] = " ".join(subject.split())[:200]  # no header injection via newlines
        msg.set_content(body)
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
            if settings.smtp_starttls:
                smtp.starttls()
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(msg)

    return send


def notify(
    db: Session,
    user_id,
    kind: str,
    title: str,
    body: str,
    link: str | None,
    dedupe_key: str,
    sender: EmailSender | None = None,
) -> Notification | None:
    """Create an in-app notification once per dedupe_key (and email it if the user opted in)."""
    if db.scalar(
        select(Notification.id).where(
            Notification.user_id == user_id, Notification.dedupe_key == dedupe_key
        )
    ):
        return None
    note = Notification(
        user_id=user_id, kind=kind, title=title[:300], body=body, link=link, dedupe_key=dedupe_key
    )
    db.add(note)
    db.flush()
    if sender:
        prefs = db.scalar(select(UserSettings).where(UserSettings.user_id == user_id))
        user = db.get(User, user_id)
        if prefs and prefs.email_alerts and user:
            try:
                sender(user.email, title, body)
            except Exception as exc:
                logger.error("email notification failed: %s", type(exc).__name__)
    return note
