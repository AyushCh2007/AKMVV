from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from hashlib import sha256
from json import dumps
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.business_errors import BusinessError, invalid, missing
from app.core.demo import DEMO_SHOP_ID
from app.models import Customer, KhataEntry, Product, StockMovement, Transaction, TransactionItem
from app.schemas.business import DraftInput, DraftItem, Posted, StockUpdate
from app.services.catalog import ZERO_BALANCE, customer_balances

PAISE = Decimal("0.01")
THOUSANDTH = Decimal("0.001")
MAX_MONEY = Decimal("999999999999.99")
MAX_QUANTITY = Decimal("99999999999.999")
ZERO_QUANTITY = Decimal("0.000")
KOLKATA = ZoneInfo("Asia/Kolkata")
CONVERSIONS = {
    ("g", "kg"): THOUSANDTH, ("kg", "g"): Decimal(1000),
    ("ml", "L"): THOUSANDTH, ("L", "ml"): Decimal(1000),
}


def business_day() -> date:
    return datetime.now(KOLKATA).date()


def money(value: Decimal, field: str = "amount") -> Decimal:
    rounded = value.quantize(PAISE, rounding=ROUND_HALF_UP)
    if abs(rounded) > MAX_MONEY:
        raise invalid("Amount exceeds supported precision.", field)
    return rounded


def in_stock_unit(quantity: Decimal, unit: str, stock_unit: str) -> Decimal:
    if unit != stock_unit:
        factor = CONVERSIONS.get((unit, stock_unit))
        if factor is None:
            raise invalid(f"{unit} cannot be converted to {stock_unit}.", "items.unit")
        quantity *= factor
    if quantity > MAX_QUANTITY or quantity != quantity.quantize(THOUSANDTH):
        raise invalid(f"Quantity must fit three decimal places in {stock_unit}.", "items.quantity")
    return quantity.quantize(THOUSANDTH)


def confirmed(value: bool) -> None:
    if value is not True:
        raise BusinessError("confirmation_required", "Explicit confirmation is required.", 400, "confirmed")


def fingerprint(operation: str, payload: dict) -> str:
    # Use one representation for equivalent decimal strings, e.g. 2 and 2.000.
    def canonical(value: object) -> str:
        if isinstance(value, Decimal):
            return format(value.normalize(), "f") if value else "0"
        return str(value)

    serialized = dumps([operation, payload], sort_keys=True, separators=(",", ":"), default=canonical)
    return sha256(serialized.encode()).hexdigest()


def start_idempotent_write(session: Session, key: str, digest: str) -> Transaction | None:
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:scope, 0))"),
        {"scope": f"akmvv:post:{DEMO_SHOP_ID}:{key}"},
    )
    record = session.scalar(select(Transaction).where(
        Transaction.shop_id == DEMO_SHOP_ID, Transaction.idempotency_key == key
    ))
    if record is not None and record.request_fingerprint != digest:
        raise BusinessError("idempotency_conflict", "This idempotency key was used for a different request.")
    return record


def load_products(session: Session, ids: set[UUID], *, lock: bool) -> dict[UUID, Product]:
    if not ids:
        return {}
    query = select(Product).where(Product.shop_id == DEMO_SHOP_ID, Product.id.in_(ids)).order_by(Product.id)
    if lock:
        query = query.with_for_update()
    products = {product.id: product for product in session.scalars(query)}
    if products.keys() != ids:
        raise missing("Product")
    return products


def load_customer(session: Session, customer_id: UUID, *, lock: bool) -> Customer:
    query = select(Customer).where(Customer.shop_id == DEMO_SHOP_ID, Customer.id == customer_id)
    if lock:
        query = query.with_for_update()
    customer = session.scalar(query)
    if customer is None:
        raise missing("Customer")
    return customer


def customer_balance(session: Session, customer: Customer) -> Decimal:
    return customer_balances(session, [customer.id]).get(customer.id, ZERO_BALANCE)


def resulting_stock(product: Product, delta: Decimal) -> Decimal:
    after = product.stock_qty + delta
    if after < 0:
        raise BusinessError("insufficient_stock", f"Insufficient stock for {product.name}.", field="items.quantity")
    if after > MAX_QUANTITY:
        raise invalid("Resulting stock exceeds supported precision.", "items.quantity")
    return after


def recorded_times(seed_at: datetime | None) -> dict[str, datetime]:
    return {"created_at": seed_at, "updated_at": seed_at} if seed_at is not None else {}


def add_transaction(session: Session, key: str, digest: str, *, seed_at: datetime | None = None, **values) -> Transaction:
    record = Transaction(
        shop_id=DEMO_SHOP_ID, idempotency_key=key, request_fingerprint=digest,
        **recorded_times(seed_at), **values,
    )
    session.add(record)
    session.flush()
    return record


def next_event_time(previous: datetime | None, seed_at: datetime | None = None) -> datetime:
    now = seed_at if seed_at is not None else datetime.now(UTC)
    if seed_at is not None and previous is not None and now <= previous:
        raise ValueError("Demo events must be posted in chronological order.")
    return max(now, previous + timedelta(microseconds=1)) if previous else now


def move_stock(
    session: Session, transaction: Transaction, product: Product, delta: Decimal, reason: str,
    *, seed_at: datetime | None = None,
) -> None:
    after = resulting_stock(product, delta)
    newest = session.scalar(select(func.max(StockMovement.created_at)).where(
        StockMovement.shop_id == DEMO_SHOP_ID, StockMovement.product_id == product.id
    ))
    # Order movements by when they took effect under the product lock.
    created = next_event_time(newest, seed_at)
    session.add(StockMovement(
        shop_id=DEMO_SHOP_ID, transaction_id=transaction.id, product_id=product.id,
        quantity_delta=delta, quantity_before=product.stock_qty, quantity_after=after,
        reason=reason, cost_snapshot=product.cost_price, created_at=created, updated_at=created,
    ))
    product.stock_qty = after
    if seed_at is not None:
        product.updated_at = created


def add_ledger(
    session: Session, transaction: Transaction, customer: Customer, delta: Decimal, balance: Decimal, reason: str,
    *, seed_at: datetime | None = None,
) -> None:
    after = balance + delta
    if after < 0:
        raise BusinessError("overpayment", "This entry would make the outstanding balance negative.", field="amount")
    newest = session.scalar(select(func.max(KhataEntry.created_at)).where(
        KhataEntry.shop_id == DEMO_SHOP_ID, KhataEntry.customer_id == customer.id
    ))
    created = next_event_time(newest, seed_at)
    session.add(KhataEntry(
        shop_id=DEMO_SHOP_ID, transaction_id=transaction.id, customer_id=customer.id,
        amount_delta=delta, balance_after=after, reason=reason, created_at=created, updated_at=created,
    ))


def post_result(session: Session, transaction: Transaction) -> Posted:
    session.flush()
    return Posted(
        transaction_id=transaction.id, customer_id=transaction.customer_id,
        stock_updates=[
            StockUpdate(
                product_id=move.product_id, quantity_before=move.quantity_before, quantity_after=move.quantity_after,
            )
            for move in sorted(transaction.movements, key=lambda move: move.product_id)
        ],
        balance=transaction.khata_entries[0].balance_after if transaction.khata_entries else None,
    )


def weighted_cost(
    previous: Decimal | None, stock_before: Decimal, added: Decimal, purchase_total: Decimal
) -> Decimal | None:
    if stock_before == 0:
        return money(purchase_total / added, "items.unit_price")
    if previous is None:
        return None
    return money((stock_before * previous + purchase_total) / (stock_before + added), "items.unit_price")


REQUIRED_FIELDS = {
    "sale": ("items", "payment_method"),
    "purchase": ("items",),
    "expense": ("amount", "category", "description"),
    "credit": ("customer_id", "amount"),
    "repayment": ("customer_id", "amount", "payment_method"),
}
ALLOWED_SPECIFIC_FIELDS = {
    "sale": {"items", "payment_method", "customer_id"},
    "purchase": {"items", "supplier_name"},
    "expense": {"category"},
    "credit": {"customer_id"},
    "repayment": {"customer_id", "payment_method"},
}


def missing_fields(data: DraftInput) -> list[str]:
    required = list(REQUIRED_FIELDS[data.type])
    if data.type == "sale" and data.payment_method == "credit":
        required.append("customer_id")
    missing_values = [field for field in required if not getattr(data, field)]
    for index, item in enumerate(data.items or []):
        missing_values.extend(
            f"items.{index}.{field}" for field in ("product_id", "quantity", "unit_price") if getattr(item, field) is None
        )
    return missing_values


def quote_total(data: DraftInput) -> Decimal | None:
    if data.type not in {"sale", "purchase"}:
        return data.amount
    if not data.items or any(item.quantity is None or item.unit_price is None for item in data.items):
        return None
    return money(sum((line_total(item) for item in data.items), ZERO_BALANCE))


def line_total(item: DraftItem) -> Decimal:
    assert item.quantity is not None and item.unit_price is not None
    total = money(item.quantity * item.unit_price, "items.unit_price")
    if total == 0:
        raise invalid("Each line must total at least one paise.", "items.unit_price")
    return total


@dataclass
class Prepared:
    total: Decimal
    products: dict[UUID, Product]
    stock_deltas: dict[UUID, Decimal]
    costs_after: dict[UUID, Decimal | None]
    customer: Customer | None
    balance: Decimal


def prepare(session: Session, data: DraftInput, *, lock: bool) -> Prepared:
    absent = missing_fields(data)
    if absent:
        raise invalid(f"Provide {absent[0]} before confirming.", absent[0])
    extraneous = data.model_dump(exclude_none=True).keys() - {"type", "amount", "business_date", "description"}
    extraneous -= ALLOWED_SPECIFIC_FIELDS[data.type]
    if extraneous:
        field = min(extraneous)
        raise invalid(f"{field} does not apply to {data.type} transactions.", field)
    if data.type == "repayment" and data.payment_method not in {"cash", "upi"}:
        raise invalid("Repayments must use cash or UPI.", "payment_method")
    total = quote_total(data)
    assert total is not None
    if data.amount is not None and total != data.amount:
        raise invalid(f"The submitted total differs from the calculated total of {total}.", "amount")

    items = data.items or []
    products = load_products(session, {item.product_id for item in items if item.product_id}, lock=lock)
    quantities: dict[UUID, Decimal] = defaultdict(lambda: ZERO_QUANTITY)
    line_costs: dict[UUID, Decimal] = defaultdict(lambda: ZERO_BALANCE)
    for item in items:
        assert item.product_id is not None and item.quantity is not None
        product = products[item.product_id]
        if not product.active:
            raise BusinessError("product_inactive", f"{product.name} is archived.", field="items.product_id")
        quantities[product.id] += in_stock_unit(item.quantity, item.unit or product.unit, product.unit)
        line_costs[product.id] += line_total(item)
    deltas = {key: -qty if data.type == "sale" else qty for key, qty in quantities.items()}
    for key, delta in deltas.items():
        resulting_stock(products[key], delta)
    costs_after = {
        key: weighted_cost(products[key].cost_price, products[key].stock_qty, delta, line_costs[key])
        for key, delta in deltas.items() if data.type == "purchase"
    }
    customer = load_customer(session, data.customer_id, lock=lock) if data.customer_id else None
    balance = ZERO_BALANCE
    if customer is not None:
        if not customer.active and data.type != "repayment":
            raise BusinessError("customer_inactive", "The customer is archived.", field="customer_id")
        if data.type == "repayment" or data.type == "credit" or data.payment_method == "credit":
            balance = customer_balance(session, customer)
    if data.type == "repayment" and total > balance:
        raise BusinessError("overpayment", "Repayment exceeds the outstanding balance.", field="amount")
    return Prepared(total, products, deltas, costs_after, customer, balance)


def post_transaction(
    session: Session, data: DraftInput, key: str, digest: str, *, seed_at: datetime | None = None,
) -> Transaction:
    prepared = prepare(session, data, lock=True)
    customer = prepared.customer
    transaction = add_transaction(
        session, key, digest, seed_at=seed_at, type=data.type, business_date=data.business_date or business_day(),
        amount=prepared.total, payment_method=data.payment_method, customer_id=data.customer_id,
        customer_name_snapshot=customer.name if customer else None, supplier_name=data.supplier_name,
        category=data.category, description=data.description,
    )
    for item in data.items or []:
        assert item.product_id is not None
        product = prepared.products[item.product_id]
        session.add(TransactionItem(
            shop_id=DEMO_SHOP_ID, transaction_id=transaction.id, product_id=product.id,
            quantity=item.quantity, unit_price=item.unit_price, line_total=line_total(item),
            product_name_snapshot=product.name, unit_snapshot=item.unit or product.unit,
            cost_snapshot=product.cost_price, **recorded_times(seed_at),
        ))
    for key_id, delta in prepared.stock_deltas.items():
        product = prepared.products[key_id]
        move_stock(session, transaction, product, delta, data.type, seed_at=seed_at)
        if data.type == "purchase":
            product.cost_price = prepared.costs_after[key_id]
    if customer and (data.type in {"credit", "repayment"} or data.payment_method == "credit"):
        delta = -prepared.total if data.type == "repayment" else prepared.total
        reason = "credit_sale" if data.type == "sale" else data.type
        add_ledger(session, transaction, customer, delta, prepared.balance, reason, seed_at=seed_at)
    return transaction
