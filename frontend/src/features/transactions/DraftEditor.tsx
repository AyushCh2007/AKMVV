import { Check, Plus, Trash2 } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { navigate } from "../../app/navigation";
import { Action, Button, Card, ErrorNotice, Field, Header, Loading, Notice } from "../../components/ui";
import { api, ApiError, useResource } from "../../lib/api";
import { useCustomers, useProducts } from "../../lib/catalog";
import { type CorrectionResult, type Customer, type Draft, type DraftItem, type DraftKind, type DraftPayload, type Payment, type Posted, type Transaction,
  type Product, type RepaymentContext, type Unit, draftTitles, payments } from "../../lib/contracts";
import { day, money, quantity, today } from "../../lib/format";
import { restore, store, useReplay } from "../../lib/replay";
import { useConnection } from "../../lib/connectivity";
import { stopFeedback } from "../voice/audio";
import { feedbackText, receiptFeedback, speakFeedback, type FeedbackMode } from "../voice/feedback";
import { activeVoiceDraft, voicePreferences } from "../voice/preferences";
import { Clarification } from "../voice/Clarification";

const blankLine: DraftItem = { product_id: null, quantity: null, unit_price: null, unit: null };
const dateLabel = "Business date";
const decimalMoney = "[0-9]+(\\.[0-9]{1,2})?";
const decimalQuantity = "[0-9]+(\\.[0-9]{1,3})?";
const empty = (kind: DraftKind, customer: string | null): DraftPayload => ({
  type: kind, items: kind === "sale" || kind === "purchase" ? [{ ...blankLine }] : null,
  amount: null, payment_method: kind === "sale" || kind === "repayment" ? "cash" : null, customer_id: customer,
  supplier_name: null, description: null, category: null, business_date: today(),
});

function scaled(value: string | null, decimals: number): bigint | null {
  if (!value || !/^\d+(\.\d+)?$/.test(value)) return null;
  const [whole, fraction = ""] = value.split(".");
  if (fraction.length > decimals) return null;
  return BigInt(whole + fraction.padEnd(decimals, "0"));
}

function linePaise(item: DraftItem): bigint | null {
  const qty = scaled(item.quantity, 3);
  const price = scaled(item.unit_price, 2);
  return qty === null || price === null ? null : (qty * price + 500n) / 1000n;
}

function paiseText(paise: bigint) {
  return `${paise / 100n}.${String(paise % 100n).padStart(2, "0")}`;
}

function allLineTotals(items: DraftItem[]) {
  const amounts = items.map(linePaise);
  return amounts.every((value) => value !== null) ? paiseText(amounts.reduce<bigint>((sum, value) => sum + (value ?? 0n), 0n)) : null;
}

function unitsFor(unit?: Unit): Unit[] {
  if (unit === "kg" || unit === "g") return ["kg", "g"];
  if (unit === "L" || unit === "ml") return ["L", "ml"];
  return unit ? [unit] : [];
}

function ItemsEditor({ items, change, products, purchase, voice }: {
  items: DraftItem[]; change: (items: DraftItem[]) => void; products: Product[]; purchase: boolean; voice?: Draft["voice_context"];
}) {
  function update(index: number, item: DraftItem) {
    change(items.map((row, i) => index === i ? item : row));
  }
  return <section className="stack" aria-label="Line items">
    <h2>Line items</h2>
    {items.map((item, index) => {
      const product = products.find((one) => one.id === item.product_id);
      const total = linePaise(item);
      return <div className="draft-item stack" key={index}>
        <div className="flex items-end gap-2">
          <div className="min-w-0 flex-1"><Field label={`Product ${index + 1}`}>
            <select required value={item.product_id ?? ""} onChange={(event) => {
              const picked = products.find((option) => option.id === event.target.value);
              if (voice && picked) {
                const recognizedUnit = item.unit && unitsFor(picked.unit).includes(item.unit) ? item.unit : picked.unit;
                update(index, { ...item, product_id: picked.id, unit: recognizedUnit,
                  unit_price: item.unit_price && voice.price_sources[index] !== "catalog" && recognizedUnit === item.unit
                    ? item.unit_price : purchase || recognizedUnit !== picked.unit ? null : picked.selling_price });
                return;
              }
              update(index, { ...item, product_id: picked?.id ?? null, unit: picked?.unit ?? null,
                unit_price: purchase ? picked?.cost_price ?? null : picked?.selling_price ?? null });
            }}>
              <option value="">Choose a product</option>
              {item.product_id && !product && <option value={item.product_id}>Product unavailable</option>}
              {products.map((option) => <option key={option.id} value={option.id}>{option.name} ({option.unit})
                {voice && products.some((one) => one.id !== option.id && one.name === option.name) ? ` · ${option.id.slice(0, 8)}` : ""}
              </option>)}
            </select>
          </Field></div>
          {items.length > 1 && <Button tone="plain" aria-label={`Remove item ${index + 1}`} onClick={() => change(items.filter((_, i) => i !== index))}><Trash2 aria-hidden /></Button>}
        </div>
        <div className="form-grid draft-line-fields">
          <Field label={`Quantity ${index + 1}`}>
            <input required inputMode="decimal" pattern={decimalQuantity} value={item.quantity ?? ""} onChange={(e) => update(index, { ...item, quantity: e.target.value || null })} />
          </Field>
          <Field label={`Unit ${index + 1}`}>
            <select required={Boolean(voice)} value={item.unit ?? (voice ? "" : product?.unit) ?? ""} onChange={(e) => update(index, {
              ...item, unit: (e.target.value || null) as Unit | null, unit_price: null,
            })}>
              {!product && <option value="">Pick item</option>}
              {voice && product && <option value="">Pick unit</option>}
              {unitsFor(product?.unit).map((unit) => <option key={unit}>{unit}</option>)}
            </select>
          </Field>
          <Field label={`${purchase ? "Unit cost" : "Unit price"} ${index + 1} (₹)`}>
            <input required inputMode="decimal" pattern={decimalMoney} value={item.unit_price ?? ""} onChange={(e) => update(index, { ...item, unit_price: e.target.value || null })} />
          </Field>
        </div>
        {total !== null && <p className="text-right text-sm text-secondary">Line total <strong className="text-ink">{money(paiseText(total))}</strong></p>}
      </div>;
    })}
    <div><Button tone="secondary" disabled={items.length >= 100} onClick={() => change([...items, { ...blankLine }])}><Plus aria-hidden /> Add product</Button></div>
  </section>;
}

type EditorState = { payload: DraftPayload; draft: Draft | null; reviewing: boolean };
type Confirmation = { confirmed: true; version: number };

export function ResumeDraft({ kind, draftId, editing, onContinueVoice }: {
  kind: DraftKind; draftId: string; editing: boolean; onContinueVoice: (context: RepaymentContext) => void;
}) {
  const current = useResource<Draft>(`/drafts/${draftId}`);
  if (current.loading) return <Loading />;
  if (current.error) return <ErrorNotice error={current.error} retry={current.retry} />;
  if (!current.data || current.data.payload.type !== kind) return <Notice>This draft does not match this transaction form.</Notice>;
  return <DraftEditor kind={kind} initialDraft={current.data} startEditing={editing} onContinueVoice={onContinueVoice} />;
}

export function DraftEditor({ kind, customerId, initialDraft, startEditing, onContinueVoice }: {
  kind: DraftKind; customerId?: string; initialDraft?: Draft; startEditing?: boolean;
  onContinueVoice?: (context: RepaymentContext) => void;
}) {
  const slot = `akmvv:draft:${kind}:${initialDraft?.draft_id ?? customerId ?? ""}`;
  const [state, setState] = useState<EditorState>(() => {
    const saved = restore<EditorState>(slot);
    if (saved && (!initialDraft || saved.draft?.version === initialDraft.version ||
      initialDraft.status === "committed" || saved.draft === null)) {
      return startEditing && initialDraft?.status === "pending" ? { ...saved, reviewing: false } : saved;
    }
    return { payload: initialDraft?.payload ?? empty(kind, customerId ?? null),
      draft: initialDraft ?? null, reviewing: Boolean(initialDraft) && !startEditing };
  });
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const [receipt, setReceipt] = useState(() => restore<Posted>(`${slot}:receipt`));
  const { online } = useConnection();
  const completed = useResource<Transaction>(receipt ? `/transactions/${receipt.transaction_id}` : "");
  const announceReceipt = useRef(false);
  const sending = useRef(false);
  const headline = useRef<HTMLHeadingElement>(null);
  const posting = useReplay<Confirmation>(`${slot}:confirmation`);
  const { payload, draft, reviewing } = state;
  const voice = draft?.voice_context;
  const prefs = voicePreferences();
  const mode = voice && draft && prefs.language === "auto"
    ? restore<FeedbackMode>(`${activeVoiceDraft}:feedback:${draft.draft_id}`) ?? "en" : voice ? prefs.language : "en";
  useEffect(() => () => stopFeedback(), []);
  useEffect(() => {
    if (!online) {
      announceReceipt.current = false;
      stopFeedback();
    } else if (receipt && announceReceipt.current && !completed.loading) {
      announceReceipt.current = false;
      speakFeedback(receiptFeedback(kind, receipt, completed.data), mode, prefs.feedback);
    }
  }, [online, receipt, completed.loading, completed.data, kind, mode, prefs.feedback]);
  const sourceId = receipt && voice && kind === "sale" && draft.payload.payment_method === "credit" ? draft.draft_id : null;
  const { data: followUp } = useResource<RepaymentContext>(sourceId ? `/voice/repayment-context/${sourceId}` : "");
  const [expiredContext, setExpiredContext] = useState<string>();
  const expiresAt = followUp?.expires_at;
  useEffect(() => {
    if (!sourceId || !expiresAt) return;
    const timer = window.setTimeout(() => setExpiredContext(sourceId), Math.max(0, Date.parse(expiresAt) - Date.now()));
    return () => window.clearTimeout(timer);
  }, [sourceId, expiresAt]);
  const back = customerId ? `/khata/${customerId}` : kind === "purchase" ? "/purchases" :
    kind === "expense" ? "/expenses" : kind === "sale" ? "/" : "/khata";
  const productOptions = useProducts();
  const customerOptions = useCustomers();
  const products = productOptions.data;
  const needsCustomer = kind === "credit" || kind === "repayment" || kind === "sale" && payload.payment_method === "credit";
  const chosenCustomer = useResource<Customer>(payload.customer_id ? `/customers/${payload.customer_id}` : "");
  const customer = chosenCustomer.data?.id === payload.customer_id ? chosenCustomer.data : customerOptions.data.find((one) => one.id === payload.customer_id);
  const entered = scaled(payload.amount, 2);
  const quote = payload.items ? allLineTotals(payload.items) : entered === null ? null : paiseText(entered);
  const beforeBalance = scaled(customer?.balance ?? null, 2);
  const afterBalance = entered !== null && beforeBalance !== null
    ? kind === "credit" ? beforeBalance + entered : beforeBalance - entered : null;
  const active = !busy && !posting.busy;
  const reviewError = error ?? posting.error;
  const expired = reviewError instanceof ApiError && ["draft_expired", "draft_cancelled", "not_found"].includes(reviewError.code);
  const stale = reviewError instanceof ApiError && reviewError.code === "stale_draft";

  useEffect(() => {
    store(slot, state);
  }, [slot, state]);
  useEffect(() => {
    if (reviewing || receipt) {
      window.scrollTo(0, 0);
      headline.current?.focus({ preventScroll: true });
    }
  }, [reviewing, receipt]);

  function change<K extends keyof DraftPayload>(field: K, value: DraftPayload[K]) {
    setState((old) => ({ ...old, payload: { ...old.payload, [field]: value } }));
  }

  async function review(event: FormEvent) {
    event.preventDefault();
    if (sending.current || posting.attempt) return;
    sending.current = true;
    setBusy(true);
    setError(undefined);
    posting.clearError();
    try {
      const edited = {
        items: payload.items, amount: payload.items && !voice ? null : payload.amount, business_date: payload.business_date,
        payment_method: payload.payment_method, customer_id: needsCustomer ? payload.customer_id : null,
        supplier_name: payload.supplier_name, category: payload.category, description: payload.description,
      };
      const next = draft
        ? await api<Draft>(`/drafts/${draft.draft_id}`, { method: "PATCH", body: { ...edited, version: draft.version } })
        : await api<Draft>("/drafts", { method: "POST", body: { ...edited, type: kind } });
      const nextState = { payload: next.payload, draft: next, reviewing: true };
      store(slot, nextState);
      setState(nextState);
    } catch (cause) { setError(cause); }
    finally { sending.current = false; setBusy(false); }
  }

  async function refresh() {
    if (!draft || sending.current) return;
    sending.current = true;
    setBusy(true);
    setError(undefined);
    posting.clearError();
    try {
      const latest = await api<Draft>(`/drafts/${draft.draft_id}`);
      if (latest.status === "pending") setState({ draft: latest, payload: latest.payload, reviewing: true });
      else setError(new ApiError(`This draft is ${latest.status}.`, 409, `draft_${latest.status}`));
    } catch (cause) { setError(cause); }
    finally { sending.current = false; setBusy(false); }
  }

  async function selectCandidate(field: string, candidateId: string) {
    if (!draft || sending.current || posting.attempt || expired || stale) return;
    sending.current = true;
    setBusy(true);
    setError(undefined);
    posting.clearError();
    try {
      const { draft: next } = await api<CorrectionResult>(`/drafts/${draft.draft_id}/correct`, {
        method: "POST", body: { field, candidate_id: candidateId, version: draft.version },
      });
      setState({ payload: next.payload, draft: next, reviewing: true });
      headline.current?.focus();
    } catch (cause) { setError(cause); }
    finally { sending.current = false; setBusy(false); }
  }

  async function cancel() {
    if (sending.current || posting.attempt) return;
    sending.current = true;
    setBusy(true);
    setError(undefined);
    try {
      if (draft) await api(`/drafts/${draft.draft_id}/cancel`, { method: "POST" });
      if (initialDraft?.draft_id === restore<string>(activeVoiceDraft)) store(activeVoiceDraft, null);
      store(slot, null);
      navigate(back);
    } catch (cause) { setError(cause); }
    finally { sending.current = false; setBusy(false); }
  }

  async function confirm() {
    if (!draft || (!draft.can_confirm && !posting.attempt) ||
      !posting.attempt && initialDraft && initialDraft.status !== "pending") return;
    const saved = await posting.send<Posted>(`/drafts/${draft.draft_id}/confirm`, { confirmed: true, version: draft.version });
    if (saved) {
      store(`${slot}:receipt`, saved);
      announceReceipt.current = Boolean(voice);
      setReceipt(saved);
      if (initialDraft?.draft_id === restore<string>(activeVoiceDraft)) store(activeVoiceDraft, null);
    }
  }

  function closeReceipt(destination: string) {
    store(`${slot}:receipt`, null);
    store(slot, null);
    navigate(destination);
  }

  if (receipt) return <div className="form-page stack"
    data-reloadable-receipt={restore<Posted>(`${slot}:receipt`)?.transaction_id === receipt.transaction_id ? "" : undefined}>
    <Header title="Transaction saved" />
    <Card className="stack receipt-panel"><div className="success-icon"><Check aria-hidden /></div>
      <h2 tabIndex={-1} ref={headline}>Saved successfully</h2>
      <p role="status">{feedbackText(receiptFeedback(kind, receipt, completed.data), mode)}</p>
      {receipt.balance !== null && <p>Outstanding balance {money(receipt.balance)}</p>}
      {receipt.stock_updates.length > 0 && <p>Stock updated for {receipt.stock_updates.length} {receipt.stock_updates.length === 1 ? "product" : "products"}.</p>}
      <div className="actions"><Action to={`/history/${receipt.transaction_id}`} onNavigate={() => {
        store(`${slot}:receipt`, null); store(slot, null);
      }}>View transaction</Action>
        {followUp && expiredContext !== sourceId && onContinueVoice && <Button tone="secondary" onClick={() => {
          if (Date.now() < Date.parse(followUp.expires_at)) { stopFeedback(); onContinueVoice(followUp); }
        }}>Continue by voice</Button>}
        <Button tone="secondary" onClick={() => closeReceipt(back)}>Done</Button></div>
    </Card>
  </div>;

  return <div className={`form-page ${kind === "sale" && !reviewing ? "pos-page" : ""}`}>
    <Header title={reviewing ? `Review ${kind === "credit" ? "credit" : kind}` : draftTitles[kind]} back={posting.attempt ? undefined : back} />
    <Card className="stack">
      <ErrorNotice error={reviewError} />
      {Boolean(posting.error) && !posting.attempt && <Notice>Save failed. Review the details before trying again.</Notice>}
      {posting.attempt && !posting.busy && <Notice>The save outcome is unknown. Retry the same confirmation to recover its receipt.</Notice>}
      {expired && !posting.attempt && <div><Button tone="secondary" onClick={() => {
        setState((old) => ({ ...old, draft: null, reviewing: false })); setError(undefined); posting.clearError();
      }}>Start a new draft with these details</Button></div>}
      {stale && !posting.attempt && <div><Button tone="secondary" disabled={busy} onClick={() => void refresh()}>Load latest review</Button></div>}
      {reviewing && draft ? <>
        <h2 tabIndex={-1} ref={headline}>Confirm details</h2>
        <p className="text-secondary">Inventory and balances update after you confirm.</p>
        {initialDraft && initialDraft.status !== "pending" && !posting.attempt &&
          <Notice>This draft is {initialDraft.status}.</Notice>}
        {voice?.issues.map((issue) => <Clarification key={issue.field} issue={issue}
          onSelect={(field, id) => void selectCandidate(field, id)}
          disabled={!active || Boolean(posting.attempt) || expired || stale || draft.status !== "pending"} />)}
        {!!draft.missing_fields.length && <Notice>Enter the missing details before confirming.</Notice>}
        {draft.warnings.map((warning) => <Notice key={warning}>{warning}</Notice>)}
        <dl className="detail-data">
          <div><dt>{dateLabel}</dt><dd>{draft.payload.business_date ? day(draft.payload.business_date) : "—"}</dd></div>
          {draft.payload.payment_method && <div><dt>Payment</dt><dd>{payments[draft.payload.payment_method]}</dd></div>}
          {customer && <div><dt>Customer</dt><dd>{customer.name}</dd></div>}
          {draft.payload.supplier_name && <div><dt>Supplier</dt><dd>{draft.payload.supplier_name}</dd></div>}
          {draft.payload.category && <div><dt>Category</dt><dd>{draft.payload.category}</dd></div>}
          {draft.payload.description && <div><dt>Description</dt><dd>{draft.payload.description}</dd></div>}
        </dl>
        {draft.payload.items?.map((item, index) => <div className="entry-row" key={index}>
          <div><strong>{products.find((product) => product.id === item.product_id)?.name ?? `Item ${index + 1}`}</strong>
            <small>{quantity(item.quantity ?? "")} {item.unit} × {money(item.unit_price)}</small>
            {voice?.price_sources[index] && <small className="block">{{
              catalog: "Catalog price", spoken: "Spoken price", spoken_total: "Unit cost from spoken total",
            }[voice.price_sources[index]]}</small>}</div>
          <span className="entry-value">{linePaise(item) === null ? "—" : money(paiseText(linePaise(item)!))}</span>
        </div>)}
        {voice && draft.payload.items && draft.payload.amount && <p>Stated total {money(draft.payload.amount)}</p>}
        <div className="review-total"><strong>Total</strong><strong>{money(draft.calculated_total)}</strong></div>
        <div className="actions">
          {!posting.attempt && <><Button tone="secondary" disabled={!active} onClick={() => {
            setState((old) => ({ ...old, reviewing: false })); setError(undefined); posting.clearError();
          }}>Edit details</Button><Button tone="plain" disabled={!active} onClick={() => void cancel()}>Cancel draft</Button></>}
          <Button disabled={!active || !posting.attempt && (!draft.can_confirm || Boolean(initialDraft && initialDraft.status !== "pending")) || expired || stale}
            onClick={() => void confirm()}>
            {posting.busy ? "Saving…" : posting.attempt ? "Retry same confirmation" : "Confirm and save"}
          </Button>
        </div>
      </> : <form className="stack" onSubmit={(event) => void review(event)}>
        <fieldset className={`stack ${kind === "sale" ? "pos-fields" : ""}`} disabled={!active || Boolean(posting.attempt)}>
          {payload.items && <div className="stack">
            <div className="form-grid two">
              <Field label={dateLabel}><input type="date" required value={payload.business_date ?? ""} onChange={(e) => change("business_date", e.target.value || null)} /></Field>
              {kind === "purchase" && <Field label="Supplier (optional)"><input maxLength={120} value={payload.supplier_name ?? ""} onChange={(e) => change("supplier_name", e.target.value || null)} /></Field>}
            </div>
            <ErrorNotice error={productOptions.error} retry={productOptions.retry} />
            {productOptions.loading && <Loading />}
            <ItemsEditor items={payload.items} change={(items) => change("items", items)} products={products} purchase={kind === "purchase"} voice={voice} />
            {voice && <Field label="Stated total (₹)" hint="Leave blank to use the calculated line total.">
              <input inputMode="decimal" pattern={decimalMoney} value={payload.amount ?? ""} onChange={(e) => change("amount", e.target.value || null)} />
            </Field>}
          </div>}
          <div className={`stack ${kind === "sale" ? "settlement-panel" : ""}`}>
            {kind === "sale" && <h2>Payment and total</h2>}
            <div className="form-grid two">
              {(kind === "sale" || kind === "repayment") && <Field label="Payment method"><select required
                value={payload.payment_method ?? (voice ? "" : "cash")} onChange={(e) => change("payment_method", (e.target.value || null) as Payment | null)}>
                {voice && <option value="">Choose a payment method</option>}
                <option value="cash">Cash</option><option value="upi">UPI</option>{kind === "sale" && <option value="credit">Credit</option>}
              </select></Field>}
              {needsCustomer && <Field label="Customer" hint={kind === "repayment" && customer ? `Outstanding balance ${money(customer.balance)}` : undefined}>
                <select required value={payload.customer_id ?? ""} onChange={(e) => change("customer_id", e.target.value || null)}>
                  <option value="">Choose a customer</option>
                  {customer && !customerOptions.data.some((one) => one.id === customer.id) && <option value={customer.id}>{customer.name}</option>}
                  {customerOptions.data.map((person) => <option key={person.id} value={person.id}>{person.name}
                    {voice && customerOptions.data.some((one) => one.id !== person.id && one.name === person.name) ? ` · ${person.id.slice(0, 8)}` : ""}
                  </option>)}
                </select>
              </Field>}
              {kind === "expense" && <Field label="Expense category"><input required maxLength={120} value={payload.category ?? ""} onChange={(e) => change("category", e.target.value || null)} /></Field>}
              {!payload.items && <Field label="Amount (₹)"><input required inputMode="decimal" pattern={decimalMoney} value={payload.amount ?? ""} onChange={(e) => change("amount", e.target.value || null)} /></Field>}
              {!payload.items && <Field label={dateLabel}><input type="date" required value={payload.business_date ?? ""} onChange={(e) => change("business_date", e.target.value || null)} /></Field>}
            </div>
            {needsCustomer && <ErrorNotice error={customerOptions.error} retry={customerOptions.retry} />}
            {(kind === "expense" || kind === "credit") && <Field label={kind === "expense" ? "Description" : "Description (optional)"}>
              <textarea required={kind === "expense"} maxLength={500} value={payload.description ?? ""} onChange={(e) => change("description", e.target.value || null)} />
            </Field>}
            {kind === "credit" && <Notice>Use standalone credit for dues that were recorded separately from a sale.</Notice>}
            {(kind === "credit" || kind === "repayment") && afterBalance !== null && (
              afterBalance < 0 ? <Notice>This amount exceeds the currently displayed outstanding balance.</Notice>
                : <div className="review-total"><strong>{kind === "repayment" ? "Remaining balance" : "Balance preview"}</strong>
                  <strong>{money(paiseText(afterBalance))}</strong></div>
            )}
            {quote !== null && <div className="review-total"><strong>Total</strong><strong>{money(quote)}</strong></div>}
          </div>
        </fieldset>
        <div className="actions"><Button tone="secondary" disabled={!active} onClick={() => void cancel()}>{draft ? "Cancel draft" : "Cancel"}</Button>
          <Button type="submit" disabled={!active || expired || stale}>{busy ? "Preparing review…" : "Review transaction"}</Button></div>
      </form>}
    </Card>
  </div>;
}
