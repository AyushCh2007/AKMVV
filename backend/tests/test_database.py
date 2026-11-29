import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest import TestCase, skipUnless
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import func, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import engine, get_read_session
from app.core.demo import DEMO_SHOP_ID
from app.core.seed import SEED_TIME, seed_demo, seed_id
from app.main import app
from app.models import Customer, Draft, KhataEntry, Product, Shop, StockMovement, Transaction, TransactionItem

OTHER_SHOP = seed_id("test-other-shop")
OTHER_PRODUCT = seed_id("test-other-product")
OTHER_CUSTOMER = seed_id("test-other-customer")
OTHER_TRANSACTION = seed_id("test-other-transaction")


@skipUnless(os.getenv("AKMVV_INTEGRATION_TESTS") == "1", "requires the isolated PostgreSQL verification database")
class DatabaseTest(TestCase):
    def setUp(self) -> None:
        connection = engine.connect()
        self.addCleanup(connection.close)
        transaction = connection.begin()
        self.addCleanup(transaction.rollback)
        self.session = Session(bind=connection, join_transaction_mode="create_savepoint")
        self.addCleanup(self.session.close)

        def test_read_session():
            with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
                yield session

        app.dependency_overrides[get_read_session] = test_read_session
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def add_other_shop(self) -> None:
        self.session.execute(insert(Shop).values(id=OTHER_SHOP, name="Other fictional shop"))
        self.session.execute(insert(Product).values(
            id=OTHER_PRODUCT, shop_id=OTHER_SHOP, name="Other rice", normalized_name="other rice",
            category="Staples", unit="kg", selling_price=Decimal("4.00"),
        ))
        self.session.execute(insert(Customer).values(
            id=OTHER_CUSTOMER, shop_id=OTHER_SHOP, name="Other customer", normalized_name="other customer",
        ))
        self.session.execute(insert(Transaction).values(
            id=OTHER_TRANSACTION, shop_id=OTHER_SHOP, type="adjustment", business_date=SEED_TIME.date(),
            amount=Decimal("0.00"), idempotency_key="seed:opening-stock", request_fingerprint="a" * 64,
        ))

    def assert_rejected(self, model, values: dict, constraint: str | tuple[str, ...]) -> None:
        with self.assertRaises(IntegrityError) as rejection:
            with self.session.begin_nested():
                self.session.execute(insert(model).values(**values))
        allowed = (constraint,) if isinstance(constraint, str) else constraint
        self.assertIn(rejection.exception.orig.diag.constraint_name, allowed)

    def transaction_values(self, **changes) -> dict:
        return {
            "shop_id": DEMO_SHOP_ID, "type": "expense", "business_date": SEED_TIME.date(),
            "amount": Decimal("10.00"), "idempotency_key": str(uuid4()),
            "request_fingerprint": "a" * 64, **changes,
        }

    def test_seed_counts_reconciliation_and_preserves_edits(self) -> None:
        for model, expected in (
            (Product, 3), (Customer, 2), (Transaction, 2),
            (StockMovement, 3), (KhataEntry, 1), (TransactionItem, 0), (Draft, 0),
        ):
            count = self.session.scalar(select(func.count()).select_from(model).where(model.shop_id == DEMO_SHOP_ID))
            self.assertEqual(count, expected)

        rice = self.session.get(Product, seed_id("rice"))
        self.assertEqual(rice.stock_qty, Decimal("25.000"))
        self.assertIsInstance(rice.selling_price, Decimal)
        self.assertEqual(rice.shop.name, "Ayush Kirana")
        self.assertEqual(rice.movements[0].quantity_after, rice.stock_qty)
        self.assertEqual(rice.movements[0].transaction.type, "adjustment")

        meera = self.session.get(Customer, seed_id("Meera Joshi"))
        entry = meera.entries[0]
        self.assertEqual(entry.amount_delta, Decimal("250.00"))
        self.assertEqual(entry.transaction.customer.id, meera.id)

        rice.name = "Renamed rice"
        self.session.flush()
        self.assertFalse(seed_demo(self.session))
        self.assertFalse(seed_demo(self.session))
        self.session.refresh(rice)
        self.assertEqual(rice.name, "Renamed rice")

    def test_product_checks_and_shop_foreign_key(self) -> None:
        values = {
            "shop_id": DEMO_SHOP_ID, "name": "Test product", "normalized_name": "test product",
            "category": "Staples", "unit": "kg", "selling_price": Decimal("1.00"),
        }
        for changes, name in (
            ({"unit": "lbs"}, "ck_product_unit"),
            ({"stock_qty": Decimal("-0.001")}, "ck_product_stock"),
            ({"stock_qty": Decimal("NaN")}, "ck_product_stock"),
            ({"selling_price": Decimal("0.00")}, "ck_product_selling_price"),
            ({"cost_price": Decimal("-0.01")}, "ck_product_cost_price"),
            ({"shop_id": uuid4()}, "products_shop_id_fkey"),
        ):
            with self.subTest(constraint=name):
                self.assert_rejected(Product, values | changes, name)

    def test_transaction_constraints_and_same_key_in_another_shop(self) -> None:
        self.add_other_shop()
        for changes, name in (
            ({"idempotency_key": "seed:opening-stock"}, "uq_transaction_idempotency"),
            ({"amount": Decimal("0.00")}, "ck_transaction_amount"),
            ({"type": "sale"}, "ck_transaction_payment_by_type"),
            ({"type": "sale", "payment_method": "credit"}, "ck_transaction_requires_customer"),
            ({"type": "repayment", "customer_id": seed_id("Ramesh")}, "ck_transaction_payment_by_type"),
            ({"customer_id": OTHER_CUSTOMER}, "fk_transaction_customer"),
            ({"request_fingerprint": ""}, "ck_transaction_request_fingerprint"),
        ):
            with self.subTest(constraint=name):
                self.assert_rejected(Transaction, self.transaction_values(**changes), name)

    def test_reversal_relationship_reason_and_uniqueness(self) -> None:
        self.add_other_shop()
        original = seed_id("opening-credit")
        values = self.transaction_values(
            type="credit", customer_id=seed_id("Meera Joshi"), reversal_of=original,
            amount=Decimal("250.00"), reversal_reason="Entered in error",
        )
        self.assert_rejected(Transaction, values | {"reversal_reason": "\t  "}, "ck_transaction_reversal")
        self.assert_rejected(Transaction, values | {"reversal_of": OTHER_TRANSACTION}, "fk_transaction_original")
        created = self.session.scalar(insert(Transaction).values(**values).returning(Transaction))
        self.assertEqual(created.original.id, original)
        self.assert_rejected(
            Transaction, values | {"idempotency_key": "another-reversal"}, "uq_transaction_reversal"
        )

    def test_item_decimal_rounding_and_composite_foreign_keys(self) -> None:
        self.add_other_shop()
        sale = self.session.scalar(insert(Transaction).values(
            **self.transaction_values(type="sale", payment_method="cash", amount=Decimal("0.01"))
        ).returning(Transaction))
        values = {
            "shop_id": DEMO_SHOP_ID, "transaction_id": sale.id, "product_id": seed_id("rice"),
            "quantity": Decimal("0.125"), "unit_price": Decimal("0.04"), "line_total": Decimal("0.01"),
            "product_name_snapshot": "Rice", "unit_snapshot": "kg",
        }
        for changes, name in (
            ({"line_total": Decimal("0.02")}, "ck_item_line_total"),
            ({"quantity": Decimal("-0.125")}, ("ck_item_quantity", "ck_item_line_total")),
            ({"transaction_id": OTHER_TRANSACTION}, "fk_item_transaction"),
            ({"product_id": OTHER_PRODUCT}, "fk_item_product"),
        ):
            with self.subTest(constraint=name):
                self.assert_rejected(TransactionItem, values | changes, name)
        item = self.session.scalar(insert(TransactionItem).values(**values).returning(TransactionItem))
        self.assertEqual(item.transaction.id, sale.id)
        self.assertEqual(item.line_total, Decimal("0.01"))

    def test_stock_snapshots_and_signed_ledger_constraints(self) -> None:
        self.add_other_shop()
        movement = {
            "shop_id": DEMO_SHOP_ID, "transaction_id": seed_id("opening-stock"),
            "product_id": seed_id("rice"), "quantity_before": Decimal("25.000"),
            "quantity_after": Decimal("24.000"), "quantity_delta": Decimal("-1.000"), "reason": "test",
        }
        self.assert_rejected(
            StockMovement, movement | {"quantity_after": Decimal("23.000")}, "ck_movement_quantity"
        )
        self.assert_rejected(StockMovement, movement | {"product_id": OTHER_PRODUCT}, "fk_movement_product")
        self.assert_rejected(
            StockMovement, movement | {"transaction_id": OTHER_TRANSACTION}, "fk_movement_transaction"
        )
        entry = {
            "shop_id": DEMO_SHOP_ID, "transaction_id": seed_id("opening-credit"),
            "customer_id": seed_id("Meera Joshi"), "amount_delta": Decimal("-5.00"), "reason": "test",
        }
        self.assert_rejected(KhataEntry, entry | {"amount_delta": Decimal("0.00")}, "ck_khata_amount")
        self.assert_rejected(KhataEntry, entry | {"customer_id": OTHER_CUSTOMER}, "fk_khata_customer")
        self.assert_rejected(KhataEntry, entry | {"transaction_id": OTHER_TRANSACTION}, "fk_khata_transaction")
        saved = self.session.scalar(insert(KhataEntry).values(**entry).returning(KhataEntry))
        self.assertEqual(saved.amount_delta, Decimal("-5.00"))

    def test_draft_status_payload_and_commit_link_constraints(self) -> None:
        self.add_other_shop()
        now = datetime.now(UTC)
        values = {
            "shop_id": DEMO_SHOP_ID, "session_id": uuid4(), "type": "sale", "payload": {"amount": "10.00"},
            "created_at": now, "expires_at": now + timedelta(minutes=30),
        }
        for changes, name in (
            ({"version": 0}, "ck_draft_version"),
            ({"expires_at": now}, "ck_draft_expiry"),
            ({"payload": []}, "ck_draft_json_objects"),
            ({"status": "committed"}, "ck_draft_commit"),
            ({"status": "committed", "committed_transaction_id": OTHER_TRANSACTION}, "fk_draft_transaction"),
        ):
            with self.subTest(constraint=name):
                self.assert_rejected(Draft, values | changes, name)
        committed = values | {"status": "committed", "committed_transaction_id": seed_id("opening-credit")}
        draft = self.session.scalar(insert(Draft).values(**committed).returning(Draft))
        self.assertEqual(draft.committed_transaction.type, "credit")
        self.assert_rejected(Draft, committed | {"session_id": uuid4()}, "uq_draft_committed_transaction")

    def test_catalog_read_contract_and_exact_decimal_strings(self) -> None:
        self.assertEqual(self.client.get("/api/v1/shop").json()["id"], str(DEMO_SHOP_ID))
        products = self.client.get("/api/v1/products", params={
            "search": "  RICE ", "category": "Staples", "limit": 1,
        }).json()
        self.assertEqual((products["total"], products["limit"], products["offset"]), (1, 1, 0))
        self.assertEqual(products["items"][0]["selling_price"], "60.00")
        self.assertEqual(products["items"][0]["stock_qty"], "25.000")
        product = self.client.get(f"/api/v1/products/{seed_id('rice')}").json()
        self.assertEqual(product["id"], str(seed_id("rice")))
        self.assertEqual(
            self.client.get(f"/api/v1/products/{seed_id('rice')}/stock-movements").json()["items"][0]["quantity_before"],
            "0.000",
        )
        ledger = self.client.get(f"/api/v1/customers/{seed_id('Meera Joshi')}/ledger").json()
        self.assertEqual(ledger["balance"], "250.00")
        self.assertEqual(ledger["items"][0]["amount_delta"], "250.00")
        self.assertTrue(ledger["items"][0]["created_at"].endswith("Z"))
        self.assertEqual(self.client.get(f"/api/v1/customers/{seed_id('Ramesh')}").json()["balance"], "0.00")
        self.assertEqual(self.client.get("/api/v1/customers", params={"limit": 101}).json()["error"]["field"], "limit")
        self.assertEqual(self.client.get("/api/v1/products/not-a-uuid").status_code, 422)

    def test_catalog_reads_cannot_switch_shops(self) -> None:
        self.add_other_shop()
        for path in (
            f"/api/v1/products/{OTHER_PRODUCT}", f"/api/v1/products/{OTHER_PRODUCT}/stock-movements",
            f"/api/v1/customers/{OTHER_CUSTOMER}", f"/api/v1/customers/{OTHER_CUSTOMER}/ledger",
        ):
            with self.subTest(path=path):
                response = self.client.get(path, params={"shop_id": str(OTHER_SHOP)})
                self.assertEqual(response.status_code, 404)
                self.assertEqual(response.json()["error"]["code"], "not_found")
        for resource, expected in (("products", 3), ("customers", 2)):
            response = self.client.get(f"/api/v1/{resource}", params={"shop_id": str(OTHER_SHOP)})
            self.assertEqual(response.json()["total"], expected)
