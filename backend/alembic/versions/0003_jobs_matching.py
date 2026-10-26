"""jobs, requirements, scoring configs, match reports

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("title", sa.String(200)),
        sa.Column("company", sa.String(200)),
        sa.Column("location", sa.String(200)),
        sa.Column("country", sa.String(100)),
        sa.Column("work_arrangement", sa.String(10)),
        sa.Column("salary_min", sa.Integer()),
        sa.Column("salary_max", sa.Integer()),
        sa.Column("currency", sa.String(10)),
        sa.Column("years_required", sa.Float()),
        sa.Column("employment_type", sa.String(50)),
        sa.Column("source_type", sa.String(20), nullable=False),
        sa.Column("source_url", sa.String(2000)),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("error", sa.String(500)),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "content_hash"),
    )
    op.create_index("ix_jobs_user_id", "jobs", ["user_id"])
    op.create_table(
        "job_requirements",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("jobs.id"), nullable=False),
        sa.Column("text", sa.String(500), nullable=False),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("normalized_skill", sa.String(100)),
        sa.Column("min_years", sa.Float()),
        sa.Column("position", sa.Integer(), nullable=False),
    )
    op.create_index("ix_job_requirements_job_id", "job_requirements", ["job_id"])
    op.create_table(
        "scoring_configs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False, unique=True),
        sa.Column("config_json", sa.JSON(), nullable=False),
    )
    op.create_table(
        "match_reports",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("jobs.id"), nullable=False),
        sa.Column(
            "profile_version_id", sa.Uuid(), sa.ForeignKey("profile_versions.id"), nullable=False
        ),
        sa.Column("profile_version_number", sa.Integer(), nullable=False),
        sa.Column("algorithm_version", sa.String(20), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("job_snapshot", sa.JSON(), nullable=False),
        sa.Column("requirements_snapshot", sa.JSON(), nullable=False),
        sa.Column("config_snapshot", sa.JSON(), nullable=False),
        sa.Column("result_json", sa.JSON(), nullable=False),
        sa.Column("overall_score", sa.Float()),
        sa.Column("band", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_match_reports_user_id", "match_reports", ["user_id"])
    op.create_index("ix_match_reports_job_id", "match_reports", ["job_id"])


def downgrade() -> None:
    op.drop_table("match_reports")
    op.drop_table("scoring_configs")
    op.drop_table("job_requirements")
    op.drop_table("jobs")
