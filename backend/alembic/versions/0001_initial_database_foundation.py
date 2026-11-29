"""initial database foundation

Revision ID: 0001
Revises:
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'shops',
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('phone', sa.Text(), nullable=True),
        sa.Column('address', sa.Text(), nullable=True),
        sa.Column('timezone', sa.Text(), server_default='Asia/Kolkata', nullable=False),
        sa.Column('owner_id', sa.Uuid(), nullable=True),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("name ~ '[^[:space:]]'", name='ck_shop_name'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_table(
        'customers',
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('normalized_name', sa.Text(), nullable=False),
        sa.Column('phone', sa.Text(), nullable=True),
        sa.Column('address', sa.Text(), nullable=True),
        sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('shop_id', sa.Uuid(), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("name ~ '[^[:space:]]' AND normalized_name ~ '[^[:space:]]'", name='ck_customer_names'),
        sa.ForeignKeyConstraint(['shop_id'], ['shops.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('shop_id', 'id', name='uq_customer_shop_id')
    )
    op.create_index('ix_customer_shop_name', 'customers', ['shop_id', 'normalized_name', 'id'], unique=False)
    op.create_table(
        'products',
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('normalized_name', sa.Text(), nullable=False),
        sa.Column('category', sa.Text(), nullable=False),
        sa.Column('unit', sa.Text(), nullable=False),
        sa.Column('stock_qty', sa.Numeric(precision=14, scale=3), server_default='0', nullable=False),
        sa.Column('cost_price', sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column('selling_price', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('shop_id', sa.Uuid(), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("cost_price >= 0 AND cost_price < 'NaN'::numeric", name='ck_product_cost_price'),
        sa.CheckConstraint("name ~ '[^[:space:]]' AND normalized_name ~ '[^[:space:]]' AND category ~ '[^[:space:]]'", name='ck_product_names'),
        sa.CheckConstraint("selling_price > 0 AND selling_price < 'NaN'::numeric", name='ck_product_selling_price'),
        sa.CheckConstraint("stock_qty >= 0 AND stock_qty < 'NaN'::numeric", name='ck_product_stock'),
        sa.CheckConstraint("unit IN ('kg', 'g', 'L', 'ml', 'pcs', 'pack')", name='ck_product_unit'),
        sa.ForeignKeyConstraint(['shop_id'], ['shops.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('shop_id', 'id', name='uq_product_shop_id')
    )
    op.create_index('ix_product_shop_category', 'products', ['shop_id', 'category'], unique=False)
    op.create_index('ix_product_shop_name', 'products', ['shop_id', 'normalized_name', 'id'], unique=False)
    op.create_table(
        'transactions',
        sa.Column('type', sa.Text(), nullable=False),
        sa.Column('business_date', sa.Date(), nullable=False),
        sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('payment_method', sa.Text(), nullable=True),
        sa.Column('customer_id', sa.Uuid(), nullable=True),
        sa.Column('supplier_name', sa.Text(), nullable=True),
        sa.Column('category', sa.Text(), nullable=True),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('status', sa.Text(), server_default='posted', nullable=False),
        sa.Column('reversal_of', sa.Uuid(), nullable=True),
        sa.Column('reversal_reason', sa.Text(), nullable=True),
        sa.Column('idempotency_key', sa.Text(), nullable=False),
        sa.Column('request_fingerprint', sa.Text(), nullable=False),
        sa.Column('shop_id', sa.Uuid(), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("(reversal_of IS NULL AND reversal_reason IS NULL) OR (reversal_of IS NOT NULL AND reversal_of <> id AND status = 'posted' AND reversal_reason IS NOT NULL AND reversal_reason ~ '[^[:space:]]')", name='ck_transaction_reversal'),
        sa.CheckConstraint("(type <> 'sale' OR payment_method IS NOT NULL) AND (type <> 'repayment' OR (payment_method IS NOT NULL AND payment_method IN ('cash', 'upi'))) AND (payment_method IS DISTINCT FROM 'credit' OR type = 'sale')", name='ck_transaction_payment_by_type'),
        sa.CheckConstraint("(type NOT IN ('credit', 'repayment') AND payment_method IS DISTINCT FROM 'credit') OR customer_id IS NOT NULL", name='ck_transaction_requires_customer'),
        sa.CheckConstraint("amount >= 0 AND amount < 'NaN'::numeric AND (type = 'adjustment' OR amount > 0)", name='ck_transaction_amount'),
        sa.CheckConstraint("idempotency_key ~ '[^[:space:]]'", name='ck_transaction_idempotency_key'),
        sa.CheckConstraint("payment_method IN ('cash', 'upi', 'credit')", name='ck_transaction_payment_method'),
        sa.CheckConstraint("request_fingerprint ~ '^[0-9a-f]{64}$'", name='ck_transaction_request_fingerprint'),
        sa.CheckConstraint("status IN ('posted', 'reversed')", name='ck_transaction_status'),
        sa.CheckConstraint("type IN ('sale', 'purchase', 'expense', 'credit', 'repayment', 'adjustment')", name='ck_transaction_type'),
        sa.ForeignKeyConstraint(['shop_id', 'customer_id'], ['customers.shop_id', 'customers.id'], name='fk_transaction_customer'),
        sa.ForeignKeyConstraint(['shop_id', 'reversal_of'], ['transactions.shop_id', 'transactions.id'], name='fk_transaction_original'),
        sa.ForeignKeyConstraint(['shop_id'], ['shops.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('shop_id', 'id', name='uq_transaction_shop_id'),
        sa.UniqueConstraint('shop_id', 'idempotency_key', name='uq_transaction_idempotency'),
        sa.UniqueConstraint('shop_id', 'reversal_of', name='uq_transaction_reversal')
    )
    op.create_index('ix_transaction_shop_customer', 'transactions', ['shop_id', 'customer_id'], unique=False)
    op.create_index('ix_transaction_shop_date', 'transactions', ['shop_id', 'business_date', 'id'], unique=False)
    op.create_index('ix_transaction_shop_status_date', 'transactions', ['shop_id', 'status', 'business_date'], unique=False)
    op.create_index('ix_transaction_shop_type_date', 'transactions', ['shop_id', 'type', 'business_date'], unique=False)
    op.create_table(
        'drafts',
        sa.Column('session_id', sa.Uuid(), nullable=False),
        sa.Column('type', sa.Text(), nullable=False),
        sa.Column('payload', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('version', sa.Integer(), server_default='1', nullable=False),
        sa.Column('status', sa.Text(), server_default='pending', nullable=False),
        sa.Column('correction_counts', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('committed_transaction_id', sa.Uuid(), nullable=True),
        sa.Column('shop_id', sa.Uuid(), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("(status = 'committed') = (committed_transaction_id IS NOT NULL)", name='ck_draft_commit'),
        sa.CheckConstraint("jsonb_typeof(payload) = 'object' AND jsonb_typeof(correction_counts) = 'object'", name='ck_draft_json_objects'),
        sa.CheckConstraint("status IN ('pending', 'committed', 'cancelled', 'expired')", name='ck_draft_status'),
        sa.CheckConstraint("type IN ('sale', 'purchase', 'expense', 'credit', 'repayment')", name='ck_draft_type'),
        sa.CheckConstraint('expires_at > created_at', name='ck_draft_expiry'),
        sa.CheckConstraint('version >= 1', name='ck_draft_version'),
        sa.ForeignKeyConstraint(['shop_id', 'committed_transaction_id'], ['transactions.shop_id', 'transactions.id'], name='fk_draft_transaction'),
        sa.ForeignKeyConstraint(['shop_id'], ['shops.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('shop_id', 'committed_transaction_id', name='uq_draft_committed_transaction')
    )
    op.create_index('ix_draft_shop_session_status', 'drafts', ['shop_id', 'session_id', 'status'], unique=False)
    op.create_index('ix_draft_shop_status_expiry', 'drafts', ['shop_id', 'status', 'expires_at'], unique=False)
    op.create_table(
        'khata_entries',
        sa.Column('transaction_id', sa.Uuid(), nullable=False),
        sa.Column('customer_id', sa.Uuid(), nullable=False),
        sa.Column('amount_delta', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('shop_id', sa.Uuid(), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("amount_delta <> 0 AND amount_delta < 'NaN'::numeric", name='ck_khata_amount'),
        sa.CheckConstraint("reason ~ '[^[:space:]]'", name='ck_khata_reason'),
        sa.ForeignKeyConstraint(['shop_id', 'customer_id'], ['customers.shop_id', 'customers.id'], name='fk_khata_customer'),
        sa.ForeignKeyConstraint(['shop_id', 'transaction_id'], ['transactions.shop_id', 'transactions.id'], name='fk_khata_transaction'),
        sa.ForeignKeyConstraint(['shop_id'], ['shops.id']),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_khata_shop_customer_recency', 'khata_entries', ['shop_id', 'customer_id', sa.literal_column('created_at DESC'), sa.literal_column('id DESC')], unique=False)
    op.create_index('ix_khata_shop_transaction', 'khata_entries', ['shop_id', 'transaction_id'], unique=False)
    op.create_table(
        'stock_movements',
        sa.Column('transaction_id', sa.Uuid(), nullable=False),
        sa.Column('product_id', sa.Uuid(), nullable=False),
        sa.Column('quantity_delta', sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column('quantity_before', sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column('quantity_after', sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('cost_snapshot', sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column('shop_id', sa.Uuid(), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("cost_snapshot >= 0 AND cost_snapshot < 'NaN'::numeric", name='ck_movement_cost'),
        sa.CheckConstraint("quantity_before >= 0 AND quantity_before < 'NaN'::numeric AND quantity_after >= 0 AND quantity_after < 'NaN'::numeric AND quantity_delta < 'NaN'::numeric AND quantity_after = quantity_before + quantity_delta", name='ck_movement_quantity'),
        sa.CheckConstraint("reason ~ '[^[:space:]]'", name='ck_movement_reason'),
        sa.ForeignKeyConstraint(['shop_id', 'product_id'], ['products.shop_id', 'products.id'], name='fk_movement_product'),
        sa.ForeignKeyConstraint(['shop_id', 'transaction_id'], ['transactions.shop_id', 'transactions.id'], name='fk_movement_transaction'),
        sa.ForeignKeyConstraint(['shop_id'], ['shops.id']),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_movement_shop_product_recency', 'stock_movements', ['shop_id', 'product_id', sa.literal_column('created_at DESC'), sa.literal_column('id DESC')], unique=False)
    op.create_index('ix_movement_shop_transaction', 'stock_movements', ['shop_id', 'transaction_id'], unique=False)
    op.create_table(
        'transaction_items',
        sa.Column('transaction_id', sa.Uuid(), nullable=False),
        sa.Column('product_id', sa.Uuid(), nullable=False),
        sa.Column('quantity', sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column('unit_price', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('cost_snapshot', sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column('line_total', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('product_name_snapshot', sa.Text(), nullable=False),
        sa.Column('unit_snapshot', sa.Text(), nullable=False),
        sa.Column('shop_id', sa.Uuid(), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("cost_snapshot >= 0 AND cost_snapshot < 'NaN'::numeric", name='ck_item_cost'),
        sa.CheckConstraint("line_total > 0 AND line_total < 'NaN'::numeric AND line_total = round(quantity * unit_price, 2)", name='ck_item_line_total'),
        sa.CheckConstraint("quantity > 0 AND quantity < 'NaN'::numeric", name='ck_item_quantity'),
        sa.CheckConstraint("unit_price > 0 AND unit_price < 'NaN'::numeric", name='ck_item_unit_price'),
        sa.CheckConstraint("unit_snapshot IN ('kg', 'g', 'L', 'ml', 'pcs', 'pack') AND product_name_snapshot ~ '[^[:space:]]'", name='ck_item_product_snapshot'),
        sa.ForeignKeyConstraint(['shop_id', 'product_id'], ['products.shop_id', 'products.id'], name='fk_item_product'),
        sa.ForeignKeyConstraint(['shop_id', 'transaction_id'], ['transactions.shop_id', 'transactions.id'], name='fk_item_transaction'),
        sa.ForeignKeyConstraint(['shop_id'], ['shops.id']),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_item_shop_product', 'transaction_items', ['shop_id', 'product_id'], unique=False)
    op.create_index('ix_item_shop_transaction', 'transaction_items', ['shop_id', 'transaction_id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_item_shop_transaction', table_name='transaction_items')
    op.drop_index('ix_item_shop_product', table_name='transaction_items')
    op.drop_table('transaction_items')
    op.drop_index('ix_movement_shop_transaction', table_name='stock_movements')
    op.drop_index('ix_movement_shop_product_recency', table_name='stock_movements')
    op.drop_table('stock_movements')
    op.drop_index('ix_khata_shop_transaction', table_name='khata_entries')
    op.drop_index('ix_khata_shop_customer_recency', table_name='khata_entries')
    op.drop_table('khata_entries')
    op.drop_index('ix_draft_shop_status_expiry', table_name='drafts')
    op.drop_index('ix_draft_shop_session_status', table_name='drafts')
    op.drop_table('drafts')
    op.drop_index('ix_transaction_shop_type_date', table_name='transactions')
    op.drop_index('ix_transaction_shop_status_date', table_name='transactions')
    op.drop_index('ix_transaction_shop_date', table_name='transactions')
    op.drop_index('ix_transaction_shop_customer', table_name='transactions')
    op.drop_table('transactions')
    op.drop_index('ix_product_shop_name', table_name='products')
    op.drop_index('ix_product_shop_category', table_name='products')
    op.drop_table('products')
    op.drop_index('ix_customer_shop_name', table_name='customers')
    op.drop_table('customers')
    op.drop_table('shops')
