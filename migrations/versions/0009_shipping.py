"""shipments, outbox, shipping order states, shipping circuit row"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

OLD = "'payment_pending', 'paid', 'payment_failed', 'payment_review', 'payment_conflict'"
NOW = sa.func.now()


def _order_statuses(values: str):
    op.drop_constraint("ck_orders_status", "orders", type_="check")
    op.create_check_constraint("ck_orders_status", "orders", f"status IN ({values})")


def upgrade():
    _order_statuses(OLD + ", 'shipping_pending', 'shipped', 'shipping_review'")
    op.create_table(
        "shipments",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("organization_id", sa.Integer, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("order_id", sa.Integer, nullable=False),
        sa.Column("reference", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("tracking_number", sa.String(100)),
        sa.Column("tries", sa.Integer, nullable=False, server_default="0"),
        sa.Column("claim_number", sa.Integer, nullable=False, server_default="0"),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("next_run_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("queued_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("order_id", name="uq_shipments_order"),
        sa.UniqueConstraint("reference", name="uq_shipments_reference"),
        sa.CheckConstraint("status IN ('pending', 'sent', 'created', 'needs_review')", name="ck_shipments_status"),
        sa.ForeignKeyConstraint(["organization_id", "order_id"], ["orders.organization_id", "orders.id"]),
    )
    op.create_index("ix_shipments_queue", "shipments", ["status", "next_run_at"])
    op.create_table(
        "outbox",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("organization_id", sa.Integer, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("order_id", sa.Integer, nullable=False),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("tries", sa.Integer, nullable=False, server_default="0"),
        sa.Column("next_run_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("order_id", "kind", name="uq_outbox_order_kind"),
        sa.ForeignKeyConstraint(["organization_id", "order_id"], ["orders.organization_id", "orders.id"]),
    )
    op.execute("INSERT INTO payment_circuit (id) VALUES (2)")  # row 1: payments, row 2: shipping
    # Orders already paid must not be forgotten.
    op.execute(
        "INSERT INTO shipments (organization_id, order_id, reference, status) "
        "SELECT organization_id, id, 'ship_' || replace(gen_random_uuid()::text, '-', ''), 'pending' "
        "FROM orders WHERE status = 'paid'"
    )


def downgrade():
    op.drop_table("outbox")
    op.drop_table("shipments")
    op.execute("DELETE FROM payment_circuit WHERE id = 2")
    op.execute("UPDATE orders SET status = 'paid' WHERE status IN ('shipping_pending', 'shipped', 'shipping_review')")
    _order_statuses(OLD)
