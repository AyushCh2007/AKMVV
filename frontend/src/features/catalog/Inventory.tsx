import { ChevronRight, ListFilter, Package, Plus } from "lucide-react";
import { type FormEvent, useRef, useState } from "react";
import { Link, navigate } from "../../app/navigation";
import { ReviewAction } from "../../components/ReviewAction";
import { Action, Badge, Button, Card, Empty, ErrorNotice, Field, Header, Loading, Notice, Pager } from "../../components/ui";
import { api, query, useResource } from "../../lib/api";
import { useProducts } from "../../lib/catalog";
import { type Movement, type Page, type Product, type Unit, units } from "../../lib/contracts";
import { day, label, money, quantity, stockQuantity, unitLabel } from "../../lib/format";
import { useReplay } from "../../lib/replay";

const limit = 12;
export function Inventory({ initialLowStock = false }: { initialLowStock?: boolean }) {
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [lowStock, setLowStock] = useState(initialLowStock);
  const [offset, setOffset] = useState(0);
  const catalog = useProducts();
  const data = useResource<Page<Product>>("/products" + query({ search, category, offset, limit, low_stock: lowStock ? "true" : undefined }));
  const categories = [...new Set(catalog.data.map((item) => item.category))].sort();
  return <>
    <Header title="Inventory" actions={<Action to="/inventory/new"><Plus aria-hidden /> Add product</Action>} />
    <div className="stack">
      <Card className="stack filter-panel">
        <div className="filter-grid">
          <Field label="Search products"><input type="search" maxLength={120} placeholder="Find a product" value={search}
            onChange={(event) => { setSearch(event.target.value); setOffset(0); }} /></Field>
          <Field label="Product category"><select value={category} onChange={(event) => {
            setCategory(event.target.value); setOffset(0);
          }}>
            <option value="">All categories</option>
            {categories.map((value) => <option key={value}>{value}</option>)}
          </select></Field>
        </div>
        <ErrorNotice error={catalog.error} retry={catalog.retry} />
        <div><Button tone={lowStock ? "primary" : "secondary"} aria-pressed={lowStock}
          onClick={() => { setLowStock(!lowStock); setOffset(0); }}><ListFilter aria-hidden />Low stock only</Button></div>
      </Card>
      {data.loading && <Loading />}
      <ErrorNotice error={data.error} retry={data.retry} />
      {data.data && <>
        <p className="record-count">{data.data.total} {data.data.total === 1 ? "product" : "products"}</p>
        {!data.data.items.length && <Empty>{search || category || lowStock ? "No products match your filters." : "No products yet."}</Empty>}
        {data.data.items.length > 0 && <div className="record-list catalog-records">
          <div className="catalog-columns" aria-hidden><span>Product / category</span><span>Available stock</span><span>Selling price</span></div>
          {data.data.items.map((item) => <Link key={item.id} className="entry-row inventory-row" href={`/inventory/${item.id}`}>
            <div className="catalog-primary"><span className="icon-tile"><Package aria-hidden /></span>
              <div className="min-w-0"><strong dir="auto">{item.name}</strong><small>{item.category}</small></div>
            </div>
            <div className="catalog-detail"><small>{stockQuantity(item.stock_qty, item.unit)} in stock</small>
              {item.low_stock && <Badge tone="warning">Low stock</Badge>}</div>
            <span className="entry-value">{money(item.selling_price)}<small className="block">per {unitLabel(item.unit)}</small></span>
          </Link>)}
        </div>}
        <Pager {...data.data} onPage={setOffset} />
      </>}
    </div>
  </>;
}

export function ProductDetail({ id }: { id: string }) {
  const product = useResource<Product>(`/products/${id}`);
  const [offset, setOffset] = useState(0);
  const moves = useResource<Page<Movement>>(`/products/${id}/stock-movements` + query({ limit, offset }));
  const [saved, setSaved] = useState(false);
  const item = product.data;
  return <>
    <Header title="Product details" back="/inventory" actions={item &&
      <Action to={`/inventory/${id}/edit`} tone="secondary">Edit product</Action>} />
    <div className="stack">
      {product.loading && <Loading />}
      <ErrorNotice error={product.error} retry={product.retry} />
      {item && <>
        <Card>
          <div className="stack">
            <div className="actions"><Badge>{item.category}</Badge>{!item.active && <Badge tone="muted">Archived</Badge>}
              {item.low_stock && <Badge tone="warning">Low stock</Badge>}</div>
            <h2>{item.name}</h2>
            <div><div className="text-sm text-secondary">Available stock</div>
              <strong data-testid="product-stock" className="metric-value">{stockQuantity(item.stock_qty, item.unit)}</strong></div>
            <dl className="detail-data">
              <div><dt>Selling price</dt><dd>{money(item.selling_price)} / {item.unit}</dd></div>
              <div><dt>Cost price</dt><dd>{money(item.cost_price)}{item.cost_price !== null ? ` / ${item.unit}` : ""}</dd></div>
              <div><dt>Low-stock threshold</dt><dd>{item.low_stock_threshold == null ? "Disabled" : stockQuantity(item.low_stock_threshold, item.unit)}</dd></div>
            </dl>
            <div><ReviewAction title="Adjust stock" unit={item.unit} endpoint={`/products/${id}/adjustments`}
              explanation="The adjustment records a stock movement with the previous and updated quantities."
              onSaved={() => { setSaved(true); product.retry(); moves.retry(); }} /></div>
          </div>
        </Card>
        {saved && <Notice success>Stock adjustment recorded.</Notice>}
        <h2>Stock movements</h2>
        {moves.loading && <Loading />}
        <ErrorNotice error={moves.error} retry={moves.retry} />
        {moves.data && <>
          {!moves.data.items.length && <Empty>No stock movements yet.</Empty>}
          {moves.data.items.map((move) => <Link className="entry-row" key={move.id} href={`/history/${move.transaction_id}`}>
            <span><strong>{label(move.reason)}</strong><small>{day(move.created_at)} · {quantity(move.quantity_before)} → {stockQuantity(move.quantity_after, item.unit)}</small></span>
            <span className="entry-value">{Number(move.quantity_delta) > 0 ? "+" : ""}{stockQuantity(move.quantity_delta, item.unit)}</span>
          </Link>)}
          <Pager {...moves.data} onPage={setOffset} />
        </>}
      </>}
    </div>
  </>;
}

type ProductBody = {
  name: string; category: string; unit: Unit; selling_price: string; cost_price: string | null;
  low_stock_threshold: string | null;
  initial_stock?: string; active?: boolean;
};

export function ProductEditor({ id }: { id?: string }) {
  if (id) return <ExistingProduct id={id} />;
  return <ProductForm />;
}

function ExistingProduct({ id }: { id: string }) {
  const item = useResource<Product>(`/products/${id}`);
  if (item.data) return <ProductForm product={item.data} />;
  return <><Header title="Edit product" back={`/inventory/${id}`} />{item.loading && <Loading />}
    <ErrorNotice error={item.error} retry={item.retry} /></>;
}

function ProductForm({ product }: { product?: Product }) {
  const back = product ? `/inventory/${product.id}` : "/inventory";
  const opening = useReplay<ProductBody>("akmvv:opening-stock");
  const initial = product ?? opening.attempt?.body;
  const [form, setForm] = useState<ProductBody>({
    name: initial?.name ?? "", category: initial?.category ?? "", unit: initial?.unit ?? "kg",
    selling_price: initial?.selling_price ?? "", cost_price: initial?.cost_price ?? "",
    low_stock_threshold: initial?.low_stock_threshold ?? null,
    ...(product ? { active: product.active } : { initial_stock: opening.attempt?.body.initial_stock ?? "0" }),
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>();
  const working = useRef(false);
  const pending = !product && opening.attempt;
  const unitChanged = Boolean(product && product.unit !== form.unit);
  const set = <K extends keyof ProductBody>(key: K, value: ProductBody[K]) => setForm((previous) => ({ ...previous, [key]: value }));

  async function save(event: FormEvent) {
    event.preventDefault();
    if (working.current) return;
    working.current = true;
    setSaving(true);
    setError(undefined);
    const body = { ...form, cost_price: form.cost_price || null, low_stock_threshold: unitChanged ? null : form.low_stock_threshold || null };
    try {
      const result = product
        ? await api<Product>(`/products/${product.id}`, { method: "PATCH", body })
        : await opening.send<Product>("/products", body);
      if (result) navigate(`/inventory/${result.id}`);
    } catch (cause) { setError(cause); }
    finally { working.current = false; setSaving(false); }
  }

  return <div className="form-page">
    <Header title={product ? "Edit product" : "Add product"} back={back} />
    <Card><form className="stack" onSubmit={(event) => void save(event)}>
      <ErrorNotice error={error ?? (!product && opening.error)} />
      {pending && !saving && <Notice>The save outcome is unknown. Retry to recover the original product.</Notice>}
      <fieldset disabled={saving || Boolean(pending)} className="stack product-fields">
        <h2>Product details</h2>
        <div className="form-grid two">
          <Field label="Product name"><input required value={form.name} maxLength={120} onChange={(e) => set("name", e.target.value)} /></Field>
          <Field label="Category"><input required value={form.category} maxLength={120} onChange={(e) => set("category", e.target.value)} /></Field>
          <Field label="Unit"><select value={form.unit} onChange={(e) => set("unit", e.target.value as Unit)}>{units.map((unit) => <option key={unit}>{unit}</option>)}</select></Field>
        </div>
        <h2>Pricing</h2>
        <div className="form-grid two">
          <Field label="Cost price (₹)"><input inputMode="decimal" pattern="[0-9]+(\.[0-9]{1,2})?" value={form.cost_price ?? ""} onChange={(e) => set("cost_price", e.target.value)} /></Field>
          <Field label="Selling price (₹)"><input required inputMode="decimal" pattern="[0-9]+(\.[0-9]{1,2})?" value={form.selling_price} onChange={(e) => set("selling_price", e.target.value)} /></Field>
        </div>
        <h2>Stock and alerts</h2>
        <div className="form-grid two">
          {product ? <Field label="Current stock" hint="Use Adjust stock on the product page."><input readOnly value={stockQuantity(product.stock_qty, product.unit)} /></Field>
            : <Field label="Opening stock"><input required inputMode="decimal" pattern="[0-9]+(\.[0-9]{1,3})?" value={form.initial_stock} onChange={(e) => set("initial_stock", e.target.value)} /></Field>}
          <Field label={`Low-stock threshold (${form.unit})`}
            hint={unitChanged ? "Save the new unit before setting a threshold." : "Leave blank to disable the alert."}>
            <input disabled={unitChanged} inputMode="decimal" pattern="[0-9]+(\.[0-9]{1,3})?"
              value={unitChanged ? "" : form.low_stock_threshold ?? ""} onChange={(e) => set("low_stock_threshold", e.target.value || null)} />
          </Field>
          {product && <Field label="Listing status"><select value={form.active ? "active" : "archived"} onChange={(e) => set("active", e.target.value === "active")}>
            <option value="active">Active</option><option value="archived">Archived</option>
          </select></Field>}
        </div>
      </fieldset>
      <div className="actions"><Action to={back} tone="secondary">Cancel</Action>
        <Button type="submit" disabled={saving}>{saving ? "Saving…" : pending ? "Retry same request" : "Save product"}<ChevronRight aria-hidden /></Button>
      </div>
    </form></Card>
  </div>;
}
