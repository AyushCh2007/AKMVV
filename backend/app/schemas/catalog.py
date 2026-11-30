from datetime import datetime
from decimal import Decimal
from typing import Generic, TypeVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict

Item = TypeVar("Item")


class Page(BaseModel, Generic[Item]):
    items: list[Item]
    total: int
    limit: int
    offset: int


class ReadModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ShopRead(ReadModel):
    id: UUID
    name: str
    phone: str | None
    address: str | None
    timezone: str


class ProductRead(ReadModel):
    id: UUID
    name: str
    category: str
    unit: str
    stock_qty: Decimal
    low_stock_threshold: Decimal | None = None
    low_stock: bool = False
    cost_price: Decimal | None
    selling_price: Decimal
    active: bool


class CustomerRead(ReadModel):
    id: UUID
    name: str
    phone: str | None
    address: str | None
    active: bool


class CustomerSummary(CustomerRead):
    balance: Decimal


class StockMovementRead(ReadModel):
    id: UUID
    transaction_id: UUID
    reason: str
    created_at: datetime
    quantity_delta: Decimal
    quantity_before: Decimal
    quantity_after: Decimal


class KhataEntryRead(ReadModel):
    id: UUID
    transaction_id: UUID
    reason: str
    created_at: datetime
    amount_delta: Decimal


class LedgerPage(Page[KhataEntryRead]):
    customer_id: UUID
    balance: Decimal
