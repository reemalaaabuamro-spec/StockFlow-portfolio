"""A payment conflict that held its order is closed with a decision; a cancelled order's shipment is cancelled too."""

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("payment_conflicts", sa.Column("decision", sa.String(20)))
    op.create_check_constraint(
        "ck_payment_conflicts_decision", "payment_conflicts", "decision IS NULL OR decision IN ('continue', 'cancel')"
    )
    op.drop_constraint("ck_shipments_status", "shipments", type_="check")
    op.create_check_constraint(
        "ck_shipments_status", "shipments", "status IN ('pending', 'sent', 'created', 'needs_review', 'cancelled')"
    )


def downgrade():
    op.execute("DELETE FROM shipments WHERE status = 'cancelled'")
    op.drop_constraint("ck_shipments_status", "shipments", type_="check")
    op.create_check_constraint("ck_shipments_status", "shipments", "status IN ('pending', 'sent', 'created', 'needs_review')")
    op.drop_constraint("ck_payment_conflicts_decision", "payment_conflicts", type_="check")
    op.drop_column("payment_conflicts", "decision")
