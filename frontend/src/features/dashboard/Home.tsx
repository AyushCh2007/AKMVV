import { ArrowRight, BookOpen, Mic, Package, PackagePlus, Receipt, ShoppingCart } from "lucide-react";
import { Link } from "../../app/navigation";
import { Action, Button, Card, Empty, ErrorNotice, Header, Loading } from "../../components/ui";
import { useResource } from "../../lib/api";
import type { Dashboard } from "../../lib/contracts";
import { day, money } from "../../lib/format";
import { TransactionRow } from "../history/History";

function Metric({ label, value, detail, receipt, test, tone }: {
  label: string; value: string | null; detail?: string; receipt?: string; test?: string; tone?: "sales" | "profit";
}) {
  return <div className={`card dashboard-metric ${tone === "sales" ? "dashboard-sales" : ""}`} data-metric={tone}>
    <dt>{label}</dt><dd className="metric-value" data-testid={test}>{money(value)}</dd>
    {receipt && <dd className="metric-detail">{receipt}</dd>}
    {detail && <dd className="metric-detail">{detail}</dd>}
  </div>;
}

function SalesSeries({ sales }: { sales: Dashboard["daily_series"] }) {
  const counts = sales.map((row) => {
    const [whole, fraction = ""] = row.sales_revenue.split(".");
    return BigInt(whole + fraction.padEnd(2, "0"));
  });
  const largest = counts.reduce((max, value) => value > max ? value : max, 0n);
  return <Card className="sales-chart">
    <div className="section-heading"><h2>Sales overview</h2><span>7 days</span></div>
    <ul className="sales-bars" aria-label="Daily sales revenue">
      {sales.map((row, index) => <li key={row.business_date} aria-label={`${day(row.business_date)}: ${money(row.sales_revenue)}`}>
        <span className="bar-area" aria-hidden><span className={index === sales.length - 1 ? "last-bar" : ""}
          style={{ height: largest && counts[index] ? `${(counts[index] * 100n) / largest}%` : "3px" }} /></span>
        <span aria-hidden>{day(row.business_date, { weekday: "short" })}</span>
      </li>)}
    </ul>
  </Card>;
}

function Details({ data }: { data: Dashboard }) {
  const rows = [
    ["Cash sales", data.cash_sales], ["UPI sales", data.upi_sales], ["Credit sales", data.credit_sales],
    ["Repayments", data.repayments], ["Cash received", data.cash_received, "cash-received"],
    ["UPI received", data.upi_received], ["Purchases", data.purchases],
    ["Cost of goods sold", data.cogs, "dashboard-cogs"], ["Gross profit", data.gross_profit, "dashboard-gross"],
  ] as const;
  return <details className="card dashboard-breakdown">
    <summary className="filter-summary">Sales and profit breakdown</summary>
    <dl className="detail-data">
      {rows.map(([title, value, test]) => <div key={title}><dt>{title}</dt><dd data-testid={test}>{money(value)}</dd></div>)}
    </dl>
    {data.cogs === null && <p className="mt-3 text-sm text-warning">Recorded sales include products with unknown cost. Gross and estimated profit are unavailable.</p>}
  </details>;
}

export function Home({ openVoice }: { openVoice: () => void }) {
  const data = useResource<Dashboard>("/dashboard");
  const salesReceipts = data.data ? `${money(data.data.cash_sales)} cash · ${money(data.data.upi_sales)} UPI sales` : undefined;
  return <div className="dashboard-layout">
    <div className="dashboard-heading">
      <Header title="Home">
        {data.data && <p className="text-sm text-secondary">{day(data.data.today, {
          weekday: "long", day: "numeric", month: "long", year: "numeric",
        })}</p>}
      </Header>
      {data.loading && <Loading />}
      <ErrorNotice error={data.error} retry={data.retry} />
    </div>
    {data.data && <dl aria-label="Shop metrics" className="dashboard-metrics">
      <Metric label="Today’s sales" value={data.data.sales_revenue} tone="sales" test="dashboard-sales"
        receipt={salesReceipts} detail={`${money(data.data.credit_sales)} sold on credit`} />
      <Metric label="Expenses" value={data.data.expenses} test="dashboard-expenses" />
      <Metric label="Estimated profit" value={data.data.estimated_profit} tone="profit" test="dashboard-estimated" detail="After COGS and expenses" />
    </dl>}
    <div className="quick-actions">
      <Action to="/new/sale" tone="secondary"><ShoppingCart aria-hidden />Sale</Action>
      <Action to="/new/purchase" tone="secondary"><PackagePlus aria-hidden />Purchase</Action>
      <Action to="/new/expense" tone="secondary"><Receipt aria-hidden />Expense</Action>
      <Action to="/khata" tone="secondary"><BookOpen aria-hidden />Khata</Action>
    </div>
    {data.data && <SalesSeries sales={data.data.daily_series} />}
    <aside className="dashboard-rail" aria-label="Shop assistant and alerts">
      <div className="voice-panel">
        <div className="section-heading"><Mic aria-hidden size={19} /><h2>Voice assistant</h2></div>
        <p>Record a transaction or ask about stock and customer balances.</p>
        <Button onClick={openVoice} aria-label="Open voice assistant"><Mic aria-hidden /> Open voice assistant</Button>
        <Action tone="secondary" to="/new/sale">Enter manually</Action>
      </div>
      {data.data &&
        <div className="dashboard-signals">
          <Link href="/khata" className="entry-row outstanding-link">
            <BookOpen aria-hidden size={18} /><span>Outstanding dues</span>
            <strong data-testid="dashboard-dues">{money(data.data.outstanding_dues)}</strong>
          </Link>
          <Link href="/inventory?low_stock=true" className="entry-row stock-link" aria-label="View low-stock inventory">
            <Package aria-hidden size={18} /><span>Low-stock products</span>
            <strong data-testid="dashboard-low-stock">{data.data.low_stock_count}</strong>
          </Link>
        </div>}
    </aside>
    {data.data && <>
      <section className="stack dashboard-recent">
        <div className="section-heading"><h2>Recent transactions</h2><Link className="inline-link" href="/history">View all <ArrowRight aria-hidden size={16} /></Link></div>
        {!data.data.recent_transactions.length && <Empty>No transactions to display.</Empty>}
        {data.data.recent_transactions.map((row) => <TransactionRow key={row.id} record={row} />)}
      </section>
      <Details data={data.data} />
    </>}
  </div>;
}
