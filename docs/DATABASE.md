# Database — PostgreSQL 16
Phase 1 Alembic revision `0001` creates the eight P0 tables. Use UUID primary keys, UTC timestamps, NUMERIC(14,2) INR and NUMERIC(14,3) quantities. Python uses Decimal and the API returns decimal strings. All shop-owned tables have a required shop foreign key. Referenced parents have a unique `(shop_id, id)` pair for composite foreign keys, so references remain within the same shop. Index shop plus date, name or status as applicable. The server selects the single demo shop. The nullable `shops.owner_id` is reserved for future ownership. The users table and authentication are deferred.

| Table | Principal fields (besides id/shop_id/timestamps) |
|---|---|
| shops | name, phone nullable, address nullable, timezone default Asia/Kolkata, owner_id nullable |
| products | name, normalized_name, category, unit (kg,g,L,ml,pcs,pack), stock_qty, cost_price nullable, selling_price, active |
| customers | name, normalized_name, phone/address nullable, active |
| transactions | type sale/purchase/expense/credit/repayment/adjustment, business_date, amount, payment_method nullable, customer_id and customer_name_snapshot nullable, supplier_name nullable, category nullable, description nullable, status posted/reversed, reversal_of nullable unique per shop, reversal_reason nonblank when reversal_of is present, idempotency_key unique per shop, request_fingerprint, optional response_snapshot for product creation |
| transaction_items | transaction_id, product_id, quantity, unit_price, cost_snapshot nullable, line_total, product_name_snapshot, unit_snapshot |
| stock_movements | transaction_id, product_id, signed quantity_delta, quantity_before, quantity_after, reason, cost_snapshot nullable |
| khata_entries | transaction_id, customer_id, signed amount_delta, reason, balance_after |
| drafts | session_id, type, payload JSONB, version, status pending/committed/cancelled/expired, correction_counts JSONB, optional voice_context JSONB, expires_at, committed_transaction_id nullable |
| suppliers (P1) | name, phone, address, active; optional supplier_id on transactions |
| product_aliases (P1) | product_id, normalized_alias, language |

P1 also adds the product low-stock threshold. Catalog names are indexed for listing and search. Duplicate names are permitted, so later draft resolution can present ambiguous matches for explicit selection.

## Invariants
Positive quantities/amounts for ordinary records; zero permitted for initial stock or explicitly free item if later approved (default reject free sales). Stock never negative; units match product or explicit supported conversion (g↔kg, ml↔L only). Round line totals to paise half-up; total sum of lines. If spoken total differs, require correction of price/quantity/total; never silently override. Credit requires customer; repayment cannot exceed current dues. Customer balance derived from signed ledger sum; stock_qty cached and reconciled with movements. Initial stock creates adjustment transaction/movement; subsequent stock edits use audited adjustment, not direct overwrite. Product/customer archive instead of deletion when referenced. No standalone credit counted as sales. No supplier payable accounting in P0.

Write stock movement balances under the product row lock using the product unit. Enforce `quantity_after = quantity_before + quantity_delta` and nonnegative before/after quantities. Index movements by `(shop_id, product_id, created_at DESC, id DESC)` for the product's paginated audit trail.

## Commit and reversal
Phase 2 writes use one database transaction. A transaction-scoped advisory lock serializes a shop's requests with the same idempotency key. The service then locks the draft or original transaction, product rows in UUID order, and the customer row as applicable. It checks draft state, stock and dues under those locks, posts all effects together, and records the committed draft. The unique key and SHA-256 fingerprint protect against duplicates and conflicting reuse. Stock and ledger receipts are derived from the committed snapshots, including `balance_after`.

Purchase cost is the rounded weighted average of previous inventory value and posted purchase line totals. With no previous stock, use the incoming cost. If positive stock has unknown prior cost, preserve the unknown valuation. Sale movements capture cost per inventory unit, including for sales entered in a converted unit. Multiply the exact deducted quantity by that snapshot, round to paise per product, and sum for transaction COGS. Missing cost yields null COGS and gross profit. Purchase payments and customer repayments are separate from revenue.

A reversal writes linked compensating effects and marks the original reversed. It is blocked if stock or dues would become negative, a purchase has a later stock movement or changed valuation, or another stock reversal would mix different valuations. Successful purchase reversals restore the prior cost. Reports exclude reversed originals and compensating records from ordinary totals. Inventory and ledger reads include both. Reversals record accounting effects.

Alembic `0002` adds and backfills historical customer names and ledger balances. Revision `0003` adds the catalog creation receipt snapshot for exact replay after later edits. Both migrations preserve existing tables and volumes.

## Seed/reset
Backend startup applies Alembic under a transaction-scoped advisory lock, then seeds in a separate transaction. The fixed demo-shop UUID makes the seed a one-time operation. Its insert and all fixtures commit together, and subsequent runs preserve existing records. Fixtures include Rice (25 kg), Sugar (15 kg), Assam Tea (12 packs), Ramesh (₹0) and Meera Joshi (₹250), backed by three opening stock movements and a standalone credit entry. The mandatory ₹180 sale and ₹100 repayment remain a later workflow test. Demo reset is deferred until essential P0 features are stable. A future reset is local-only, explicitly confirmed, and atomic. Draft TTL remains a proposed 30 minutes. Store no audio.
