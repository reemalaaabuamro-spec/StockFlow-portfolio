"""Tokens that logging out ends, and the company a person of several chose last (ADR 0024, 0025)."""

import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ended_tokens",
        sa.Column("jti", sa.String(32), primary_key=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.add_column("memberships", sa.Column("chosen_at", sa.DateTime(timezone=True)))


def downgrade():
    op.drop_column("memberships", "chosen_at")
    op.drop_table("ended_tokens")
