"""Persist structured clarification metadata on existing drafts."""
from alembic import op
from sqlalchemy import Column
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("drafts", Column("voice_context", JSONB(none_as_null=True), nullable=True))


def downgrade() -> None:
    op.drop_column("drafts", "voice_context")
