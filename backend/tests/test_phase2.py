import csv
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from io import StringIO
from threading import Barrier
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select, text
from sqlalchemy.orm import Session

from app.core.database import engine, get_read_session, get_write_session
from app.core.demo import DEMO_SHOP_ID
from app.core.seed import seed_demo, seed_id
from app.main import app
from app.models import Customer, Draft, KhataEntry, Product, Shop, StockMovement, Transaction, TransactionItem

API = "/api/v1"
CSV_EXPORT = API + "/reports/transactions.csv"
DATE = "2026-11-28"
RICE, SUGAR, TEA, RAMESH, MEERA = map(
    lambda name: str(seed_id(name)), ("rice", "sugar", "tea", "Ramesh", "Meera Joshi")
)


def line(product=RICE, quantity="1.000", price="60.00", **extra):
    return {"product_id": product, "quantity": quantity, "unit_price": price, **extra}


@skipUnless(os.getenv("AKMVV_PHASE2_TESTS") == "1", "requires the dedicated PostgreSQL verification database")
class PhaseTwoTest(TestCase):
    def setUp(self):
        self.assertEqual(engine.url.database, "akmvv_phase2_verify", "Refusing to run write tests on the main database")
        self.admin = engine.execution_options(isolation_level="AUTOCOMMIT")
        self.database = f"akmvv_p2_{uuid4().hex}"
        with self.admin.connect() as conn:
            conn.exec_driver_sql(f"CREATE DATABASE {self.database}")
        self.addCleanup(self.drop_test_database)
        self.db = create_engine(engine.url.set(database=self.database))
        self.addCleanup(self.db.dispose)
        with patch("app.core.database.engine", self.db):
            command.upgrade(Config("alembic.ini"), "head")
        with Session(self.db) as session, session.begin():
            seed_demo(session)

        def test_session():
            with Session(self.db) as session:
                yield session

        app.dependency_overrides[get_read_session] = test_session
        app.dependency_overrides[get_write_session] = test_session
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app, raise_server_exceptions=False)
        self.addCleanup(self.client.close)

    def drop_test_database(self):
        with self.admin.connect() as conn:
            conn.exec_driver_sql(f"DROP DATABASE {self.database}")

    def response(self, method, path, expected=200, data=None, key=None, headers=None):
        headers = dict(headers or {})
        if key is not None:
            headers["Idempotency-Key"] = key
        result = self.client.request(method, API + path, headers=headers, json=data)
        self.assertEqual(result.status_code, expected, result.text)
        return result.json()

    def draft(self, type, **data):
        return self.response("POST", "/drafts", 201, {"type": type, "business_date": DATE, **data})

    def confirm(self, draft, key=None, expected=200, **changes):
        return self.response(
            "POST", f"/drafts/{draft['draft_id']}/confirm", expected,
            {"confirmed": True, "version": draft["version"], **changes}, key=key or str(uuid4()),
        )

    def post(self, type, **data):
        draft = self.draft(type, **data)
        self.assertTrue(draft["can_confirm"], draft)
        return self.confirm(draft)

    def reverse(self, tx, expected=200, key=None, **changes):
        return self.response("POST", f"/transactions/{tx['transaction_id']}/reverse", expected, {
            "confirmed": True, "reason": "Incorrect entry", **changes,
        }, key=key or str(uuid4()))

    def detail(self, tx):
        return self.response("GET", f"/transactions/{tx['transaction_id']}")

    def product(self, product=RICE):
        return self.response("GET", f"/products/{product}")

    def test_csv_export_filters_order_and_accounting_columns(self):
        sale = self.post("sale", payment_method="credit", customer_id=RAMESH, items=[line(price="60.35")])
        reversal = self.reverse(sale, reason="Wrong entry")
        purchase = self.post("purchase", supplier_name='राम, "Depot"', items=[line(price="12.34")])
        with Session(self.db) as session, session.begin():
            original = session.get(Transaction, UUID(sale["transaction_id"]))
            original.created_at = datetime(2026, 11, 27, 18, 30, tzinfo=UTC)
            compensating = session.get(Transaction, UUID(reversal["transaction_id"]))
            compensating.business_date = date(2026, 11, 29)
            compensating.created_at = datetime(2026, 11, 28, 18, 30, tzinfo=UTC)
        filters = {"from": DATE, "to": "2026-11-29", "search": "Rice"}
        expected = self.client.get(API + "/transactions", params=filters).json()["items"]
        response = self.client.get(CSV_EXPORT, params=filters)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["Content-Type"], "text/csv; charset=utf-8")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertRegex(response.headers["Content-Disposition"], r'^attachment; filename="akmvv-transactions-\d{4}-\d{2}-\d{2}\.csv"$')
        self.assertTrue(response.content.startswith(b"\xef\xbb\xbf"))
        export = csv.DictReader(StringIO(response.content.decode("utf-8-sig"), newline=""))
        self.assertEqual(export.fieldnames, [
            "transaction_id", "business_date", "recorded_at_ist", "type", "customer_name", "supplier_name",
            "payment_method", "amount_inr", "status", "reversal_of", "category", "description", "reversal_reason",
        ])
        rows = list(export)
        self.assertEqual([row["transaction_id"] for row in rows], [record["id"] for record in expected])
        by_id = {row["transaction_id"]: row for row in rows}
        self.assertEqual(len(rows), 3)
        self.assertEqual(by_id[sale["transaction_id"]]["recorded_at_ist"], "2026-11-28T00:00:00+05:30")
        self.assertEqual(by_id[sale["transaction_id"]]["amount_inr"], "60.35")
        self.assertEqual(by_id[sale["transaction_id"]]["status"], "reversed")
        self.assertEqual(by_id[sale["transaction_id"]]["customer_name"], "Ramesh")
        self.assertEqual(by_id[purchase["transaction_id"]]["supplier_name"], 'राम, "Depot"')
        self.assertEqual(by_id[purchase["transaction_id"]]["customer_name"], "")
        self.assertEqual(by_id[reversal["transaction_id"]]["reversal_of"], sale["transaction_id"])
        self.assertEqual(by_id[reversal["transaction_id"]]["reversal_reason"], "Wrong entry")
        only_original = self.client.get(CSV_EXPORT, params={
            "from": DATE, "to": DATE, "type": "sale", "status": "reversed",
        })
        self.assertEqual(
            [row["transaction_id"] for row in csv.DictReader(StringIO(only_original.content.decode("utf-8-sig")))],
            [sale["transaction_id"]],
        )

    def test_csv_export_sanitizes_text_and_is_read_only_and_shop_scoped(self):
        values = ["=1+1", "+1", "-1", "@SUM(1)", "\tordinary", "\rordinary", "\nordinary",
                  ' \u200b\x01\uff1d"हिंदी, पाठ"\ncontinued', 'साफ़, "quoted"\nline']
        ids = []
        with Session(self.db) as session, session.begin():
            other = Shop(id=uuid4(), name="Other shop")
            session.add(other)
            session.flush()
            for index, value in enumerate([*values, "Other shop expense"]):
                record = Transaction(
                    id=uuid4(), shop_id=DEMO_SHOP_ID if index < len(values) else other.id,
                    type="expense", business_date=date.fromisoformat(DATE), amount=Decimal("0.07"),
                    description=value, category="\u2003@Hidden", idempotency_key=f"csv-secret-{index}",
                    request_fingerprint="a" * 64,
                )
                session.add(record)
                ids.append(str(record.id))
        before = self.counts()
        observed = []

        def observe(connection, cursor, statement, parameters, context, executemany):
            if statement.lstrip().startswith("SELECT") and "FROM transactions" in statement:
                with connection.connection.cursor() as probe:
                    probe.execute("SHOW transaction_read_only")
                    observed.append(probe.fetchone()[0])

        event.listen(self.db, "before_cursor_execute", observe)
        try:
            response = self.client.get(CSV_EXPORT, params={"type": "expense"})
        finally:
            event.remove(self.db, "before_cursor_execute", observe)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(observed, ["on"])
        self.assertEqual(self.counts(), before)
        self.assertNotIn("csv-secret", response.text)
        rows = {row["transaction_id"]: row for row in csv.DictReader(
            StringIO(response.content.decode("utf-8-sig"), newline="")
        )}
        self.assertEqual(set(rows), set(ids[:-1]))
        for index, value in enumerate(values):
            self.assertEqual(rows[ids[index]]["description"], ("'" if index < len(values) - 1 else "") + value)
            self.assertEqual(rows[ids[index]]["category"], "'\u2003@Hidden")
            self.assertEqual(rows[ids[index]]["amount_inr"], "0.07")

    def test_csv_export_empty_invalid_and_over_limit(self):
        empty = self.client.get(CSV_EXPORT, params={"search": "No such entry"})
        self.assertEqual(empty.status_code, 200)
        self.assertEqual(len(list(csv.reader(StringIO(empty.content.decode("utf-8-sig"))))), 1)
        for params in ({"from": "2000-01-02", "to": "2000-01-01"}, {"type": "invalid"}, {"from": "not-a-date"}):
            self.assertEqual(self.client.get(CSV_EXPORT, params=params).status_code, 422)
        self.post("expense", amount="1.00", category="Supplies", description="Pens")
        self.post("expense", amount="2.00", category="Supplies", description="Paper")
        with patch("app.services.history.EXPORT_ROW_LIMIT", 1):
            refused = self.client.get(CSV_EXPORT)
        self.assertEqual(refused.status_code, 422)
        self.assertEqual(refused.json()["error"]["code"], "export_too_large")
        self.assertIn("Narrow the filters", refused.json()["error"]["message"])
        self.assertNotIn("Content-Disposition", refused.headers)

    def ledger(self, customer=RAMESH):
        return self.response("GET", f"/customers/{customer}/ledger")

    def counts(self):
        with Session(self.db) as session:
            return tuple(session.scalar(select(func.count()).select_from(table)) for table in (
                Transaction, TransactionItem, StockMovement, KhataEntry,
            ))

    def assert_reconciled(self):
        with Session(self.db) as session:
            for product in session.scalars(select(Product)):
                movement = session.scalar(select(func.sum(StockMovement.quantity_delta)).where(
                    StockMovement.shop_id == product.shop_id, StockMovement.product_id == product.id,
                ))
                self.assertEqual(product.stock_qty, movement or 0)
            for entry in session.scalars(select(KhataEntry)):
                self.assertGreaterEqual(entry.balance_after, 0)

    def test_catalog_create_edit_archive_opening_stock_and_price_history(self):
        payload = {"name": "Chana", "category": "Staples", "unit": "kg", "selling_price": "50",
                   "cost_price": "22.00", "initial_stock": "3.000"}
        opened = self.response("POST", "/products", 201, payload, key="new-product")
        replay = self.response("POST", "/products", 201, payload | {"initial_stock": "3"}, key="new-product")
        self.assertEqual(opened, replay)
        self.assertEqual(opened["selling_price"], "50.00")
        product_id = opened["id"]
        customer = self.response("POST", "/customers", 201, {"name": "Historical name", "phone": "000"})
        tx = self.post("sale", payment_method="credit", customer_id=customer["id"], items=[line(product_id, price="50")])
        self.response("PATCH", f"/products/{product_id}", data={
            "name": "Updated chana", "selling_price": "75", "cost_price": None, "active": False,
        })
        self.response("PATCH", f"/customers/{customer['id']}", data={"name": "Updated name", "active": False})
        self.assertEqual(self.response("POST", "/products", 201, payload, key="new-product"), opened)
        detail = self.detail(tx)
        self.assertEqual(detail["customer_name_snapshot"], "Historical name")
        self.assertEqual(detail["items"][0]["product_name_snapshot"], "Chana")
        self.assertEqual(detail["items"][0]["unit_price"], "50.00")
        self.assertEqual(detail["items"][0]["cost_snapshot"], "22.00")
        self.assertEqual(detail["cogs"], "22.00")
        self.assertEqual(self.product(product_id)["stock_qty"], "2.000")
        self.assertEqual(self.response("GET", f"/products/{product_id}/stock-movements")["total"], 2)
        self.response("PATCH", f"/products/{product_id}", 422, {"stock_qty": "50"})
        self.response("PATCH", f"/products/{product_id}", 409, {"unit": "pcs"})
        self.response("POST", "/customers", 422, {"name": "  "})
        self.response("POST", "/products", 422, payload | {"selling_price": "0"}, key="bad-product")
        self.assert_reconciled()

    def test_mandatory_credit_sale_and_repayment(self):
        self.assertEqual([self.product(p)["stock_qty"] for p in (RICE, SUGAR, TEA)], ["25.000", "15.000", "12.000"])
        sale = self.post(
            "sale", payment_method="credit", customer_id=RAMESH, amount="180.00",
            items=[line(RICE, "2", "60"), line(SUGAR, "1", "60")],
        )
        detail = self.detail(sale)
        self.assertEqual((detail["amount"], detail["cash_received"], detail["cogs"], detail["gross_profit"]),
                         ("180.00", "0.00", "124.00", "56.00"))
        self.assertEqual(len(detail["items"]), 2)
        self.assertEqual(len(sale["stock_updates"]), 2)
        self.assertEqual(sale["balance"], "180.00")
        self.assertEqual(self.ledger(MEERA)["balance"], "250.00")
        self.assertEqual(sum(Decimal(row["balance"]) for row in self.response("GET", "/customers")["items"]),
                         Decimal("430.00"))
        repayment = self.post("repayment", payment_method="cash", customer_id=RAMESH, amount="100.00")
        receipt = self.detail(repayment)
        self.assertEqual((receipt["amount"], receipt["cash_received"], receipt["gross_profit"]), ("100.00", "100.00", None))
        self.assertEqual(repayment["stock_updates"], [])
        self.assertEqual(self.ledger()["balance"], "80.00")
        self.assertEqual(self.ledger(MEERA)["balance"], "250.00")
        self.assertEqual([row["amount_delta"] for row in self.ledger()["items"]], ["-100.00", "180.00"])
        self.assertEqual([self.product(p)["stock_qty"] for p in (RICE, SUGAR, TEA)], ["23.000", "14.000", "12.000"])
        totals = self.response("GET", "/customers")["items"]
        self.assertEqual(sorted(row["balance"] for row in totals), ["250.00", "80.00"])
        self.assertEqual(sum(Decimal(row["balance"]) for row in totals), Decimal("330.00"))
        self.assertEqual(self.response("GET", "/transactions?type=sale")["total"], 1)
        self.assertEqual(self.counts(), (4, 2, 5, 3))
        self.assert_reconciled()

    def test_cash_and_upi_sales_and_unit_conversion(self):
        cash = self.post("sale", payment_method="cash", items=[line(quantity="500", price="0.06", unit="g")])
        upi = self.post("sale", payment_method="upi", items=[line(quantity="2", price="70")])
        self.assertEqual(self.detail(cash)["cash_received"], "30.00")
        self.assertEqual(self.detail(cash)["cogs"], "20.00")
        self.assertEqual(self.detail(cash)["items"][0]["unit_snapshot"], "g")
        self.assertEqual(self.detail(upi)["upi_received"], "140.00")
        self.assertEqual(self.product()["stock_qty"], "22.500")
        self.assertEqual(self.ledger()["balance"], "0.00")
        self.assert_reconciled()

    def test_low_stock_threshold_validation_and_unit_change(self):
        def patch_threshold(value, expected=200):
            return self.response("PATCH", f"/products/{RICE}", expected, {"low_stock_threshold": value})

        self.assertIsNone(self.product()["low_stock_threshold"])
        self.assertFalse(self.product()["low_stock"])
        before = self.counts()
        for value, expected in (("24.999", False), ("25", True), ("25.001", True)):
            updated = patch_threshold(value)
            self.assertEqual(updated["low_stock"], expected)
            self.assertEqual(updated["stock_qty"], "25.000")
        for value in ("-1", "1.1111", "NaN", "100000000000", 0.5, True):
            patch_threshold(value, 422)
        self.assertFalse(patch_threshold(None)["low_stock"])
        self.assertEqual(self.counts(), before)
        payload = {"name": "Low stock test", "category": "Staples", "unit": "kg", "selling_price": "1",
                   "low_stock_threshold": "0"}
        created = self.response("POST", "/products", 201, payload, key="low-stock-create")
        self.assertEqual(created, self.response("POST", "/products", 201, payload, key="low-stock-create"))
        self.assertEqual((created["low_stock_threshold"], created["stock_qty"], created["low_stock"]), ("0.000", "0.000", True))
        path = f"/products/{created['id']}"
        before = self.counts()
        self.response("PATCH", path, 422, {"unit": "g", "low_stock_threshold": "0"})
        changed = self.response("PATCH", path, data={"unit": "g"})
        self.assertEqual((changed["unit"], changed["low_stock_threshold"], changed["low_stock"]), ("g", None, False))
        self.assertEqual(self.counts(), before)
        self.response("PATCH", f"/products/{RICE}", 409, {"unit": "g"})

    def test_low_stock_filter_and_dashboard_remain_active_and_shop_scoped(self):
        before = self.counts()
        with Session(self.db) as session, session.begin():
            shop = Shop(id=uuid4(), name="Other shop")
            session.add(shop)
            session.flush()
            other = Product(id=uuid4(), shop_id=shop.id, name="Other stock", normalized_name="other stock",
                            category="Staples", unit="kg", selling_price=Decimal("1"), low_stock_threshold=Decimal("1"))
            session.add(other)
            other_id = str(other.id)
        self.response("PATCH", f"/products/{other_id}", 404, {"low_stock_threshold": "2"})
        for product in (RICE, SUGAR):
            self.response("PATCH", f"/products/{product}", data={"low_stock_threshold": "25"})
        self.response("PATCH", f"/products/{SUGAR}", data={"active": False})
        self.assertFalse(self.product(SUGAR)["low_stock"])
        items = self.response("GET", "/products?low_stock=true&search=rice")["items"]
        self.assertEqual([item["id"] for item in items], [RICE])
        self.assertEqual(self.response("GET", "/products?low_stock=true&search=sugar")["total"], 0)
        self.assertEqual(self.response("GET", "/dashboard")["low_stock_count"], 1)
        self.assertEqual(self.counts(), before)

    def test_low_stock_follows_confirmed_stock_and_reversal_only(self):
        self.response("PATCH", f"/products/{RICE}", data={"low_stock_threshold": "24.000"})
        sale = self.draft("sale", payment_method="credit", customer_id=RAMESH, items=[line(quantity="2")])
        self.assertFalse(self.product()["low_stock"])
        self.confirm(sale)
        self.assertEqual((self.product()["stock_qty"], self.product()["low_stock"]), ("23.000", True))
        self.post("repayment", customer_id=RAMESH, payment_method="cash", amount="100")
        self.post("expense", amount="10", category="Test supplies", description="Paper labels")
        self.assertEqual((self.product()["stock_qty"], self.product()["low_stock"]), ("23.000", True))
        purchase = self.post("purchase", items=[line(quantity="2")])
        self.assertEqual((self.product()["stock_qty"], self.product()["low_stock"]), ("25.000", False))
        self.reverse(purchase)
        self.assertTrue(self.product()["low_stock"])
        self.response("POST", f"/products/{RICE}/adjustments", data={"confirmed": True, "quantity_delta": "1",
                      "reason": "Stocktake"}, key="low-stock-adjustment")
        self.assertEqual((self.product()["stock_qty"], self.product()["low_stock"]), ("24.000", True))

    def test_purchases_weighted_average_and_valuation_reversal(self):
        first = self.post("purchase", supplier_name="Sample supplier", items=[line(quantity="5", price="70")])
        self.assertEqual(self.product()["cost_price"], "45.00")
        self.assertEqual(self.product()["stock_qty"], "30.000")
        rec = self.detail(first)
        self.assertEqual((rec["supplier_name"], rec["cash_received"], rec["cogs"]), ("Sample supplier", "0.00", None))
        second = self.post("purchase", items=[line(quantity="2", price="60"), line(SUGAR, "5", "60")])
        self.assertEqual((self.product()["cost_price"], self.product(SUGAR)["cost_price"]), ("45.94", "48.00"))
        self.assertEqual(self.reverse(first, 409)["error"]["code"], "reversal_blocked")
        self.reverse(second)
        self.assertEqual((self.product()["cost_price"], self.product(SUGAR)["cost_price"]), ("45.00", "44.00"))
        self.assertEqual((self.product()["stock_qty"], self.product(SUGAR)["stock_qty"]), ("30.000", "15.000"))
        self.assert_reconciled()

    def test_expense_and_history_filter_date_status_search_and_paging(self):
        expense = self.post("expense", amount="150.01", category="Transport", description="Delivery cart")
        self.assertEqual(self.detail(expense)["items"], [])
        self.assertEqual(self.product()["stock_qty"], "25.000")
        self.assertEqual(self.ledger(MEERA)["balance"], "250.00")
        page = self.response("GET", f"/transactions?from={DATE}&to={DATE}&search=delivery&type=expense&limit=1")
        self.assertEqual((page["total"], page["items"][0]["id"]), (1, expense["transaction_id"]))
        self.assertEqual(self.response("GET", "/transactions?type=expense&offset=1")["items"], [])
        self.reverse(expense)
        self.assertEqual(self.response("GET", "/transactions?status=reversed")["total"], 1)
        self.response("GET", "/transactions?from=2026-12-01&to=2026-11-01", 422)

    def test_standalone_credit_partial_and_full_repayments(self):
        self.post("credit", customer_id=RAMESH, amount="125")
        self.assertEqual(self.post("repayment", customer_id=RAMESH, amount="25", payment_method="upi")["balance"], "100.00")
        self.assertEqual(self.post("repayment", customer_id=RAMESH, amount="100", payment_method="cash")["balance"], "0.00")
        excess = self.draft("repayment", customer_id=RAMESH, amount="0.01", payment_method="cash")
        self.assertEqual(self.confirm(excess, expected=409)["error"]["code"], "overpayment")
        self.assertEqual(self.response("GET", "/transactions?type=sale")["total"], 0)
        self.assertEqual(self.product()["stock_qty"], "25.000")
        self.assertEqual(self.ledger()["total"], 3)

    def test_stock_adjustments_reason_replay_and_rollback(self):
        path = f"/products/{RICE}/adjustments"
        data = {"confirmed": True, "quantity_delta": "2", "reason": "Count correction"}
        posted = self.response("POST", path, data=data, key="adjust")
        self.assertEqual(self.response("POST", path, data=data | {"quantity_delta": "2.000"}, key="adjust"), posted)
        self.assertEqual(self.response("POST", path, 409, data | {"reason": "Different reason"}, key="adjust")
                         ["error"]["code"], "idempotency_conflict")
        self.response("POST", path, data=data | {"quantity_delta": "-2.500"}, key="adjust-negative")
        self.response("POST", path, 422, data | {"reason": " "}, key="invalid")
        before = self.counts()
        self.response("POST", path, 409, data | {"quantity_delta": "-100"}, key="too-much")
        self.assertEqual(self.counts(), before)
        self.assertEqual(self.product()["stock_qty"], "24.500")
        move = self.response("GET", f"/products/{RICE}/stock-movements")["items"][0]
        self.assertEqual((move["reason"], move["quantity_before"], move["quantity_after"]),
                         ("Count correction", "27.000", "24.500"))
        self.assert_reconciled()

    def test_reversal_compensates_and_blocks_repaid_credit_and_duplicates(self):
        sale = self.post("sale", payment_method="credit", customer_id=RAMESH, items=[line()])
        repayment = self.post("repayment", payment_method="cash", customer_id=RAMESH, amount="40")
        self.assertEqual(self.reverse(sale, 409)["error"]["code"], "reversal_blocked")
        self.assertEqual(self.reverse(repayment)["balance"], "60.00")
        self.reverse(sale, 422, reason=" ")
        reversal = self.reverse(sale, key="reverse-sale")
        self.assertEqual(self.reverse(sale, key="reverse-sale"), reversal)
        self.assertEqual(self.reverse(sale, 409)["error"]["code"], "already_reversed")
        self.assertEqual(self.reverse(reversal, 409)["error"]["code"], "already_reversed")
        original, compensation = self.detail(sale), self.detail(reversal)
        self.assertEqual(original["status"], "reversed")
        self.assertEqual(original["reversal_id"], reversal["transaction_id"])
        self.assertEqual(compensation["reversal_of"], sale["transaction_id"])
        self.assertEqual(compensation["reversal_reason"], "Incorrect entry")
        self.assertEqual(compensation["cash_received"], "0.00")
        self.assertEqual(self.product()["stock_qty"], "25.000")
        self.assertEqual(self.ledger()["balance"], "0.00")
        self.assert_reconciled()

    def test_validation_quantity_price_units_totals_and_unknown_cost(self):
        self.response("POST", "/drafts", 422, {"type": "sale", "items": [line(quantity="0")]})
        self.response("POST", "/drafts", 422, {"type": "sale", "items": [line(price=2.25)]})
        self.response("POST", "/drafts", 422, {"type": "expense", "amount": "2.001"})
        self.response("POST", "/drafts", 422, {"type": "expense", "business_date": "2026-02-30"})
        self.confirm(self.draft("sale", payment_method="cash", items=[line(unit="pack")]), expected=422)
        self.confirm(self.draft("sale", payment_method="credit", items=[line()]), expected=422)
        self.confirm(self.draft("sale", payment_method="cash", items=[line(quantity="30")]), expected=409)
        mismatch = self.draft("sale", payment_method="cash", items=[line()], amount="59")
        self.assertEqual(mismatch["calculated_total"], "60.00")
        self.assertFalse(mismatch["can_confirm"])
        self.confirm(mismatch, expected=422)
        self.response("PATCH", f"/products/{RICE}", data={"cost_price": None})
        purchase = self.post("purchase", items=[line(price="40")])
        self.assertIsNone(self.product()["cost_price"])
        self.assertIsNone(self.detail(purchase)["cogs"])
        sale = self.post("sale", payment_method="cash", items=[line(quantity="0.125", price="0.04")])
        self.assertEqual(self.detail(sale)["amount"], "0.01")
        self.assertIsNone(self.detail(sale)["gross_profit"])

    def test_draft_review_version_session_cancel_expiry_and_safe_retry(self):
        draft = self.draft("credit", customer_id=RAMESH)
        self.assertIn("amount", draft["missing_fields"])
        with TestClient(app) as other:
            self.assertEqual(other.get(f"{API}/drafts/{draft['draft_id']}").status_code, 404)
        path = f"/drafts/{draft['draft_id']}"
        self.assertEqual(self.response("GET", path)["version"], 1)
        edited = self.response("PATCH", path, data={"version": 1, "amount": "150"})
        self.assertEqual(edited["version"], 2)
        self.confirm(draft, expected=409)
        self.confirm(edited, expected=400, confirmed=False)
        self.confirm(edited, expected=422, confirmed="true")
        self.assertEqual(self.ledger()["balance"], "0.00")
        committed = self.confirm(edited, key="credit-retry")
        self.post("repayment", customer_id=RAMESH, amount="100", payment_method="cash")
        self.assertEqual(self.confirm(edited, key="credit-retry"), committed)
        self.assertEqual(committed["balance"], "150.00")
        self.confirm(edited, key="credit-retry", expected=409, version=1)
        self.confirm(edited, key="different-confirm-key", expected=409)
        cancelled = self.draft("credit", customer_id=RAMESH, amount="50")
        self.response("POST", f"/drafts/{cancelled['draft_id']}/cancel")
        self.confirm(cancelled, expected=409)
        expired = self.draft("credit", customer_id=RAMESH, amount="30")
        now = datetime.now(UTC)
        with Session(self.db) as session, session.begin():
            row = session.get(Draft, UUID(expired["draft_id"]))
            row.created_at = now - timedelta(hours=2)
            row.expires_at = now - timedelta(hours=1)
        self.assertEqual(self.response("GET", f"/drafts/{expired['draft_id']}")["status"], "expired")
        self.confirm(expired, expected=409)
        self.assertEqual(self.ledger()["balance"], "50.00")

    def test_origin_and_cross_shop_references(self):
        self.response("POST", "/drafts", 403, {"type": "expense"}, headers={"Origin": "https://other.example"})
        self.response("POST", "/drafts", 201, {"type": "expense"}, headers={"Origin": "http://testserver"})
        with Session(self.db) as session, session.begin():
            shop, product, customer = uuid4(), uuid4(), uuid4()
            session.add(Shop(id=shop, name="Other shop"))
            session.flush()
            session.add_all([
                Product(id=product, shop_id=shop, name="Other", normalized_name="other", category="Test",
                        selling_price=1, unit="kg"),
                Customer(id=customer, shop_id=shop, name="Other", normalized_name="other"),
            ])
        self.confirm(self.draft("sale", payment_method="cash", items=[line(str(product))]), expected=404)
        self.confirm(self.draft("credit", customer_id=str(customer), amount="10"), expected=404)
        self.response("PATCH", f"/customers/{customer}", 404, {"name": "Blocked"})
        self.response("PATCH", f"/products/{product}", 404, {"name": "Blocked"})

    def test_full_rollback_when_ledger_write_fails_and_retry_is_safe(self):
        draft = self.draft("sale", payment_method="credit", customer_id=RAMESH, items=[line()])
        before = self.counts()
        with patch("app.services.posting.add_ledger", side_effect=RuntimeError("Injected write failure")):
            failed = self.client.post(f"{API}/drafts/{draft['draft_id']}/confirm",
                                      json={"confirmed": True, "version": draft["version"]},
                                      headers={"Idempotency-Key": "rollback-key"})
        self.assertEqual(failed.status_code, 500)
        self.assertEqual(self.counts(), before)
        self.assertEqual(self.product()["stock_qty"], "25.000")
        self.assertEqual(self.ledger()["balance"], "0.00")
        self.confirm(draft, key="rollback-key")
        self.assertEqual(self.product()["stock_qty"], "24.000")
        self.assertEqual(self.ledger()["balance"], "60.00")

    def parallel_confirm(self, *requests):
        barrier = Barrier(len(requests), timeout=10)
        cookies = dict(self.client.cookies)

        def execute(request):
            draft, key = request
            with TestClient(app, cookies=cookies) as client:
                barrier.wait()
                result = client.post(f"{API}/drafts/{draft['draft_id']}/confirm",
                                     json={"confirmed": True, "version": draft["version"]},
                                     headers={"Idempotency-Key": key})
                return result.status_code, result.json()

        with ThreadPoolExecutor(max_workers=len(requests)) as workers:
            return list(workers.map(execute, requests))

    def test_concurrent_duplicate_key_posts_once(self):
        draft = self.draft("sale", payment_method="cash", items=[line()])
        first, second = self.parallel_confirm((draft, "same"), (draft, "same"))
        self.assertEqual(first, second)
        self.assertEqual(first[0], 200)
        self.assertEqual(self.product()["stock_qty"], "24.000")
        self.assertEqual(self.response("GET", "/transactions?type=sale")["total"], 1)

    def test_concurrent_deductions_and_repayments_cannot_overspend(self):
        one = self.draft("sale", payment_method="cash", items=[line(quantity="20")])
        two = self.draft("sale", payment_method="cash", items=[line(quantity="20")])
        results = sorted(self.parallel_confirm((one, "one"), (two, "two")), key=lambda pair: pair[0])
        self.assertEqual([status for status, _ in results], [200, 409])
        self.assertEqual(results[1][1]["error"]["code"], "insufficient_stock")
        self.assertEqual(self.product()["stock_qty"], "5.000")
        one = self.draft("repayment", customer_id=MEERA, amount="200", payment_method="upi")
        two = self.draft("repayment", customer_id=MEERA, amount="200", payment_method="cash")
        results = sorted(self.parallel_confirm((one, "three"), (two, "four")), key=lambda pair: pair[0])
        self.assertEqual([status for status, _ in results], [200, 409])
        self.assertEqual(results[1][1]["error"]["code"], "overpayment")
        self.assertEqual(self.ledger(MEERA)["balance"], "50.00")
        self.assert_reconciled()

    def test_dashboard_uses_persisted_cost_and_excludes_reversed_effects(self):
        path = f"/dashboard?from={DATE}&to={DATE}"
        sale = self.post("sale", payment_method="credit", customer_id=RAMESH, amount="180",
                         items=[line(RICE, "2", "60"), line(SUGAR)])
        payment = self.post("repayment", customer_id=RAMESH, amount="100", payment_method="cash")
        self.post("expense", amount="5", category="Transport", description="Cart")
        self.response("PATCH", f"/products/{RICE}", data={"cost_price": "900"})
        actual = self.response("GET", path)
        self.assertEqual((actual["sales_revenue"], actual["credit_sales"], actual["cash_sales"]), ("180.00", "180.00", "0.00"))
        self.assertEqual((actual["cash_received"], actual["repayments"], actual["outstanding_dues"]), ("100.00", "100.00", "330.00"))
        self.assertEqual((actual["cogs"], actual["gross_profit"], actual["estimated_profit"]), ("124.00", "56.00", "51.00"))
        self.assertEqual(actual["daily_series"][-1], {"business_date": DATE, "sales_revenue": "180.00"})
        self.response("PATCH", f"/products/{RICE}", data={"cost_price": "40"})
        self.reverse(payment)
        self.reverse(sale)
        actual = self.response("GET", path)
        self.assertEqual((actual["sales_revenue"], actual["cash_received"], actual["cogs"], actual["gross_profit"]),
                         ("0.00", "0.00", "0.00", "0.00"))
        self.assertEqual(actual["outstanding_dues"], "250.00")
        self.assertEqual(actual["estimated_profit"], "-5.00")
        self.assertEqual(self.detail(sale)["cogs"], "124.00")

    def test_dashboard_unknown_cost_purchases_and_profile(self):
        self.response("PATCH", "/shop", data={"name": "Edited demo shop", "phone": "123"})
        self.assertEqual(self.response("GET", "/shop")["name"], "Edited demo shop")
        self.response("PATCH", "/shop", 422, {"timezone": "UTC"})
        self.response("PATCH", f"/products/{RICE}", data={"cost_price": None})
        self.post("purchase", items=[line(SUGAR, "1", "60")])
        self.post("sale", payment_method="upi", items=[line(RICE)])
        actual = self.response("GET", f"/dashboard?from={DATE}&to={DATE}")
        self.assertEqual((actual["purchases"], actual["sales_revenue"], actual["upi_received"]), ("60.00", "60.00", "60.00"))
        self.assertIsNone(actual["cogs"])
        self.assertIsNone(actual["estimated_profit"])
        self.response("GET", "/dashboard?from=2026-12-01&to=2026-11-01", 422)


class DocumentationTest(TestCase):
    def test_docs_and_openapi_paths(self):
        with TestClient(app) as client:
            for path in ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"):
                self.assertEqual(client.get(API + path).status_code, 200)
            schema = client.get(API + "/openapi.json").json()
            self.assertIn("post", schema["paths"][API + "/drafts/{draft_id}/confirm"])
            self.assertIn("get", schema["paths"][API + "/transactions"])
