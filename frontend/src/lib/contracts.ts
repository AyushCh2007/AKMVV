export type Unit = "kg" | "g" | "L" | "ml" | "pcs" | "pack";
export type Payment = "cash" | "upi" | "credit";
export type DraftKind = "sale" | "purchase" | "expense" | "credit" | "repayment";
export type Kind = DraftKind | "adjustment";
export const units: Unit[] = ["kg", "g", "L", "ml", "pcs", "pack"];
export const kinds: Record<Kind, string> = {
  sale: "Sale", purchase: "Purchase", expense: "Expense", credit: "Standalone credit",
  repayment: "Repayment", adjustment: "Stock adjustment",
};
export const draftTitles: Record<DraftKind, string> = {
  sale: "New sale", purchase: "New purchase", expense: "New expense",
  credit: "Add credit", repayment: "Record repayment",
};
export const payments: Record<Payment, string> = { cash: "Cash", upi: "UPI", credit: "Credit" };

export type Page<T> = { items: T[]; total: number; limit: number; offset: number };
export type Shop = { id: string; name: string; phone: string | null; address: string | null; timezone: string };
export type RepaymentContext = { source_draft_id: string; customer_name: string; expires_at: string };
export type Product = {
  id: string; name: string; category: string; unit: Unit; stock_qty: string;
  low_stock_threshold: string | null; low_stock: boolean;
  cost_price: string | null; selling_price: string; active: boolean;
};
export type Customer = { id: string; name: string; phone: string | null; address: string | null; active: boolean; balance: string };
export type Movement = {
  id: string; transaction_id: string; reason: string; created_at: string;
  quantity_delta: string; quantity_before: string; quantity_after: string;
};
export type Entry = { id: string; transaction_id: string; reason: string; created_at: string; amount_delta: string };
export type Ledger = Page<Entry> & { balance: string; customer_id: string };
export type Transaction = {
  id: string; type: Kind; business_date: string; amount: string; payment_method: Payment | null;
  customer_id: string | null; customer_name_snapshot: string | null; supplier_name: string | null;
  category: string | null; description: string | null; status: "posted" | "reversed";
  reversal_of: string | null; created_at: string;
};
export type TransactionDetail = Transaction & {
  items: { product_id: string; product_name_snapshot: string; unit_snapshot: Unit;
    quantity: string; unit_price: string; line_total: string; cost_snapshot: string | null }[];
  reversal_reason: string | null; reversal_id: string | null; cogs: string | null;
  gross_profit: string | null; cash_received: string; upi_received: string;
};
export type DraftItem = { product_id: string | null; quantity: string | null; unit_price: string | null; unit: Unit | null };
export type DraftPayload = {
  type: DraftKind; items: DraftItem[] | null; amount: string | null; payment_method: Payment | null;
  customer_id: string | null; supplier_name: string | null; category: string | null;
  description: string | null; business_date: string | null;
};
export type VoiceContext = {
  issues: { field: string; message: string; candidates: { id: string; name: string }[] }[];
  price_sources: Record<string, "catalog" | "spoken" | "spoken_total">;
};
export type Draft = {
  draft_id: string; version: number; status: "pending" | "committed" | "cancelled" | "expired";
  payload: DraftPayload; calculated_total: string | null; missing_fields: string[];
  warnings: string[]; can_confirm: boolean; expires_at: string; correction_counts: Record<string, number>;
  voice_context?: VoiceContext | null;
};
export type CorrectionResult = { draft: Draft; applied: boolean; message: string };
type QueryEntity = { id: string; name: string };
export type VoiceQueryResult =
  | { status: "answered"; kind: "stock"; entity: QueryEntity; quantity: string; unit: Unit }
  | { status: "answered"; kind: "balance"; entity: QueryEntity; balance: string }
  | { status: "clarification"; kind: "stock" | "balance"; issue: VoiceContext["issues"][number] };
export type Posted = {
  transaction_id: string; status: "posted"; customer_id: string | null; balance: string | null;
  stock_updates: { product_id: string; quantity_before: string; quantity_after: string }[];
};
export type Dashboard = {
  from_date: string; to_date: string; today: string; sales_revenue: string; cash_sales: string;
  upi_sales: string; credit_sales: string; repayments: string; cash_received: string; upi_received: string;
  purchases: string; expenses: string; outstanding_dues: string; cogs: string | null;
  low_stock_count: number;
  gross_profit: string | null; estimated_profit: string | null;
  daily_series: { business_date: string; sales_revenue: string }[]; recent_transactions: Transaction[];
};
