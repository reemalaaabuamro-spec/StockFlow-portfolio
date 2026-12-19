"""orders.total_amount and orders.item_count, filled once and never changed"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("orders", sa.Column("total_amount", sa.Numeric(14, 2)))
    op.add_column("orders", sa.Column("item_count", sa.Integer))
    op.execute(
        "UPDATE orders SET total_amount = t.total, item_count = t.pieces FROM ("
        " SELECT order_id, sum(unit_price * quantity) AS total, sum(quantity) AS pieces"
        " FROM order_items GROUP BY order_id) AS t WHERE orders.id = t.order_id"
    )
    op.execute("UPDATE orders SET total_amount = 0, item_count = 0 WHERE total_amount IS NULL")
    op.alter_column("orders", "total_amount", nullable=False)
    op.alter_column("orders", "item_count", nullable=False)


def downgrade():
    op.drop_column("orders", "item_count")
    op.drop_column("orders", "total_amount")
