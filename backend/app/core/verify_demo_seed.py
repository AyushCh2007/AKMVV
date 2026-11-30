"""Read-only acceptance checks for a freshly initialized rich demo database."""

import csv
import json
from collections import Counter
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from io import StringIO

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, selectinload

from app.core.database import engine
from app.core.demo import DEMO_SHOP_ID, seed_id
from app.core.rich_demo import CATALOG, CUSTOMERS, DAYS, DEMO_STOCK, KEY_PREFIX, LOW_STEPS, SUPPLIERS
from app.core.seed import seed_rich_demo
from app.models import Customer, Draft, Product, Shop, Transaction
from app.schemas.voice import VoiceQuery
from app.services.dashboard import read_dashboard
from app.services.history import EXPORT_COLUMNS, export_transactions, list_transactions
from app.services.posting import KOLKATA
from app.services.voice import answer_query
from app.voice.parser import parse, parse_repayment_follow_up

ZERO = Decimal("0.00")
PAISE = Decimal("0.01")


def check(condition: object, detail: str) -> None:
    if not condition:
        raise ValueError(detail)


def paise(amount: Decimal) -> Decimal:
    return amount.quantize(PAISE, rounding=ROUND_HALF_UP)


def verify_postings(
    rows: list[Transaction], products: list[Product], customers: list[Customer], now: datetime,
) -> dict:
    catalog = {product.id: product for product in products}
    people = {customer.id: customer for customer in customers}
    by_id = {row.id: row for row in rows}
    stock = dict.fromkeys(catalog, ZERO)
    valuation: dict = {}
    balances = dict.fromkeys(people, ZERO)
    ledger_counts: Counter = Counter()
    types = Counter()
    tally = Counter()
    reversals = set()
    check(len({row.idempotency_key for row in rows}) == len(rows), "Duplicate transaction keys")
    check(len({row.created_at for row in rows}) == len(rows), "Historical postings must have a strict order")

    for row in rows:
        check(row.idempotency_key.startswith(KEY_PREFIX), f"Unexpected transaction {row.id}")
        check(row.created_at <= now and row.created_at.astimezone(KOLKATA).date() == row.business_date,
              f"Incorrect historical timestamp for {row.id}")
        check(row.type in {"sale", "purchase", "expense", "credit", "repayment", "adjustment"}, f"Unknown type {row.type}")
        check(row.status in {"posted", "reversed"}, f"Unknown status {row.status}")
        original = by_id[row.reversal_of] if row.reversal_of else None
        if original is None:
            types[row.type] += 1
        else:
            check(row.reversal_of not in reversals and original.reversal_of is None and original.status == "reversed"
                  and row.status == "posted" and row.reversal_reason and original.created_at < row.created_at
                  and (row.type, row.amount, row.customer_id, row.payment_method) ==
                  (original.type, original.amount, original.customer_id, original.payment_method),
                  f"Invalid reversal for {original.id}")
            reversals.add(original.id)

        if row.customer_id is not None:
            check(people[row.customer_id].name == row.customer_name_snapshot, f"Incorrect customer reference in {row.id}")
        line_totals = {}
        quantities = {}
        for item in row.items:
            product = catalog[item.product_id]
            check(item.product_id not in quantities and item.shop_id == DEMO_SHOP_ID and item.created_at == row.created_at
                  and item.unit_snapshot == product.unit and item.product_name_snapshot == product.name
                  and item.quantity > 0 and item.unit_price > 0 and item.line_total == paise(item.quantity * item.unit_price),
                  f"Invalid item {item.id}")
            line_totals[item.product_id] = item.line_total
            quantities[item.product_id] = item.quantity
            if original:
                check(any(item.product_id == prior.product_id and item.quantity == prior.quantity
                          and item.unit_price == prior.unit_price and item.cost_snapshot == prior.cost_snapshot
                          for prior in original.items), f"Reversal item does not match the original {item.id}")
        if row.type in {"sale", "purchase"}:
            check(line_totals and row.amount == sum(line_totals.values(), ZERO), f"Invalid transaction total {row.id}")
            check(set(quantities) == {mov.product_id for mov in row.movements}, f"Mismatched stock items for {row.id}")
        else:
            check(not row.items, f"Unexpected line items in {row.type}")
        if row.type == "purchase":
            check(row.supplier_name in SUPPLIERS and row.payment_method is None, f"Invalid purchase fields for {row.id}")
        if row.type == "expense":
            check(row.category and row.description, f"Missing expense details for {row.id}")

        if row.type == "adjustment":
            check(row.amount == 0 and {mov.product_id for mov in row.movements} == set(stock), "Incomplete opening stock")
        elif row.type not in {"sale", "purchase"}:
            check(not row.movements, f"Unexpected stock changes in {row.type}")
        if original is not None:
            check(len(row.items) == len(original.items) and len(row.movements) == len(original.movements),
                  f"Incomplete compensating entries for {original.id}")

        for movement in row.movements:
            pid = movement.product_id
            before = stock[pid]
            after = before + movement.quantity_delta
            check(movement.shop_id == DEMO_SHOP_ID and movement.created_at == row.created_at
                  and before == movement.quantity_before and after == movement.quantity_after >= 0,
                  f"Broken stock audit chain for {catalog[pid].name}")
            prior_cost = movement.cost_snapshot
            check(prior_cost is not None and prior_cost >= 0, f"Missing inventory valuation for {catalog[pid].name}")
            if row.type == "adjustment":
                check(movement.reason == "opening_stock" and pid not in valuation, f"Repeated opening for {catalog[pid].name}")
                valuation[pid] = prior_cost
            else:
                delta = -quantities[pid] if row.type == "sale" else quantities[pid]
                check(movement.quantity_delta == (-delta if original else delta) and prior_cost == valuation[pid],
                      f"Stock movement or valuation mismatch for {row.id}")
                if row.type == "purchase":
                    valuation[pid] = paise((before * prior_cost + line_totals[pid]) / after)
            stock[pid] = after

        ledger_delta = row.amount if row.type == "credit" or row.payment_method == "credit" else (
            -row.amount if row.type == "repayment" else ZERO
        )
        if ledger_delta:
            if original:
                ledger_delta = -ledger_delta
            check(row.customer_id in people and len(row.khata_entries) == 1, f"Missing ledger entry for {row.id}")
            entry = row.khata_entries[0]
            after = balances[entry.customer_id] + ledger_delta
            check(entry.shop_id == DEMO_SHOP_ID and entry.created_at == row.created_at
                  and entry.customer_id == row.customer_id and entry.amount_delta == ledger_delta
                  and entry.balance_after == after >= 0, f"Broken ledger audit chain for {row.id}")
            balances[entry.customer_id] = after
            ledger_counts[entry.customer_id] += 1
            if row.type == "repayment":
                check(row.payment_method in {"cash", "upi"}, f"Invalid repayment payment {row.id}")
                tally["full_repayments" if after == 0 else "partial_repayments"] += 1
        else:
            check(not row.khata_entries, f"Unexpected ledger entries in {row.type}")

        tally["items"] += len(row.items)
        tally["movements"] += len(row.movements)
        tally["ledger_entries"] += len(row.khata_entries)
        if row.type == "sale" and not original:
            tally[f"{row.payment_method}_sales"] += 1

    check(reversals == {row.id for row in rows if row.status == "reversed"} and len(reversals) == 2, "Unpaired reversals")
    check(types == {"sale": 304, "purchase": 45, "repayment": 45, "credit": 4, "adjustment": 1, "expense": types["expense"]}
          and 25 <= types["expense"] <= 40 and tally["credit_sales"] == 60
          and tally["full_repayments"] and tally["partial_repayments"], "Unexpected transaction or payment mix")
    check(all((product.stock_qty, product.cost_price) == (stock[product.id], valuation[product.id]) for product in products),
          "Current inventory does not match audited stock and cost")
    low_stock = {product.name for product in products
                 if product.low_stock_threshold is not None and product.stock_qty <= product.low_stock_threshold}
    out_of_stock = {product.name for product in products if product.stock_qty == 0}
    check(low_stock == set(LOW_STEPS) and out_of_stock == {name for name, steps in LOW_STEPS.items() if steps == 0},
          "Unexpected low-stock and out-of-stock mix")
    for name, expected in DEMO_STOCK.items():
        product = catalog[seed_id(name.casefold())]
        check((product.stock_qty, product.low_stock_threshold) == expected, f"Unexpected starting stock for {name}")
    check(balances[seed_id("Ramesh")] == ZERO and balances[seed_id("Meera Joshi")] == 250, "Incorrect demo balances")
    check(any(count >= 2 and balances[customer] == 0 for customer, count in ledger_counts.items()), "No settled customer examples")
    return {
        "originals": dict(types), "compensations": len(reversals), **tally,
        "low_stock": sorted(low_stock), "out_of_stock": sorted(out_of_stock),
        "customers_with_dues": sum(balance > 0 for balance in balances.values()), "dues": sum(balances.values(), ZERO),
    }


def verify_dashboard(session: Session, rows: list[Transaction], start, end, audit: dict) -> dict:
    posted = [row for row in rows if row.status == "posted" and row.reversal_of is None and start <= row.business_date <= end]
    sales = [row for row in posted if row.type == "sale"]
    repayments = [row for row in posted if row.type == "repayment"]
    revenue = sum((row.amount for row in sales), ZERO)
    expenses = sum((row.amount for row in posted if row.type == "expense"), ZERO)
    purchases = sum((row.amount for row in posted if row.type == "purchase"), ZERO)
    cogs = sum((paise(-mov.quantity_delta * mov.cost_snapshot) for row in sales for mov in row.movements), ZERO)
    dashboard = read_dashboard(session, start, end)
    check(
        (dashboard.sales_revenue, dashboard.expenses, dashboard.purchases, dashboard.cogs, dashboard.gross_profit,
         dashboard.estimated_profit, dashboard.outstanding_dues, dashboard.low_stock_count)
        == (revenue, expenses, purchases, cogs, revenue - cogs, revenue - cogs - expenses, audit["dues"], len(audit["low_stock"])),
        f"Dashboard values disagree with History for {start} through {end}",
    )
    for method in ("cash", "upi", "credit"):
        check(getattr(dashboard, f"{method}_sales") == sum((row.amount for row in sales if row.payment_method == method), ZERO),
              f"Incorrect {method} sales total")
        if method != "credit":
            received = sum((row.amount for row in sales + repayments if row.payment_method == method), ZERO)
            check(getattr(dashboard, f"{method}_received") == received, f"Incorrect {method} receipt total")
    check(dashboard.repayments == sum((row.amount for row in repayments), ZERO), "Incorrect dashboard repayments")
    for bucket in dashboard.daily_series:
        check(bucket.sales_revenue == sum((row.amount for row in rows if row.type == "sale"
              and row.status == "posted" and not row.reversal_of and row.business_date == bucket.business_date), ZERO),
              f"Incorrect daily series for {bucket.business_date}")
    check([row.id for row in dashboard.recent_transactions] == [row.id for row in rows[-5:][::-1]], "Incorrect recent records")
    return {key: getattr(dashboard, key) for key in (
        "sales_revenue", "expenses", "purchases", "cogs", "gross_profit", "estimated_profit", "outstanding_dues",
    )}


def verify_csv(session: Session, rows: list[Transaction], start, end) -> dict[str, int]:
    newest = sorted(rows, key=lambda row: (row.business_date, row.created_at, row.id), reverse=True)
    filters = (
        ("complete", (None, None, None, None, ""), newest),
        ("recent_sales", ("sale", "posted", end - timedelta(days=6), end, ""),
         [row for row in newest if row.type == "sale" and row.status == "posted" and end - timedelta(days=6) <= row.business_date <= end]),
        ("customer_credit", ("credit", None, start, end, "Meera Joshi"),
         [row for row in newest if row.type == "credit" and row.customer_name_snapshot == "Meera Joshi"]),
        ("reversed", (None, "reversed", None, None, ""), [row for row in newest if row.status == "reversed"]),
        ("empty", (None, None, None, None, "no_matching_fixture_record"), []),
    )
    counts = {}
    for label, params, expected in filters:
        data = export_transactions(session, *params)
        report = csv.DictReader(StringIO(data.decode("utf-8-sig"), newline=""))
        exported = list(report)
        check(tuple(report.fieldnames or ()) == EXPORT_COLUMNS and data.startswith(b"\xef\xbb\xbf")
              and len(exported) == len(expected), f"Incorrect size or header in {label} CSV")
        for actual, row in zip(exported, expected, strict=True):
            check(list(actual.values()) == [
                str(row.id), row.business_date.isoformat(), row.created_at.astimezone(KOLKATA).isoformat(), row.type,
                row.customer_name_snapshot or "", row.supplier_name or "", row.payment_method or "", f"{row.amount:.2f}",
                row.status, str(row.reversal_of or ""), row.category or "", row.description or "", row.reversal_reason or "",
            ], f"Incorrect CSV export for {row.id}")
        page = list_transactions(session, *params, 25, 0)
        check(page.total == len(expected) and [row.id for row in page.items] == [row.id for row in expected[:25]],
              f"History disagrees with export for {label}")
        counts[label] = len(exported)
    return counts


def verify_voice(session: Session, products: list[Product], customers: list[Customer]) -> None:
    questions = (
        ("How much rice is left?", "Rice", Decimal(25)),
        ("कितनी चीनी बची हुई हैं", "Sugar", Decimal(15)),
        ("Kitna chawal bacha hai", "Rice", Decimal(25)),
        ("कितना आटा बचा है", "Whole Wheat Atta", next(p.stock_qty for p in products if p.name == "Whole Wheat Atta")),
        ("How much does Ramesh owe?", "Ramesh", ZERO),
        ("मीरा जोशी का कितना उधार बाकी है", "Meera Joshi", Decimal(250)),
    )
    for transcript, name, expected in questions:
        answer = answer_query(session, VoiceQuery(transcript=transcript))
        check(answer.status == "answered" and answer.entity.name == name
              and (answer.quantity if answer.kind == "stock" else answer.balance) == expected,
              f"Unexpected demo query answer for {name}")
    typo = "How much rcie is left?"
    clarifications = answer_query(session, VoiceQuery(transcript=typo))
    check(clarifications.status == "clarification" and any(candidate.name == "Rice" for candidate in clarifications.issue.candidates),
          "Fuzzy demo query must offer an explicit choice")
    selected = answer_query(session, VoiceQuery(transcript=typo, candidate_id=seed_id("rice")))
    check(selected.status == "answered" and selected.entity.name == "Rice", "Fuzzy choice did not resolve to Rice")
    for command in (
        "Sold 2 kg of rice to Ramesh for 120 rupees on credit",
        "रमेश को 2 किलो चावल उधार दिया कुल 120 रुपये",
        "Ramesh ko 2 kilo chawal aur 1 kilo chini diya total 180 rupaye udhaar mein",
    ):
        draft, context = parse(command, products, customers)
        check(draft.type == "sale" and draft.customer_id == seed_id("Ramesh") and draft.payment_method == "credit"
              and draft.items and draft.items[0].product_id == seed_id("rice") and not context.issues, "Unresolved demo sale")
    draft, _ = parse_repayment_follow_up("Usne abhi 100 rupaye diye", seed_id("Ramesh"))
    check(draft.type == "repayment" and draft.amount == 100 and draft.customer_id == seed_id("Ramesh"),
          "Incorrect contextual repayment draft")


def main() -> None:
    with Session(engine) as session, session.begin():
        session.execute(text("SET TRANSACTION READ ONLY"))
        shop = session.get(Shop, DEMO_SHOP_ID)
        check(shop and not shop.phone and not shop.address and session.scalar(select(func.count()).select_from(Shop)) == 1,
              "Expected one fictional shop with blank contact fields")
        products = list(session.scalars(select(Product).where(Product.shop_id == DEMO_SHOP_ID)))
        customers = list(session.scalars(select(Customer).where(Customer.shop_id == DEMO_SHOP_ID)))
        check(len(products) == 72 and {product.category for product in products} == set(CATALOG), "Unexpected catalog size")
        check(len(customers) == len(CUSTOMERS) and {customer.name for customer in customers} == set(CUSTOMERS)
              and all(not customer.phone and not customer.address for customer in customers), "Unexpected identities or contact data")
        check(not session.scalar(select(func.count()).select_from(Draft)), "A fresh demo should contain no drafts")
        rows = list(session.scalars(select(Transaction).where(Transaction.shop_id == DEMO_SHOP_ID).options(
            selectinload(Transaction.items), selectinload(Transaction.movements), selectinload(Transaction.khata_entries),
        ).order_by(Transaction.created_at)))
        check(rows, "The database has no rich demo records")
        start, end = rows[0].business_date, rows[-1].business_date
        check({row.business_date for row in rows} == {start + timedelta(days=offset) for offset in range(DAYS)},
              "The seed must span 90 consecutive business dates")
        audit = verify_postings(rows, products, customers, datetime.now(KOLKATA))
        period = verify_dashboard(session, rows, start, end, audit)
        reference_day = verify_dashboard(session, rows, end, end, audit)
        exports = verify_csv(session, rows, start, end)
        verify_voice(session, products, customers)
        check(not seed_rich_demo(session), "Repeated initialization must preserve the existing shop")
        print(json.dumps({
            "products": len(products), "categories": list(CATALOG), "customers": len(customers),
            "transactions": len(rows), "dates": [start, end], **audit,
            "dashboard_period": period, "dashboard_reference_day": reference_day, "csv_rows": exports,
        }, indent=2, default=str, ensure_ascii=False))


if __name__ == "__main__":
    main()
