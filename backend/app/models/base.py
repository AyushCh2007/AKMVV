from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, ForeignKeyConstraint, Numeric, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

MONEY = Numeric(14, 2)
QUANTITY = Numeric(14, 3)
VALID_UNITS = "('kg', 'g', 'L', 'ml', 'pcs', 'pack')"


class Base(DeclarativeBase):
    pass


class Record:
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ShopRecord(Record):
    shop_id: Mapped[UUID] = mapped_column(ForeignKey("shops.id"))


def shop_reference(column: str, target: str, name: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(["shop_id", column], [f"{target}.shop_id", f"{target}.id"], name=name)
