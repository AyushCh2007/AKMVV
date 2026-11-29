"""Preserve customer names and the balance returned by a committed transaction."""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("transactions", sa.Column("customer_name_snapshot", sa.Text(), nullable=True))
    op.execute("""
        UPDATE transactions AS t
        SET customer_name_snapshot = c.name
        FROM customers AS c
        WHERE c.shop_id = t.shop_id AND c.id = t.customer_id
    """)
    op.add_column("khata_entries", sa.Column("balance_after", sa.Numeric(), nullable=True))
    op.execute("""
        WITH balances AS (
            SELECT id, sum(amount_delta) OVER (
                PARTITION BY shop_id, customer_id ORDER BY created_at, id
                ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
            ) AS balance
            FROM khata_entries
        )
        UPDATE khata_entries AS k SET balance_after = b.balance
        FROM balances AS b WHERE k.id = b.id AND b.balance >= 0
    """)
    op.create_check_constraint(
        "ck_khata_balance_after", "khata_entries", "balance_after >= 0 AND balance_after < 'NaN'::numeric"
    )


def downgrade() -> None:
    op.drop_constraint("ck_khata_balance_after", "khata_entries", type_="check")
    op.drop_column("khata_entries", "balance_after")
    op.drop_column("transactions", "customer_name_snapshot")
