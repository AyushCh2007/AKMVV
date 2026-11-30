from datetime import date, timedelta

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.business_errors import invalid
from app.core.demo import DEMO_SHOP_ID
from app.models import KhataEntry, StockMovement, Transaction
from app.schemas.business import TransactionSummary
from app.schemas.dashboard import DailySales, DashboardRead
from app.services.catalog import ZERO_BALANCE, low_stock_count
from app.services.posting import business_day


def read_dashboard(session: Session, start: date | None, end: date | None) -> DashboardRead:
    today = business_day()
    last = end or today
    first = start or last
    if first > last:
        raise invalid("The end date must be on or after the start date.", "to")
    posted = and_(
        Transaction.shop_id == DEMO_SHOP_ID, Transaction.status == "posted", Transaction.reversal_of.is_(None),
    )
    period = and_(posted, Transaction.business_date.between(first, last))
    sale = Transaction.type == "sale"
    receipt = Transaction.type.in_(("sale", "repayment"))

    def total(condition, name: str):
        return func.coalesce(func.sum(Transaction.amount).filter(condition), ZERO_BALANCE).label(name)

    totals = session.execute(select(
        total(sale, "sales_revenue"),
        total(and_(sale, Transaction.payment_method == "cash"), "cash_sales"),
        total(and_(sale, Transaction.payment_method == "upi"), "upi_sales"),
        total(and_(sale, Transaction.payment_method == "credit"), "credit_sales"),
        total(Transaction.type == "repayment", "repayments"),
        total(and_(receipt, Transaction.payment_method == "cash"), "cash_received"),
        total(and_(receipt, Transaction.payment_method == "upi"), "upi_received"),
        total(Transaction.type == "purchase", "purchases"),
        total(Transaction.type == "expense", "expenses"),
    ).where(period)).mappings().one()

    costs = select(
        StockMovement.transaction_id.label("sale_id"),
        func.count().label("movements"),
        func.count(StockMovement.cost_snapshot).label("known"),
        func.sum(func.round(-StockMovement.quantity_delta * StockMovement.cost_snapshot, 2)).label("cost"),
    ).join(Transaction, and_(
        Transaction.shop_id == StockMovement.shop_id, Transaction.id == StockMovement.transaction_id,
    )).where(period, sale).group_by(StockMovement.transaction_id).subquery()
    incomplete, captured_cogs = session.execute(select(
        func.count().filter(or_(costs.c.sale_id.is_(None), costs.c.movements != costs.c.known)),
        func.coalesce(func.sum(costs.c.cost), ZERO_BALANCE),
    ).select_from(Transaction).outerjoin(costs, Transaction.id == costs.c.sale_id).where(period, sale)).one()
    cogs = None if incomplete else captured_cogs
    gross = None if cogs is None else totals["sales_revenue"] - cogs

    series_start = last - timedelta(days=min(6, last.toordinal() - 1))
    daily = dict(session.execute(select(Transaction.business_date, func.sum(Transaction.amount)).where(
        posted, sale, Transaction.business_date.between(series_start, last),
    ).group_by(Transaction.business_date)).tuples().all())
    days = [series_start + timedelta(days=offset) for offset in range((last - series_start).days + 1)]
    dues = session.scalar(select(func.coalesce(func.sum(KhataEntry.amount_delta), ZERO_BALANCE)).where(
        KhataEntry.shop_id == DEMO_SHOP_ID,
    ))
    recent = session.scalars(select(Transaction).where(Transaction.shop_id == DEMO_SHOP_ID).order_by(
        Transaction.created_at.desc(), Transaction.id.desc(),
    ).limit(5))
    return DashboardRead(
        **dict(totals), from_date=first, to_date=last, today=today,
        outstanding_dues=dues, low_stock_count=low_stock_count(session), cogs=cogs, gross_profit=gross,
        estimated_profit=None if gross is None else gross - totals["expenses"],
        daily_series=[DailySales(business_date=day, sales_revenue=daily.get(day, ZERO_BALANCE)) for day in days],
        recent_transactions=[TransactionSummary.model_validate(record) for record in recent],
    )
