"""soft delete for products; SKU unique among live products only"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("products", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.drop_constraint("uq_products_org_sku", "products", type_="unique")
    op.create_index(
        "uq_products_org_sku_live",
        "products",
        ["organization_id", "sku"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )


def downgrade():
    # Deleted rows may share a SKU with a live row, so they cannot be kept.
    op.execute("DELETE FROM products WHERE deleted_at IS NOT NULL")
    op.drop_index("uq_products_org_sku_live", table_name="products")
    op.create_unique_constraint("uq_products_org_sku", "products", ["organization_id", "sku"])
    op.drop_column("products", "deleted_at")
