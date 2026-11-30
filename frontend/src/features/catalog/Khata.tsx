import { BookOpen, Plus, UserRound } from "lucide-react";
import { useRef, useState } from "react";
import { Link, navigate } from "../../app/navigation";
import { Action, Badge, Button, Card, Empty, ErrorNotice, Field, Header, Loading, Notice, Pager } from "../../components/ui";
import { api, ApiError, query, useResource } from "../../lib/api";
import type { Customer, Dashboard, Ledger, Page } from "../../lib/contracts";
import { day, label, money } from "../../lib/format";

const limit = 12;
export function Khata() {
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const page = useResource<Page<Customer>>("/customers" + query({ limit, offset, search }));
  const totals = useResource<Pick<Dashboard, "outstanding_dues">>("/dashboard");
  return <>
    <Header title="Digital Khata" actions={<Action to="/khata/new"><Plus aria-hidden /> Add customer</Action>} />
    <div className="stack">
      <Card className="balance-panel"><div className="flex items-center gap-2 text-sm"><BookOpen aria-hidden size={18} />Total outstanding dues</div>
        {totals.data ? <strong className="metric-value" data-testid="khata-total">{money(totals.data.outstanding_dues)}</strong> : totals.loading && <p role="status">Loading dues…</p>}
        <ErrorNotice error={totals.error} retry={totals.retry} />
      </Card>
      <Field label="Search customers"><input type="search" maxLength={120} placeholder="Find a customer" value={search}
        onChange={(event) => { setSearch(event.target.value); setOffset(0); }} /></Field>
      {page.loading && <Loading />}
      <ErrorNotice error={page.error} retry={page.retry} />
      {page.data && <>
        {!page.data.items.length && <Empty>{search ? "No customers match your search." : "No customers yet."}</Empty>}
        {page.data.items.length > 0 && <div className="record-list catalog-records">
          <div className="catalog-columns" aria-hidden><span>Customer</span><span>Status</span><span>Balance</span></div>
          {page.data.items.map((item) => {
            const settled = /^0(?:\.0+)?$/.test(item.balance);
            return <Link className="entry-row customer-row" key={item.id} href={`/khata/${item.id}`}>
              <div className="catalog-primary"><span className="icon-tile"><UserRound aria-hidden /></span>
                <div><strong>{item.name}</strong><small>{item.phone ?? "Customer ledger"}</small></div>
              </div>
              <div className="catalog-detail"><Badge tone={settled ? "success" : "warning"}>{settled ? "Settled" : "Outstanding"}</Badge></div>
              <span className={`entry-value ${settled ? "balance-settled" : "balance-due"}`}>{money(item.balance)}</span>
            </Link>;
          })}
        </div>}
        <Pager {...page.data} onPage={setOffset} />
      </>}
    </div>
  </>;
}

export function CustomerLedger({ id }: { id: string }) {
  const customer = useResource<Customer>(`/customers/${id}`);
  const [offset, setOffset] = useState(0);
  const ledger = useResource<Ledger>(`/customers/${id}/ledger` + query({ limit, offset }));
  return <>
    <Header title="Customer ledger" back="/khata" actions={customer.data &&
      <Action to={`/khata/${id}/edit`} tone="secondary">Edit customer</Action>} />
    <div className="stack">
      {customer.loading && <Loading />}
      <ErrorNotice error={customer.error} retry={customer.retry} />
      {customer.data && <Card className="stack">
        <h2>{customer.data.name}</h2>
        <div className="ledger-balance">
          <div className="text-sm text-secondary">Outstanding balance</div>
          <strong className="metric-value" data-testid="customer-balance">{money(ledger.data?.balance ?? customer.data.balance)}</strong>
        </div>
        {!customer.data.active && <div><Badge tone="muted">Archived</Badge></div>}
        {customer.data.phone && <p>{customer.data.phone}</p>}
        {customer.data.address && <p>{customer.data.address}</p>}
        <div className="actions">
          {customer.data.active && <Action to={`/new/credit?customer=${id}`}>Add credit</Action>}
          <Action to={`/new/repayment?customer=${id}`} tone="secondary">Record repayment</Action>
        </div>
      </Card>}
      <h2>Ledger history</h2>
      {ledger.loading && <Loading />}
      <ErrorNotice error={ledger.error} retry={ledger.retry} />
      {ledger.data && <>
        {!ledger.data.items.length && <Empty>No ledger entries yet.</Empty>}
        {ledger.data.items.map((entry) => <Link className="entry-row" key={entry.id} href={`/history/${entry.transaction_id}`}>
          <span><strong>{label(entry.reason)}</strong><small>{day(entry.created_at)}</small></span>
          <span className={`entry-value ${entry.amount_delta.startsWith("-") ? "ledger-repayment" : "balance-due"}`}>
            {entry.amount_delta.startsWith("-") ? "" : "+"}{money(entry.amount_delta)}</span>
        </Link>)}
        <Pager {...ledger.data} onPage={setOffset} />
      </>}
    </div>
  </>;
}

export function CustomerEditor({ id }: { id?: string }) {
  if (id) return <ExistingCustomer id={id} />;
  return <CustomerForm />;
}

function ExistingCustomer({ id }: { id: string }) {
  const item = useResource<Customer>(`/customers/${id}`);
  if (item.data) return <CustomerForm customer={item.data} />;
  return <><Header title="Edit customer" back={`/khata/${id}`} />{item.loading && <Loading />}
    <ErrorNotice error={item.error} retry={item.retry} /></>;
}

function CustomerForm({ customer }: { customer?: Customer }) {
  const back = customer ? `/khata/${customer.id}` : "/khata";
  const [form, setForm] = useState({
    name: customer?.name ?? "", phone: customer?.phone ?? "", address: customer?.address ?? "", active: customer?.active ?? true,
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const submitting = useRef(false);
  const uncertain = !customer && error instanceof ApiError && error.uncertain;
  return <div className="form-page">
    <Header title={customer ? "Edit customer" : "Add customer"} back={back} />
    <Card><form className="stack" onSubmit={async (event) => {
      event.preventDefault();
      if (submitting.current || uncertain) return;
      submitting.current = true;
      setBusy(true);
      setError(undefined);
      try {
        const saved = await api<Customer>(customer ? `/customers/${customer.id}` : "/customers", {
          method: customer ? "PATCH" : "POST",
          body: { name: form.name, phone: form.phone || null, address: form.address || null, ...(customer && { active: form.active }) },
        });
        navigate(`/khata/${saved.id}`);
      } catch (cause) { setError(cause); }
      finally { setBusy(false); submitting.current = false; }
    }}>
      <ErrorNotice error={error} />
      {uncertain && <Notice>Check Digital Khata for the customer before attempting to add them again.</Notice>}
      <fieldset className="form-grid" disabled={busy || uncertain}>
        <Field label="Customer name"><input required maxLength={120} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
        <Field label="Phone (optional)"><input type="tel" maxLength={40} value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} /></Field>
        <Field label="Address (optional)"><textarea maxLength={500} value={form.address} onChange={(e) => setForm({ ...form, address: e.target.value })} /></Field>
        {customer && <Field label="Customer status"><select value={form.active ? "active" : "archived"} onChange={(e) => setForm({ ...form, active: e.target.value === "active" })}>
          <option value="active">Active</option><option value="archived">Archived</option>
        </select></Field>}
      </fieldset>
      <div className="actions"><Action to={back} tone="secondary">{uncertain ? "Check Digital Khata" : "Cancel"}</Action>
        <Button type="submit" disabled={busy || uncertain}>{busy ? "Saving…" : "Save customer"}</Button></div>
    </form></Card>
  </div>;
}
