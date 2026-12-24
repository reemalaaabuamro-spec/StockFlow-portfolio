"""A notification that keeps failing is given up after a limit, and an admin can send it again (ADR 0009)."""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("outbox", sa.Column("gave_up_at", sa.DateTime(timezone=True)))


def downgrade():
    op.drop_column("outbox", "gave_up_at")
