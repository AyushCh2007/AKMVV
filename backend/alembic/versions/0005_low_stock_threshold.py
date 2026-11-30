"""Add optional inventory thresholds without assigning defaults."""
from alembic import op
from sqlalchemy import Column, Numeric

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("products", Column("low_stock_threshold", Numeric(14, 3), nullable=True))
    op.create_check_constraint(
        "ck_product_low_stock_threshold", "products",
        "low_stock_threshold >= 0 AND low_stock_threshold < 'NaN'::numeric",
    )


def downgrade() -> None:
    op.drop_constraint("ck_product_low_stock_threshold", "products", type_="check")
    op.drop_column("products", "low_stock_threshold")
