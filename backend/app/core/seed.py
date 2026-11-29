from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from uuid import UUID, uuid5

from sqlalchemy import insert
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.database import engine
from app.core.demo import DEMO_SHOP_ID
from app.models import Customer, KhataEntry, Product, Shop, StockMovement, Transaction

SEED_TIME = datetime(2026, 11, 28, 4, 30, tzinfo=UTC)


def seed_id(name: str) -> UUID:
    return uuid5(DEMO_SHOP_ID, name)


def seed_demo(session: Session) -> bool:
    timestamps = {"created_at": SEED_TIME, "updated_at": SEED_TIME}
    shop = session.execute(
        pg_insert(Shop)
        .values(id=DEMO_SHOP_ID, name="Ayush Kirana", **timestamps)
        .on_conflict_do_nothing(index_elements=[Shop.id])
        .returning(Shop.id)
    ).scalar_one_or_none()
    if shop is None:
        return False

    common = {"shop_id": shop, **timestamps}
    products = [
        ("rice", "Rice", "Staples", "kg", "25.000", "40.00", "60.00"),
        ("sugar", "Sugar", "Staples", "kg", "15.000", "44.00", "60.00"),
        ("tea", "Assam Tea", "Beverages", "pack", "12.000", "85.00", "110.00"),
    ]
    session.execute(insert(Product), [
        {
            **common, "id": seed_id(key), "name": name, "normalized_name": name.casefold(),
            "category": category, "unit": unit, "stock_qty": Decimal(quantity),
            "cost_price": Decimal(cost), "selling_price": Decimal(price),
        }
        for key, name, category, unit, quantity, cost, price in products
    ])
    session.execute(insert(Customer), [
        {**common, "id": seed_id(name), "name": name, "normalized_name": name.casefold()}
        for name in ("Ramesh", "Meera Joshi")
    ])

    opening_id = seed_id("opening-stock")
    credit_id = seed_id("opening-credit")
    session.execute(insert(Transaction), [
        {
            **common, "id": opening_id, "type": "adjustment", "business_date": SEED_TIME.date(),
            "amount": Decimal("0.00"), "description": "Fictional demo opening stock",
            "idempotency_key": "seed:opening-stock",
            "request_fingerprint": sha256(b"seed:opening-stock").hexdigest(),
        },
        {
            **common, "id": credit_id, "type": "credit", "business_date": SEED_TIME.date(),
            "amount": Decimal("250.00"), "customer_id": seed_id("Meera Joshi"),
            "customer_name_snapshot": "Meera Joshi",
            "description": "Fictional demo opening credit",
            "idempotency_key": "seed:opening-credit",
            "request_fingerprint": sha256(b"seed:opening-credit").hexdigest(),
        },
    ])
    session.execute(insert(StockMovement), [
        {
            **common, "id": seed_id(f"{key}-opening"), "transaction_id": opening_id,
            "product_id": seed_id(key), "quantity_delta": Decimal(quantity),
            "quantity_before": Decimal("0.000"), "quantity_after": Decimal(quantity),
            "reason": "opening_stock", "cost_snapshot": Decimal(cost),
        }
        for key, _, _, _, quantity, cost, _ in products
    ])
    session.execute(insert(KhataEntry), {
        **common, "id": seed_id("opening-credit-entry"), "transaction_id": credit_id,
        "customer_id": seed_id("Meera Joshi"), "amount_delta": Decimal("250.00"),
        "balance_after": Decimal("250.00"),
        "reason": "opening_credit",
    })
    return True


if __name__ == "__main__":
    with Session(engine) as session, session.begin():
        seed_demo(session)
