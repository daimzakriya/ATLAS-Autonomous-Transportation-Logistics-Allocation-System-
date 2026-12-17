import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { AlertTriangle, Radio, Search, X } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { get } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago, dt, km, label } from "../lib/format";
import { MapView, type MapLine, type MapMarker } from "../components/MapView";
import { Badge, Button, KV, Status } from "../components/ui";

const STATUS_COLOR: Record<string, string> = {
  IN_TRANSIT: "#2563eb", LOADING: "#0891b2", UNLOADING: "#0891b2", ASSIGNED: "#38bdf8", AVAILABLE: "#10b981",
  MAINTENANCE: "#f59e0b", BREAKDOWN: "#dc2626", OUT_OF_SERVICE: "#64748b",
};

function TripPanel({ v, onClose }: { v: any; onClose: () => void }) {
  const trip = useQuery({ queryKey: ["trip", v.trip?.id], queryFn: () => get(`/trips/${v.trip.id}`), enabled: !!v.trip, refetchInterval: 10000 });
  const t = trip.data;
  return (
    <aside className="absolute right-3 top-3 z-10 flex max-h-[calc(100%-1.5rem)] w-[380px] flex-col overflow-hidden rounded-lg border border-slate-200 bg-white shadow-xl">
      <div className="flex items-start justify-between border-b px-4 py-3">
        <div>
          <div className="flex items-center gap-2"><span className="text-base font-semibold">{v.fleet_code}</span><Status value={v.status} /></div>
          <div className="text-xs text-slate-500">{v.registration_number} · {label(v.category)} · {v.org_name}</div>
        </div>
        <button onClick={onClose} className="rounded p-1 text-slate-400 hover:bg-slate-100" aria-label="Close"><X className="h-4 w-4" /></button>
      </div>
      <div className="space-y-4 overflow-y-auto p-4 text-sm">
        <div>
          <div className="label">Last position</div>
          {v.position ? (
            <div className="flex flex-wrap items-center gap-2">
              <span>{v.position.lat.toFixed(4)}, {v.position.lon.toFixed(4)}</span>
              <Status value={v.position.source} />
              <span className="text-xs text-slate-500">{ago(v.position.recorded_at)} · {v.position.speed_kph ?? 0} km/h</span>
            </div>
          ) : <span className="text-slate-500">No GPS fix yet (showing home base)</span>}
        </div>
        {!v.trip && <p className="text-slate-500">No active trip.</p>}
        {t && (
          <>
            <div className="rounded-md bg-slate-50 p-3">
              <div className="flex items-center justify-between">
                <Link to={`/shipments/${t.shipment.id}`} className="font-semibold text-brand-700 hover:underline">{t.shipment.reference}</Link>
                <Status value={t.shipment.status} />
              </div>
              <div className="mt-1 text-slate-600">{t.shipment.pickup_city} → {t.shipment.delivery_city}</div>
              <div className="mt-2 h-2 overflow-hidden rounded-full bg-slate-200"><div className="h-full bg-brand-500" style={{ width: `${Number(t.progress_pct ?? 0)}%` }} /></div>
              <div className="mt-1 flex justify-between text-xs text-slate-500"><span>{Number(t.progress_pct ?? 0).toFixed(0)}% of route</span><span>{km(t.remaining_distance_m)} remaining</span></div>
            </div>
            <KV items={[
              ["Trip", <Link key="t" to={`/trips/${t.id}`} className="text-brand-700 hover:underline">{t.reference}</Link>],
              ["Driver", <span key="d">{t.driver?.full_name}<br /><span className="text-xs text-slate-500">{t.driver?.phone}</span></span>],
              ["Planned delivery", dt(t.planned_delivery_at)],
              ["Estimated arrival", <span key="e">{dt(t.eta_at)}<br /><span className="text-xs text-slate-500">{label(t.eta_basis)} · no live traffic</span></span>],
              ["Delay", t.delay_minutes ? <Badge key="dl" tone="amber">{t.delay_minutes} min late</Badge> : "On schedule"],
              ["Cargo", `${t.shipment.cargo_description} · ${Number(t.shipment.weight_kg).toLocaleString()} kg`],
            ]} />
            {t.routes?.[0] && <p className="text-xs text-slate-500">Planned route: {t.routes.find((r: any) => r.is_active)?.summary} · {km(t.planned_distance_m)} · <Status value={t.routes[0].geometry_quality} /></p>}
            {t.open_exceptions.length > 0 && (
              <div className="space-y-2">
                <div className="label">Alerts</div>
                {t.open_exceptions.map((e: any) => (
                  <div key={e.id} className="flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 p-2 text-amber-900"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /><span>{e.title}</span></div>
                ))}
                <Link to={`/trips/${t.id}`}><Button size="sm" variant="secondary" className="mt-1">Handle in trip view</Button></Link>
              </div>
            )}
          </>
        )}
      </div>
    </aside>
  );
}

export function ControlTower() {
  const { me } = useAuth();
  const [sp, setSp] = useSearchParams();
  const [filter, setFilter] = useState({ status: "", q: "", city: "", onlyActive: false, showIncidents: true, showRoutes: true });
  const vq = useQuery({ queryKey: ["fleet-positions"], queryFn: () => get("/tracking/vehicles"), refetchInterval: 5000 });
  const iq = useQuery({ queryKey: ["incidents-open"], queryFn: () => get("/incidents", { open_only: true }), refetchInterval: 15000 });
  const selectedId = sp.get("vehicle") ?? (sp.get("trip") ? (vq.data ?? []).find((v: any) => v.trip?.id === sp.get("trip"))?.vehicle_id : null);
  const selected = (vq.data ?? []).find((v: any) => v.vehicle_id === selectedId);
  const tq = useQuery({ queryKey: ["trip", selected?.trip?.id], queryFn: () => get(`/trips/${selected.trip.id}`), enabled: !!selected?.trip });
  const hq = useQuery({
    queryKey: ["trace", selected?.vehicle_id, selected?.trip?.id], enabled: !!selected?.trip, refetchInterval: 10000,
    queryFn: () => get(`/tracking/vehicles/${selected.vehicle_id}/history`, { trip_id: selected.trip.id, max_points: 1500 }),
  });

  const vehicles = useMemo(() => (vq.data ?? []).filter((v: any) => {
    if (filter.status && v.status !== filter.status) return false;
    if (filter.onlyActive && !v.trip) return false;
    if (filter.q && !`${v.fleet_code} ${v.registration_number} ${v.trip?.reference ?? ""} ${v.trip?.shipment_reference ?? ""} ${v.trip?.driver ?? ""}`.toLowerCase().includes(filter.q.toLowerCase())) return false;
    if (filter.city && ![v.trip?.pickup_city, v.trip?.delivery_city].some((c) => c?.toLowerCase().includes(filter.city.toLowerCase()))) return false;
    return true;
  }), [vq.data, filter]);

  const markers: MapMarker[] = useMemo(() => {
    const ms: MapMarker[] = [];
    for (const v of vehicles) {
      const p = v.position ?? v.home_location;
      if (!p) continue;
      const stale = !v.position || v.position.age_seconds > 900;
      ms.push({ id: `v-${v.vehicle_id}`, lat: p.lat, lon: p.lon, kind: v.position ? "truck" : "home", heading: v.position?.heading,
        color: STATUS_COLOR[v.status], label: v.position ? v.fleet_code : undefined, stale, selected: v.vehicle_id === selectedId,
        title: `${v.fleet_code} · ${label(v.status)}${v.position ? ` · ${v.position.source}` : " · home base (no GPS)"}`,
        onClick: () => setSp({ vehicle: v.vehicle_id }) });
    }
    if (filter.showIncidents) for (const i of iq.data ?? []) if (i.location) ms.push({ id: `i-${i.id}`, lat: i.location.lat, lon: i.location.lon, kind: "incident", title: `${i.reference} ${label(i.category)} (${i.severity})` });
    const s = tq.data?.shipment;
    if (s) {
      ms.push({ id: "pick", lat: s.pickup_location.lat, lon: s.pickup_location.lon, kind: "pickup", title: `Pickup: ${s.pickup_address}` });
      ms.push({ id: "drop", lat: s.delivery_location.lat, lon: s.delivery_location.lon, kind: "delivery", title: `Delivery: ${s.delivery_address}` });
    }
    return ms;
  }, [vehicles, iq.data, tq.data, selectedId, filter.showIncidents, setSp]);

  const lines: MapLine[] = useMemo(() => {
    const ls: MapLine[] = [];
    if (!filter.showRoutes || !tq.data) return ls;
    for (const r of tq.data.routes ?? []) {
      if (r.kind === "ALTERNATIVE") ls.push({ id: `alt-${r.id}`, coords: r.coordinates, color: "#94a3b8", width: 3, dashed: true, opacity: 0.7 });
      else if (r.is_active) ls.push({ id: `plan-${r.id}`, coords: r.coordinates, color: "#2563eb", width: 4, opacity: 0.55 });
    }
    const trace = (hq.data ?? []).filter((p: any) => !p.is_late).map((p: any) => [p.lat, p.lon] as [number, number]);
    if (trace.length > 1) ls.push({ id: "actual", coords: trace, color: "#f97316", width: 4 });
    return ls;
  }, [tq.data, hq.data, filter.showRoutes]);

  const counts = (vq.data ?? []).reduce((a: Record<string, number>, v: any) => ({ ...a, [v.status]: (a[v.status] ?? 0) + 1 }), {});
  const delayed = (vq.data ?? []).filter((v: any) => v.trip?.delay_minutes > 0).length;

  return (
    <div className="-m-4 flex h-[calc(100vh-3.5rem)] flex-col lg:-m-6">
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 bg-white px-4 py-2">
        <div className="relative">
          <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-slate-400" />
          <input className="input w-56 pl-8" placeholder="Truck, trip, shipment, driver" value={filter.q} onChange={(e) => setFilter({ ...filter, q: e.target.value })} />
        </div>
        <select className="input w-40" value={filter.status} onChange={(e) => setFilter({ ...filter, status: e.target.value })} aria-label="Vehicle status">
          <option value="">All statuses</option>
          {Object.keys(STATUS_COLOR).map((s) => <option key={s} value={s}>{label(s)}</option>)}
        </select>
        <input className="input w-36" placeholder="City" value={filter.city} onChange={(e) => setFilter({ ...filter, city: e.target.value })} />
        {[["onlyActive", "Active trips only"], ["showIncidents", "Incidents"], ["showRoutes", "Routes"]].map(([k, l]) => (
          <label key={k} className="flex items-center gap-1.5 text-sm text-slate-600"><input type="checkbox" checked={(filter as any)[k]} onChange={(e) => setFilter({ ...filter, [k]: e.target.checked })} />{l}</label>
        ))}
        <div className="ml-auto flex flex-wrap items-center gap-2 text-xs">
          {Object.entries(counts).map(([s, n]) => <span key={s} className="flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-full" style={{ background: STATUS_COLOR[s] ?? "#94a3b8" }} />{label(s)} {n as number}</span>)}
          {delayed > 0 && <Badge tone="amber">{delayed} delayed</Badge>}
          {(iq.data ?? []).length > 0 && <Badge tone="red">{iq.data.length} open incident(s)</Badge>}
        </div>
      </div>
      <div className="relative flex min-h-0 flex-1">
        <div className="hidden w-72 shrink-0 overflow-y-auto border-r border-slate-200 bg-white xl:block">
          {vehicles.filter((v: any) => v.trip).map((v: any) => (
            <button key={v.vehicle_id} onClick={() => setSp({ vehicle: v.vehicle_id })}
              className={clsx("block w-full border-b border-slate-100 px-3 py-2.5 text-left hover:bg-slate-50", v.vehicle_id === selectedId && "bg-brand-50")}>
              <div className="flex items-center justify-between text-sm"><span className="font-semibold">{v.fleet_code}</span><Status value={v.trip.shipment_status} /></div>
              <div className="text-xs text-slate-500">{v.trip.pickup_city} → {v.trip.delivery_city} · {v.trip.driver}</div>
              <div className="mt-1 flex items-center justify-between text-xs">
                <span className="text-slate-500">{Number(v.trip.progress_pct ?? 0).toFixed(0)}% · ETA {dt(v.trip.eta_at)}</span>
                {v.position?.source === "SIMULATED" && <Radio className="h-3 w-3 text-violet-500" />}
              </div>
            </button>
          ))}
          {vehicles.filter((v: any) => v.trip).length === 0 && <p className="p-4 text-sm text-slate-500">No active trips match the filters.</p>}
        </div>
        <div className="relative min-w-0 flex-1">
          <MapView className="h-full w-full" markers={markers} lines={lines} fit={selected ? (lines.length ? "lines" : null) : "markers"} padRight={selected ? 400 : 0} />
          {selected && <TripPanel v={selected} onClose={() => setSp({})} />}
          <div className="absolute bottom-3 left-3 rounded-md bg-white/95 px-3 py-2 text-[11px] text-slate-600 shadow">
            <div className="flex items-center gap-3">
              <span className="flex items-center gap-1"><span className="inline-block h-1 w-5 rounded bg-blue-600/60" />Planned</span>
              <span className="flex items-center gap-1"><span className="inline-block h-1 w-5 rounded bg-orange-500" />Actual GPS</span>
              <span className="flex items-center gap-1"><span className="inline-block h-1 w-5 border-t-2 border-dashed border-slate-400" />Alternative</span>
            </div>
            <div className="mt-1 text-slate-500">Refreshes every 5 s · {me?.active_org_type === "PLATFORM" ? "all tenants" : "your fleet"} · ETAs are routing estimates</div>
          </div>
        </div>
      </div>
    </div>
  );
}
