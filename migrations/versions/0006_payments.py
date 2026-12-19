"""payment attempts and payment order states"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("ck_orders_status", "orders", type_="check")
    op.execute("UPDATE orders SET status = 'paid' WHERE status = 'confirmed'")
    op.execute("UPDATE orders SET status = 'payment_failed' WHERE status = 'cancelled'")
    op.create_check_constraint(
        "ck_orders_status", "orders", "status IN ('payment_pending', 'paid', 'payment_failed', 'payment_review')"
    )
    op.create_table(
        "payment_attempts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("organization_id", sa.Integer, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("order_id", sa.Integer, nullable=False),
        sa.Column("reference", sa.String(64), nullable=False),
        sa.Column("amount", sa.Numeric(20, 2), nullable=False),
        sa.Column("payment_token", sa.String(100), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("tries", sa.Integer, nullable=False, server_default="0"),
        sa.Column("claim_number", sa.Integer, nullable=False, server_default="0"),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("next_run_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("reference", name="uq_payment_attempts_reference"),
        sa.CheckConstraint(
            "status IN ('pending', 'sent', 'succeeded', 'declined', 'voided', 'needs_review')",
            name="ck_payment_attempts_status",
        ),
        sa.ForeignKeyConstraint(["organization_id", "order_id"], ["orders.organization_id", "orders.id"]),
    )
    op.create_index("ix_payment_attempts_queue", "payment_attempts", ["status", "next_run_at"])


def downgrade():
    op.drop_table("payment_attempts")
    op.drop_constraint("ck_orders_status", "orders", type_="check")
    op.execute("UPDATE orders SET status = 'confirmed' WHERE status = 'paid'")
    op.execute("UPDATE orders SET status = 'cancelled' WHERE status <> 'confirmed'")
    op.create_check_constraint("ck_orders_status", "orders", "status IN ('confirmed', 'cancelled')")
