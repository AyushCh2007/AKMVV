import argparse
import os
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from hashlib import sha256
from uuid import UUID

from sqlalchemy import insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.database import engine
from app.core.demo import DEMO_SHOP_ID, seed_id
from app.models import Customer, KhataEntry, Product, Shop, StockMovement, Transaction

SEED_TIME = datetime(2026, 11, 28, 4, 30, tzinfo=UTC)


def claim_shop(session: Session, name: str, opened_at: datetime) -> UUID | None:
    return session.execute(
        pg_insert(Shop)
        .values(id=DEMO_SHOP_ID, name=name, created_at=opened_at, updated_at=opened_at)
        .on_conflict_do_nothing(index_elements=[Shop.id])
        .returning(Shop.id)
    ).scalar_one_or_none()


def seed_demo(session: Session) -> bool:
    timestamps = {"created_at": SEED_TIME, "updated_at": SEED_TIME}
    shop = claim_shop(session, "Ayush Kirana", SEED_TIME)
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


def seed_rich_demo(session: Session, reference_date: date | None = None) -> bool:
    from app.core.rich_demo import DAYS, populate_demo
    from app.services.posting import KOLKATA

    if session.scalar(select(Shop.id).limit(1)) is not None:
        return False
    now = datetime.now(KOLKATA)
    last_day = reference_date or now.date()
    if last_day > now.date():
        raise ValueError("The demo reference date cannot be in the future.")
    first_day = last_day - timedelta(days=DAYS - 1)
    opened_at = datetime.combine(first_day, time(7), KOLKATA)
    if claim_shop(session, "Ayush Kirana (Fictional Demo)", opened_at) is None:
        return False
    populate_demo(session, opened_at, last_day, now)
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialize an empty fictional AKMVV shop.")
    parser.add_argument("--mode", choices=("rich", "minimal"), default=os.getenv("AKMVV_SEED_MODE", "rich"))
    parser.add_argument("--reference-date", type=date.fromisoformat, default=os.getenv("AKMVV_SEED_REFERENCE_DATE") or None)
    args = parser.parse_args()
    if args.mode not in {"rich", "minimal"}:
        parser.error("AKMVV_SEED_MODE must be rich or minimal.")
    if args.mode == "minimal" and args.reference_date is not None:
        parser.error("A reference date applies only to rich mode.")
    with Session(engine) as session, session.begin():
        initialized = seed_demo(session) if args.mode == "minimal" else seed_rich_demo(session, args.reference_date)
    print(f"Initialized {args.mode} fictional demo." if initialized else "Existing shop preserved.")


if __name__ == "__main__":
    main()
