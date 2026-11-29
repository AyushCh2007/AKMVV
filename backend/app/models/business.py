from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, Index, Numeric, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import MONEY, QUANTITY, VALID_UNITS, Base, ShopRecord, shop_reference
from app.models.catalog import Customer, Product, Shop

TRANSACTION_TYPES = "('sale', 'purchase', 'expense', 'credit', 'repayment', 'adjustment')"


class Transaction(ShopRecord, Base):
    __tablename__ = "transactions"
    __table_args__ = (
        UniqueConstraint("shop_id", "id", name="uq_transaction_shop_id"),
        UniqueConstraint("shop_id", "idempotency_key", name="uq_transaction_idempotency"),
        UniqueConstraint("shop_id", "reversal_of", name="uq_transaction_reversal"),
        shop_reference("customer_id", "customers", "fk_transaction_customer"),
        shop_reference("reversal_of", "transactions", "fk_transaction_original"),
        CheckConstraint(f"type IN {TRANSACTION_TYPES}", name="ck_transaction_type"),
        CheckConstraint("status IN ('posted', 'reversed')", name="ck_transaction_status"),
        CheckConstraint(
            "amount >= 0 AND amount < 'NaN'::numeric AND (type = 'adjustment' OR amount > 0)",
            name="ck_transaction_amount",
        ),
        CheckConstraint("payment_method IN ('cash', 'upi', 'credit')", name="ck_transaction_payment_method"),
        CheckConstraint(
            "(type <> 'sale' OR payment_method IS NOT NULL) "
            "AND (type <> 'repayment' OR (payment_method IS NOT NULL AND payment_method IN ('cash', 'upi'))) "
            "AND (payment_method IS DISTINCT FROM 'credit' OR type = 'sale')",
            name="ck_transaction_payment_by_type",
        ),
        CheckConstraint(
            "(type NOT IN ('credit', 'repayment') AND payment_method IS DISTINCT FROM 'credit') "
            "OR customer_id IS NOT NULL",
            name="ck_transaction_requires_customer",
        ),
        CheckConstraint(
            "(reversal_of IS NULL AND reversal_reason IS NULL) OR "
            "(reversal_of IS NOT NULL AND reversal_of <> id AND status = 'posted' "
            "AND reversal_reason IS NOT NULL AND reversal_reason ~ '[^[:space:]]')",
            name="ck_transaction_reversal",
        ),
        CheckConstraint("idempotency_key ~ '[^[:space:]]'", name="ck_transaction_idempotency_key"),
        CheckConstraint("request_fingerprint ~ '^[0-9a-f]{64}$'", name="ck_transaction_request_fingerprint"),
        Index("ix_transaction_shop_date", "shop_id", "business_date", "id"),
        Index("ix_transaction_shop_type_date", "shop_id", "type", "business_date"),
        Index("ix_transaction_shop_status_date", "shop_id", "status", "business_date"),
        Index("ix_transaction_shop_customer", "shop_id", "customer_id"),
    )

    type: Mapped[str] = mapped_column(Text)
    business_date: Mapped[date]
    amount: Mapped[Decimal] = mapped_column(MONEY)
    payment_method: Mapped[str | None] = mapped_column(Text)
    customer_id: Mapped[UUID | None]
    customer_name_snapshot: Mapped[str | None] = mapped_column(Text)
    supplier_name: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="posted")
    reversal_of: Mapped[UUID | None]
    reversal_reason: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(Text)
    request_fingerprint: Mapped[str] = mapped_column(Text)
    response_snapshot: Mapped[dict[str, object] | None] = mapped_column(JSONB(none_as_null=True))

    shop: Mapped[Shop] = relationship(viewonly=True)
    customer: Mapped[Customer | None] = relationship(viewonly=True)
    original: Mapped[Transaction | None] = relationship(
        remote_side=lambda: [Transaction.shop_id, Transaction.id], viewonly=True
    )
    items: Mapped[list[TransactionItem]] = relationship(back_populates="transaction", viewonly=True)
    movements: Mapped[list[StockMovement]] = relationship(back_populates="transaction", viewonly=True)
    khata_entries: Mapped[list[KhataEntry]] = relationship(back_populates="transaction", viewonly=True)


class TransactionItem(ShopRecord, Base):
    __tablename__ = "transaction_items"
    __table_args__ = (
        shop_reference("transaction_id", "transactions", "fk_item_transaction"),
        shop_reference("product_id", "products", "fk_item_product"),
        CheckConstraint("quantity > 0 AND quantity < 'NaN'::numeric", name="ck_item_quantity"),
        CheckConstraint("unit_price > 0 AND unit_price < 'NaN'::numeric", name="ck_item_unit_price"),
        CheckConstraint("cost_snapshot >= 0 AND cost_snapshot < 'NaN'::numeric", name="ck_item_cost"),
        CheckConstraint(
            "line_total > 0 AND line_total < 'NaN'::numeric AND line_total = round(quantity * unit_price, 2)",
            name="ck_item_line_total",
        ),
        CheckConstraint(
            f"unit_snapshot IN {VALID_UNITS} AND product_name_snapshot ~ '[^[:space:]]'",
            name="ck_item_product_snapshot",
        ),
        Index("ix_item_shop_transaction", "shop_id", "transaction_id"),
        Index("ix_item_shop_product", "shop_id", "product_id"),
    )

    transaction_id: Mapped[UUID]
    product_id: Mapped[UUID]
    quantity: Mapped[Decimal] = mapped_column(QUANTITY)
    unit_price: Mapped[Decimal] = mapped_column(MONEY)
    cost_snapshot: Mapped[Decimal | None] = mapped_column(MONEY)
    line_total: Mapped[Decimal] = mapped_column(MONEY)
    product_name_snapshot: Mapped[str] = mapped_column(Text)
    unit_snapshot: Mapped[str] = mapped_column(Text)

    transaction: Mapped[Transaction] = relationship(back_populates="items", viewonly=True)
    product: Mapped[Product] = relationship(viewonly=True)


class StockMovement(ShopRecord, Base):
    __tablename__ = "stock_movements"
    __table_args__ = (
        shop_reference("transaction_id", "transactions", "fk_movement_transaction"),
        shop_reference("product_id", "products", "fk_movement_product"),
        CheckConstraint(
            "quantity_before >= 0 AND quantity_before < 'NaN'::numeric "
            "AND quantity_after >= 0 AND quantity_after < 'NaN'::numeric "
            "AND quantity_delta < 'NaN'::numeric AND quantity_after = quantity_before + quantity_delta",
            name="ck_movement_quantity",
        ),
        CheckConstraint("cost_snapshot >= 0 AND cost_snapshot < 'NaN'::numeric", name="ck_movement_cost"),
        CheckConstraint("reason ~ '[^[:space:]]'", name="ck_movement_reason"),
        Index("ix_movement_shop_product_recency", "shop_id", "product_id", text("created_at DESC"), text("id DESC")),
        Index("ix_movement_shop_transaction", "shop_id", "transaction_id"),
    )

    transaction_id: Mapped[UUID]
    product_id: Mapped[UUID]
    quantity_delta: Mapped[Decimal] = mapped_column(QUANTITY)
    quantity_before: Mapped[Decimal] = mapped_column(QUANTITY)
    quantity_after: Mapped[Decimal] = mapped_column(QUANTITY)
    reason: Mapped[str] = mapped_column(Text)
    cost_snapshot: Mapped[Decimal | None] = mapped_column(MONEY)

    transaction: Mapped[Transaction] = relationship(back_populates="movements", viewonly=True)
    product: Mapped[Product] = relationship(back_populates="movements", viewonly=True)


class KhataEntry(ShopRecord, Base):
    __tablename__ = "khata_entries"
    __table_args__ = (
        shop_reference("transaction_id", "transactions", "fk_khata_transaction"),
        shop_reference("customer_id", "customers", "fk_khata_customer"),
        CheckConstraint("amount_delta <> 0 AND amount_delta < 'NaN'::numeric", name="ck_khata_amount"),
        CheckConstraint("balance_after >= 0 AND balance_after < 'NaN'::numeric", name="ck_khata_balance_after"),
        CheckConstraint("reason ~ '[^[:space:]]'", name="ck_khata_reason"),
        Index("ix_khata_shop_customer_recency", "shop_id", "customer_id", text("created_at DESC"), text("id DESC")),
        Index("ix_khata_shop_transaction", "shop_id", "transaction_id"),
    )

    transaction_id: Mapped[UUID]
    customer_id: Mapped[UUID]
    amount_delta: Mapped[Decimal] = mapped_column(MONEY)
    balance_after: Mapped[Decimal | None] = mapped_column(Numeric())
    reason: Mapped[str] = mapped_column(Text)

    transaction: Mapped[Transaction] = relationship(back_populates="khata_entries", viewonly=True)
    customer: Mapped[Customer] = relationship(back_populates="entries", viewonly=True)


class Draft(ShopRecord, Base):
    __tablename__ = "drafts"
    __table_args__ = (
        shop_reference("committed_transaction_id", "transactions", "fk_draft_transaction"),
        UniqueConstraint("shop_id", "committed_transaction_id", name="uq_draft_committed_transaction"),
        CheckConstraint(
            "type IN ('sale', 'purchase', 'expense', 'credit', 'repayment')", name="ck_draft_type"
        ),
        CheckConstraint("status IN ('pending', 'committed', 'cancelled', 'expired')", name="ck_draft_status"),
        CheckConstraint("version >= 1", name="ck_draft_version"),
        CheckConstraint("expires_at > created_at", name="ck_draft_expiry"),
        CheckConstraint(
            "(status = 'committed') = (committed_transaction_id IS NOT NULL)", name="ck_draft_commit"
        ),
        CheckConstraint(
            "jsonb_typeof(payload) = 'object' AND jsonb_typeof(correction_counts) = 'object'",
            name="ck_draft_json_objects",
        ),
        Index("ix_draft_shop_session_status", "shop_id", "session_id", "status"),
        Index("ix_draft_shop_status_expiry", "shop_id", "status", "expires_at"),
    )

    session_id: Mapped[UUID]
    type: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, object]] = mapped_column(JSONB)
    version: Mapped[int] = mapped_column(server_default="1")
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    correction_counts: Mapped[dict[str, int]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    voice_context: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    committed_transaction_id: Mapped[UUID | None]

    shop: Mapped[Shop] = relationship(viewonly=True)
    committed_transaction: Mapped[Transaction | None] = relationship(viewonly=True)
