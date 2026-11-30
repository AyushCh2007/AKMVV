from decimal import Decimal
from typing import TypeVar
from unicodedata import normalize
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.demo import DEMO_SHOP_ID
from app.models import Customer, KhataEntry, Product, Shop, StockMovement
from app.schemas.catalog import (
    CustomerRead,
    CustomerSummary,
    KhataEntryRead,
    LedgerPage,
    Page,
    ProductRead,
    ReadModel,
    ShopRead,
    StockMovementRead,
)

Entity = TypeVar("Entity")
Schema = TypeVar("Schema", bound=ReadModel)
ZERO_BALANCE = Decimal("0.00")


def normalize_search(search: str) -> str:
    return " ".join(normalize("NFKC", search).casefold().split())


def page_rows(
    session: Session, query: Select[tuple[Entity]], limit: int, offset: int
) -> tuple[list[Entity], int]:
    total = session.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    rows = session.scalars(query.limit(limit).offset(offset))
    return list(rows), total or 0


def read_page(
    session: Session, query: Select[tuple[Entity]], schema: type[Schema], limit: int, offset: int
) -> Page[Schema]:
    rows, total = page_rows(session, query, limit, offset)
    return Page(items=[schema.model_validate(row) for row in rows], total=total, limit=limit, offset=offset)


def read_shop(session: Session) -> ShopRead | None:
    shop = session.get(Shop, DEMO_SHOP_ID)
    return ShopRead.model_validate(shop) if shop else None


def list_products(
    session: Session, search: str, category: str | None, limit: int, offset: int, low_stock: bool = False,
) -> Page[ProductRead]:
    query = select(Product).where(Product.shop_id == DEMO_SHOP_ID, Product.active)
    term = normalize_search(search)
    if term:
        query = query.where(Product.normalized_name.contains(term, autoescape=True))
    if category is not None:
        query = query.where(Product.category == category)
    if low_stock:
        query = query.where(Product.low_stock)
    return read_page(session, query.order_by(Product.normalized_name, Product.id), ProductRead, limit, offset)


def low_stock_count(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(Product).where(
        Product.shop_id == DEMO_SHOP_ID, Product.low_stock,
    )) or 0


def read_product(session: Session, product_id: UUID) -> ProductRead | None:
    product = session.scalar(select(Product).where(Product.shop_id == DEMO_SHOP_ID, Product.id == product_id))
    return ProductRead.model_validate(product) if product else None


def list_movements(
    session: Session, product_id: UUID, limit: int, offset: int
) -> Page[StockMovementRead] | None:
    if read_product(session, product_id) is None:
        return None
    query = (
        select(StockMovement)
        .where(StockMovement.shop_id == DEMO_SHOP_ID, StockMovement.product_id == product_id)
        .order_by(StockMovement.created_at.desc(), StockMovement.id.desc())
    )
    return read_page(session, query, StockMovementRead, limit, offset)


def customer_balances(session: Session, customer_ids: list[UUID]) -> dict[UUID, Decimal]:
    if not customer_ids:
        return {}
    result = session.execute(
        select(KhataEntry.customer_id, func.sum(KhataEntry.amount_delta))
        .where(KhataEntry.shop_id == DEMO_SHOP_ID, KhataEntry.customer_id.in_(customer_ids))
        .group_by(KhataEntry.customer_id)
    )
    return {customer_id: balance for customer_id, balance in result}


def customer_summary(customer: Customer, balance: Decimal) -> CustomerSummary:
    details = CustomerRead.model_validate(customer)
    return CustomerSummary(**details.model_dump(), balance=balance)


def list_customers(session: Session, search: str, limit: int, offset: int) -> Page[CustomerSummary]:
    query = select(Customer).where(Customer.shop_id == DEMO_SHOP_ID, Customer.active)
    term = normalize_search(search)
    if term:
        query = query.where(Customer.normalized_name.contains(term, autoescape=True))
    customers, total = page_rows(session, query.order_by(Customer.normalized_name, Customer.id), limit, offset)
    balances = customer_balances(session, [customer.id for customer in customers])
    return Page(
        items=[customer_summary(customer, balances.get(customer.id, ZERO_BALANCE)) for customer in customers],
        total=total, limit=limit, offset=offset,
    )


def read_customer(session: Session, customer_id: UUID) -> CustomerSummary | None:
    customer = session.scalar(select(Customer).where(Customer.shop_id == DEMO_SHOP_ID, Customer.id == customer_id))
    if customer is None:
        return None
    return customer_summary(customer, customer_balances(session, [customer_id]).get(customer_id, ZERO_BALANCE))


def read_ledger(session: Session, customer_id: UUID, limit: int, offset: int) -> LedgerPage | None:
    customer = read_customer(session, customer_id)
    if customer is None:
        return None
    query = (
        select(KhataEntry)
        .where(KhataEntry.shop_id == DEMO_SHOP_ID, KhataEntry.customer_id == customer_id)
        .order_by(KhataEntry.created_at.desc(), KhataEntry.id.desc())
    )
    entries = read_page(session, query, KhataEntryRead, limit, offset)
    return LedgerPage(
        items=entries.items, total=entries.total, limit=limit, offset=offset,
        customer_id=customer_id, balance=customer.balance,
    )
