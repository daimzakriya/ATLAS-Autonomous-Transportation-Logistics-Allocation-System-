import clsx from "clsx";
import { AlertTriangle, Inbox, Loader2, X } from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import { ApiError } from "../lib/api";
import { label } from "../lib/format";

export function Button({ variant = "primary", size = "md", loading, className, children, ...rest }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "ghost" | "danger"; size?: "sm" | "md" | "lg"; loading?: boolean }) {
  return (
    <button
      {...rest}
      disabled={rest.disabled || loading}
      className={clsx(
        "inline-flex items-center justify-center gap-2 rounded-md font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50",
        { sm: "px-2.5 py-1.5 text-xs", md: "px-3.5 py-2 text-sm", lg: "px-5 py-3.5 text-base" }[size],
        {
          primary: "bg-brand-600 text-white shadow-sm hover:bg-brand-700",
          secondary: "border border-slate-300 bg-white text-slate-700 shadow-sm hover:bg-slate-50",
          ghost: "text-slate-600 hover:bg-slate-100",
          danger: "bg-red-600 text-white shadow-sm hover:bg-red-700",
        }[variant],
        className,
      )}
    >
      {loading && <Loader2 className="h-4 w-4 animate-spin" />}
      {children}
    </button>
  );
}

export function Card({ title, actions, children, className, padded = true }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; padded?: boolean }) {
  return (
    <section className={clsx("rounded-lg border border-slate-200 bg-white shadow-card", className)}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-3 border-b border-slate-100 px-4 py-3">
          <h3 className="text-sm font-semibold text-slate-800">{title}</h3>
          <div className="flex items-center gap-2">{actions}</div>
        </header>
      )}
      <div className={clsx(padded && "p-4")}>{children}</div>
    </section>
  );
}

const TONES: Record<string, string> = {
  green: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  blue: "bg-sky-50 text-sky-700 ring-sky-600/20",
  amber: "bg-amber-50 text-amber-800 ring-amber-600/25",
  red: "bg-red-50 text-red-700 ring-red-600/20",
  slate: "bg-slate-100 text-slate-700 ring-slate-500/20",
  violet: "bg-violet-50 text-violet-700 ring-violet-600/20",
};

const STATUS_TONE: Record<string, string> = {
  COMPLETED: "green", DELIVERED: "green", PAID: "green", AVAILABLE: "green", ACTIVE: "green", RESOLVED: "green", APPROVED: "green", PASS: "green", SENT: "green", ACCEPTED: "green",
  IN_TRANSIT: "blue", PICKED_UP: "blue", IN_PROGRESS: "blue", ASSIGNED: "blue", DRIVER_ACCEPTED: "blue", READY_FOR_PICKUP: "blue", LOADING: "blue", UNLOADING: "blue",
  ARRIVED_AT_PICKUP: "blue", ARRIVED_AT_DESTINATION: "blue", EN_ROUTE: "blue", ARRIVED: "blue", BOOKED: "violet", OFFER_ACCEPTED: "violet", ISSUED: "violet", RUNNING: "blue",
  AWAITING_ASSIGNMENT: "amber", QUOTATION_PENDING: "amber", REQUESTED: "amber", POD_PENDING_REVIEW: "amber", PENDING_VERIFICATION: "amber", PARTIALLY_PAID: "amber",
  DELAYED: "amber", MAINTENANCE: "amber", OPEN: "amber", SUBMITTED: "amber", OFFERED: "amber", AWAITING_APPROVAL: "amber", ACKNOWLEDGED: "amber", COUNTERED: "amber",
  PASS_WITH_DEFECTS: "amber", ASSISTANCE_REQUESTED: "amber", PROVIDER_ASSIGNED: "blue", ON_HOLD: "amber", DUE_SOON: "amber", PENDING: "amber", MEDIUM: "amber", WARNING: "amber",
  INCIDENT_REPORTED: "red", BREAKDOWN: "red", CANCELLED: "slate", DISPUTED: "red", SUSPENDED: "red", REJECTED: "red", FAILED: "red", FAIL: "red", OVERDUE: "red",
  DEAD: "red", OUT_OF_SERVICE: "red", CRITICAL: "red", HIGH: "red", EXPIRED: "slate", WITHDRAWN: "slate", VOID: "slate", DRAFT: "slate", LOW: "slate", INFO: "slate",
  SIMULATED: "violet", DEVICE_REPORTED: "green", MANUAL_UPDATE: "slate", APPROXIMATE_CORRIDOR: "amber", ROAD_NETWORK: "green",
};

export function Badge({ children, tone = "slate", className }: { children: ReactNode; tone?: string; className?: string }) {
  return <span className={clsx("inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs font-medium ring-1 ring-inset", TONES[tone], className)}>{children}</span>;
}

export function Status({ value, className }: { value: string | null | undefined; className?: string }) {
  if (!value) return <span className="text-slate-400">—</span>;
  return <Badge tone={STATUS_TONE[value] ?? "slate"} className={className}>{label(value)}</Badge>;
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={clsx("h-5 w-5 animate-spin text-slate-400", className)} />;
}

export function Loading({ text = "Loading…" }: { text?: string }) {
  return (
    <div className="flex items-center justify-center gap-2 py-16 text-sm text-slate-500">
      <Spinner /> {text}
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={clsx("animate-pulse rounded bg-slate-200", className)} />;
}

export function Empty({ title, hint, action, icon }: { title: string; hint?: string; action?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-14 text-center">
      <div className="mb-3 rounded-full bg-slate-100 p-3 text-slate-400">{icon ?? <Inbox className="h-6 w-6" />}</div>
      <p className="text-sm font-semibold text-slate-700">{title}</p>
      {hint && <p className="mt-1 max-w-sm text-sm text-slate-500">{hint}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function ErrorBox({ error }: { error: unknown }) {
  if (!error) return null;
  const e = error as ApiError;
  const details = e?.details?.errors as { loc: string[]; msg: string }[] | undefined;
  return (
    <div className="flex gap-3 rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-800">
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
      <div>
        <p className="font-medium">{e?.message ?? "Something went wrong"}</p>
        {details && <ul className="mt-1 list-disc pl-4 text-xs">{details.map((d, i) => <li key={i}>{d.loc.slice(1).join(".")}: {d.msg}</li>)}</ul>}
        {e?.details && !details && Object.keys(e.details).length > 0 && (
          <pre className="mt-1 whitespace-pre-wrap text-xs text-red-700">{Object.entries(e.details).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join("; ") : typeof v === "object" ? JSON.stringify(v) : v}`).join("\n")}</pre>
        )}
        {e?.correlationId && <p className="mt-1 text-xs text-red-600/80">Reference: {e.correlationId}</p>}
      </div>
    </div>
  );
}

export function PageHeader({ title, subtitle, actions, kicker }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode; kicker?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        {kicker && <div className="mb-1 text-xs font-semibold uppercase tracking-wider text-brand-600">{kicker}</div>}
        <h1 className="text-xl font-semibold tracking-tight text-slate-900">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-slate-500">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Stat({ label: l, value, hint, tone, icon }: { label: string; value: ReactNode; hint?: ReactNode; tone?: "red" | "amber" | "green"; icon?: ReactNode }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-card">
      <div className="flex items-center justify-between text-xs font-medium uppercase tracking-wide text-slate-500">
        {l}
        {icon && <span className="text-slate-400">{icon}</span>}
      </div>
      <div className={clsx("mt-2 text-2xl font-semibold tabular-nums", tone === "red" ? "text-red-600" : tone === "amber" ? "text-amber-600" : tone === "green" ? "text-emerald-600" : "text-slate-900")}>{value}</div>
      {hint && <div className="mt-1 text-xs text-slate-500">{hint}</div>}
    </div>
  );
}

export function Table({ head, children, empty }: { head: ReactNode[]; children: ReactNode; empty?: ReactNode }) {
  const rows = Array.isArray(children) ? children.flat().filter(Boolean) : children ? [children] : [];
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full divide-y divide-slate-200">
        <thead className="bg-slate-50">
          <tr>{head.map((h, i) => <th key={i} className="th">{h}</th>)}</tr>
        </thead>
        <tbody className="divide-y divide-slate-100 bg-white">{children}</tbody>
      </table>
      {rows.length === 0 && (empty ?? <Empty title="Nothing here yet" />)}
    </div>
  );
}

export function Modal({ open, onClose, title, children, wide }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-slate-900/40 p-4 pt-16" onMouseDown={onClose}>
      <div role="dialog" aria-modal className={clsx("w-full rounded-lg bg-white shadow-xl", wide ? "max-w-3xl" : "max-w-lg")} onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between border-b border-slate-100 px-5 py-3">
          <h2 className="text-base font-semibold">{title}</h2>
          <button onClick={onClose} className="rounded p-1 text-slate-400 hover:bg-slate-100" aria-label="Close"><X className="h-5 w-5" /></button>
        </div>
        <div className="p-5">{children}</div>
      </div>
    </div>
  );
}

export function Field({ label: l, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="block">
      <span className="label">{l}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-slate-500">{hint}</span>}
    </label>
  );
}

export function Tabs({ tabs, value, onChange }: { tabs: { id: string; label: ReactNode }[]; value: string; onChange: (v: string) => void }) {
  return (
    <div className="mb-4 flex gap-1 border-b border-slate-200">
      {tabs.map((t) => (
        <button key={t.id} onClick={() => onChange(t.id)}
          className={clsx("-mb-px border-b-2 px-3 py-2 text-sm font-medium", value === t.id ? "border-brand-600 text-brand-700" : "border-transparent text-slate-500 hover:text-slate-800")}>
          {t.label}
        </button>
      ))}
    </div>
  );
}

export function KV({ items }: { items: [ReactNode, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-2">
      {items.map(([k, v], i) => (
        <div key={i}>
          <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">{k}</dt>
          <dd className="mt-0.5 text-sm text-slate-800">{v ?? "—"}</dd>
        </div>
      ))}
    </dl>
  );
}

type Toast = { id: number; text: string; tone: "ok" | "err" };
const ToastCtx = createContext<(text: string, tone?: "ok" | "err") => void>(() => undefined);
export const useToast = () => useContext(ToastCtx);
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const push = useCallback((text: string, tone: "ok" | "err" = "ok") => {
    const id = Date.now() + Math.random();
    setItems((x) => [...x, { id, text, tone }]);
    setTimeout(() => setItems((x) => x.filter((t) => t.id !== id)), 4500);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="pointer-events-none fixed bottom-4 right-4 z-[60] flex flex-col gap-2">
        {items.map((t) => (
          <div key={t.id} className={clsx("pointer-events-auto rounded-md px-4 py-3 text-sm text-white shadow-lg", t.tone === "ok" ? "bg-ink-900" : "bg-red-600")}>{t.text}</div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}
