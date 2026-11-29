"""Persist the original product response for an idempotent opening adjustment."""
from alembic import op
from sqlalchemy import Column
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("transactions", Column("response_snapshot", JSONB(none_as_null=True), nullable=True))


def downgrade() -> None:
    op.drop_column("transactions", "response_snapshot")
