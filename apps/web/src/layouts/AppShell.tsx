import { useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import {
  Activity, AlertTriangle, BarChart3, Bell, Building2, ClipboardList, FileText, Gauge, LifeBuoy, LogOut, Map as MapIcon,
  Package, PlusCircle, Radio, Route, ScrollText, Settings, ShieldCheck, Store, Truck, Users, Wallet, Wrench,
} from "lucide-react";
import { Suspense, useState, type ReactNode } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { ErrorBoundary } from "../components/ErrorBoundary";
import { api, post } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago } from "../lib/format";
import { Badge, Loading } from "../components/ui";

type Item = { to: string; label: string; icon: ReactNode; perm?: string };

export function navFor(orgType: string | null | undefined, can: (p: string) => boolean): Item[] {
  const I = (C: any) => <C className="h-4 w-4" />;
  const items: Record<string, Item[]> = {
    PLATFORM: [
      { to: "/", label: "Overview", icon: I(Gauge) }, { to: "/admin/organizations", label: "Organizations", icon: I(Building2) },
      { to: "/admin/users", label: "Users", icon: I(Users) }, { to: "/control-tower", label: "Control tower", icon: I(MapIcon) },
      { to: "/shipments", label: "Shipments", icon: I(Package) }, { to: "/marketplace", label: "Marketplace", icon: I(Store) },
      { to: "/incidents", label: "Incidents", icon: I(AlertTriangle) }, { to: "/admin/providers", label: "Service providers", icon: I(LifeBuoy) },
      { to: "/admin/disputes", label: "Disputes", icon: I(ShieldCheck) }, { to: "/admin/audit", label: "Audit logs", icon: I(ScrollText) },
      { to: "/admin/health", label: "System health", icon: I(Activity) },
    ],
    CARRIER: [
      { to: "/", label: "Dashboard", icon: I(Gauge), perm: "analytics:read" },
      { to: "/control-tower", label: "Control tower", icon: I(MapIcon), perm: "tracking:read" },
      { to: "/dispatch", label: "Dispatch", icon: I(Route), perm: "dispatch:read" },
      { to: "/marketplace", label: "Freight marketplace", icon: I(Store), perm: "freight:browse" },
      { to: "/shipments", label: "Shipments", icon: I(Package), perm: "shipments:read" },
      { to: "/trips", label: "Trips", icon: I(ClipboardList), perm: "dispatch:read" },
      { to: "/fleet", label: "Fleet", icon: I(Truck), perm: "fleet:read" },
      { to: "/drivers", label: "Drivers", icon: I(Users), perm: "drivers:read" },
      { to: "/incidents", label: "Roadside incidents", icon: I(AlertTriangle), perm: "incidents:read" },
      { to: "/maintenance", label: "Maintenance", icon: I(Wrench), perm: "maintenance:read" },
      { to: "/customers", label: "Customers", icon: I(Building2), perm: "customers:read" },
      { to: "/finance", label: "Finance", icon: I(Wallet), perm: "billing:read" },
      { to: "/settings", label: "Settings", icon: I(Settings) },
    ],
    SHIPPER: [
      { to: "/", label: "Dashboard", icon: I(Gauge) }, { to: "/shipments/new", label: "Create shipment", icon: I(PlusCircle), perm: "shipments:create" },
      { to: "/shipments", label: "My shipments", icon: I(Package) }, { to: "/marketplace", label: "Quotations", icon: I(Store), perm: "freight:publish" },
      { to: "/finance", label: "Invoices", icon: I(FileText), perm: "billing:read" }, { to: "/disputes", label: "Disputes", icon: I(ShieldCheck) },
      { to: "/settings", label: "Settings", icon: I(Settings) },
    ],
    ROADSIDE_PROVIDER: [
      { to: "/", label: "Service dashboard", icon: I(Gauge) }, { to: "/provider/jobs", label: "Jobs", icon: I(LifeBuoy) },
      { to: "/provider/profile", label: "Profile & availability", icon: I(Radio) }, { to: "/finance", label: "Earnings", icon: I(Wallet), perm: "billing:read" },
      { to: "/settings", label: "Settings", icon: I(Settings) },
    ],
  };
  return (items[orgType ?? ""] ?? []).filter((i) => !i.perm || can(i.perm));
}

function Notifications() {
  const [open, setOpen] = useState(false);
  const qc = useQueryClient();
  const nav = useNavigate();
  const q = useQuery({ queryKey: ["notifications"], queryFn: () => api("/notifications", { params: { limit: 15 } }), refetchInterval: 15000 });
  return (
    <div className="relative">
      <button onClick={() => setOpen(!open)} className="relative rounded-md p-2 text-slate-500 hover:bg-slate-100" aria-label="Notifications">
        <Bell className="h-5 w-5" />
        {q.data?.unread > 0 && <span className="absolute right-1 top-1 min-w-[16px] rounded-full bg-brand-600 px-1 text-center text-[10px] font-bold leading-4 text-white">{q.data.unread}</span>}
      </button>
      {open && (
        <div className="absolute right-0 z-40 mt-2 w-96 rounded-lg border border-slate-200 bg-white shadow-xl">
          <div className="flex items-center justify-between border-b px-4 py-2.5">
            <span className="text-sm font-semibold">Notifications</span>
            <button className="text-xs text-brand-700 hover:underline" onClick={async () => { await post("/notifications/read", {}); qc.invalidateQueries({ queryKey: ["notifications"] }); }}>Mark all read</button>
          </div>
          <ul className="max-h-96 divide-y overflow-y-auto">
            {(q.data?.items ?? []).map((n: any) => (
              <li key={n.id}>
                <button className={clsx("w-full px-4 py-3 text-left hover:bg-slate-50", !n.read_at && "bg-brand-50/40")}
                  onClick={async () => { setOpen(false); await post("/notifications/read", { ids: [n.id] }); qc.invalidateQueries({ queryKey: ["notifications"] }); if (n.link) nav(n.link); }}>
                  <div className="flex items-start gap-2">
                    {n.severity !== "INFO" && <span className={clsx("mt-1.5 h-2 w-2 shrink-0 rounded-full", n.severity === "CRITICAL" ? "bg-red-500" : "bg-amber-500")} />}
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium text-slate-800">{n.title}</p>
                      {n.body && <p className="line-clamp-2 text-xs text-slate-500">{n.body}</p>}
                      <p className="mt-0.5 text-[11px] text-slate-400">{ago(n.created_at)}</p>
                    </div>
                  </div>
                </button>
              </li>
            ))}
            {q.data?.items?.length === 0 && <li className="px-4 py-8 text-center text-sm text-slate-500">You're all caught up.</li>}
          </ul>
        </div>
      )}
    </div>
  );
}

function SimulationBanner() {
  const { me } = useAuth();
  const enabled = me?.active_org_type === "CARRIER" || me?.active_org_type === "PLATFORM";
  const q = useQuery({ queryKey: ["sim-status"], queryFn: () => api("/tracking/status"), refetchInterval: 20000, enabled });
  if (!enabled || !q.data?.simulation_active) return null;
  return (
    <div className="flex items-center justify-center gap-2 bg-violet-600 px-4 py-1.5 text-xs font-medium text-white">
      <Radio className="h-3.5 w-3.5" />
      {q.data.simulated_vehicles_last_5_min > 0
        ? <>Simulation mode active — {q.data.simulated_vehicles_last_5_min} vehicle(s) reporting SIMULATED GPS positions (not real devices).</>
        : <>Simulation mode — {q.data.open_simulation_runs} simulated trip(s) queued; the GPS simulator is not currently reporting.</>}
    </div>
  );
}

export function AppShell() {
  const { me, org, can, switchOrg, logout } = useAuth();
  const location = useLocation();
  const items = navFor(me?.active_org_type, can);
  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col bg-ink-950 text-slate-300 lg:flex">
        <Link to="/" className="flex items-center gap-2.5 px-5 py-5">
          <img src="/favicon.svg" alt="" className="h-8 w-8" />
          <div>
            <div className="text-base font-semibold leading-none text-white">RoadOS</div>
            <div className="mt-1 text-[10px] uppercase tracking-widest text-slate-500">Freight · Fleet · Roadside</div>
          </div>
        </Link>
        <nav className="flex-1 space-y-0.5 overflow-y-auto px-3 pb-4">
          {items.map((i) => (
            <NavLink key={i.to} to={i.to} end={i.to === "/"}
              className={({ isActive }) => clsx("flex items-center gap-3 rounded-md px-3 py-2 text-sm", isActive ? "bg-ink-800 text-white" : "hover:bg-ink-900 hover:text-white")}>
              {i.icon}{i.label}
            </NavLink>
          ))}
        </nav>
        <div className="border-t border-ink-800 p-4 text-xs">
          <div className="truncate font-medium text-white">{me?.user.full_name}</div>
          <div className="truncate text-slate-500">{me?.user.email}</div>
          <div className="mt-1 text-slate-500">{me?.roles.map((r) => r.replace(/_/g, " ").toLowerCase()).join(", ")}</div>
          <button onClick={logout} className="mt-3 flex items-center gap-1.5 text-slate-400 hover:text-white"><LogOut className="h-3.5 w-3.5" />Sign out</button>
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <SimulationBanner />
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-4 border-b border-slate-200 bg-white/90 px-4 backdrop-blur lg:px-6">
          <div className="flex min-w-0 items-center gap-3">
            {me && me.memberships.length > 1 ? (
              <select className="input w-auto py-1.5" value={me.active_org_id ?? ""} onChange={(e) => switchOrg(e.target.value)} aria-label="Active organisation">
                {me.memberships.map((m) => <option key={m.org_id} value={m.org_id}>{m.org_name} · {m.org_type.toLowerCase()}</option>)}
              </select>
            ) : (
              <span className="truncate text-sm font-semibold text-slate-800">{org?.org_name}</span>
            )}
            {org?.org_status && org.org_status !== "ACTIVE" && <Badge tone="amber">{org.org_status.replace(/_/g, " ").toLowerCase()}</Badge>}
            {org?.is_demo && <Badge tone="violet">Demo data</Badge>}
          </div>
          <div className="flex items-center gap-2">
            <BarChart3 className="hidden" />
            <Notifications />
          </div>
        </header>
        {org && org.org_status === "PENDING_VERIFICATION" && (
          <div className="border-b border-amber-200 bg-amber-50 px-6 py-2 text-sm text-amber-800">
            Your organisation is awaiting verification by a RoadOS administrator. You can set up your account; marketplace and operations unlock once approved.
          </div>
        )}
        <main className="min-w-0 flex-1 p-4 lg:p-6">
          {/* per-page boundary: a crash on one screen keeps the navigation usable; it resets on navigation */}
          <ErrorBoundary key={location.pathname}><Suspense fallback={<Loading />}><Outlet /></Suspense></ErrorBoundary>
        </main>
      </div>
    </div>
  );
}
