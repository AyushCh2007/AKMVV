import csv
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from io import StringIO
from unicodedata import category, normalize
from uuid import UUID

from sqlalchemy import Select, Text, cast, func, or_, select, text
from sqlalchemy.orm import Session

from app.core.business_errors import BusinessError, invalid, missing
from app.core.demo import DEMO_SHOP_ID
from app.models import StockMovement, Transaction, TransactionItem
from app.schemas.business import ItemRead, Posted, Reverse, TransactionDetail, TransactionSummary
from app.schemas.catalog import Page
from app.services.catalog import ZERO_BALANCE, normalize_search, read_page
from app.services.posting import (
    KOLKATA, PAISE, add_ledger, add_transaction, business_day, confirmed, customer_balance, fingerprint,
    load_customer, load_products, move_stock, post_result, recorded_times, resulting_stock, start_idempotent_write,
    weighted_cost,
)

EXPORT_ROW_LIMIT = 10_000
EXPORT_COLUMNS = (
    "transaction_id", "business_date", "recorded_at_ist", "type", "customer_name", "supplier_name",
    "payment_method", "amount_inr", "status", "reversal_of", "category", "description", "reversal_reason",
)


def scoped_history():
    return select(Transaction).where(Transaction.shop_id == DEMO_SHOP_ID)


def filtered_transactions(
    type_filter: str | None, status: str | None, start: date | None, end: date | None, search: str,
) -> Select[tuple[Transaction]]:
    if start and end and start > end:
        raise invalid("The end date must be on or after the start date.", "to")
    query = scoped_history()
    if type_filter:
        query = query.where(Transaction.type == type_filter)
    if status:
        query = query.where(Transaction.status == status)
    if start:
        query = query.where(Transaction.business_date >= start)
    if end:
        query = query.where(Transaction.business_date <= end)
    term = normalize_search(search)
    if term:
        query = query.where(or_(
            cast(Transaction.id, Text).contains(term, autoescape=True),
            func.lower(Transaction.customer_name_snapshot).contains(term, autoescape=True),
            func.lower(Transaction.supplier_name).contains(term, autoescape=True),
            func.lower(Transaction.category).contains(term, autoescape=True),
            func.lower(Transaction.description).contains(term, autoescape=True),
            Transaction.items.any(func.lower(TransactionItem.product_name_snapshot).contains(term, autoescape=True)),
        ))
    return query.order_by(Transaction.business_date.desc(), Transaction.created_at.desc(), Transaction.id.desc())


def list_transactions(
    session: Session, type_filter: str | None, status: str | None, start: date | None, end: date | None,
    search: str, limit: int, offset: int,
) -> Page[TransactionSummary]:
    query = filtered_transactions(type_filter, status, start, end, search)
    return read_page(session, query, TransactionSummary, limit, offset)


def spreadsheet_text(value: str | None) -> str:
    if value is None:
        return ""
    for char in normalize("NFKC", value):
        if char in "=+-@\t\r\n":
            return "'" + value
        if not char.isspace() and not category(char).startswith("C"):
            break
    return value


def export_transactions(
    session: Session, type_filter: str | None, status: str | None, start: date | None, end: date | None,
    search: str,
) -> bytes:
    query = filtered_transactions(type_filter, status, start, end, search)
    session.execute(text("SET TRANSACTION READ ONLY"))
    records = session.scalars(query.limit(EXPORT_ROW_LIMIT + 1)).all()
    if len(records) > EXPORT_ROW_LIMIT:
        raise BusinessError(
            "export_too_large", f"More than {EXPORT_ROW_LIMIT:,} transactions match. Narrow the filters to export CSV.", 422,
        )
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(EXPORT_COLUMNS)
    for record in records:
        writer.writerow((
            record.id, record.business_date.isoformat(), record.created_at.astimezone(KOLKATA).isoformat(),
            record.type, spreadsheet_text(record.customer_name_snapshot), spreadsheet_text(record.supplier_name),
            record.payment_method, format(record.amount, ".2f"), record.status, record.reversal_of,
            spreadsheet_text(record.category), spreadsheet_text(record.description), spreadsheet_text(record.reversal_reason),
        ))
    return output.getvalue().encode("utf-8-sig")


def load_transaction(session: Session, transaction_id: UUID, *, lock: bool) -> Transaction:
    query = scoped_history().where(Transaction.id == transaction_id)
    if lock:
        query = query.with_for_update()
    record = session.scalar(query)
    if record is None:
        raise missing("Transaction")
    return record


def transaction_detail(session: Session, transaction_id: UUID) -> TransactionDetail:
    record = load_transaction(session, transaction_id, lock=False)
    reversal_id = session.scalar(select(Transaction.id).where(
        Transaction.shop_id == DEMO_SHOP_ID, Transaction.reversal_of == record.id,
    ))
    cogs = None
    gross = None
    cash = upi = ZERO_BALANCE
    if record.reversal_of is None and record.type in {"sale", "repayment"}:
        if record.payment_method == "cash":
            cash = record.amount
        elif record.payment_method == "upi":
            upi = record.amount
    if record.type == "sale" and record.reversal_of is None and record.movements:
        if all(move.cost_snapshot is not None for move in record.movements):
            cogs = sum(
                ((-move.quantity_delta * move.cost_snapshot).quantize(PAISE, rounding=ROUND_HALF_UP)
                 for move in record.movements), ZERO_BALANCE
            )
            gross = record.amount - cogs
    return TransactionDetail(
        **TransactionSummary.model_validate(record).model_dump(),
        items=[ItemRead.model_validate(item) for item in sorted(record.items, key=lambda item: item.id)],
        reversal_reason=record.reversal_reason, reversal_id=reversal_id, cogs=cogs, gross_profit=gross,
        cash_received=cash, upi_received=upi,
    )


def reverse_transaction(
    session: Session, transaction_id: UUID, data: Reverse, key: str, *, seed_at: datetime | None = None,
) -> Posted:
    confirmed(data.confirmed)
    digest = fingerprint("reverse", {"transaction_id": transaction_id, "reason": data.reason})
    with (session.begin_nested() if seed_at is not None else session.begin()):
        replay = start_idempotent_write(session, key, digest)
        if replay:
            return post_result(session, replay)
        original = load_transaction(session, transaction_id, lock=True)
        if original.reversal_of is not None or original.status == "reversed":
            raise BusinessError("already_reversed", "This record is a reversal or has already been reversed.")
        products = load_products(session, {move.product_id for move in original.movements}, lock=True)
        purchase_totals: dict[UUID, Decimal] = defaultdict(lambda: ZERO_BALANCE)
        if original.type == "purchase":
            for item in original.items:
                purchase_totals[item.product_id] += item.line_total
        for move in original.movements:
            product = products[move.product_id]
            if product.stock_qty - move.quantity_delta < 0:
                raise BusinessError("reversal_blocked", f"Reversal would make stock negative for {product.name}.")
            resulting_stock(product, -move.quantity_delta)
            if original.type == "purchase":
                latest = session.scalar(select(StockMovement.id).where(
                    StockMovement.shop_id == DEMO_SHOP_ID, StockMovement.product_id == product.id,
                ).order_by(StockMovement.created_at.desc(), StockMovement.id.desc()).limit(1))
                expected = weighted_cost(
                    move.cost_snapshot, move.quantity_before, move.quantity_delta, purchase_totals[product.id]
                )
                if latest != move.id or product.cost_price != expected:
                    raise BusinessError("reversal_blocked", f"Later stock or cost changes prevent reversal for {product.name}.")
            elif move.quantity_delta and product.cost_price != move.cost_snapshot:
                raise BusinessError("reversal_blocked", f"Inventory cost changed for {product.name}.")

        customer = load_customer(session, original.customer_id, lock=True) if original.customer_id else None
        balance = customer_balance(session, customer) if customer and original.khata_entries else ZERO_BALANCE
        opposite = -sum((entry.amount_delta for entry in original.khata_entries), ZERO_BALANCE)
        if balance + opposite < 0:
            raise BusinessError("reversal_blocked", "Reversal would make the customer's outstanding balance negative.")
        reversal = add_transaction(
            session, key, digest, seed_at=seed_at, type=original.type,
            business_date=seed_at.astimezone(KOLKATA).date() if seed_at is not None else business_day(),
            amount=original.amount,
            payment_method=original.payment_method, customer_id=original.customer_id,
            customer_name_snapshot=original.customer_name_snapshot, supplier_name=original.supplier_name,
            category=original.category, reversal_of=original.id, reversal_reason=data.reason,
            description=original.description,
        )
        session.add_all([
            TransactionItem(
                shop_id=DEMO_SHOP_ID, transaction_id=reversal.id, product_id=item.product_id,
                quantity=item.quantity, unit_price=item.unit_price, line_total=item.line_total,
                product_name_snapshot=item.product_name_snapshot, unit_snapshot=item.unit_snapshot,
                cost_snapshot=item.cost_snapshot, **recorded_times(seed_at),
            )
            for item in original.items
        ])
        for move in original.movements:
            product = products[move.product_id]
            move_stock(session, reversal, product, -move.quantity_delta, "reversal", seed_at=seed_at)
            if original.type == "purchase":
                product.cost_price = move.cost_snapshot
        if customer and opposite:
            add_ledger(session, reversal, customer, opposite, balance, "reversal", seed_at=seed_at)
        original.status = "reversed"
        if seed_at is not None:
            original.updated_at = seed_at
        return post_result(session, reversal)
