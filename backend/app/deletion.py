from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app import audit, storage
from app.models import (
    Application,
    ApplicationDoc,
    ApplicationEvent,
    AuditEvent,
    DiscoveredJob,
    Export,
    Job,
    JobRequirement,
    JobSource,
    LearningItem,
    MatchReport,
    Notification,
    ProfileVersion,
    ResumeProfile,
    ResumeUpload,
    ScoringConfigRow,
    SearchProfile,
    TailoredChange,
    TailoredResume,
    User,
    UserSettings,
)


def delete_user_data(db: Session, user: User) -> dict[str, int]:
    """Permanently delete the user and everything they own, including stored files.

    Files are removed only after the database commit succeeds, so a failure can leave an
    orphaned file but never a database row pointing at a missing file."""
    uid = user.id
    upload_keys = list(db.scalars(select(ResumeUpload.storage_key).where(ResumeUpload.user_id == uid)))
    export_keys = list(db.scalars(select(Export.storage_key).where(Export.user_id == uid)))
    counts = {
        "resumes": len(upload_keys),
        "exports": len(export_keys),
        "jobs": db.scalar(select(func.count()).select_from(Job).where(Job.user_id == uid)) or 0,
        "applications": db.scalar(
            select(func.count()).select_from(Application).where(Application.user_id == uid)
        )
        or 0,
    }

    app_ids = select(Application.id).where(Application.user_id == uid)
    tailored_ids = select(TailoredResume.id).where(TailoredResume.user_id == uid)
    job_ids = select(Job.id).where(Job.user_id == uid)

    db.execute(delete(ApplicationEvent).where(ApplicationEvent.application_id.in_(app_ids)))
    db.execute(delete(Application).where(Application.user_id == uid))
    db.execute(delete(ApplicationDoc).where(ApplicationDoc.user_id == uid))
    db.execute(delete(LearningItem).where(LearningItem.user_id == uid))
    db.execute(delete(Notification).where(Notification.user_id == uid))
    db.execute(delete(DiscoveredJob).where(DiscoveredJob.user_id == uid))
    db.execute(delete(JobSource).where(JobSource.user_id == uid))
    db.execute(delete(SearchProfile).where(SearchProfile.user_id == uid))
    db.execute(delete(UserSettings).where(UserSettings.user_id == uid))
    db.execute(delete(Export).where(Export.user_id == uid))
    db.execute(delete(TailoredChange).where(TailoredChange.tailored_id.in_(tailored_ids)))
    db.execute(delete(TailoredResume).where(TailoredResume.user_id == uid))
    db.execute(delete(MatchReport).where(MatchReport.user_id == uid))
    db.execute(delete(JobRequirement).where(JobRequirement.job_id.in_(job_ids)))
    db.execute(delete(Job).where(Job.user_id == uid))
    db.execute(delete(ScoringConfigRow).where(ScoringConfigRow.user_id == uid))
    db.execute(delete(ProfileVersion).where(ProfileVersion.user_id == uid))
    db.execute(delete(ResumeProfile).where(ResumeProfile.user_id == uid))
    db.execute(delete(ResumeUpload).where(ResumeUpload.user_id == uid))
    db.execute(update(AuditEvent).where(AuditEvent.user_id == uid).values(user_id=None))
    db.execute(delete(User).where(User.id == uid))
    audit.record(db, None, "account_deleted", "user", None, counts)
    db.commit()

    for key in upload_keys + export_keys:
        storage.delete(key)
    return counts
