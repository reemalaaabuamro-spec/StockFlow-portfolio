"""index for the order list: (organization_id, created_at, id)"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_orders_org_created_id", "orders", ["organization_id", "created_at", "id"])


def downgrade():
    op.drop_index("ix_orders_org_created_id", table_name="orders")
