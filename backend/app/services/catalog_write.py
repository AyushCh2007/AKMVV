from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.business_errors import BusinessError, invalid, missing
from app.core.demo import DEMO_SHOP_ID
from app.models import Customer, Product, Shop, StockMovement
from app.schemas.business import Adjustment, CustomerCreate, CustomerPatch, Posted, ProductCreate, ProductPatch, ShopPatch
from app.schemas.catalog import CustomerSummary, ProductRead, ShopRead
from app.services.catalog import ZERO_BALANCE, customer_summary, normalize_search
from app.services.posting import (
    add_transaction, business_day, confirmed, customer_balance, fingerprint, load_customer, load_products,
    move_stock, post_result, start_idempotent_write,
)


def create_product(session: Session, data: ProductCreate, key: str) -> ProductRead:
    values = data.model_dump()
    if data.low_stock_threshold is None:
        # Preserve the request fingerprint of pre-threshold product receipts.
        values.pop("low_stock_threshold")
    digest = fingerprint("create_product", values)
    with session.begin():
        replay = start_idempotent_write(session, key, digest)
        if replay:
            return ProductRead.model_validate(replay.response_snapshot or replay.movements[0].product)
        product = Product(
            shop_id=DEMO_SHOP_ID, normalized_name=normalize_search(data.name),
            **data.model_dump(exclude={"initial_stock"}),
        )
        session.add(product)
        session.flush()
        record = add_transaction(
            session, key, digest, type="adjustment", amount=ZERO_BALANCE,
            business_date=business_day(), description="Opening stock",
        )
        move_stock(session, record, product, data.initial_stock, "opening_stock")
        result = ProductRead.model_validate(product)
        record.response_snapshot = result.model_dump(mode="json")
        return result


def patch_metadata(record: Product | Customer, values: dict, nullable: set[str]) -> None:
    for field, value in values.items():
        if value is None and field not in nullable:
            raise invalid(f"{field} cannot be cleared.", field)
        setattr(record, field, value)
    if "name" in values:
        record.normalized_name = normalize_search(record.name)


def edit_product(session: Session, product_id: UUID, data: ProductPatch) -> ProductRead:
    with session.begin():
        product = load_products(session, {product_id}, lock=True)[product_id]
        values = data.model_dump(exclude_unset=True)
        if values.get("unit") is not None and values["unit"] != product.unit:
            historical = session.scalar(select(StockMovement.id).where(
                StockMovement.shop_id == DEMO_SHOP_ID, StockMovement.product_id == product_id,
                StockMovement.quantity_delta != 0,
            ).limit(1))
            if historical or product.stock_qty:
                raise BusinessError("unit_has_history", "The inventory unit is fixed after a stock movement.", field="unit")
            if values.get("low_stock_threshold") is not None:
                raise invalid("Save the new unit before setting its low-stock threshold.", "low_stock_threshold")
            values["low_stock_threshold"] = None
        patch_metadata(product, values, {"cost_price", "low_stock_threshold"})
        return ProductRead.model_validate(product)


def create_customer(session: Session, data: CustomerCreate) -> CustomerSummary:
    with session.begin():
        customer = Customer(shop_id=DEMO_SHOP_ID, normalized_name=normalize_search(data.name), **data.model_dump())
        session.add(customer)
        session.flush()
        return customer_summary(customer, ZERO_BALANCE)


def edit_customer(session: Session, customer_id: UUID, data: CustomerPatch) -> CustomerSummary:
    with session.begin():
        customer = load_customer(session, customer_id, lock=True)
        patch_metadata(customer, data.model_dump(exclude_unset=True), {"phone", "address"})
        return customer_summary(customer, customer_balance(session, customer))


def edit_shop(session: Session, data: ShopPatch) -> ShopRead:
    with session.begin():
        shop = session.get(Shop, DEMO_SHOP_ID, with_for_update=True)
        if shop is None:
            raise missing("Shop")
        for field, value in data.model_dump(exclude_unset=True).items():
            if field == "name" and value is None:
                raise invalid("Shop name cannot be cleared.", field)
            setattr(shop, field, value)
        return ShopRead.model_validate(shop)


def adjust_stock(session: Session, product_id: UUID, data: Adjustment, key: str) -> Posted:
    confirmed(data.confirmed)
    if data.quantity_delta == 0:
        raise invalid("Enter a positive or negative stock change.", "quantity_delta")
    digest = fingerprint("adjust_stock", {"product_id": product_id, **data.model_dump()})
    with session.begin():
        replay = start_idempotent_write(session, key, digest)
        if replay:
            return post_result(session, replay)
        product = load_products(session, {product_id}, lock=True)[product_id]
        transaction = add_transaction(
            session, key, digest, type="adjustment", amount=ZERO_BALANCE,
            business_date=data.business_date or business_day(), description=data.reason,
        )
        move_stock(session, transaction, product, data.quantity_delta, data.reason)
        return post_result(session, transaction)
