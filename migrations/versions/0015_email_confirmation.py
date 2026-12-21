"""users must confirm their email address: confirmed_at and a one-time code (only its hash is stored)"""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("confirmed_at", sa.DateTime(timezone=True)))
    op.add_column("users", sa.Column("confirm_code_hash", sa.String(64), unique=True))
    op.add_column("users", sa.Column("confirm_expires_at", sa.DateTime(timezone=True)))
    op.add_column("users", sa.Column("confirm_sent_at", sa.DateTime(timezone=True)))
    # Everyone who exists today could already sign in, so they count as confirmed.
    op.execute("UPDATE users SET confirmed_at = now()")


def downgrade():
    for column in ("confirm_sent_at", "confirm_expires_at", "confirm_code_hash", "confirmed_at"):
        op.drop_column("users", column)
