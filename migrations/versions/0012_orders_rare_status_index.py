"""partial index for the status filter, only the rare statuses that wait for a person"""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

NAME = "ix_orders_org_status_rare"
RARE = "status IN ('payment_conflict', 'payment_review', 'shipping_review')"


def upgrade():
    # As in 0011: outside a transaction, and dropping first repairs a build that failed half way.
    with op.get_context().autocommit_block():
        op.drop_index(NAME, table_name="orders", if_exists=True, postgresql_concurrently=True)
        op.create_index(
            NAME, "orders", ["organization_id", "status", "created_at", "id"],
            postgresql_where=sa.text(RARE), postgresql_concurrently=True,
        )


def downgrade():
    with op.get_context().autocommit_block():
        op.drop_index(NAME, table_name="orders", if_exists=True, postgresql_concurrently=True)
