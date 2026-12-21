"""indexes for the stock movement history, built without stopping writes (ADR 0017)"""

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

# (name, table, columns). The movements index is descending on id: newest first, as the endpoint returns them.
INDEXES = [
    ("ix_stock_org_product", "stock", "organization_id, product_id"),
    ("ix_stock_movements_org_stock_id", "stock_movements", "organization_id, stock_id, id DESC"),
]


def upgrade():
    # CONCURRENTLY cannot run inside a transaction. A build that failed half way leaves an INVALID
    # index under the same name, so drop first: running the migration again then repairs it.
    with op.get_context().autocommit_block():
        for name, table, columns in INDEXES:
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
            op.execute(f"CREATE INDEX CONCURRENTLY {name} ON {table} ({columns})")


def downgrade():
    with op.get_context().autocommit_block():
        for name, _, _ in INDEXES:
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
