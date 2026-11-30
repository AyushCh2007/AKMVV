import { AlertCircle, ChevronLeft, ChevronRight, CircleCheck, X } from "lucide-react";
import { type ButtonHTMLAttributes, type ReactElement, type ReactNode, cloneElement, useEffect, useId, useRef } from "react";
import { Link } from "../app/navigation";
import { message } from "../lib/api";
import { offlineMessage, useConnection } from "../lib/connectivity";

type Tone = "primary" | "secondary" | "danger" | "plain";
export function Button({ tone = "primary", className = "", ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { tone?: Tone }) {
  return <button type="button" {...props} className={`button button-${tone} ${className}`} />;
}
export function Action({ to, children, tone = "primary", className = "", onNavigate }: {
  to: string; children: ReactNode; tone?: Tone; className?: string; onNavigate?: () => void;
}) {
  return <Link href={to} className={`button button-${tone} ${className}`} onClick={onNavigate}>{children}</Link>;
}
export function Header({ title, back, actions, children }: { title: string; back?: string; actions?: ReactNode; children?: ReactNode }) {
  return <header className="page-header">
    {back && <Link href={back} className="back-link"><ChevronLeft aria-hidden /> Back</Link>}
    <div className="page-heading"><h1 tabIndex={-1}>{title}</h1>{actions}</div>
    {children}
  </header>;
}
export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <section className={`card ${className}`}>{children}</section>;
}
export function Field({ label, children, hint }: {
  label: string; children: ReactElement<{ id?: string; "aria-describedby"?: string }>; hint?: string;
}) {
  const id = useId();
  const hintId = hint ? `${id}-hint` : undefined;
  const description = [children.props["aria-describedby"], hintId].filter(Boolean).join(" ");
  return <div className="field"><label htmlFor={id}>{label}</label>
    {cloneElement(children, { id, "aria-describedby": description || undefined })}
    {hint && <small id={hintId}>{hint}</small>}
  </div>;
}
export function ErrorNotice({ error, retry }: { error: unknown; retry?: () => void }) {
  if (!error) return null;
  return <div role="alert" className="notice notice-error"><AlertCircle aria-hidden /><div>
    <p>{message(error)}</p>{retry && <Button tone="secondary" onClick={retry}>Try again</Button>}
  </div></div>;
}
export function Notice({ children, success = false }: { children: ReactNode; success?: boolean }) {
  const Icon = success ? CircleCheck : AlertCircle;
  return <div role="status" className={`notice ${success ? "notice-success" : ""}`}><Icon aria-hidden /><div>{children}</div></div>;
}
export function Loading() {
  return <section className="card" role="status" aria-label="Loading shop data">
    <p className="loading-label">Loading shop data…</p>
    <div className="skeleton" /><div className="skeleton w-2/3" /><div className="skeleton w-4/5" />
  </section>;
}
export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}
export function Badge({ children, tone = "rose" }: { children: ReactNode; tone?: "rose" | "success" | "muted" | "warning" }) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}
export function DataTable({ label, columns, rows }: { label: string; columns: string[]; rows: ReactNode[][] }) {
  return <div className="table-scroll"><table aria-label={label} className="data-table">
    <thead><tr>{columns.map((name) => <th key={name} scope="col">{name}</th>)}</tr></thead>
    <tbody>{rows.map((row, index) => <tr key={index}>{row.map((cell, column) =>
      column === 0 ? <th key={column} scope="row">{cell}</th> : <td key={column}>{cell}</td>,
    )}</tr>)}</tbody>
  </table></div>;
}
export function Pager({ total, offset, limit, onPage }: { total: number; offset: number; limit: number; onPage: (offset: number) => void }) {
  if (total <= limit && offset === 0) return null;
  return <nav className="pager" aria-label="Pagination">
    <Button tone="secondary" disabled={offset === 0} onClick={() => onPage(Math.max(0, offset - limit))} aria-label="Previous page"><ChevronLeft aria-hidden /></Button>
    <span>{Math.min(offset + 1, total)}–{Math.min(total, offset + limit)} of {total}</span>
    <Button tone="secondary" disabled={offset + limit >= total} onClick={() => onPage(offset + limit)} aria-label="Next page"><ChevronRight aria-hidden /></Button>
  </nav>;
}
export function Dialog({ title, children, onClose, busy = false, className = "" }: {
  title: string; children: ReactNode; onClose: () => void; busy?: boolean; className?: string;
}) {
  const { online } = useConnection();
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    const trigger = document.activeElement;
    dialog?.showModal();
    return () => {
      dialog?.close();
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus();
    };
  }, []);
  return <dialog ref={ref} className={`modal ${className}`} aria-label={title}
    onCancel={(event) => { event.preventDefault(); if (!busy) onClose(); }}>
    <div className="modal-heading">
      <h2>{title}</h2><Button tone="plain" aria-label="Close dialog" disabled={busy} onClick={onClose}><X aria-hidden /></Button>
    </div>
    {!online && <Notice>{offlineMessage}</Notice>}
    <div hidden={!online} inert={!online}>{children}</div>
  </dialog>;
}
