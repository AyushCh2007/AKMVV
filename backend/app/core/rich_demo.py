"""Fictional catalog and deterministic business activity for a fresh demo shop."""

from collections.abc import Iterator
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from itertools import count
from random import Random
from typing import Any

from sqlalchemy.orm import Session

from app.core.demo import DEMO_SHOP_ID, seed_id
from app.models import Customer, Product, Transaction
from app.schemas.business import CustomerCreate, DraftInput, DraftItem, ProductCreate, Reverse
from app.services.catalog import ZERO_BALANCE, normalize_search
from app.services.history import reverse_transaction
from app.services.posting import KOLKATA, add_transaction, fingerprint, money, move_stock, post_transaction, recorded_times

DAYS = 90
RANDOM_SEED = 61407
KEY_PREFIX = "seed:rich:"

# Catalog prices are per inventory unit, including gram and millilitre refills.
CATALOG = {
    "Rice & grains": (
        ("Rice", "kg", 40, 60), ("Sona Masoori Rice", "kg", 49, 66), ("Aged Basmati Rice", "kg", 92, 124),
        ("Brown Rice", "kg", 64, 86), ("Pearl Millet", "kg", 34, 48), ("Whole Barley", "kg", 41, 58),
    ),
    "Pulses & lentils": (
        ("Toor Dal", "kg", 115, 146), ("Yellow Moong Dal", "kg", 96, 126), ("Masoor Dal", "kg", 74, 98),
        ("Chana Dal", "kg", 71, 94), ("Kabuli Chana", "kg", 108, 138), ("Red Rajma", "kg", 112, 146),
    ),
    "Flour & cereals": (
        ("Whole Wheat Atta", "kg", 31, 43), ("Besan", "kg", 70, 94), ("Fine Sooji", "kg", 34, 51),
        ("Poha", "kg", 40, 56), ("Ragi Flour", "kg", 54, 78), ("Rolled Oats 500 g", "pack", 63, 85),
    ),
    "Sugar & salt": (
        ("Sugar", "kg", 44, 60), ("Iodised Salt", "kg", 15, 23), ("Jaggery", "kg", 43, 62),
        ("Rock Salt 200 g", "pack", 14, 22), ("Mishri 250 g", "pack", 27, 38), ("Brown Sugar", "kg", 53, 72),
    ),
    "Cooking oils": (
        ("Mustard Oil", "L", 128, 153), ("Sunflower Oil", "L", 112, 135), ("Rice Bran Oil", "L", 122, 146),
        ("Groundnut Oil", "L", 157, 191), ("Coconut Oil 200 ml", "pcs", 64, 84), ("Vanaspati 500 g", "pack", 49, 66),
    ),
    "Spices": (
        ("Turmeric Powder", "g", ".25", ".38"), ("Cumin Seeds", "g", ".44", ".61"),
        ("Fennel Seeds", "g", ".24", ".38"), ("Kashmiri Chilli Powder", "g", ".38", ".56"),
        ("Coriander Powder", "g", ".16", ".25"), ("Garam Masala 50 g", "pack", 33, 48),
    ),
    "Tea & beverages": (
        ("Assam Tea", "pack", 85, 110), ("Ginger Tea 100 g", "pack", 39, 54), ("Filter Coffee 200 g", "pack", 119, 159),
        ("Rose Syrup", "pcs", 82, 110), ("Lemon Drink 250 ml", "pcs", 12, 18), ("Mango Drink 1 L", "pcs", 52, 68),
    ),
    "Biscuits & snacks": (
        ("Glucose Biscuits", "pack", 7, 10), ("Jeera Biscuits", "pack", 20, 29),
        ("Whole Wheat High-Fibre Digestive Biscuits", "pack", 38, 52), ("Masala Peanuts", "pack", 18, 26),
        ("Salted Banana Chips", "pack", 26, 36), ("Roasted Chana", "kg", 77, 108),
    ),
    "Packaged foods": (
        ("Instant Noodles", "pack", 11, 15), ("Tomato Ketchup 500 g", "pcs", 69, 95),
        ("Mango Pickle 400 g", "pcs", 72, 96), ("Vermicelli 200 g", "pack", 18, 27),
        ("Dried Papad 200 g", "pack", 36, 49), ("Macaroni 500 g", "pack", 42, 60),
    ),
    "Personal care": (
        ("Neem Bath Soap", "pcs", 24, 34), ("Mint Toothpaste 100 g", "pcs", 43, 58),
        ("Soft Toothbrush", "pcs", 15, 23), ("Shampoo Sachets", "pack", 19, 29),
        ("Talcum Powder 100 g", "pcs", 44, 60), ("Sanitary Pads 8 Pack", "pack", 32, 45),
    ),
    "Household cleaning": (
        ("Laundry Detergent 1 kg", "pack", 76, 99), ("Dishwash Bar", "pcs", 11, 16), ("Floor Cleaner", "pcs", 56, 75),
        ("Dishwashing Liquid Refill", "ml", ".08", ".12"), ("Glass Cleaner 500 ml", "pcs", 67, 92),
        ("Scrub Pads 3 Pack", "pack", 17, 26),
    ),
    "Daily essentials": (
        ("Matchbox Bundle", "pack", 7, 11), ("Cotton Wicks", "pack", 12, 19), ("Incense Sticks", "pack", 14, 22),
        ("Plain Paper Bags", "pcs", 2, 3), ("Aluminium Foil Roll", "pcs", 47, 66), ("AA Battery Pair", "pack", 25, 36),
    ),
}
SUPPLIERS = {
    "Demo Grain Distributors": ("Rice & grains", "Pulses & lentils", "Flour & cereals"),
    "Demo Grocery Traders": ("Sugar & salt", "Cooking oils", "Spices"),
    "Demo Wholesale Supplies": ("Tea & beverages", "Biscuits & snacks", "Packaged foods"),
    "Demo Household Products": ("Personal care", "Household cleaning", "Daily essentials"),
}
CUSTOMERS = (
    "Ramesh", "Meera Joshi", "Aarav Kulkarni", "Ananya Lakshmi Ramanathan Iyer", "Asha Bhandari",
    "Bhavesh Parmar", "Chitra Nair", "Devika Rao", "Farhan Qureshi", "Gauri Shinde", "Harish Menon",
    "Ila Chatterjee", "Ishaan Sethi", "Jaya Hegde", "Kabir Soman", "Kavita Prasad", "Kiran Raut",
    "Lakshmi Babu", "Manoj Tiwari", "Neha Shetty", "Nikhil Desai", "Nisha Borkar", "Omkar Patil",
    "Parul Mehta", "Pranav Dixit", "Rekha Mathur", "Ritu Saxena", "Saira Khan", "Sameer Bedi",
    "Shalini Verma", "Sonal Vora", "Sujata Naik", "Tanvi Shah", "Uma Nambiar", "Vikram Soni", "Zoya Mir",
)
STEPS = {unit: Decimal(step) for unit, step in (
    ("kg", ".5"), ("L", ".5"), ("g", "50"), ("ml", "100"), ("pack", "1"), ("pcs", "1"),
)}
DEMO_STOCK = {"Rice": (25, 24), "Sugar": (15, 4), "Assam Tea": (12, None)}
# The final clearance sales take these products to zero, below or exactly at their threshold.
LOW_STEPS = {
    "Jaggery": 0, "Fennel Seeds": 0, "Rose Syrup": 0, "Floor Cleaner": 0, "Brown Rice": 1,
    "Red Rajma": 1, "Filter Coffee 200 g": 1, "Fine Sooji": 2, "Salted Banana Chips": 2, "Incense Sticks": 2,
}
EXPENSES = (
    ("Electricity", "Metered shop electricity", 730, 1280),
    ("Transport", "Local delivery cart and loading", 45, 180),
    ("Packaging", "Paper sacks and packing tape", 45, 230),
    ("Cleaning", "Shop floor and counter supplies", 90, 210),
    ("Maintenance", "Shelf and weighing scale upkeep", 160, 480),
    ("Internet", "Shop phone and data recharge", 159, 299),
    ("Miscellaneous", "Counter stationery", 35, 120),
)


def opening_catalog(session: Session, opened_at: datetime, rng: Random) -> list[Product]:
    timestamps = recorded_times(opened_at)
    products = []
    opening_quantities = []
    for category, rows in CATALOG.items():
        for name, unit, cost, price in rows:
            step = STEPS[unit]
            if name in DEMO_STOCK:
                quantity, threshold = DEMO_STOCK[name]
            elif name in LOW_STEPS:
                quantity, threshold = step * (LOW_STEPS[name] + rng.randint(3, 7)), step * 2
            else:
                quantity = step * rng.randint(14, 32)
                threshold = None if rng.randrange(9) == 0 else step * 2
            product_data = ProductCreate(
                name=name, category=category, unit=unit, cost_price=cost, selling_price=price,
                initial_stock=quantity, low_stock_threshold=threshold,
            )
            product = Product(
                id=seed_id(name.casefold()), shop_id=DEMO_SHOP_ID, normalized_name=normalize_search(name),
                **product_data.model_dump(exclude={"initial_stock"}), **timestamps,
            )
            products.append(product)
            opening_quantities.append(product_data.initial_stock)
    session.add_all(products)
    for name in CUSTOMERS:
        customer = CustomerCreate(name=name)
        session.add(Customer(
            id=seed_id(name), shop_id=DEMO_SHOP_ID, normalized_name=normalize_search(name),
            **customer.model_dump(), **timestamps,
        ))
    key = KEY_PREFIX + "opening"
    opening = add_transaction(
        session, key, fingerprint(key, {}), seed_at=opened_at, type="adjustment", amount=ZERO_BALANCE,
        business_date=opened_at.date(), description="Fictional opening inventory",
    )
    for product, quantity in zip(products, opening_quantities, strict=True):
        move_stock(session, opening, product, quantity, "opening_stock", seed_at=opened_at)
    return products


def daily_slots(day: date, now: datetime) -> Iterator[datetime]:
    midnight = datetime.combine(day, time.min, KOLKATA)
    opening = midnight + timedelta(hours=8)
    step = timedelta(hours=1)
    if day == now.date():
        elapsed = now - midnight
        opening = min(opening, midnight + elapsed / 2)
        step = max(timedelta(microseconds=1), min(step, (now - opening) / 20))
    return (opening + index * step for index in count())


def post(session: Session, slots: Iterator[datetime], key: str, **fields: Any) -> Transaction:
    at = next(slots)
    data = DraftInput(business_date=at.date(), **fields)
    return post_transaction(session, data, KEY_PREFIX + key, fingerprint("rich_demo", data.model_dump()), seed_at=at)


def line(product: Product, quantity: Decimal, price: Decimal | None = None) -> DraftItem:
    return DraftItem(product_id=product.id, quantity=quantity, unit=product.unit,
                     unit_price=product.selling_price if price is None else price)


def populate_demo(session: Session, opened_at: datetime, last_day: date, now: datetime) -> None:
    rng = Random(RANDOM_SEED)
    products = opening_catalog(session, opened_at, rng)
    ordinary = [product for product in products if product.name not in DEMO_STOCK and product.name not in LOW_STEPS]
    clearance = [product for product in products if product.name in LOW_STEPS]
    original_costs = {product.id: product.cost_price for product in ordinary}
    vendor_names = list(SUPPLIERS)
    credit_customers = CUSTOMERS[2:26]
    balances = dict.fromkeys(credit_customers, ZERO_BALANCE)
    sale_index = repayments = 0

    for offset in range(DAYS):
        day = opened_at.date() + timedelta(days=offset)
        slots = daily_slots(day, now)
        if offset == 0:
            post(session, slots, "legacy-credit", type="credit", customer_id=seed_id("Meera Joshi"), amount=250,
                 description="Opening balance carried into the fictional shop ledger")

        if day == last_day:
            for index in range(0, len(clearance), 3):
                items = [line(product, product.stock_qty - STEPS[product.unit] * LOW_STEPS[product.name])
                         for product in clearance[index:index + 3]]
                post(session, slots, f"clearance:{index}", type="sale", items=items,
                     payment_method="cash", description="Stock clearance")

        if offset % 2 == 0:
            supplier = vendor_names[(offset // 2) % len(vendor_names)]
            pool = [product for product in ordinary if product.category in SUPPLIERS[supplier]]
            lowest = sorted(rng.sample(pool, 7), key=lambda product: product.stock_qty / STEPS[product.unit])
            replenishment = []
            for product in lowest[:rng.randint(2, 4)]:
                base = original_costs[product.id]
                assert base is not None
                cost = min(product.selling_price - Decimal(".01"), money(base * rng.choice(
                    (Decimal(".98"), Decimal("1.00"), Decimal("1.03")),
                )))
                replenishment.append(line(product, STEPS[product.unit] * rng.randint(9, 22), cost))
            post(session, slots, f"purchase:{offset}", type="purchase", supplier_name=supplier, items=replenishment)

        for _ in range(4 if offset % 3 == 0 else 3):
            eligible = [product for product in ordinary if product.stock_qty >= STEPS[product.unit] * 4]
            items = []
            for product in rng.sample(eligible, rng.choice((1, 1, 2, 2, 3, 4, 6))):
                step = STEPS[product.unit]
                available = int(product.stock_qty // step) - 3
                items.append(line(product, step * rng.randint(1, min(5, available))))
            terms: dict[str, Any] = {"payment_method": rng.choice(("cash", "cash", "upi"))}
            customer = rng.choice(credit_customers) if sale_index % 5 == 0 else None
            if customer is not None:
                terms = {"payment_method": "credit", "customer_id": seed_id(customer)}
            sale = post(session, slots, f"sale:{sale_index}", type="sale", items=items, **terms)
            if customer is not None:
                balances[customer] += sale.amount
            if sale_index == 37:
                reverse_transaction(session, sale.id, Reverse(confirmed=True, reason="Duplicate counter receipt"),
                                    KEY_PREFIX + "reverse:sale", seed_at=next(slots))
            sale_index += 1

        if offset in (22, 48, 73):
            customer = credit_customers[offset % len(credit_customers)]
            credit = post(session, slots, f"credit:{offset}", type="credit", customer_id=seed_id(customer),
                          amount=rng.randint(55, 185), description="Earlier counter order entered in Khata")
            balances[customer] += credit.amount

        if offset % 2 == 1:
            customer = rng.choice([name for name, balance in balances.items() if balance > 0])
            due = balances[customer]
            amount = due if repayments % 3 == 0 or due < 20 else money(due / 2)
            post(session, slots, f"repayment:{offset}", type="repayment", customer_id=seed_id(customer),
                 amount=amount, payment_method=rng.choice(("cash", "upi")))
            balances[customer] -= amount
            repayments += 1

        if offset % 3 == 0 or day.day == 1 or day == last_day:
            if day.day == 1:
                category, description, amount = "Rent", "Monthly rent for the fictional shop", 6700
            elif day == last_day:
                category, description, amount = "Packaging", "Paper sacks for counter orders", 42
            else:
                category, description, low, high = rng.choice(EXPENSES)
                amount = rng.randint(low, high)
            post(session, slots, f"expense:{offset}", type="expense", category=category,
                 description=description, amount=amount)

        if offset == 40:
            duplicate = post(session, slots, "expense:duplicate", type="expense", category="Transport",
                             description="Duplicate local delivery charge entry", amount=85)
            reverse_transaction(session, duplicate.id, Reverse(confirmed=True, reason="Charge already recorded"),
                                KEY_PREFIX + "reverse:expense", seed_at=next(slots))
