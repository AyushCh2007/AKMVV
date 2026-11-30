import { ArrowDownLeft, ArrowUpRight, Download, History as HistoryIcon, Plus } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "../../app/navigation";
import { ReviewAction } from "../../components/ReviewAction";
import { Action, Badge, Button, Card, DataTable, Empty, ErrorNotice, Field, Header, Loading, Notice, Pager } from "../../components/ui";
import { ApiError, query, useResource } from "../../lib/api";
import { shopConnected, useConnection } from "../../lib/connectivity";
import { kinds, payments, type Dashboard, type Kind, type Page, type Transaction, type TransactionDetail } from "../../lib/contracts";
import { day, money, quantity, today } from "../../lib/format";
import { restore } from "../../lib/replay";

const limit = 12;

function CsvExport({ filters }: { filters: string }) {
  const { online } = useConnection();
  const request = useRef<AbortController | null>(null);
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => () => request.current?.abort(), [online]);

  async function download() {
    if (request.current || !shopConnected()) return;
    const controller = new AbortController();
    request.current = controller;
    setDownloading(true);
    setError(null);
    try {
      const response = await fetch("/api/v1/reports/transactions.csv" + filters, {
        cache: "no-store", credentials: "same-origin",
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(30_000)]),
      });
      if (!response.ok) {
        const failure = await response.json().catch(() => null);
        throw new ApiError(failure?.error?.message ?? "Could not export transactions.", response.status);
      }
      if (!response.headers.get("Content-Type")?.startsWith("text/csv")) {
        throw new ApiError("The shop service returned an unreadable CSV.");
      }
      const file = await response.blob();
      if (controller.signal.aborted || !shopConnected()) return;
      const filename = response.headers.get("Content-Disposition")?.match(/filename="(akmvv-transactions-\d{4}-\d{2}-\d{2}\.csv)"/)?.[1]
        ?? `akmvv-transactions-${today()}.csv`;
      const url = URL.createObjectURL(file);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      document.body.append(link);
      try {
        link.click();
      } finally {
        link.remove();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
    } catch (failure) {
      if (!controller.signal.aborted && shopConnected()) {
        setError(failure instanceof ApiError ? failure : new ApiError("Could not export transactions. Try again."));
      }
    } finally {
      request.current = null;
      setDownloading(false);
    }
  }

  return <>
    <div><Button tone="secondary" disabled={!online || downloading} onClick={() => void download()}>
      <Download aria-hidden /> {downloading ? "Exporting CSV…" : "Export CSV"}
    </Button></div>
    <ErrorNotice error={error} />
  </>;
}

export function TransactionRow({ record }: { record: Transaction }) {
  const title = record.reversal_of ? `${kinds[record.type]} reversal` : kinds[record.type];
  const name = record.customer_name_snapshot ?? record.supplier_name ?? record.category ?? record.description;
  const Icon = record.reversal_of ? HistoryIcon : record.type === "expense" || record.type === "purchase" ? ArrowUpRight : ArrowDownLeft;
  return <Link href={`/history/${record.id}`} className="entry-row">
    <div className="flex min-w-0 items-center gap-3">
      <span className="icon-tile"><Icon aria-hidden /></span>
      <span><strong>{title}{name ? ` · ${name}` : ""}</strong><small>{day(record.business_date)}{record.payment_method ? ` · ${payments[record.payment_method]}` : ""}</small></span>
    </div>
    <span className="entry-value"><strong>{money(record.amount)}</strong>
      {record.status === "reversed" ? <Badge tone="muted">Reversed</Badge> : record.reversal_of && <Badge tone="muted">Compensating</Badge>}
    </span>
  </Link>;
}

export function HistoryPage({ category }: { category?: "purchase" | "expense" }) {
  const [filter, setFilter] = useState<Kind | "">("");
  const [search, setSearch] = useState("");
  const [range, setRange] = useState({ from: "", to: "", status: "" });
  const [offset, setOffset] = useState(0);
  const filters = { type: category ?? filter, search, ...range };
  const page = useResource<Page<Transaction>>("/transactions" + query({ ...filters, limit, offset }));
  const startOfMonth = today().slice(0, 7) + "-01";
  const totals = useResource<Dashboard>(category === "purchase"
    ? "/dashboard" + query({ from: startOfMonth }) : category === "expense" ? "/dashboard" : "");
  const title = category === "purchase" ? "Purchases" : category === "expense" ? "Expenses" : "Transaction history";
  return <>
    <Header title={title} actions={category && <Action to={`/new/${category}`}><Plus aria-hidden /> New {category}</Action>} />
    <div className={`stack ${category === "expense" ? "cashflow-layout" : ""}`}>
      {category && <>
        {totals.loading && <Loading />}
        <ErrorNotice error={totals.error} retry={totals.retry} />
        {totals.data && <Card className={category === "expense" ? "cashflow-summary" : "tint-panel"}><p>{category === "purchase" ? "Purchases this month" : "Today’s expenses"}</p>
          <strong className="metric-value">{money(category === "purchase" ? totals.data.purchases : totals.data.expenses)}</strong>
        </Card>}
      </>}
      <Card className="stack filter-panel">
        <Field label="Search transactions"><input type="search" maxLength={120} placeholder="Find a transaction" value={search}
          onChange={(e) => { setSearch(e.target.value); setOffset(0); }} /></Field>
        {!category && <div role="group" aria-label="Transaction type" className="actions history-filters">
          {(["", ...Object.keys(kinds)] as (Kind | "")[]).map((type) => <Button key={type} tone={type === filter ? "primary" : "secondary"}
            aria-pressed={type === filter} onClick={() => { setFilter(type); setOffset(0); }}>{type ? kinds[type] : "All"}</Button>)}
        </div>}
        <details className="filter-disclosure"><summary className="filter-summary">Date and status filters</summary>
          <div className="filter-grid pt-2">
            <Field label="From date"><input type="date" value={range.from} onChange={(e) => { setRange({ ...range, from: e.target.value }); setOffset(0); }} /></Field>
            <Field label="To date"><input type="date" value={range.to} onChange={(e) => { setRange({ ...range, to: e.target.value }); setOffset(0); }} /></Field>
            <Field label="Status"><select value={range.status} onChange={(e) => { setRange({ ...range, status: e.target.value }); setOffset(0); }}>
              <option value="">All records</option><option value="posted">Posted</option><option value="reversed">Reversed</option>
            </select></Field>
          </div>
        </details>
        {!category && <CsvExport filters={query(filters)} />}
      </Card>
      {page.loading && <Loading />}
      <ErrorNotice error={page.error} retry={page.retry} />
      {page.data && <>
        {!page.data.items.length && <Empty>No transactions match these filters.</Empty>}
        <div className="record-list">{page.data.items.map((record) => <TransactionRow key={record.id} record={record} />)}</div>
        <Pager {...page.data} onPage={setOffset} />
      </>}
    </div>
  </>;
}

const reversalEffects: Record<Kind, string> = {
  sale: "Restore the sold stock and remove any outstanding credit from this sale.",
  purchase: "Remove the purchased stock and restore its previous inventory cost.",
  expense: "Remove the expense from reported totals.",
  credit: "Remove this credit from the customer’s balance.",
  repayment: "Restore the repaid amount to the customer’s outstanding balance.",
  adjustment: "Apply the opposite stock adjustment.",
};

export function TransactionPage({ id }: { id: string }) {
  const entry = useResource<TransactionDetail>(`/transactions/${id}`);
  const [saved, setSaved] = useState(false);
  const item = entry.data;
  const pending = restore(`akmvv:write:/transactions/${id}/reverse`);
  return <>
    <Header title="Transaction details" back="/history" />
    <div className="stack">
      {saved && <Notice success>Transaction reversed. The original record is preserved.</Notice>}
      {entry.loading && <Loading />}
      <ErrorNotice error={entry.error} retry={entry.retry} />
      {item && <>
        <Card className="stack">
          <div><div className="text-sm text-secondary">{kinds[item.type]}{item.reversal_of ? " reversal" : ""}</div>
            <strong className="metric-value">{money(item.amount)}</strong></div>
          <div><Badge tone={item.status === "reversed" ? "muted" : "success"}>{item.status === "reversed" ? "Reversed" : "Posted"}</Badge></div>
          <dl className="detail-data">
            <div><dt>Business date</dt><dd>{day(item.business_date)}</dd></div>
            <div><dt>Recorded at</dt><dd>{day(item.created_at, { dateStyle: "medium", timeStyle: "short" })}</dd></div>
            {item.payment_method && <div><dt>Payment</dt><dd>{payments[item.payment_method]}</dd></div>}
            {item.customer_id && <div><dt>Customer</dt><dd><Link className="inline-link" href={`/khata/${item.customer_id}`}>{item.customer_name_snapshot ?? "Customer ledger"}</Link></dd></div>}
            {item.supplier_name && <div><dt>Supplier</dt><dd>{item.supplier_name}</dd></div>}
            {item.category && <div><dt>Category</dt><dd>{item.category}</dd></div>}
            {item.description && <div><dt>Description</dt><dd>{item.description}</dd></div>}
            {item.type === "sale" && !item.reversal_of && <>
              <div><dt>Cost of goods sold</dt><dd>{money(item.cogs)}</dd></div>
              <div><dt>Gross profit</dt><dd>{money(item.gross_profit)}</dd></div>
            </>}
          </dl>
        </Card>
        {item.items.length > 0 && <section className="stack" aria-labelledby="line-items-heading">
          <h2 id="line-items-heading">Line items</h2>
          <div className="stack md:hidden">{item.items.map((line, index) =>
            <div className="entry-row" key={index}><div><strong>{line.product_name_snapshot}</strong>
              <small>{quantity(line.quantity)} {line.unit_snapshot} × {money(line.unit_price)}</small></div>
              <span>{money(line.line_total)}</span></div>)}</div>
          <div className="hidden md:block"><DataTable label="Transaction line items" columns={["Product", "Quantity", "Unit price", "Total"]}
            rows={item.items.map((line) => [line.product_name_snapshot, `${quantity(line.quantity)} ${line.unit_snapshot}`,
              money(line.unit_price), money(line.line_total)])} /></div>
        </section>}
        {item.reversal_reason && <Card><h2>Reversal reason</h2><p>{item.reversal_reason}</p></Card>}
        {item.reversal_of && <div><Action to={`/history/${item.reversal_of}`} tone="secondary">View original record</Action></div>}
        {item.reversal_id && <div><Action to={`/history/${item.reversal_id}`} tone="secondary">View reversal record</Action></div>}
        {(pending || item.status === "posted" && !item.reversal_of) ? <div><ReviewAction title="Reverse transaction"
          explanation={`${reversalEffects[item.type]} This records accounting effects only.`}
          endpoint={`/transactions/${id}/reverse`} onSaved={() => { setSaved(true); entry.retry(); }} /></div> : null}
      </>}
    </div>
  </>;
}
