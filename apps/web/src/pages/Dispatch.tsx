import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { Radio, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { get, post } from "../lib/api";
import { useAuth } from "../lib/auth";
import { dt, km, label, num } from "../lib/format";
import { MapView } from "../components/MapView";
import { Badge, Button, Card, Empty, ErrorBox, Field, KV, Loading, Modal, PageHeader, Status, Table, Tabs, useToast } from "../components/ui";

const local = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);

function AssignPanel({ shipment }: { shipment: any }) {
  const qc = useQueryClient();
  const toast = useToast();
  const nav = useNavigate();
  const start = new Date(Math.max(Date.now(), new Date(shipment.pickup_window_start ?? Date.now()).getTime() - 3600000));
  const [times, setTimes] = useState({ start: local(start), pickup: local(new Date(start.getTime() + 3600000)),
    delivery: local(new Date(shipment.delivery_deadline ?? start.getTime() + 2 * 86400000)) });
  const [pick, setPick] = useState<{ vehicle?: string; driver?: string; explanation?: any }>({});
  const m = useQuery({ queryKey: ["matches", shipment.id, times.start, times.delivery], queryFn: () => get(`/dispatch/shipments/${shipment.id}/matches`, { start: new Date(times.start).toISOString(), end: new Date(times.delivery).toISOString() }) });
  const drivers = useQuery({ queryKey: ["drivers-available"], queryFn: () => get("/drivers", { availability: "AVAILABLE" }) });
  useEffect(() => {
    const c = m.data?.candidates?.[0];
    if (c && !pick.vehicle) setPick({ vehicle: c.vehicle_id, driver: c.suggested_driver?.id, explanation: { text: c.explanation, score: c.score } });
  }, [m.data, pick.vehicle]);
  const assign = useMutation({
    mutationFn: () => post("/trips", { shipment_id: shipment.id, vehicle_id: pick.vehicle, driver_id: pick.driver, explanation: pick.explanation,
      planned_start_at: new Date(times.start).toISOString(), planned_pickup_at: new Date(times.pickup).toISOString(), planned_delivery_at: new Date(times.delivery).toISOString() }),
    onSuccess: (t: any) => { toast(`${t.reference} created — driver notified`); qc.invalidateQueries(); nav(`/trips/${t.id}`); },
  });
  return (
    <div className="space-y-4">
      <Card title={<span>{shipment.reference} · {shipment.pickup_city} → {shipment.delivery_city}</span>} actions={<Status value={shipment.status} />}>
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Planned start"><input className="input" type="datetime-local" value={times.start} onChange={(e) => setTimes({ ...times, start: e.target.value })} /></Field>
          <Field label="Planned pickup"><input className="input" type="datetime-local" value={times.pickup} onChange={(e) => setTimes({ ...times, pickup: e.target.value })} /></Field>
          <Field label="Planned delivery"><input className="input" type="datetime-local" value={times.delivery} onChange={(e) => setTimes({ ...times, delivery: e.target.value })} /></Field>
        </div>
        <p className="mt-2 text-xs text-slate-500">{shipment.cargo_description} · {num(shipment.weight_kg)} kg · requires {label(shipment.vehicle_category_required)}{shipment.hazardous && " · hazardous"}</p>
      </Card>
      <Card title={<span className="flex items-center gap-2"><Sparkles className="h-4 w-4 text-brand-600" />Recommended trucks</span>} padded={false}
        actions={<span className="text-xs text-slate-500">{m.data?.method}</span>}>
        {m.isLoading ? <Loading text="Scoring your fleet…" /> : (
          <ul className="divide-y divide-slate-100">
            {(m.data?.candidates ?? []).map((c: any, i: number) => (
              <li key={c.vehicle_id}>
                <button onClick={() => setPick({ vehicle: c.vehicle_id, driver: c.suggested_driver?.id, explanation: { text: c.explanation, score: c.score } })}
                  className={clsx("w-full px-4 py-3 text-left hover:bg-slate-50", pick.vehicle === c.vehicle_id && "bg-brand-50 ring-1 ring-inset ring-brand-200")}>
                  <div className="flex items-center justify-between">
                    <span className="font-semibold">{c.fleet_code} <span className="font-normal text-slate-500">{c.registration_number} · {label(c.category)} · {num(c.capacity_kg)} kg</span></span>
                    <span className="flex items-center gap-2">{i === 0 && <Badge tone="green">Best match</Badge>}<Badge>score {c.score}</Badge></span>
                  </div>
                  <p className="mt-1 text-sm text-slate-700">{c.explanation}</p>
                  <p className="mt-1 text-xs text-slate-500">{c.reasons.join(" · ")}{c.suggested_driver && ` · driver: ${c.suggested_driver.full_name} (${c.suggested_driver.note})`}</p>
                </button>
              </li>
            ))}
            {m.data?.candidates?.length === 0 && <Empty title="No eligible trucks for this window" hint="Check the reasons below or change the planned window." />}
          </ul>
        )}
        {(m.data?.ineligible ?? []).length > 0 && (
          <details className="border-t px-4 py-3 text-sm"><summary className="cursor-pointer text-slate-600">{m.data.ineligible.length} truck(s) not eligible — why?</summary>
            <ul className="mt-2 space-y-1 text-xs text-slate-600">{m.data.ineligible.map((x: any) => <li key={x.vehicle_id}><b>{x.fleet_code}</b>: {x.reasons.join("; ")}</li>)}</ul>
          </details>
        )}
      </Card>
      <Card>
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Driver"><select className="input w-64" value={pick.driver ?? ""} onChange={(e) => setPick({ ...pick, driver: e.target.value })}>
            <option value="">Select driver…</option>{(drivers.data ?? []).map((d: any) => <option key={d.id} value={d.id}>{d.full_name} · {d.licence_category} · {d.employee_code}</option>)}</select></Field>
          <Button size="lg" disabled={!pick.vehicle || !pick.driver} loading={assign.isPending} onClick={() => assign.mutate()}>Assign &amp; notify driver</Button>
        </div>
        <p className="mt-2 text-xs text-slate-500">Vehicle and driver are reserved with database-level double-booking protection; if any step fails the reservation is rolled back.</p>
        <div className="mt-3"><ErrorBox error={assign.error} /></div>
      </Card>
    </div>
  );
}

export function Dispatch() {
  const [sp, setSp] = useSearchParams();
  const queue = useQuery({ queryKey: ["queue"], queryFn: () => get("/shipments", { status: ["AWAITING_ASSIGNMENT"], role: "carrier", limit: 200 }), refetchInterval: 20000 });
  const ex = useQuery({ queryKey: ["exceptions"], queryFn: () => get("/trip-exceptions"), refetchInterval: 15000 });
  const selected = (queue.data?.items ?? []).find((s: any) => s.id === sp.get("shipment")) ?? queue.data?.items?.[0];
  return (
    <div>
      <PageHeader title="Dispatch" subtitle="Assign booked loads to trucks and drivers. Matching is rule-based and explains every recommendation."
        actions={<><Link to="/trips"><Button variant="secondary">Active trips</Button></Link><Link to="/control-tower"><Button variant="secondary">Control tower</Button></Link></>} />
      {(ex.data ?? []).length > 0 && (
        <Card className="mb-4" title={`Open trip exceptions (${ex.data.length})`} padded={false}>
          <ul className="divide-y divide-slate-100 text-sm">{ex.data.slice(0, 6).map((e: any) => (
            <li key={e.id} className="flex items-center justify-between px-4 py-2"><span><Status value={e.severity} /> {e.title}</span><Link className="text-xs text-brand-700" to={`/trips/${e.trip_id}`}>Open trip →</Link></li>))}</ul>
        </Card>
      )}
      <div className="grid gap-4 lg:grid-cols-[340px_1fr]">
        <Card title={`Awaiting assignment (${queue.data?.total ?? 0})`} padded={false}>
          {queue.isLoading ? <Loading /> : (
            <ul className="max-h-[70vh] divide-y divide-slate-100 overflow-y-auto">
              {(queue.data?.items ?? []).map((s: any) => (
                <li key={s.id}><button onClick={() => setSp({ shipment: s.id })} className={clsx("w-full px-4 py-3 text-left hover:bg-slate-50", selected?.id === s.id && "bg-brand-50")}>
                  <div className="flex justify-between text-sm"><span className="font-semibold">{s.reference}</span><span className="text-xs text-slate-500">{dt(s.pickup_window_start)}</span></div>
                  <div className="text-sm text-slate-600">{s.pickup_city} → {s.delivery_city}</div>
                  <div className="text-xs text-slate-400">{label(s.vehicle_category_required)} · {num(s.weight_kg)} kg · {s.shipper_name}</div>
                </button></li>
              ))}
              {queue.data?.items?.length === 0 && <Empty title="Nothing to dispatch" hint="Accepted quotations and direct bookings appear here." />}
            </ul>
          )}
        </Card>
        {selected ? <AssignPanel key={selected.id} shipment={selected} /> : <Card><Empty title="Select a shipment to dispatch" /></Card>}
      </div>
    </div>
  );
}

export function Trips() {
  const [tab, setTab] = useState("active");
  const q = useQuery({ queryKey: ["trips", tab], queryFn: () => get("/trips", { status: tab === "active" ? ["ASSIGNED", "ACCEPTED", "IN_PROGRESS", "PAUSED"] : ["COMPLETED", "CANCELLED", "REJECTED"] }), refetchInterval: 15000 });
  return (
    <div>
      <PageHeader title="Trips" />
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "active", label: "Active" }, { id: "history", label: "History" }]} />
      <Card padded={false}>
        {q.isLoading ? <Loading /> : (
          <Table head={["Trip", "Shipment", "Vehicle", "Driver", "Status", "Progress", "ETA / delivered", "Alerts"]} empty={<Empty title="No trips" />}>
            {(q.data ?? []).map((t: any) => (
              <tr key={t.id} className="hover:bg-slate-50">
                <td className="td"><Link className="font-medium text-brand-700 hover:underline" to={`/trips/${t.id}`}>{t.reference}</Link></td>
                <td className="td">{t.shipment.reference}<div className="text-xs text-slate-400">{t.shipment.pickup_city} → {t.shipment.delivery_city}</div></td>
                <td className="td">{t.vehicle?.fleet_code}</td><td className="td">{t.driver?.full_name}</td>
                <td className="td"><Status value={t.status} /> <Status value={t.shipment.status} /></td>
                <td className="td">{Number(t.progress_pct ?? 0).toFixed(0)}%</td>
                <td className="td">{t.completed_at ? dt(t.actual_delivery_at ?? t.completed_at) : dt(t.eta_at)}{t.delay_minutes > 0 && <Badge tone="amber" className="ml-1">+{t.delay_minutes}m</Badge>}</td>
                <td className="td">{t.open_exceptions.length > 0 && <Badge tone="red">{t.open_exceptions.length}</Badge>}</td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </div>
  );
}

export function TripDetail() {
  const { id } = useParams();
  const { can } = useAuth();
  const qc = useQueryClient();
  const toast = useToast();
  const nav = useNavigate();
  const [modal, setModal] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [profile, setProfile] = useState({ profile: "NORMAL_HIGHWAY", time_scale: 60 });
  const t = useQuery({ queryKey: ["trip", id], queryFn: () => get(`/trips/${id}`), refetchInterval: 8000 });
  const trace = useQuery({ queryKey: ["trace", id], enabled: !!t.data, refetchInterval: 10000, queryFn: () => get(`/tracking/vehicles/${t.data.vehicle_id}/history`, { trip_id: id }) });
  const opts = useQuery({ queryKey: ["reassign", id], queryFn: () => get(`/trips/${id}/reassignment-options`), enabled: modal === "reassign" });
  const ex = useQuery({ queryKey: ["exceptions"], queryFn: () => get("/trip-exceptions") });
  const act = useMutation({
    mutationFn: ({ path, body }: any) => post(path, body),
    onSuccess: (r: any, v: any) => { qc.invalidateQueries(); setModal(null); toast("Done"); if (v.path.endsWith("/reassign")) nav(`/trips/${r.id}`); },
    onError: (e: any) => toast(e.message, "err"),
  });
  if (t.isLoading) return <Loading />;
  if (t.error) return <ErrorBox error={t.error} />;
  const x = t.data;
  const active = ["ASSIGNED", "ACCEPTED", "IN_PROGRESS", "PAUSED"].includes(x.status);
  const tripEx = (ex.data ?? []).filter((e: any) => e.trip_id === x.id);
  const lines = [
    ...x.routes.filter((r: any) => r.kind === "ALTERNATIVE").map((r: any) => ({ id: r.id, coords: r.coordinates, color: "#94a3b8", dashed: true, width: 3 })),
    ...x.routes.filter((r: any) => r.is_active).map((r: any) => ({ id: r.id, coords: r.coordinates, color: "#2563eb", opacity: 0.55 })),
    ...((trace.data ?? []).length > 1 ? [{ id: "trace", coords: trace.data.filter((p: any) => !p.is_late).map((p: any) => [p.lat, p.lon]), color: "#f97316" }] : []),
  ];
  return (
    <div>
      <PageHeader kicker="Trip" title={<span className="flex items-center gap-3">{x.reference}<Status value={x.status} /></span>}
        subtitle={<>{x.shipment.pickup_city} → {x.shipment.delivery_city} · <Link className="text-brand-700" to={`/shipments/${x.shipment.id}`}>{x.shipment.reference}</Link> <Status value={x.shipment.status} /></>}
        actions={active && can("dispatch:assign") && <>
          {["ACCEPTED", "IN_PROGRESS"].includes(x.status) && can("simulation:manage") && <Button variant="secondary" onClick={() => setModal("sim")}><Radio className="h-4 w-4" />Simulate GPS</Button>}
          {x.status === "IN_PROGRESS" && <Button variant="secondary" loading={act.isPending} onClick={() => act.mutate({ path: `/trips/${x.id}/reroute`, body: {} })}>Recalculate route</Button>}
          <Button variant="secondary" onClick={() => setModal("reassign")}>Reassign</Button>
          <Button variant="ghost" onClick={() => setModal("cancel")}>Cancel trip</Button>
        </>} />
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <Card padded={false}>
            <MapView className="h-96 w-full rounded-lg" lines={lines} fit="lines" markers={[
              { id: "p", kind: "pickup", lat: x.shipment.pickup_location.lat, lon: x.shipment.pickup_location.lon },
              { id: "d", kind: "delivery", lat: x.shipment.delivery_location.lat, lon: x.shipment.delivery_location.lon },
              ...(x.position ? [{ id: "v", kind: "truck" as const, lat: x.position.lat, lon: x.position.lon, heading: x.position.heading, label: x.vehicle.fleet_code }] : [])]} />
          </Card>
          {tripEx.length > 0 && (
            <Card title="Exceptions">
              <ul className="space-y-2">{tripEx.map((e: any) => (
                <li key={e.id} className="flex items-start justify-between gap-3 rounded-md border border-amber-200 bg-amber-50 p-3 text-sm">
                  <div><div className="font-medium text-amber-900">{e.title}</div><div className="text-xs text-amber-800">{dt(e.opened_at)} · <Status value={e.status} /></div></div>
                  <div className="flex shrink-0 gap-1">
                    {e.status === "OPEN" && <Button size="sm" variant="secondary" onClick={() => act.mutate({ path: `/trip-exceptions/${e.id}/acknowledge`, body: {} })}>Acknowledge</Button>}
                    <Button size="sm" onClick={() => { const note = prompt("Resolution note"); if (note) act.mutate({ path: `/trip-exceptions/${e.id}/resolve`, body: { note } }); }}>Resolve</Button>
                  </div>
                </li>))}</ul>
            </Card>
          )}
          <Card title="Assignment history" padded={false}>
            <Table head={["When", "Action", "Reason / explanation"]}>
              {x.assignments.map((a: any, i: number) => <tr key={i}><td className="td">{dt(a.created_at)}</td><td className="td"><Status value={a.action} /></td><td className="td whitespace-normal text-xs">{a.reason ?? a.explanation?.text ?? "—"}</td></tr>)}
            </Table>
          </Card>
        </div>
        <div className="space-y-4">
          <Card title="Progress">
            <div className="h-2 overflow-hidden rounded-full bg-slate-200"><div className="h-full bg-brand-500" style={{ width: `${Number(x.progress_pct ?? 0)}%` }} /></div>
            <div className="mt-2 flex justify-between text-xs text-slate-500"><span>{Number(x.progress_pct ?? 0).toFixed(1)}%</span><span>{km(x.remaining_distance_m)} left of {km(x.planned_distance_m)}</span></div>
            <div className="mt-4"><KV items={[["Planned delivery", dt(x.planned_delivery_at)], ["ETA", dt(x.eta_at)], ["ETA basis", <span key="b">{label(x.eta_basis)} <span className="text-xs text-slate-400">(no live traffic)</span></span>],
              ["Delay", x.delay_minutes ? `${x.delay_minutes} min` : "—"], ["Started", dt(x.actual_start_at)], ["Picked up", dt(x.actual_pickup_at)], ["Delivered", dt(x.actual_delivery_at)],
              ["Time scale", Number(x.time_scale) !== 1 ? <Badge key="ts" tone="violet">simulated ×{Number(x.time_scale)}</Badge> : "real time"]]} /></div>
          </Card>
          <Card title="Vehicle & driver">
            <KV items={[["Vehicle", <Link key="v" className="text-brand-700" to={`/fleet/${x.vehicle.id}`}>{x.vehicle.fleet_code} · {x.vehicle.registration_number}</Link>], ["Vehicle status", <Status key="vs" value={x.vehicle.status} />],
              ["Driver", x.driver?.full_name], ["Phone", x.driver?.phone], ["Last GPS", x.position ? `${dt(x.position.recorded_at)} · ${x.position.source}` : "—"]]} />
          </Card>
          <Card title="Stops">
            <ul className="space-y-3 text-sm">{(x.stops ?? []).map((s: any) => <li key={s.id}><div className="font-medium">{label(s.kind)} · {s.city}</div><div className="text-xs text-slate-500">{s.address}</div>
              <div className="text-xs text-slate-500">planned {dt(s.planned_arrival_at)} · arrived {dt(s.arrived_at)} · departed {dt(s.departed_at)}</div></li>)}</ul>
          </Card>
        </div>
      </div>
      <Modal open={modal === "cancel"} onClose={() => setModal(null)} title="Cancel trip">
        <Field label="Reason"><input className="input" value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
        <p className="mt-2 text-xs text-slate-500">Vehicle and driver are released; the shipment returns to the dispatch queue. Not possible once cargo is on board — reassign instead.</p>
        <ErrorBox error={act.error} />
        <div className="mt-4 flex justify-end"><Button variant="danger" onClick={() => act.mutate({ path: `/trips/${x.id}/cancel`, body: { reason } })}>Cancel trip</Button></div>
      </Modal>
      <Modal open={modal === "reassign"} onClose={() => setModal(null)} title="Reassign load" wide>
        {opts.isLoading ? <Loading text="Finding alternative vehicles…" /> : (
          <div className="space-y-3">
            <p className="text-sm text-slate-600">Nothing changes until you confirm. If cargo is already on board, a new trip carries the load from the current position.</p>
            <Field label="Reason"><input className="input" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. breakdown — load transfer" /></Field>
            <ul className="divide-y rounded-md border">{(opts.data?.candidates ?? []).map((c: any) => (
              <li key={c.vehicle_id} className="flex items-center justify-between gap-3 px-3 py-2 text-sm">
                <div><b>{c.fleet_code}</b> · {c.distance_to_pickup_km} km away · {c.suggested_driver?.full_name ?? "no driver"}<div className="text-xs text-slate-500">{c.explanation}</div></div>
                <Button size="sm" disabled={!c.suggested_driver || reason.length < 3} onClick={() => act.mutate({ path: `/trips/${x.id}/reassign`, body: { vehicle_id: c.vehicle_id, driver_id: c.suggested_driver.id, reason } })}>Confirm</Button>
              </li>))}</ul>
            {opts.data?.candidates?.length === 0 && <Empty title="No alternative vehicle available" />}
            <ErrorBox error={act.error} />
          </div>
        )}
      </Modal>
      <Modal open={modal === "sim"} onClose={() => setModal(null)} title="Start GPS simulation">
        <div className="space-y-3">
          <p className="text-sm text-slate-600">The external RoadOS GPS simulator will drive this truck along the planned route and post <b>SIMULATED</b> positions through the normal ingestion API.</p>
          <Field label="Profile"><select className="input" value={profile.profile} onChange={(e) => setProfile({ ...profile, profile: e.target.value })}>
            {["NORMAL_HIGHWAY", "URBAN_CONGESTION", "TRAFFIC_DELAYS", "UNEXPECTED_STOPS", "ROUTE_DEVIATION", "BREAKDOWN", "DELIVERY_ARRIVAL"].map((p) => <option key={p} value={p}>{label(p)}</option>)}</select></Field>
          <Field label="Time acceleration" hint="Simulated seconds per real second"><input className="input" type="number" value={profile.time_scale} onChange={(e) => setProfile({ ...profile, time_scale: Number(e.target.value) })} /></Field>
          <ErrorBox error={act.error} />
          <div className="flex justify-end"><Button onClick={() => act.mutate({ path: "/tracking/simulation/runs", body: { trip_id: x.id, ...profile } })}>Queue simulation</Button></div>
        </div>
      </Modal>
    </div>
  );
}
