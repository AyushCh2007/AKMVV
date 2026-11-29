from alembic import context
from sqlalchemy import text

from app.core.database import engine
from app.models import Base

# All AKMVV migration runners use this transaction-scoped PostgreSQL lock.
MIGRATION_LOCK_ID = 715238439663610019

if context.is_offline_mode():
    context.configure(dialect_name="postgresql", target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    with engine.begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": MIGRATION_LOCK_ID})
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
