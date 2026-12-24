"""Limits on sign-in attempts, password reset, and tokens that can be ended before they expire (ADR 0021, 0022)."""

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "attempt_counts",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("count", sa.Integer, nullable=False),
        sa.Column("resets_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.add_column("users", sa.Column("reset_code_hash", sa.String(64), unique=True))
    op.add_column("users", sa.Column("reset_expires_at", sa.DateTime(timezone=True)))
    op.add_column("users", sa.Column("reset_sent_at", sa.DateTime(timezone=True)))
    op.add_column("memberships", sa.Column("token_version", sa.Integer, nullable=False, server_default="0"))


def downgrade():
    op.drop_column("memberships", "token_version")
    for column in ("reset_sent_at", "reset_expires_at", "reset_code_hash"):
        op.drop_column("users", column)
    op.drop_table("attempt_counts")
