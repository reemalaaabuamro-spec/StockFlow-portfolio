"""csv import jobs, errors and seen SKUs"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "import_jobs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("organization_id", sa.Integer, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("error_message", sa.Text),
        sa.Column("total_rows", sa.Integer),
        sa.Column("rows_done", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("updated_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("unchanged_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("rejected_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("claimed_by", sa.String(100)),
        sa.Column("heartbeat_at", sa.DateTime),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", sa.DateTime),
        sa.UniqueConstraint("organization_id", "id", name="uq_import_jobs_org_id"),
        sa.CheckConstraint("status IN ('queued', 'running', 'completed', 'failed')", name="ck_import_jobs_status"),
    )
    op.create_table(
        "import_errors",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("organization_id", sa.Integer, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("job_id", sa.Integer, nullable=False),
        sa.Column("line_number", sa.Integer, nullable=False),
        sa.Column("sku", sa.Text),
        sa.Column("name", sa.Text),
        sa.Column("price", sa.Text),
        sa.Column("reason", sa.Text, nullable=False),
        sa.UniqueConstraint("job_id", "line_number", name="uq_import_errors_job_line"),
        sa.ForeignKeyConstraint(["organization_id", "job_id"], ["import_jobs.organization_id", "import_jobs.id"]),
    )
    op.create_table(
        "import_seen_skus",
        sa.Column("job_id", sa.Integer, sa.ForeignKey("import_jobs.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("sku", sa.String(64), primary_key=True),
        sa.Column("line_number", sa.Integer, nullable=False),
    )
    # The queue query looks for queued jobs and stale running ones.
    op.create_index("ix_import_jobs_status", "import_jobs", ["status", "heartbeat_at"])


def downgrade():
    op.drop_table("import_seen_skus")
    op.drop_table("import_errors")
    op.drop_table("import_jobs")
