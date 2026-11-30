from datetime import date
from decimal import Decimal

from pydantic import BaseModel

from app.schemas.business import TransactionSummary


class DailySales(BaseModel):
    business_date: date
    sales_revenue: Decimal


class DashboardRead(BaseModel):
    from_date: date
    to_date: date
    today: date
    sales_revenue: Decimal
    cash_sales: Decimal
    upi_sales: Decimal
    credit_sales: Decimal
    repayments: Decimal
    cash_received: Decimal
    upi_received: Decimal
    purchases: Decimal
    expenses: Decimal
    outstanding_dues: Decimal
    low_stock_count: int
    cogs: Decimal | None
    gross_profit: Decimal | None
    estimated_profit: Decimal | None
    daily_series: list[DailySales]
    recent_transactions: list[TransactionSummary]
