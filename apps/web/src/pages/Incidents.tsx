import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Plus } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { get, post } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago, dt, label, money } from "../lib/format";
import { MapView } from "../components/MapView";
import { Badge, Button, Card, Empty, ErrorBox, Field, KV, Loading, Modal, PageHeader, Status, Table, Tabs, useToast } from "../components/ui";

export function Incidents() {
  const { can } = useAuth();
  const [tab, setTab] = useState("open");
  const [open, setOpen] = useState(false);
  const q = useQuery({ queryKey: ["incidents", tab], queryFn: () => get("/incidents", tab === "open" ? { open_only: true } : {}), refetchInterval: 15000 });
  return (
    <div>
      <PageHeader title="Roadside incidents" subtitle="Breakdowns and emergencies, prioritised by configurable rules."
        actions={can("incidents:manage") && <Button onClick={() => setOpen(true)}><Plus className="h-4 w-4" />Log incident</Button>} />
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "open", label: "Open" }, { id: "all", label: "All" }]} />
      <Card padded={false}>
        {q.isLoading ? <Loading /> : (
          <Table head={["Incident", "Vehicle", "Category", "Severity", "Status", "Reported", "Location"]} empty={<Empty title="No incidents" icon={<AlertTriangle className="h-6 w-6" />} />}>
            {(q.data ?? []).map((i: any) => (
              <tr key={i.id} className="hover:bg-slate-50">
                <td className="td"><Link to={`/incidents/${i.id}`} className="font-medium text-brand-700 hover:underline">{i.reference}</Link>{i.escalated && <Badge tone="red" className="ml-2">escalated</Badge>}</td>
                <td className="td">{i.vehicle?.fleet_code}</td><td className="td">{label(i.category)}</td>
                <td className="td"><Status value={i.severity} /> <span className="text-xs text-slate-400">{i.priority_score}</span></td>
                <td className="td"><Status value={i.status} /></td><td className="td">{ago(i.reported_at)}</td>
                <td className="td text-xs">{i.location ? `${i.location.lat.toFixed(3)}, ${i.location.lon.toFixed(3)} (${label(i.location_source)})` : "unknown"}</td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
      <LogIncident open={open} onClose={() => setOpen(false)} />
    </div>
  );
}

function LogIncident({ open, onClose }: { open: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const vehicles = useQuery({ queryKey: ["vehicles", {}], queryFn: () => get("/vehicles"), enabled: open });
  const [f, setF] = useState({ vehicle_id: "", category: "ENGINE_FAILURE", description: "", injuries_reported: false, road_blocked: false, cargo_at_risk: false });
  const m = useMutation({ mutationFn: () => post("/incidents", f), onSuccess: () => { qc.invalidateQueries({ queryKey: ["incidents"] }); onClose(); } });
  return (
    <Modal open={open} onClose={onClose} title="Log incident">
      <div className="space-y-3">
        <Field label="Vehicle"><select className="input" value={f.vehicle_id} onChange={(e) => setF({ ...f, vehicle_id: e.target.value })}><option value="">Select…</option>{(vehicles.data ?? []).map((v: any) => <option key={v.id} value={v.id}>{v.fleet_code} · {label(v.status)}</option>)}</select></Field>
        <Field label="Category"><select className="input" value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })}>{["ENGINE_FAILURE", "TIRE_PUNCTURE", "BATTERY_FAILURE", "ELECTRICAL_ISSUE", "FUEL_SHORTAGE", "ACCIDENT", "VEHICLE_OVERHEATING", "MECHANICAL_FAILURE", "TOWING_REQUIREMENT", "OTHER_EMERGENCY"].map((c) => <option key={c} value={c}>{label(c)}</option>)}</select></Field>
        <Field label="Description"><textarea className="input" rows={2} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></Field>
        <div className="flex gap-4 text-sm">{(["injuries_reported", "road_blocked", "cargo_at_risk"] as const).map((k) => <label key={k} className="flex items-center gap-1.5"><input type="checkbox" checked={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.checked })} />{label(k)}</label>)}</div>
        <p className="text-xs text-slate-500">Location is taken from the vehicle's last GPS position.</p>
        <ErrorBox error={m.error} />
        <div className="flex justify-end"><Button loading={m.isPending} onClick={() => m.mutate()}>Log incident</Button></div>
      </div>
    </Modal>
  );
}

export function IncidentDetail() {
  const { id } = useParams();
  const { can } = useAuth();
  const qc = useQueryClient();
  const toast = useToast();
  const [cat, setCat] = useState<string | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [resolve, setResolve] = useState(false);
  const [res, setRes] = useState({ resolution: "REPAIRED_ON_SITE", note: "" });
  const inc = useQuery({ queryKey: ["incident", id], queryFn: () => get(`/incidents/${id}`), refetchInterval: 10000 });
  const svc = cat ?? inc.data?.suggested_service;
  const providers = useQuery({ queryKey: ["providers", id, svc], queryFn: () => get(`/incidents/${id}/providers`, { service_category: svc }),
    enabled: !!inc.data && can("incidents:manage") && !["RESOLVED", "CLOSED"].includes(inc.data.status) && !!inc.data.location });
  const act = useMutation({
    mutationFn: ({ path, body }: any) => post(path, body),
    onSuccess: () => { qc.invalidateQueries(); setResolve(false); toast("Done"); }, onError: (e: any) => toast(e.message, "err"),
  });
  if (inc.isLoading) return <Loading />;
  if (inc.error) return <ErrorBox error={inc.error} />;
  const x = inc.data;
  const closed = ["RESOLVED", "CLOSED", "CANCELLED"].includes(x.status);
  const hasActiveReq = x.jobs?.some((j: any) => ["OPEN", "ASSIGNED"].includes(j.request.status));
  return (
    <div>
      <PageHeader kicker="Incident" title={<span className="flex items-center gap-3">{x.reference}<Status value={x.severity} /><Status value={x.status} /></span>}
        subtitle={`${label(x.category)} · ${x.vehicle?.fleet_code} · reported ${dt(x.reported_at)}`}
        actions={can("incidents:manage") && !closed && <>
          {x.status === "OPEN" && <Button variant="secondary" onClick={() => act.mutate({ path: `/incidents/${id}/acknowledge`, body: {} })}>Acknowledge</Button>}
          {!x.escalated && <Button variant="secondary" onClick={() => { const r = prompt("Escalation reason"); if (r) act.mutate({ path: `/incidents/${id}/escalate`, body: { reason: r } }); }}>Escalate</Button>}
          {x.trip_id && <Link to={`/trips/${x.trip_id}`}><Button variant="secondary">Reassign load</Button></Link>}
          <Button onClick={() => setResolve(true)}>Resolve</Button>
        </>} />
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <Card padded={false}>
            <MapView className="h-72 w-full rounded-lg" fit="markers" markers={[
              ...(x.location ? [{ id: "i", kind: "incident" as const, lat: x.location.lat, lon: x.location.lon, title: x.reference }] : []),
              ...(providers.data ?? []).map((p: any) => ({ id: p.provider_id, kind: "provider" as const, lat: p.location.lat, lon: p.location.lon, label: `${p.distance_km} km`, title: p.name })),
            ]} />
          </Card>
          {can("incidents:manage") && !closed && !hasActiveReq && (
            <Card title="Nearby verified providers" actions={
              <select className="input py-1" value={svc} onChange={(e) => { setCat(e.target.value); setPicked([]); }}>{["MECHANICAL", "TIRE", "BATTERY", "FUEL_DELIVERY", "TOWING", "ELECTRICAL", "EMERGENCY_RECOVERY"].map((c) => <option key={c} value={c}>{label(c)}</option>)}</select>} padded={false}>
              {!x.location ? <Empty title="Incident location unknown" /> : providers.isLoading ? <Loading /> : (
                <>
                  <ul className="divide-y divide-slate-100">{(providers.data ?? []).map((p: any) => (
                    <li key={p.provider_id} className="flex items-center gap-3 px-4 py-3">
                      <input type="checkbox" checked={picked.includes(p.provider_id)} onChange={(e) => setPicked(e.target.checked ? [...picked, p.provider_id] : picked.filter((z) => z !== p.provider_id))} />
                      <div className="flex-1 text-sm"><div className="font-medium">{p.name} <span className="font-normal text-slate-500">· {p.base_city}</span></div><div className="text-xs text-slate-500">{p.explanation}</div></div>
                      <div className="text-right text-sm"><div className="font-semibold">{money(p.estimated_cost)}</div><div className="text-xs text-slate-500">~{p.estimated_arrival_minutes} min</div></div>
                    </li>))}</ul>
                  {providers.data?.length === 0 && <Empty title="No verified provider in range for this service" />}
                  {(providers.data ?? []).length > 0 && (
                    <div className="flex items-center justify-between border-t px-4 py-3">
                      <span className="text-xs text-slate-500">Offers go to the selected providers; the first to accept is assigned. Quotes above your approval limit need your approval.</span>
                      <Button disabled={!picked.length} loading={act.isPending} onClick={() => act.mutate({ path: `/incidents/${id}/roadside-requests`, body: { service_category: svc, provider_ids: picked } })}>Request assistance</Button>
                    </div>
                  )}
                </>
              )}
            </Card>
          )}
          <Card title="Assistance jobs" padded={false}>
            <Table head={["Provider", "Service", "Status", "ETA", "Quote / approved", "Charges", ""]} empty={<Empty title="No assistance requested yet" />}>
              {(x.jobs ?? []).map((j: any) => (
                <tr key={j.id}>
                  <td className="td">{j.provider_name}<div className="text-xs text-slate-400">{j.distance_km} km</div></td><td className="td">{label(j.request.service_category)}</td>
                  <td className="td"><Status value={j.status} /></td><td className="td">{j.eta_minutes ? `${j.eta_minutes} min` : "—"}</td>
                  <td className="td">{money(j.quoted_amount)}<div className="text-xs text-slate-400">{j.approved_amount ? `approved ${money(j.approved_amount)}` : ""}</div></td>
                  <td className="td">{j.repair_order ? <>{money(j.repair_order.total_amount)} <Status value={j.repair_order.status} /></> : "—"}</td>
                  <td className="td">
                    {j.status === "AWAITING_APPROVAL" && can("incidents:manage") && <div className="flex gap-1"><Button size="sm" onClick={() => act.mutate({ path: `/roadside-jobs/${j.id}/approval`, body: { approve: true } })}>Approve quote</Button><Button size="sm" variant="secondary" onClick={() => act.mutate({ path: `/roadside-jobs/${j.id}/approval`, body: { approve: false } })}>Reject</Button></div>}
                    {j.repair_order?.status === "SUBMITTED" && can("incidents:manage") && <Button size="sm" onClick={() => act.mutate({ path: `/repair-orders/${j.repair_order.id}/approval`, body: { approve: true } })}>Approve charges</Button>}
                  </td>
                </tr>
              ))}
            </Table>
          </Card>
        </div>
        <div className="space-y-4">
          <Card title="Triage">
            <KV items={[["Priority score", x.priority_score], ["Severity", <Status key="s" value={x.severity} />], ["Suggested service", label(x.suggested_service)],
              ["Injuries", x.injuries_reported ? "Yes" : "No"], ["Road blocked", x.road_blocked ? "Yes" : "No"], ["Cargo at risk", x.cargo_at_risk ? "Yes" : "No"]]} />
            <ul className="mt-3 space-y-0.5 text-xs text-slate-500">{x.priority_reasons.map((r: string) => <li key={r}>· {r}</li>)}</ul>
          </Card>
          <Card title="Context">
            <KV items={[["Vehicle", `${x.vehicle?.fleet_code} · ${x.vehicle?.registration_number}`], ["Vehicle status", <Status key="v" value={x.vehicle?.status} />],
              ["Trip", x.trip_id ? <Link key="t" className="text-brand-700" to={`/trips/${x.trip_id}`}>open trip</Link> : "—"], ["Shipment", x.shipment_id ? <Link key="sh" className="text-brand-700" to={`/shipments/${x.shipment_id}`}>open shipment</Link> : "—"],
              ["Description", x.description], ["Location source", label(x.location_source)], ["Resolution", x.resolution ? `${label(x.resolution)}${x.resolution_note ? ` — ${x.resolution_note}` : ""}` : "—"]]} />
          </Card>
          <Card title={`Evidence (${x.evidence?.length ?? 0})`}><ul className="space-y-1 text-sm">{(x.evidence ?? []).map((e: any) => <li key={e.id}>{label(e.kind)} · {e.file_name}</li>)}</ul></Card>
        </div>
      </div>
      <Modal open={resolve} onClose={() => setResolve(false)} title="Resolve incident">
        <div className="space-y-3">
          <Field label="Outcome"><select className="input" value={res.resolution} onChange={(e) => setRes({ ...res, resolution: e.target.value })}>
            <option value="REPAIRED_ON_SITE">Repaired on site — journey resumes</option><option value="TOWED">Towed — vehicle to workshop</option>
            <option value="REPLACEMENT_VEHICLE">Replacement vehicle (reassign the load first)</option><option value="SELF_RESOLVED">Resolved by driver</option><option value="OTHER">Other</option></select></Field>
          <Field label="Note"><textarea className="input" rows={2} value={res.note} onChange={(e) => setRes({ ...res, note: e.target.value })} /></Field>
          <ErrorBox error={act.error} />
          <div className="flex justify-end"><Button loading={act.isPending} onClick={() => act.mutate({ path: `/incidents/${id}/resolve`, body: res })}>Resolve</Button></div>
        </div>
      </Modal>
    </div>
  );
}

export function Maintenance() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const toast = useToast();
  const [tab, setTab] = useState("orders");
  const [wo, setWo] = useState<any>(null);
  const [item, setItem] = useState({ kind: "PART", description: "", quantity: "1", unit_cost: "" });
  const [fuel, setFuel] = useState(false);
  const [ff, setFf] = useState<any>({ vehicle_id: "", litres: "", price_per_litre: "283.6", odometer_km: "", station: "" });
  const orders = useQuery({ queryKey: ["orders"], queryFn: () => get("/maintenance/orders") });
  const sched = useQuery({ queryKey: ["schedules"], queryFn: () => get("/maintenance/schedules"), enabled: tab === "schedules" });
  const alerts = useQuery({ queryKey: ["fleet-alerts"], queryFn: () => get("/maintenance/alerts") });
  const fuelR = useQuery({ queryKey: ["fuel-report"], queryFn: () => get("/maintenance/fuel/report", { days: 30 }), enabled: tab === "fuel" });
  const vehicles = useQuery({ queryKey: ["vehicles", {}], queryFn: () => get("/vehicles"), enabled: fuel || !!wo });
  const act = useMutation({ mutationFn: ({ path, body }: any) => post(path, body), onSuccess: () => { qc.invalidateQueries(); toast("Saved"); }, onError: (e: any) => toast(e.message, "err") });
  return (
    <div>
      <PageHeader title="Maintenance & fuel" subtitle="Preventive schedules, work orders, fuel efficiency and rule-based alerts (thresholds in Settings)."
        actions={can("maintenance:manage") && <>
          <Button variant="secondary" onClick={() => act.mutate({ path: "/maintenance/alerts/evaluate", body: {} })}>Run alert rules</Button>
          <Button variant="secondary" onClick={() => setFuel(true)}>Record fuel</Button>
          <Button onClick={() => setWo({ vehicle_id: "", kind: "CORRECTIVE", description: "", workshop_name: "", takes_vehicle_offline: true })}>New work order</Button></>} />
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "orders", label: "Work orders" }, { id: "alerts", label: `Alerts (${alerts.data?.length ?? 0})` }, { id: "schedules", label: "Schedules" }, { id: "fuel", label: "Fuel" }]} />
      {tab === "orders" && <Card padded={false}><Table head={["Work order", "Vehicle", "Kind", "Status", "Description", "Total", "Downtime", ""]}>
        {(orders.data ?? []).map((o: any) => (
          <tr key={o.id}><td className="td font-medium">{o.reference}</td><td className="td">{o.fleet_code}</td><td className="td">{label(o.kind)}</td><td className="td"><Status value={o.status} /></td>
            <td className="td max-w-xs truncate">{o.description}<div className="text-xs text-slate-400">{o.items.length} line(s)</div></td><td className="td">{money(o.total_amount)}</td>
            <td className="td">{o.downtime_minutes != null ? `${Math.round(o.downtime_minutes / 60)} h` : "—"}</td>
            <td className="td">{["OPEN", "IN_PROGRESS"].includes(o.status) && can("maintenance:manage") && <div className="flex gap-1">
              <Button size="sm" variant="secondary" onClick={() => setWo({ ...o, addItem: true })}>Add line</Button>
              {o.status === "OPEN" && <Button size="sm" variant="secondary" onClick={() => act.mutate({ path: `/maintenance/orders/${o.id}/start`, body: {} })}>Start</Button>}
              <Button size="sm" onClick={() => act.mutate({ path: `/maintenance/orders/${o.id}/complete`, body: {} })}>Complete</Button></div>}</td></tr>
        ))}</Table></Card>}
      {tab === "alerts" && <Card padded={false}><Table head={["Alert", "Severity", "Message", "Raised", ""]} empty={<Empty title="No open alerts" />}>
        {(alerts.data ?? []).map((a: any) => <tr key={a.id}><td className="td">{label(a.kind)}</td><td className="td"><Status value={a.severity} /></td><td className="td whitespace-normal">{a.message}</td><td className="td">{ago(a.created_at)}</td>
          <td className="td">{a.vehicle_id && can("maintenance:manage") && <Button size="sm" variant="secondary" onClick={() => setWo({ vehicle_id: a.vehicle_id, kind: "PREVENTIVE", description: a.message, alert_id: a.id, takes_vehicle_offline: true })}>Create work order</Button>}</td></tr>)}</Table></Card>}
      {tab === "schedules" && <Card padded={false}><Table head={["Vehicle", "Service", "Interval", "Last service", "Remaining", "State"]}>
        {(sched.data ?? []).map((s: any) => <tr key={s.id}><td className="td">{s.fleet_code}</td><td className="td">{label(s.service_type)}</td><td className="td">{s.interval_km} km</td><td className="td">{s.last_service_km} km</td><td className="td">{s.km_remaining} km</td><td className="td"><Status value={s.state} /></td></tr>)}</Table></Card>}
      {tab === "fuel" && <Card padded={false}><Table head={["Vehicle", "Fill-ups", "Litres", "Cost", "Avg km/L", "Anomalies"]}>
        {(fuelR.data ?? []).filter((r: any) => r.fills > 0).map((r: any) => <tr key={r.vehicle_id}><td className="td">{r.fleet_code}</td><td className="td">{r.fills}</td><td className="td">{r.litres}</td><td className="td">{money(r.cost)}</td><td className="td">{r.avg_km_per_litre ?? "—"}</td><td className="td">{r.anomalies ? <Badge tone="red">{r.anomalies}</Badge> : "—"}</td></tr>)}</Table></Card>}
      <Modal open={!!wo && !wo.addItem} onClose={() => setWo(null)} title="New work order">
        {wo && <div className="space-y-3">
          <Field label="Vehicle"><select className="input" value={wo.vehicle_id} onChange={(e) => setWo({ ...wo, vehicle_id: e.target.value })}><option value="">Select…</option>{(vehicles.data ?? []).map((v: any) => <option key={v.id} value={v.id}>{v.fleet_code} · {label(v.status)}</option>)}</select></Field>
          <Field label="Kind"><select className="input" value={wo.kind} onChange={(e) => setWo({ ...wo, kind: e.target.value })}><option>PREVENTIVE</option><option>CORRECTIVE</option></select></Field>
          <Field label="Description"><textarea className="input" rows={2} value={wo.description} onChange={(e) => setWo({ ...wo, description: e.target.value })} /></Field>
          <Field label="Workshop"><input className="input" value={wo.workshop_name ?? ""} onChange={(e) => setWo({ ...wo, workshop_name: e.target.value })} /></Field>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={wo.takes_vehicle_offline} onChange={(e) => setWo({ ...wo, takes_vehicle_offline: e.target.checked })} />Take vehicle offline (status MAINTENANCE)</label>
          <ErrorBox error={act.error} />
          <div className="flex justify-end"><Button onClick={() => act.mutate({ path: "/maintenance/orders", body: wo }, { onSuccess: () => setWo(null) })}>Open work order</Button></div>
        </div>}
      </Modal>
      <Modal open={!!wo?.addItem} onClose={() => setWo(null)} title={`Add line to ${wo?.reference}`}>
        <div className="space-y-3">
          <Field label="Type"><select className="input" value={item.kind} onChange={(e) => setItem({ ...item, kind: e.target.value })}><option>PART</option><option>LABOUR</option><option>OTHER</option></select></Field>
          <Field label="Description"><input className="input" value={item.description} onChange={(e) => setItem({ ...item, description: e.target.value })} /></Field>
          <div className="grid grid-cols-2 gap-3"><Field label="Quantity"><input className="input" type="number" value={item.quantity} onChange={(e) => setItem({ ...item, quantity: e.target.value })} /></Field>
            <Field label="Unit cost (PKR)"><input className="input" type="number" value={item.unit_cost} onChange={(e) => setItem({ ...item, unit_cost: e.target.value })} /></Field></div>
          <div className="flex justify-end"><Button onClick={() => act.mutate({ path: `/maintenance/orders/${wo.id}/items`, body: item }, { onSuccess: () => setWo(null) })}>Add</Button></div>
        </div>
      </Modal>
      <Modal open={fuel} onClose={() => setFuel(false)} title="Record fuel purchase">
        <div className="space-y-3">
          <Field label="Vehicle"><select className="input" value={ff.vehicle_id} onChange={(e) => setFf({ ...ff, vehicle_id: e.target.value })}><option value="">Select…</option>{(vehicles.data ?? []).map((v: any) => <option key={v.id} value={v.id}>{v.fleet_code} · odo {v.odometer_km}</option>)}</select></Field>
          <div className="grid grid-cols-3 gap-3"><Field label="Litres"><input className="input" type="number" value={ff.litres} onChange={(e) => setFf({ ...ff, litres: e.target.value })} /></Field>
            <Field label="PKR / litre"><input className="input" type="number" value={ff.price_per_litre} onChange={(e) => setFf({ ...ff, price_per_litre: e.target.value })} /></Field>
            <Field label="Odometer"><input className="input" type="number" value={ff.odometer_km} onChange={(e) => setFf({ ...ff, odometer_km: e.target.value })} /></Field></div>
          <Field label="Station"><input className="input" value={ff.station} onChange={(e) => setFf({ ...ff, station: e.target.value })} /></Field>
          <ErrorBox error={act.error} />
          <div className="flex justify-end"><Button onClick={() => act.mutate({ path: "/maintenance/fuel", body: { ...ff, filled_at: new Date().toISOString(), full_tank: true } }, { onSuccess: () => setFuel(false) })}>Save</Button></div>
        </div>
      </Modal>
    </div>
  );
}
