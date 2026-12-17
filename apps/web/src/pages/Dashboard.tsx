import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Clock, Package, Truck, Wallet, Wrench } from "lucide-react";
import { Link } from "react-router-dom";
import { get } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago, label, money, num } from "../lib/format";
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader, Stat, Status, Table } from "../components/ui";

function Bar({ parts }: { parts: { label: string; value: number; color: string }[] }) {
  const total = parts.reduce((a, p) => a + p.value, 0) || 1;
  return (
    <div>
      <div className="flex h-3 overflow-hidden rounded-full bg-slate-100">
        {parts.filter((p) => p.value).map((p) => <div key={p.label} style={{ width: `${(p.value / total) * 100}%`, background: p.color }} title={`${p.label}: ${p.value}`} />)}
      </div>
      <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600">
        {parts.map((p) => <span key={p.label} className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full" style={{ background: p.color }} />{p.label} <b className="tabular-nums">{p.value}</b></span>)}
      </div>
    </div>
  );
}

function Activity() {
  const q = useQuery({ queryKey: ["activity"], queryFn: () => get("/analytics/activity", { limit: 12 }), refetchInterval: 30000 });
  return (
    <Card title="Recent activity" padded={false}>
      <ul className="divide-y divide-slate-100">
        {(q.data ?? []).map((a: any, i: number) => (
          <li key={i} className="flex items-center justify-between gap-3 px-4 py-2.5 text-sm">
            <div className="min-w-0">
              <Link to={`/shipments/${a.shipment_id}`} className="font-medium text-slate-800 hover:text-brand-700">{a.reference}</Link>
              <span className="ml-2 text-slate-500">{a.title}</span>
            </div>
            <span className="shrink-0 text-xs text-slate-400">{ago(a.occurred_at)}</span>
          </li>
        ))}
        {q.data?.length === 0 && <Empty title="No activity yet" />}
      </ul>
    </Card>
  );
}

function Alerts() {
  const { can } = useAuth();
  const ex = useQuery({ queryKey: ["exceptions"], queryFn: () => get("/trip-exceptions"), enabled: can("dispatch:read"), refetchInterval: 20000 });
  const fa = useQuery({ queryKey: ["fleet-alerts"], queryFn: () => get("/maintenance/alerts"), enabled: can("maintenance:read") });
  const items = [
    ...(ex.data ?? []).map((e: any) => ({ key: e.id, sev: e.severity, title: e.title, when: e.opened_at, to: `/control-tower?trip=${e.trip_id}` })),
    ...(fa.data ?? []).slice(0, 8).map((a: any) => ({ key: a.id, sev: a.severity, title: a.message, when: a.created_at, to: "/maintenance" })),
  ];
  return (
    <Card title="Operational alerts" padded={false} actions={<Badge tone={items.length ? "amber" : "green"}>{items.length} open</Badge>}>
      <ul className="max-h-80 divide-y divide-slate-100 overflow-y-auto">
        {items.map((i) => (
          <li key={i.key}><Link to={i.to} className="flex items-start gap-3 px-4 py-2.5 hover:bg-slate-50">
            <AlertTriangle className={i.sev === "HIGH" || i.sev === "CRITICAL" ? "mt-0.5 h-4 w-4 text-red-500" : "mt-0.5 h-4 w-4 text-amber-500"} />
            <div className="min-w-0 flex-1"><p className="text-sm text-slate-800">{i.title}</p><p className="text-xs text-slate-400">{ago(i.when)}</p></div>
          </Link></li>
        ))}
        {items.length === 0 && <Empty title="No open alerts" hint="Route deviations, delays, breakdowns and maintenance alerts appear here." />}
      </ul>
    </Card>
  );
}

function Carrier({ d }: { d: any }) {
  const f = d.fleet;
  const s = d.shipments;
  return (
    <>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-6">
        <Stat label="Fleet" value={f.total} icon={<Truck className="h-4 w-4" />} hint={`${f.available} available`} />
        <Stat label="Active vehicles" value={f.active} hint={`${f.assigned} assigned`} />
        <Stat label="Active shipments" value={s.active} icon={<Package className="h-4 w-4" />} hint={`${s.awaiting_assignment} awaiting dispatch`} />
        <Stat label="Delayed" value={s.delayed} tone={s.delayed ? "amber" : undefined} icon={<Clock className="h-4 w-4" />} />
        <Stat label="Open incidents" value={d.operations.open_incidents} tone={d.operations.open_incidents ? "red" : undefined} icon={<AlertTriangle className="h-4 w-4" />} />
        <Stat label="Utilisation" value={`${f.utilisation_pct}%`} hint={`last ${d.period_days} days`} />
      </div>
      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <Card title="Fleet status" className="lg:col-span-2">
          <Bar parts={[{ label: "Available", value: f.available, color: "#10b981" }, { label: "Assigned", value: f.assigned, color: "#38bdf8" },
            { label: "On the road", value: f.active, color: "#2563eb" }, { label: "Maintenance", value: f.maintenance, color: "#f59e0b" },
            { label: "Breakdown", value: f.breakdown, color: "#dc2626" }, { label: "Out of service", value: f.out_of_service, color: "#64748b" }]} />
          <div className="mt-6 grid grid-cols-2 gap-4 sm:grid-cols-4">
            <div><div className="label">Revenue ({d.period_days}d)</div><div className="text-lg font-semibold">{money(d.finance.revenue)}</div></div>
            <div><div className="label">Operating expenses</div><div className="text-lg font-semibold">{money(d.finance.operating_expenses)}</div></div>
            <div><div className="label">Completed deliveries</div><div className="text-lg font-semibold">{s.completed_in_period}</div></div>
            <div><div className="label">On-time rate</div><div className="text-lg font-semibold">{d.operations.on_time_rate_pct ?? "—"}{d.operations.on_time_rate_pct != null && "%"}</div></div>
            <div><div className="label">Avg delivery time</div><div className="text-lg font-semibold">{d.operations.avg_delivery_hours ?? "—"} h</div></div>
            <div><div className="label">Breakdowns ({d.period_days}d)</div><div className="text-lg font-semibold">{d.operations.breakdowns_in_period}</div></div>
            <div><div className="label">Open exceptions</div><div className="text-lg font-semibold">{d.open_exceptions}</div></div>
            <div><div className="label">Fleet alerts</div><div className="text-lg font-semibold">{d.open_fleet_alerts}</div></div>
          </div>
        </Card>
        <Alerts />
      </div>
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Card title="Shipments by status">
          <div className="flex flex-wrap gap-2">{Object.entries(s.by_status).sort().map(([k, v]) => <span key={k} className="flex items-center gap-1.5"><Status value={k} /><b className="text-sm tabular-nums">{v as number}</b></span>)}</div>
        </Card>
        <Activity />
      </div>
    </>
  );
}

function Shipper({ d }: { d: any }) {
  return (
    <>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        <Stat label="Active shipments" value={d.shipments.active} />
        <Stat label="Awaiting quotes" value={d.shipments.awaiting_quotes} hint={`${d.pending_quotations} quotation(s) to review`} />
        <Stat label="Delayed / incident" value={d.shipments.delayed} tone={d.shipments.delayed ? "amber" : undefined} />
        <Stat label="Completed" value={d.shipments.completed} tone="green" />
        <Stat label={`Transport spend (${d.period_days}d)`} value={money(d.finance.transport_spend)} hint={`${money(d.finance.outstanding)} outstanding`} icon={<Wallet className="h-4 w-4" />} />
      </div>
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Card title="Carrier performance" padded={false}>
          <Table head={["Carrier", "Shipments", "Completed", "On time", "Rating"]}>
            {d.provider_performance.map((p: any) => (
              <tr key={p.carrier_org_id}><td className="td font-medium">{p.name}</td><td className="td">{p.shipments}</td><td className="td">{p.completed}</td>
                <td className="td">{p.on_time_rate_pct ?? "—"}{p.on_time_rate_pct != null && "%"}</td><td className="td">{p.rating ?? "—"}</td></tr>
            ))}
          </Table>
        </Card>
        <Activity />
      </div>
    </>
  );
}

function Provider({ d }: { d: any }) {
  return (
    <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
      <Stat label="Incoming requests" value={d.jobs.incoming} tone={d.jobs.incoming ? "amber" : undefined} />
      <Stat label="Active jobs" value={d.jobs.active} />
      <Stat label={`Completed (${d.period_days}d)`} value={d.jobs.completed_in_period} tone="green" />
      <Stat label="Avg response" value={d.avg_response_minutes != null ? `${d.avg_response_minutes} min` : "—"} hint={d.avg_arrival_minutes != null ? `arrival ${d.avg_arrival_minutes} min` : undefined} />
      <Stat label="Service revenue" value={money(d.earnings.revenue)} hint={`${money(d.earnings.pending_settlement)} pending settlement`} />
    </div>
  );
}

function Platform({ d }: { d: any }) {
  const orgs = Object.entries(d.organizations as Record<string, number>);
  return (
    <>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-6">
        <Stat label="Users" value={num(d.totals.users)} />
        <Stat label="Vehicles" value={num(d.totals.vehicles)} />
        <Stat label="Shipments" value={num(d.totals.shipments)} />
        <Stat label="Active trips" value={d.active_trips} />
        <Stat label="Pending verifications" value={d.pending_verifications} tone={d.pending_verifications ? "amber" : undefined} />
        <Stat label={`Incidents (${d.period_days}d)`} value={d.incidents_in_period} />
      </div>
      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <Card title="Organisations">
          <ul className="space-y-1.5 text-sm">{orgs.map(([k, v]) => { const [t, s] = k.split(":"); return <li key={k} className="flex justify-between"><span>{label(t)} <Status value={s} /></span><b>{v}</b></li>; })}</ul>
        </Card>
        <Card title="Platform usage">
          <ul className="space-y-2 text-sm">
            <li className="flex justify-between"><span>Open freight requests</span><b>{d.open_freight_requests}</b></li>
            <li className="flex justify-between"><span>Open disputes</span><b>{d.open_disputes}</b></li>
            <li className="flex justify-between"><span>Invoiced value ({d.period_days}d)</span><b>{money(d.invoiced_value)}</b></li>
            <li className="flex justify-between"><span>GPS points (1h)</span><b>{num(d.gps_points_last_hour.total)} <span className="font-normal text-violet-600">({num(d.gps_points_last_hour.simulated)} simulated)</span></b></li>
            <li className="flex justify-between"><span>Demo organisations</span><b>{d.demo_organisations}</b></li>
          </ul>
        </Card>
        <Card title="Shortcuts">
          <div className="space-y-2 text-sm">
            <Link className="block text-brand-700 hover:underline" to="/admin/organizations?status=PENDING_VERIFICATION">Review pending organisations →</Link>
            <Link className="block text-brand-700 hover:underline" to="/admin/health">System health &amp; event pipeline →</Link>
            <Link className="block text-brand-700 hover:underline" to="/admin/disputes">Disputes →</Link>
          </div>
        </Card>
      </div>
    </>
  );
}

export function Dashboard() {
  const { me, org } = useAuth();
  const q = useQuery({ queryKey: ["dashboard", me?.active_org_id], queryFn: () => get("/analytics/dashboard", { days: 30 }), refetchInterval: 30000 });
  if (q.isLoading) return <Loading />;
  if (q.error) return <ErrorBox error={q.error} />;
  const d = q.data;
  return (
    <div>
      <PageHeader kicker={label(d.kind)} title={org?.org_name ?? "Overview"}
        subtitle={<>All figures computed live from operational records{d.is_demo_data && <> · <span className="text-violet-700">demo dataset</span></>}.</>}
        actions={d.kind === "CARRIER" ? <Link to="/control-tower" className="rounded-md bg-ink-900 px-3.5 py-2 text-sm font-medium text-white hover:bg-ink-800">Open control tower</Link> : null} />
      {d.kind === "CARRIER" && <Carrier d={d} />}
      {d.kind === "SHIPPER" && <Shipper d={d} />}
      {d.kind === "ROADSIDE_PROVIDER" && <Provider d={d} />}
      {d.kind === "PLATFORM" && <Platform d={d} />}
      <Wrench className="hidden" />
    </div>
  );
}
