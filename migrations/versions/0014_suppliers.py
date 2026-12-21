"""suppliers, and an optional supplier on a product"""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "suppliers",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("organization_id", sa.Integer, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("email", sa.String(320)),
        sa.Column("phone", sa.String(40)),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        # Target of the composite foreign key from products.
        sa.UniqueConstraint("organization_id", "id", name="uq_suppliers_org_id"),
    )
    op.create_index(
        "uq_suppliers_org_name_live", "suppliers", ["organization_id", "name"], unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    # Nullable and without a default: PostgreSQL adds it without rewriting the table.
    op.add_column("products", sa.Column("supplier_id", sa.Integer))
    # With supplier_id NULL the key is not checked; with a value, the supplier must be of the same company.
    op.create_foreign_key(
        "fk_products_supplier", "products", "suppliers",
        ["organization_id", "supplier_id"], ["organization_id", "id"],
    )


def downgrade():
    op.drop_constraint("fk_products_supplier", "products", type_="foreignkey")
    op.drop_column("products", "supplier_id")
    op.drop_table("suppliers")
