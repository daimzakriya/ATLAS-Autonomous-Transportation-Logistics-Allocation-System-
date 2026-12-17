import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { AlertTriangle, Camera, ChevronLeft, ClipboardCheck, CloudOff, LogOut, MapPin, Navigation, Phone, Truck } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { get, newKey, post } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { dt, label } from "../../lib/format";
import { flush, onQueueChange, pending, perform } from "../../lib/offlineQueue";
import { ErrorBox, Loading, Status, useToast } from "../../components/ui";

function useOnline() {
  const [on, setOn] = useState(navigator.onLine);
  useEffect(() => { const a = () => setOn(true), b = () => setOn(false); window.addEventListener("online", a); window.addEventListener("offline", b); return () => { window.removeEventListener("online", a); window.removeEventListener("offline", b); }; }, []);
  return on;
}
function useQueueCount() {
  const [n, setN] = useState(0);
  useEffect(() => { const u = () => { pending().then((x) => setN(x.length)); }; u(); const off = onQueueChange(u); return () => { off(); }; }, []);
  return n;
}

function Shell({ title, back, children }: { title: string; back?: boolean; children: ReactNode }) {
  const online = useOnline();
  const queued = useQueueCount();
  const { logout, me } = useAuth();
  const nav = useNavigate();
  useEffect(() => { if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => undefined); }, []);
  return (
    <div className="mx-auto min-h-screen max-w-md bg-slate-100 pb-24">
      <header className="sticky top-0 z-20 bg-ink-950 px-4 pb-3 pt-[max(env(safe-area-inset-top),0.75rem)] text-white">
        <div className="flex items-center justify-between">
          {back ? <button onClick={() => nav("/driver")} className="flex items-center gap-1 text-sm text-slate-300"><ChevronLeft className="h-5 w-5" />Jobs</button>
            : <div className="flex items-center gap-2"><Truck className="h-5 w-5 text-brand-400" /><span className="font-semibold">RoadOS Driver</span></div>}
          <div className="flex items-center gap-3 text-xs">
            {!online && <span className="flex items-center gap-1 rounded bg-amber-500 px-2 py-0.5 font-medium text-black"><CloudOff className="h-3.5 w-3.5" />Offline</span>}
            {queued > 0 && <button onClick={() => flush()} className="rounded bg-violet-500 px-2 py-0.5 font-medium">{queued} queued</button>}
            {!back && <button onClick={logout} aria-label="Sign out"><LogOut className="h-4 w-4 text-slate-400" /></button>}
          </div>
        </div>
        <h1 className="mt-2 text-lg font-semibold">{title}</h1>
        {!back && <p className="text-xs text-slate-400">{me?.user.full_name}</p>}
      </header>
      <main className="space-y-3 p-3">{children}</main>
    </div>
  );
}

const Big = ({ children, tone = "brand", ...p }: any) => (
  <button {...p} className={clsx("flex w-full items-center justify-center gap-2 rounded-xl px-4 py-4 text-lg font-semibold shadow-sm active:scale-[.99] disabled:opacity-50",
    tone === "brand" ? "bg-brand-600 text-white" : tone === "red" ? "bg-red-600 text-white" : "border border-slate-300 bg-white text-slate-800", p.className)}>{children}</button>
);

export function DriverHome() {
  const q = useQuery({ queryKey: ["my-trips"], queryFn: () => get("/trips", { mine: true, limit: 50 }), refetchInterval: 20000 });
  const active = (q.data ?? []).filter((t: any) => ["ASSIGNED", "ACCEPTED", "IN_PROGRESS", "PAUSED"].includes(t.status));
  const past = (q.data ?? []).filter((t: any) => !active.includes(t));
  return (
    <Shell title="My jobs">
      {q.isLoading && <Loading />}
      {q.error && <ErrorBox error={q.error} />}
      {active.length === 0 && !q.isLoading && <div className="rounded-xl bg-white p-6 text-center text-slate-500">No jobs assigned. You will be notified when dispatch assigns one.</div>}
      {active.map((t: any) => (
        <Link key={t.id} to={`/driver/jobs/${t.id}`} className="block rounded-xl bg-white p-4 shadow-sm">
          <div className="flex items-center justify-between"><span className="text-lg font-semibold">{t.shipment.pickup_city} → {t.shipment.delivery_city}</span><Status value={t.status} /></div>
          <div className="mt-1 text-sm text-slate-500">{t.reference} · {t.vehicle.fleet_code} · {t.shipment.cargo_description}</div>
          <div className="mt-2 flex items-center justify-between text-sm"><Status value={t.shipment.status} /><span className="text-slate-500">pickup {dt(t.planned_pickup_at)}</span></div>
        </Link>
      ))}
      <Link to="/driver/report" className="block"><Big tone="red"><AlertTriangle className="h-5 w-5" />Report breakdown / emergency</Big></Link>
      {past.length > 0 && <h2 className="px-1 pt-3 text-sm font-semibold text-slate-500">Trip history</h2>}
      {past.slice(0, 15).map((t: any) => (
        <div key={t.id} className="rounded-lg bg-white px-4 py-3 text-sm"><div className="flex justify-between"><span>{t.shipment.pickup_city} → {t.shipment.delivery_city}</span><Status value={t.status} /></div>
          <div className="text-xs text-slate-500">{t.reference} · {dt(t.completed_at ?? t.planned_start_at)}</div></div>
      ))}
    </Shell>
  );
}

const NEXT: Record<string, { to: string; text: string }> = {
  READY_FOR_PICKUP: { to: "ARRIVED_AT_PICKUP", text: "I've arrived at pickup" }, ARRIVED_AT_PICKUP: { to: "LOADING", text: "Start loading" },
  LOADING: { to: "PICKED_UP", text: "Cargo loaded" }, PICKED_UP: { to: "IN_TRANSIT", text: "Depart for delivery" },
  IN_TRANSIT: { to: "ARRIVED_AT_DESTINATION", text: "I've arrived at delivery" }, DELAYED: { to: "ARRIVED_AT_DESTINATION", text: "I've arrived at delivery" },
  ARRIVED_AT_DESTINATION: { to: "UNLOADING", text: "Start unloading" }, UNLOADING: { to: "DELIVERED", text: "Cargo delivered" },
};

function useShareLocation(trip: any) {
  const [on, setOn] = useState(false);
  const last = useRef(0);
  useEffect(() => {
    if (!on || !("geolocation" in navigator)) return;
    const id = navigator.geolocation.watchPosition((pos) => {
      if (Date.now() - last.current < 30000) return;
      last.current = Date.now();
      post("/tracking/locations", { points: [{ vehicle_id: trip.vehicle_id, lat: pos.coords.latitude, lon: pos.coords.longitude, recorded_at: new Date(pos.timestamp).toISOString(),
        speed_kph: pos.coords.speed != null ? pos.coords.speed * 3.6 : null, accuracy_m: pos.coords.accuracy, source: "MANUAL_UPDATE" }] }).catch(() => undefined);
    }, () => setOn(false), { enableHighAccuracy: true });
    return () => navigator.geolocation.clearWatch(id);
  }, [on, trip?.vehicle_id]);
  return [on, setOn] as const;
}

export function DriverJob() {
  const { id } = useParams();
  const qc = useQueryClient();
  const toast = useToast();
  const [pod, setPod] = useState<{ name: string; files: File[]; notes: string }>({ name: "", files: [], notes: "" });
  const [insp, setInsp] = useState(false);
  const q = useQuery({ queryKey: ["trip", id], queryFn: () => get(`/trips/${id}`), refetchInterval: 15000 });
  const [sharing, setSharing] = useShareLocation(q.data);
  const run = useMutation({
    mutationFn: (a: Parameters<typeof perform>[0]) => perform(a),
    onSuccess: (r) => { toast(r.queued ? "Saved offline — will sync when you're back online" : "Updated"); qc.invalidateQueries({ queryKey: ["trip", id] }); qc.invalidateQueries({ queryKey: ["my-trips"] }); },
    onError: (e: any) => toast(e.message, "err"),
  });
  if (q.isLoading) return <Shell title="Job" back><Loading /></Shell>;
  if (q.error) return <Shell title="Job" back><ErrorBox error={q.error} /></Shell>;
  const t = q.data;
  const s = t.shipment;
  const nav = (p: any) => `https://www.google.com/maps/dir/?api=1&destination=${p.lat},${p.lon}&travelmode=driving`;
  const step = NEXT[s.status];
  const go = (status: string) => run.mutate({ id: newKey(), label: label(status), path: `/trips/${t.id}/progress`, body: { status, client_id: newKey() } });
  return (
    <Shell title={`${s.pickup_city} → ${s.delivery_city}`} back>
      <div className="rounded-xl bg-white p-4 shadow-sm">
        <div className="flex items-center justify-between"><span className="text-sm text-slate-500">{t.reference} · {t.vehicle.fleet_code} ({t.vehicle.registration_number})</span><Status value={s.status} /></div>
        <p className="mt-2 font-medium">{s.cargo_description} · {Number(s.weight_kg).toLocaleString()} kg</p>
        {s.special_instructions && <p className="mt-1 rounded bg-amber-50 p-2 text-sm text-amber-900">{s.special_instructions}</p>}
      </div>
      {[["PICKUP", s.pickup_address, s.pickup_location, s.pickup_contact_name, s.pickup_contact_phone, t.planned_pickup_at], ["DELIVERY", s.delivery_address, s.delivery_location, s.delivery_contact_name, s.delivery_contact_phone, t.planned_delivery_at]].map(([k, addr, loc, name, phone, when]: any) => (
        <div key={k} className="rounded-xl bg-white p-4 shadow-sm">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-slate-500"><MapPin className="h-4 w-4" />{k} · {dt(when)}</div>
          <p className="mt-1">{addr}</p>
          <div className="mt-3 grid grid-cols-2 gap-2">
            <a href={nav(loc)} target="_blank" rel="noreferrer" className="flex items-center justify-center gap-2 rounded-lg bg-ink-900 py-3 font-medium text-white"><Navigation className="h-4 w-4" />Navigate</a>
            {phone ? <a href={`tel:${phone}`} className="flex items-center justify-center gap-2 rounded-lg border border-slate-300 py-3 font-medium"><Phone className="h-4 w-4" />{name ?? "Call"}</a> : <span />}
          </div>
        </div>
      ))}
      {t.status === "ASSIGNED" && <>
        <Big onClick={() => run.mutate({ id: newKey(), label: "Accept job", path: `/trips/${t.id}/accept` })} disabled={run.isPending}>Accept job</Big>
        <Big tone="plain" onClick={() => { const r = prompt("Why can't you take this job?"); if (r) run.mutate({ id: newKey(), label: "Reject job", path: `/trips/${t.id}/reject`, body: { reason: r } }); }}>Can't take this job</Big>
      </>}
      {t.status === "ACCEPTED" && <>
        <Big tone="plain" onClick={() => setInsp(true)}><ClipboardCheck className="h-5 w-5" />Pre-trip inspection</Big>
        <Big onClick={() => run.mutate({ id: newKey(), label: "Start trip", path: `/trips/${t.id}/start` })} disabled={run.isPending}>Start trip</Big>
      </>}
      {t.status === "IN_PROGRESS" && step && <Big onClick={() => go(step.to)} disabled={run.isPending}>{step.text}</Big>}
      {t.status === "IN_PROGRESS" && s.status === "INCIDENT_REPORTED" && <div className="rounded-xl bg-red-50 p-4 text-sm text-red-800">An incident is open. Stay safe; dispatch is arranging assistance and will resume or reassign the trip.</div>}
      {t.status === "IN_PROGRESS" && s.status === "DELIVERED" && (
        <div className="space-y-3 rounded-xl bg-white p-4 shadow-sm">
          <h3 className="font-semibold">Proof of delivery</h3>
          <input className="input py-3 text-base" placeholder="Received by (name)" value={pod.name} onChange={(e) => setPod({ ...pod, name: e.target.value })} />
          <textarea className="input" placeholder="Notes (optional)" value={pod.notes} onChange={(e) => setPod({ ...pod, notes: e.target.value })} />
          <label className="flex cursor-pointer items-center justify-center gap-2 rounded-lg border-2 border-dashed border-slate-300 py-4 text-slate-600">
            <Camera className="h-5 w-5" />{pod.files.length ? `${pod.files.length} photo(s)` : "Take photo / signature"}
            <input type="file" accept="image/*" capture="environment" multiple className="hidden" onChange={(e) => setPod({ ...pod, files: Array.from(e.target.files ?? []).slice(0, 5) })} />
          </label>
          <Big disabled={pod.name.length < 2 || run.isPending} onClick={() => run.mutate({ id: newKey(), label: "Proof of delivery", path: `/trips/${t.id}/pod`,
            fields: { received_by_name: pod.name, ...(pod.notes ? { notes: pod.notes } : {}) }, files: pod.files.map((f) => ({ field: "files", name: f.name, blob: f })) })}>Submit &amp; complete trip</Big>
        </div>
      )}
      {t.status === "IN_PROGRESS" && <>
        <label className="flex items-center justify-between rounded-xl bg-white p-4 text-sm shadow-sm"><span>Share my phone location<br /><span className="text-xs text-slate-500">Sent as MANUAL_UPDATE every 30 s (in addition to the truck's tracker)</span></span>
          <input type="checkbox" className="h-6 w-6" checked={sharing} onChange={(e) => setSharing(e.target.checked)} /></label>
        <Link to={`/driver/report?trip=${t.id}`} className="block"><Big tone="red"><AlertTriangle className="h-5 w-5" />Report breakdown</Big></Link>
      </>}
      {insp && <Inspection trip={t} onDone={() => setInsp(false)} />}
    </Shell>
  );
}

const CHECKS = ["brakes", "tyres", "lights", "steering", "horn", "mirrors", "fluids", "load_securing", "fire_extinguisher", "documents"];
function Inspection({ trip, onDone }: { trip: any; onDone: () => void }) {
  const toast = useToast();
  const [c, setC] = useState<Record<string, string>>(Object.fromEntries(CHECKS.map((k) => [k, "OK"])));
  const [odo, setOdo] = useState("");
  const submit = async () => {
    const r = await perform({ id: newKey(), label: "Inspection", path: `/trips/${trip.id}/inspection`, body: { kind: "PRE_TRIP", checklist: c, odometer_km: odo || null, client_id: newKey() } });
    toast(r.queued ? "Inspection saved offline" : `Inspection ${label(r.result.result)}`);
    onDone();
  };
  return (
    <div className="space-y-2 rounded-xl bg-white p-4 shadow-sm">
      <h3 className="font-semibold">Pre-trip inspection</h3>
      {CHECKS.map((k) => (
        <div key={k} className="flex items-center justify-between py-1"><span>{label(k)}</span>
          <div className="flex overflow-hidden rounded-lg border">{["OK", "DEFECT"].map((v) => <button key={v} onClick={() => setC({ ...c, [k]: v })} className={clsx("px-4 py-2 text-sm font-medium", c[k] === v ? (v === "OK" ? "bg-emerald-600 text-white" : "bg-red-600 text-white") : "bg-white")}>{v}</button>)}</div></div>
      ))}
      <input className="input py-3" type="number" placeholder="Odometer (km)" value={odo} onChange={(e) => setOdo(e.target.value)} />
      <p className="text-xs text-slate-500">Defects on brakes, steering or tyres fail the inspection and block departure until fixed.</p>
      <Big onClick={submit}>Submit inspection</Big>
    </div>
  );
}

const CATS = [["ENGINE_FAILURE", "Engine failure"], ["TIRE_PUNCTURE", "Tyre puncture"], ["BATTERY_FAILURE", "Battery"], ["FUEL_SHORTAGE", "Out of fuel"], ["VEHICLE_OVERHEATING", "Overheating"],
  ["ELECTRICAL_ISSUE", "Electrical"], ["MECHANICAL_FAILURE", "Mechanical"], ["ACCIDENT", "Accident"], ["TOWING_REQUIREMENT", "Need towing"], ["OTHER_EMERGENCY", "Other emergency"]];

export function DriverReport() {
  const nav = useNavigate();
  const toast = useToast();
  const [cat, setCat] = useState<string | null>(null);
  const [f, setF] = useState({ description: "", injuries_reported: false, road_blocked: false, cargo_at_risk: false });
  const [loc, setLoc] = useState<{ lat: number; lon: number } | null>(null);
  const [locState, setLocState] = useState("Locating…");
  useEffect(() => {
    if (!("geolocation" in navigator)) { setLocState("Location unavailable — your truck's last GPS position will be used"); return; }
    navigator.geolocation.getCurrentPosition((p) => { setLoc({ lat: p.coords.latitude, lon: p.coords.longitude }); setLocState(`Location captured (±${Math.round(p.coords.accuracy)} m)`); },
      () => setLocState("Location permission denied — your truck's last GPS position will be used"), { enableHighAccuracy: true, timeout: 8000 });
  }, []);
  const submit = async () => {
    const r = await perform({ id: newKey(), label: "Incident report", path: "/incidents", body: { category: cat, ...f, location: loc, client_id: newKey() } }).catch((e) => { toast(e.message, "err"); return null; });
    if (!r) return;
    toast(r.queued ? "Report saved offline — it will be sent automatically" : `Incident ${r.result.reference} reported — dispatch notified`);
    nav("/driver");
  };
  return (
    <Shell title="Report breakdown" back>
      <p className="px-1 text-sm text-slate-600">If anyone is hurt call <a href="tel:1122" className="font-semibold text-red-600">1122</a> first.</p>
      <div className="grid grid-cols-2 gap-2">{CATS.map(([k, l]) => (
        <button key={k} onClick={() => setCat(k)} className={clsx("rounded-xl border-2 px-3 py-4 text-left font-medium", cat === k ? "border-red-600 bg-red-50 text-red-800" : "border-transparent bg-white shadow-sm")}>{l}</button>))}</div>
      <div className="space-y-3 rounded-xl bg-white p-4 shadow-sm">
        {(["injuries_reported", "road_blocked", "cargo_at_risk"] as const).map((k) => <label key={k} className="flex items-center justify-between text-base">{label(k)}<input type="checkbox" className="h-6 w-6" checked={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.checked })} /></label>)}
        <textarea className="input" placeholder="What happened? (optional)" value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />
        <p className="flex items-center gap-1 text-xs text-slate-500"><MapPin className="h-3.5 w-3.5" />{locState}</p>
      </div>
      <Big tone="red" disabled={!cat} onClick={submit}>Send report</Big>
    </Shell>
  );
}
