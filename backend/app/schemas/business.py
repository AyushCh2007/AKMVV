from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, StrictBool, StringConstraints

from app.schemas.catalog import ReadModel

Unit = Literal["kg", "g", "L", "ml", "pcs", "pack"]
DraftType = Literal["sale", "purchase", "expense", "credit", "repayment"]
TransactionType = Literal["sale", "purchase", "expense", "credit", "repayment", "adjustment"]
Payment = Literal["cash", "upi", "credit"]
TransactionStatus = Literal["posted", "reversed"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Phone = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


def exact_decimal(value: object) -> object:
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
        raise ValueError("Send a decimal string or an integer.")
    return value


def iso_date(value: object) -> object:
    if type(value) is date or isinstance(value, str) and len(value) == 10:
        return value
    raise ValueError("Use an ISO date (YYYY-MM-DD).")


Day = Annotated[date, BeforeValidator(iso_date)]
Money = Annotated[
    Decimal, BeforeValidator(exact_decimal, json_schema_input_type=str | int), Field(max_digits=14, decimal_places=2),
    AfterValidator(lambda value: value.quantize(Decimal("0.01"))),
]
PositiveMoney = Annotated[Money, Field(gt=0)]
NonnegativeMoney = Annotated[Money, Field(ge=0)]
Quantity = Annotated[
    Decimal, BeforeValidator(exact_decimal, json_schema_input_type=str | int), Field(max_digits=14, decimal_places=3),
    AfterValidator(lambda value: value.quantize(Decimal("0.001"))),
]
PositiveQuantity = Annotated[Quantity, Field(gt=0)]
NonnegativeQuantity = Annotated[Quantity, Field(ge=0)]
Version = Annotated[int, Field(strict=True, ge=1, le=2_147_483_647)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProductCreate(Input):
    name: Name
    category: Name
    unit: Unit
    selling_price: PositiveMoney
    cost_price: NonnegativeMoney | None = None
    initial_stock: Annotated[Quantity, Field(ge=0)] = Decimal("0.000")
    low_stock_threshold: NonnegativeQuantity | None = None


class ProductPatch(Input):
    name: Name | None = None
    category: Name | None = None
    unit: Unit | None = None
    selling_price: PositiveMoney | None = None
    cost_price: NonnegativeMoney | None = None
    active: StrictBool | None = None
    low_stock_threshold: NonnegativeQuantity | None = None


class CustomerCreate(Input):
    name: Name
    phone: Phone | None = None
    address: Note | None = None


class CustomerPatch(CustomerCreate):
    name: Name | None = None
    active: StrictBool | None = None


class ShopPatch(Input):
    name: Name | None = None
    phone: Phone | None = None
    address: Note | None = None


class DraftItem(Input):
    product_id: UUID | None = None
    quantity: PositiveQuantity | None = None
    unit: Unit | None = None
    unit_price: PositiveMoney | None = None


class DraftFields(Input):
    business_date: Day | None = None
    amount: PositiveMoney | None = None
    payment_method: Payment | None = None
    customer_id: UUID | None = None
    supplier_name: Name | None = None
    category: Name | None = None
    description: Note | None = None
    items: Annotated[list[DraftItem], Field(max_length=100)] | None = None


class DraftInput(DraftFields):
    type: DraftType


class DraftPatch(DraftFields):
    version: Version


class VoiceCandidate(BaseModel):
    id: UUID
    name: str


class VoiceIssue(BaseModel):
    field: str
    message: str
    candidates: list[VoiceCandidate] = Field(default_factory=list)


class VoiceContext(BaseModel):
    issues: list[VoiceIssue] = Field(default_factory=list)
    price_sources: dict[str, Literal["catalog", "spoken", "spoken_total"]] = Field(default_factory=dict)


class DraftRead(BaseModel):
    draft_id: UUID
    version: int
    status: Literal["pending", "committed", "cancelled", "expired"]
    payload: DraftInput
    calculated_total: Decimal | None
    missing_fields: list[str]
    warnings: list[str]
    correction_counts: dict[str, int]
    can_confirm: bool
    expires_at: datetime
    voice_context: VoiceContext | None = None


class Confirm(Input):
    confirmed: StrictBool
    version: Version


class Adjustment(Input):
    confirmed: StrictBool
    quantity_delta: Quantity
    reason: Note
    business_date: Day | None = None


class Reverse(Input):
    confirmed: StrictBool
    reason: Note


class StockUpdate(BaseModel):
    product_id: UUID
    quantity_before: Decimal
    quantity_after: Decimal


class Posted(BaseModel):
    transaction_id: UUID
    status: Literal["posted"] = "posted"
    stock_updates: list[StockUpdate]
    customer_id: UUID | None
    balance: Decimal | None


class TransactionSummary(ReadModel):
    id: UUID
    type: TransactionType
    business_date: date
    amount: Decimal
    payment_method: Payment | None
    customer_id: UUID | None
    customer_name_snapshot: str | None
    supplier_name: str | None
    category: str | None
    description: str | None
    status: TransactionStatus
    reversal_of: UUID | None
    created_at: datetime


class ItemRead(ReadModel):
    product_id: UUID
    product_name_snapshot: str
    unit_snapshot: Unit
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal
    cost_snapshot: Decimal | None


class TransactionDetail(TransactionSummary):
    items: list[ItemRead]
    reversal_reason: str | None
    reversal_id: UUID | None
    cogs: Decimal | None
    gross_profit: Decimal | None
    cash_received: Decimal
    upi_received: Decimal
