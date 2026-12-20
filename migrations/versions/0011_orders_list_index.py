"""index for the order list: (organization_id, created_at, id), built without stopping writes"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

NAME = "ix_orders_org_created_id"


def upgrade():
    # CONCURRENTLY cannot run inside a transaction. A build that failed half way leaves an INVALID
    # index under the same name, so drop first: running the migration again then repairs it.
    with op.get_context().autocommit_block():
        op.drop_index(NAME, table_name="orders", if_exists=True, postgresql_concurrently=True)
        op.create_index(NAME, "orders", ["organization_id", "created_at", "id"], postgresql_concurrently=True)


def downgrade():
    with op.get_context().autocommit_block():
        op.drop_index(NAME, table_name="orders", if_exists=True, postgresql_concurrently=True)
