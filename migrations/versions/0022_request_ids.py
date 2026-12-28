"""Which request started an order or an import, and since when a notification waits (ADR 0026)."""

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("orders", sa.Column("request_id", sa.String(64)))
    op.add_column("import_jobs", sa.Column("request_id", sa.String(64)))
    # Existing rows get the time of the migration; PostgreSQL does not rewrite the table for this.
    op.add_column("outbox", sa.Column("queued_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))


def downgrade():
    op.drop_column("outbox", "queued_at")
    op.drop_column("import_jobs", "request_id")
    op.drop_column("orders", "request_id")
