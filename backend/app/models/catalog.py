from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import CheckConstraint, Index, Text, UniqueConstraint, and_, text
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import MONEY, QUANTITY, VALID_UNITS, Base, Record, ShopRecord

if TYPE_CHECKING:
    from app.models.business import KhataEntry, StockMovement


class Shop(Record, Base):
    __tablename__ = "shops"
    __table_args__ = (CheckConstraint("name ~ '[^[:space:]]'", name="ck_shop_name"),)

    name: Mapped[str] = mapped_column(Text)
    phone: Mapped[str | None] = mapped_column(Text)
    address: Mapped[str | None] = mapped_column(Text)
    timezone: Mapped[str] = mapped_column(Text, server_default="Asia/Kolkata")
    owner_id: Mapped[UUID | None]


class Product(ShopRecord, Base):
    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("shop_id", "id", name="uq_product_shop_id"),
        CheckConstraint(
            "name ~ '[^[:space:]]' AND normalized_name ~ '[^[:space:]]' AND category ~ '[^[:space:]]'",
            name="ck_product_names",
        ),
        CheckConstraint(f"unit IN {VALID_UNITS}", name="ck_product_unit"),
        CheckConstraint("stock_qty >= 0 AND stock_qty < 'NaN'::numeric", name="ck_product_stock"),
        CheckConstraint("low_stock_threshold >= 0 AND low_stock_threshold < 'NaN'::numeric",
                        name="ck_product_low_stock_threshold"),
        CheckConstraint("selling_price > 0 AND selling_price < 'NaN'::numeric", name="ck_product_selling_price"),
        CheckConstraint("cost_price >= 0 AND cost_price < 'NaN'::numeric", name="ck_product_cost_price"),
        Index("ix_product_shop_name", "shop_id", "normalized_name", "id"),
        Index("ix_product_shop_category", "shop_id", "category"),
    )

    name: Mapped[str] = mapped_column(Text)
    normalized_name: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text)
    unit: Mapped[str] = mapped_column(Text)
    stock_qty: Mapped[Decimal] = mapped_column(QUANTITY, server_default="0")
    low_stock_threshold: Mapped[Decimal | None] = mapped_column(QUANTITY)
    cost_price: Mapped[Decimal | None] = mapped_column(MONEY)
    selling_price: Mapped[Decimal] = mapped_column(MONEY)
    active: Mapped[bool] = mapped_column(server_default=text("true"))

    shop: Mapped[Shop] = relationship(viewonly=True)
    movements: Mapped[list[StockMovement]] = relationship(back_populates="product", viewonly=True)

    @hybrid_property
    def low_stock(self) -> bool:
        return self.active and self.low_stock_threshold is not None and self.stock_qty <= self.low_stock_threshold

    @low_stock.inplace.expression
    @classmethod
    def _low_stock_expression(cls):
        return and_(cls.active, cls.low_stock_threshold.is_not(None), cls.stock_qty <= cls.low_stock_threshold)


class Customer(ShopRecord, Base):
    __tablename__ = "customers"
    __table_args__ = (
        UniqueConstraint("shop_id", "id", name="uq_customer_shop_id"),
        CheckConstraint("name ~ '[^[:space:]]' AND normalized_name ~ '[^[:space:]]'", name="ck_customer_names"),
        Index("ix_customer_shop_name", "shop_id", "normalized_name", "id"),
    )

    name: Mapped[str] = mapped_column(Text)
    normalized_name: Mapped[str] = mapped_column(Text)
    phone: Mapped[str | None] = mapped_column(Text)
    address: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(server_default=text("true"))

    shop: Mapped[Shop] = relationship(viewonly=True)
    entries: Mapped[list[KhataEntry]] = relationship(back_populates="customer", viewonly=True)
