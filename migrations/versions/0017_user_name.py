"""users.name: what the greeting says. Existing users get the first part of their email, tidied."""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("name", sa.String(100)))
    op.execute(
        "UPDATE users SET name = left(initcap(trim(regexp_replace(split_part(email, '@', 1), '[._-]+', ' ', 'g'))), 100)"
    )
    op.execute("UPDATE users SET name = 'User' WHERE name IS NULL OR name = ''")
    op.alter_column("users", "name", nullable=False)


def downgrade():
    op.drop_column("users", "name")
