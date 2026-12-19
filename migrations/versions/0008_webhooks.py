"""webhook events, payment conflicts, audit log"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

OLD = "'payment_pending', 'paid', 'payment_failed', 'payment_review'"


def _order_statuses(values: str):
    op.drop_constraint("ck_orders_status", "orders", type_="check")
    op.create_check_constraint("ck_orders_status", "orders", f"status IN ({values})")


def upgrade():
    _order_statuses(OLD + ", 'payment_conflict'")
    op.create_table(
        "webhook_events",
        sa.Column("event_id", sa.String(100), primary_key=True),
        sa.Column("reference", sa.String(64), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "payment_conflicts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("organization_id", sa.Integer, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("order_id", sa.Integer, nullable=False),
        sa.Column("attempt_id", sa.Integer, sa.ForeignKey("payment_attempts.id"), nullable=False),
        sa.Column("reason", sa.String(40), nullable=False),
        sa.Column("claimed_outcome", sa.String(20), nullable=False),
        sa.Column("claimed_amount", sa.Numeric(20, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("attempt_id", "reason", name="uq_payment_conflicts_attempt_reason"),
        sa.ForeignKeyConstraint(["organization_id", "order_id"], ["orders.organization_id", "orders.id"]),
    )
    op.create_table(
        "audit_log",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("organization_id", sa.Integer, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("action", sa.String(50), nullable=False),
        sa.Column("entity_id", sa.Integer, nullable=False),
        sa.Column("note", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade():
    op.drop_table("audit_log")
    op.drop_table("payment_conflicts")
    op.drop_table("webhook_events")
    op.execute("UPDATE orders SET status = 'payment_review' WHERE status = 'payment_conflict'")
    _order_statuses(OLD)
