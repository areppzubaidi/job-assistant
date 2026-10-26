"""tailored resumes and changes

Revision ID: 0004
Revises: 0003
"""
import sqlalchemy as sa

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tailored_resumes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("jobs.id"), nullable=False),
        sa.Column("match_report_id", sa.Uuid(), sa.ForeignKey("match_reports.id")),
        sa.Column(
            "profile_version_id", sa.Uuid(), sa.ForeignKey("profile_versions.id"), nullable=False
        ),
        sa.Column("profile_version_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("error", sa.String(500)),
        sa.Column("ordering_json", sa.JSON()),
        sa.Column("approved_snapshot", sa.JSON()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_tailored_resumes_user_id", "tailored_resumes", ["user_id"])
    op.create_index("ix_tailored_resumes_job_id", "tailored_resumes", ["job_id"])
    op.create_table(
        "tailored_changes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "tailored_id", sa.Uuid(), sa.ForeignKey("tailored_resumes.id"), nullable=False
        ),
        sa.Column("entry_id", sa.String(64), nullable=False),
        sa.Column("bullet_id", sa.String(64), nullable=False),
        sa.Column("original_text", sa.Text(), nullable=False),
        sa.Column("revised_text", sa.Text(), nullable=False),
        sa.Column("reason", sa.String(300), nullable=False),
        sa.Column("evidence_refs", sa.JSON(), nullable=False),
        sa.Column("validator_status", sa.String(10), nullable=False),
        sa.Column("validator_issues", sa.JSON(), nullable=False),
        sa.Column("validator_warnings", sa.JSON(), nullable=False),
        sa.Column("user_decision", sa.String(10), nullable=False),
        sa.Column("edited_text", sa.Text()),
        sa.Column("asserted_evidence", sa.String(500)),
        sa.Column("position", sa.Integer(), nullable=False),
    )
    op.create_index("ix_tailored_changes_tailored_id", "tailored_changes", ["tailored_id"])


def downgrade() -> None:
    op.drop_table("tailored_changes")
    op.drop_table("tailored_resumes")
