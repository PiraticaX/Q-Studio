// Reusable component library (Industrial × Precision). Pages compose these; they do not restyle them.
import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { LuCircleAlert, LuCircleCheck, LuCircleX, LuClock, LuInbox, LuLoader, LuX, LuCircleSlash, LuCircleHelp, LuTimerOff } from "react-icons/lu";
import { ApiError } from "../lib/api";

export function Button({ variant, size, icon, loading, children, className = "", ...rest }:
  { variant?: "primary" | "ghost" | "danger"; size?: "sm"; icon?: React.ReactNode; loading?: boolean } & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  const cls = ["btn", variant, size, !children && icon ? "icon" : "", className].filter(Boolean).join(" ");
  return <button type="button" className={cls} disabled={loading || rest.disabled} {...rest}>
    {loading ? <LuLoader className="spin" size={14} aria-hidden /> : icon}{children}
  </button>;
}

export function Field({ label, hint, error, children, htmlFor }: { label: string; hint?: string; error?: string | null; children: React.ReactNode; htmlFor?: string }) {
  return <div className="field"><label htmlFor={htmlFor}>{label}</label>{children}
    {error ? <div className="error" role="alert">{error}</div> : hint ? <div className="hint">{hint}</div> : null}</div>;
}

export function Panel({ title, actions, children, flush, className = "" }: { title?: React.ReactNode; actions?: React.ReactNode; children: React.ReactNode; flush?: boolean; className?: string }) {
  return <section className={`panel ${className}`}>
    {title !== undefined && <div className="panel-head"><h3>{title}</h3><div className="row">{actions}</div></div>}
    <div className={`panel-body ${flush ? "flush" : ""}`}>{children}</div>
  </section>;
}

export function Badge({ tone, children, title }: { tone?: "ok" | "warn" | "err" | "info" | "accent"; children: React.ReactNode; title?: string }) {
  return <span className={`badge ${tone || ""}`} title={title}>{children}</span>;
}

const STATUS: Record<string, { tone: any; icon: React.ReactNode; label: string }> = {
  queued: { tone: "info", icon: <LuClock size={12} />, label: "Queued" },
  validating: { tone: "info", icon: <LuClock size={12} />, label: "Validating" },
  provisioning: { tone: "info", icon: <LuLoader size={12} />, label: "Provisioning" },
  compiling: { tone: "info", icon: <LuLoader size={12} />, label: "Compiling" },
  submitted: { tone: "info", icon: <LuClock size={12} />, label: "Submitted" },
  running: { tone: "accent", icon: <LuLoader size={12} />, label: "Running" },
  collecting: { tone: "accent", icon: <LuLoader size={12} />, label: "Collecting" },
  succeeded: { tone: "ok", icon: <LuCircleCheck size={12} />, label: "Succeeded" },
  failed: { tone: "err", icon: <LuCircleX size={12} />, label: "Failed" },
  cancelled: { tone: undefined, icon: <LuCircleSlash size={12} />, label: "Cancelled" },
  timed_out: { tone: "warn", icon: <LuTimerOff size={12} />, label: "Timed out" },
  unknown: { tone: "warn", icon: <LuCircleHelp size={12} />, label: "Unknown" },
};
export function StatusBadge({ status }: { status: string }) {
  const s = STATUS[status] || { tone: undefined, icon: null, label: status };
  return <Badge tone={s.tone}>{s.icon}{s.label}</Badge>;
}

const FID: Record<string, any> = { exact: "ok", equivalent: "info", approximate: "warn", partial: "warn", unsupported: "err" };
export function FidelityBadge({ fidelity }: { fidelity?: string | null }) {
  if (!fidelity) return null;
  return <Badge tone={FID[fidelity]} title="Conversion fidelity">{fidelity === "exact" ? <LuCircleCheck size={12} /> : <LuCircleAlert size={12} />}{fidelity}</Badge>;
}

export function Empty({ icon, title, children, action }: { icon?: React.ReactNode; title: string; children?: React.ReactNode; action?: React.ReactNode }) {
  return <div className="empty">{icon || <LuInbox size={28} />}<div style={{ fontWeight: 600, color: "var(--text-primary)" }}>{title}</div>
    {children && <div style={{ maxWidth: 440 }}>{children}</div>}{action}</div>;
}

export function Skeleton({ h = 16, w = "100%", style }: { h?: number; w?: number | string; style?: React.CSSProperties }) {
  return <div className="skeleton" style={{ height: h, width: w, ...style }} aria-hidden />;
}
export function SkeletonRows({ n = 4 }: { n?: number }) {
  return <div className="stack" aria-busy="true" aria-label="Loading">{Array.from({ length: n }, (_, i) => <Skeleton key={i} h={18} />)}</div>;
}

export function ErrorNotice({ error, onRetry }: { error: any; onRetry?: () => void }) {
  if (!error) return null;
  const e = error as ApiError;
  return <div className="notice err" role="alert"><LuCircleAlert size={16} style={{ color: "var(--error)", flex: "none", marginTop: 2 }} />
    <div className="grow"><div>{e.message || String(error)}</div>
      {Array.isArray(e.details) && <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>{e.details.map((d: any, i: number) => <li key={i}>{d.field ? `${d.field}: ` : ""}{d.message || JSON.stringify(d)}</li>)}</ul>}
      {e.diagnosticId && <div className="meta">Diagnostic ID {e.diagnosticId}</div>}</div>
    {onRetry && <Button size="sm" onClick={onRetry}>Retry</Button>}</div>;
}

export function Notice({ tone = "info", children }: { tone?: "info" | "warn" | "err" | "ok"; children: React.ReactNode }) {
  const icon = tone === "ok" ? <LuCircleCheck size={16} /> : <LuCircleAlert size={16} />;
  const color = { info: "var(--info)", warn: "var(--warning)", err: "var(--error)", ok: "var(--success)" }[tone];
  return <div className={`notice ${tone}`}><span style={{ color, flex: "none", marginTop: 2 }}>{icon}</span><div className="grow">{children}</div></div>;
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { id: T; label: React.ReactNode }[]; value: T; onChange: (v: T) => void }) {
  return <div className="tabs" role="tablist">{tabs.map((t) =>
    <button key={t.id} role="tab" aria-selected={t.id === value} onClick={() => onChange(t.id)}>{t.label}</button>)}</div>;
}

export function Seg<T extends string>({ options, value, onChange, label }: { options: { id: T; label: React.ReactNode }[]; value: T; onChange: (v: T) => void; label?: string }) {
  return <div className="seg" role="group" aria-label={label}>{options.map((o) =>
    <button key={o.id} aria-pressed={o.id === value} onClick={() => onChange(o.id)}>{o.label}</button>)}</div>;
}

export function Modal({ title, onClose, children, footer, wide }: { title: React.ReactNode; onClose: () => void; children: React.ReactNode; footer?: React.ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    const first = ref.current?.querySelector<HTMLElement>("input,select,textarea,button:not([data-close])");
    first?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => { window.removeEventListener("keydown", onKey); prev?.focus?.(); };
  }, [onClose]);
  return <div className="overlay" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
    <div className={`modal ${wide ? "wide" : ""}`} role="dialog" aria-modal="true" ref={ref}>
      <div className="modal-head"><h2 style={{ fontSize: 16 }}>{title}</h2><Button variant="ghost" size="sm" icon={<LuX />} aria-label="Close" data-close onClick={onClose} /></div>
      <div className="modal-body">{children}</div>
      {footer && <div className="modal-foot">{footer}</div>}
    </div></div>;
}

export function Confirm({ title, message, confirmLabel = "Confirm", danger, onConfirm, onClose }: { title: string; message: React.ReactNode; confirmLabel?: string; danger?: boolean; onConfirm: () => Promise<void> | void; onClose: () => void }) {
  const [busy, setBusy] = useState(false); const [err, setErr] = useState<any>(null);
  return <Modal title={title} onClose={onClose} footer={<>
    <Button onClick={onClose}>Cancel</Button>
    <Button variant={danger ? "danger" : "primary"} loading={busy} onClick={async () => { setBusy(true); setErr(null); try { await onConfirm(); onClose(); } catch (e) { setErr(e); } finally { setBusy(false); } }}>{confirmLabel}</Button></>}>
    <div className="stack">{message}<ErrorNotice error={err} /></div></Modal>;
}

// ------------------------------------------------------------------- toasts
type Toast = { id: number; tone: "ok" | "err" | "warn" | "info"; text: string };
const ToastCtx = createContext<(tone: Toast["tone"], text: string) => void>(() => undefined);
export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const push = useCallback((tone: Toast["tone"], text: string) => {
    const id = Date.now() + Math.random();
    setItems((x) => [...x, { id, tone, text }]);
    setTimeout(() => setItems((x) => x.filter((t) => t.id !== id)), tone === "err" ? 8000 : 4000);
  }, []);
  return <ToastCtx.Provider value={push}>{children}
    <div className="toasts" role="status" aria-live="polite">{items.map((t) => <div key={t.id} className={`toast ${t.tone}`}>{t.text}</div>)}</div>
  </ToastCtx.Provider>;
}
export const useToast = () => useContext(ToastCtx);

// -------------------------------------------------------------------- hooks
export function useAsync<T>(fn: () => Promise<T>, deps: any[]): { data: T | undefined; error: any; loading: boolean; reload: () => void; setData: (d: T) => void } {
  const [state, setState] = useState<{ data?: T; error?: any; loading: boolean }>({ loading: true });
  const [n, setN] = useState(0);
  const inFlight = useRef<Promise<T> | null>(null);
  const reload = useCallback(() => {
    // Do not let the one-second job poller pile up requests while SQLite is busy.
    if (!inFlight.current) setN((x) => x + 1);
  }, []);
  useEffect(() => {
    let alive = true;
    setState((s) => ({ ...s, loading: true, error: undefined }));
    const request = fn();
    inFlight.current = request;
    request.then((d) => alive && setState({ data: d, loading: false }), (e) => alive && setState({ error: e, loading: false }))
      .finally(() => { if (inFlight.current === request) inFlight.current = null; });
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, n]);
  return { data: state.data, error: state.error, loading: state.loading, reload, setData: (d: T) => setState({ data: d, loading: false }) };
}

export function useInterval(fn: () => void, ms: number | null) {
  const ref = useRef(fn); ref.current = fn;
  useEffect(() => { if (ms == null) return; const id = setInterval(() => ref.current(), ms); return () => clearInterval(id); }, [ms]);
}

export function Kbd({ children }: { children: React.ReactNode }) { return <span className="kbd">{children}</span>; }

export function Spinner({ label }: { label?: string }) {
  return <div className="stack" style={{ alignItems: "center", padding: 24 }}><div className="progress" style={{ width: 160 }} />{label && <span className="meta">{label}</span>}</div>;
}
