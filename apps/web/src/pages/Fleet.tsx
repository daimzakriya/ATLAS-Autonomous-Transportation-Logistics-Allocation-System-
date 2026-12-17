import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { get, patch, post } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago, date, dt, label, num } from "../lib/format";
import { Badge, Button, Card, Empty, ErrorBox, Field, KV, Loading, Modal, PageHeader, Stat, Status, Table, Tabs, useToast } from "../components/ui";

const CATS = ["PICKUP", "SMALL_TRUCK", "MEDIUM_TRUCK", "HEAVY_TRUCK", "FLATBED", "CONTAINER_CARRIER", "REFRIGERATED", "TANKER", "SPECIALIZED"];

export function Fleet() {
  const { can } = useAuth();
  const [f, setF] = useState({ status: "", category: "", q: "" });
  const [open, setOpen] = useState(false);
  const q = useQuery({ queryKey: ["vehicles", f], queryFn: () => get("/vehicles", f) });
  const util = useQuery({ queryKey: ["utilisation"], queryFn: () => get("/vehicles/utilisation", { days: 30 }) });
  const u = Object.fromEntries((util.data ?? []).map((x: any) => [x.vehicle_id, x]));
  const all = q.data ?? [];
  const count = (s: string) => all.filter((v: any) => v.status === s).length;
  return (
    <div>
      <PageHeader title="Fleet" subtitle="Vehicles, documents, inspections, availability and utilisation."
        actions={can("fleet:manage") && <Button onClick={() => setOpen(true)}><Plus className="h-4 w-4" />Register vehicle</Button>} />
      <div className="mb-4 grid grid-cols-2 gap-4 md:grid-cols-5">
        <Stat label="Vehicles" value={all.length} /><Stat label="Available" value={count("AVAILABLE")} tone="green" />
        <Stat label="On trips" value={count("IN_TRANSIT") + count("ASSIGNED") + count("LOADING") + count("UNLOADING")} />
        <Stat label="Maintenance" value={count("MAINTENANCE")} tone={count("MAINTENANCE") ? "amber" : undefined} />
        <Stat label="Breakdown / out of service" value={count("BREAKDOWN") + count("OUT_OF_SERVICE")} tone={count("BREAKDOWN") ? "red" : undefined} />
      </div>
      <Card padded={false} title={<div className="flex flex-wrap gap-2">
        <input className="input w-56" placeholder="Fleet code or registration" value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} />
        <select className="input w-40" value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}><option value="">All statuses</option>{["AVAILABLE", "ASSIGNED", "IN_TRANSIT", "LOADING", "UNLOADING", "MAINTENANCE", "BREAKDOWN", "OUT_OF_SERVICE"].map((s) => <option key={s} value={s}>{label(s)}</option>)}</select>
        <select className="input w-44" value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })}><option value="">All categories</option>{CATS.map((s) => <option key={s} value={s}>{label(s)}</option>)}</select>
      </div>}>
        {q.isLoading ? <Loading /> : (
          <Table head={["Vehicle", "Category", "Capacity", "Status", "Driver", "Odometer", "Utilisation (30d)", "Downtime", "Documents", "Last GPS"]} empty={<Empty title="No vehicles" />}>
            {all.map((v: any) => (
              <tr key={v.id} className="hover:bg-slate-50">
                <td className="td"><Link to={`/fleet/${v.id}`} className="font-medium text-brand-700 hover:underline">{v.fleet_code}</Link><div className="text-xs text-slate-400">{v.registration_number} · {v.make} {v.model}</div></td>
                <td className="td">{label(v.category)}</td><td className="td">{num(v.capacity_kg)} kg</td><td className="td"><Status value={v.status} /></td>
                <td className="td">{v.current_driver?.full_name ?? "—"}</td><td className="td">{num(v.odometer_km)} km</td>
                <td className="td"><div className="flex items-center gap-2"><div className="h-1.5 w-16 overflow-hidden rounded bg-slate-200"><div className="h-full bg-brand-500" style={{ width: `${u[v.id]?.utilisation_pct ?? 0}%` }} /></div>{u[v.id]?.utilisation_pct ?? 0}%</div></td>
                <td className="td">{u[v.id]?.downtime_hours ?? 0} h</td>
                <td className="td">{v.documents_expiring.length ? <Badge tone="amber">{v.documents_expiring.join(", ")}</Badge> : <Badge tone="green">valid</Badge>}</td>
                <td className="td text-xs">{v.position ? <>{ago(v.position.recorded_at)} <Status value={v.position.source} /></> : "—"}</td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
      <VehicleForm open={open} onClose={() => setOpen(false)} />
    </div>
  );
}

function VehicleForm({ open, onClose }: { open: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const [f, setF] = useState<any>({ fleet_code: "", registration_number: "", make: "", model: "", year: 2022, category: "HEAVY_TRUCK", capacity_kg: "", home_city: "Karachi", odometer_km: 0, insurance_expiry: "", registration_expiry: "", fitness_expiry: "" });
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  const m = useMutation({ mutationFn: () => post("/vehicles", Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v === "" ? null : v]))), onSuccess: () => { qc.invalidateQueries({ queryKey: ["vehicles"] }); onClose(); } });
  return (
    <Modal open={open} onClose={onClose} title="Register vehicle" wide>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Fleet code"><input className="input" value={f.fleet_code} onChange={set("fleet_code")} placeholder="TRK-104" /></Field>
        <Field label="Registration no."><input className="input" value={f.registration_number} onChange={set("registration_number")} /></Field>
        <Field label="Category"><select className="input" value={f.category} onChange={set("category")}>{CATS.map((c) => <option key={c} value={c}>{label(c)}</option>)}</select></Field>
        <Field label="Make"><input className="input" value={f.make} onChange={set("make")} /></Field>
        <Field label="Model"><input className="input" value={f.model} onChange={set("model")} /></Field>
        <Field label="Year"><input className="input" type="number" value={f.year} onChange={set("year")} /></Field>
        <Field label="Capacity (kg)"><input className="input" type="number" value={f.capacity_kg} onChange={set("capacity_kg")} /></Field>
        <Field label="Home city"><input className="input" value={f.home_city} onChange={set("home_city")} /></Field>
        <Field label="Odometer (km)"><input className="input" type="number" value={f.odometer_km} onChange={set("odometer_km")} /></Field>
        <Field label="Insurance expiry"><input className="input" type="date" value={f.insurance_expiry} onChange={set("insurance_expiry")} /></Field>
        <Field label="Registration expiry"><input className="input" type="date" value={f.registration_expiry} onChange={set("registration_expiry")} /></Field>
        <Field label="Fitness expiry"><input className="input" type="date" value={f.fitness_expiry} onChange={set("fitness_expiry")} /></Field>
      </div>
      <div className="mt-3"><ErrorBox error={m.error} /></div>
      <div className="mt-4 flex justify-end"><Button loading={m.isPending} onClick={() => m.mutate()}>Register</Button></div>
    </Modal>
  );
}

export function VehicleDetail() {
  const { id } = useParams();
  const { can } = useAuth();
  const qc = useQueryClient();
  const toast = useToast();
  const [tab, setTab] = useState("overview");
  const [statusModal, setStatusModal] = useState(false);
  const [st, setSt] = useState({ status: "OUT_OF_SERVICE", reason: "" });
  const v = useQuery({ queryKey: ["vehicle", id], queryFn: () => get(`/vehicles/${id}`) });
  const docs = useQuery({ queryKey: ["vdocs", id], queryFn: () => get(`/vehicles/${id}/documents`), enabled: tab === "documents" });
  const insp = useQuery({ queryKey: ["vinsp", id], queryFn: () => get(`/vehicles/${id}/inspections`), enabled: tab === "inspections" });
  const hist = useQuery({ queryKey: ["vhist", id], queryFn: () => get(`/vehicles/${id}/status-history`), enabled: tab === "history" });
  const maint = useQuery({ queryKey: ["vmaint", id], queryFn: () => get(`/maintenance/vehicles/${id}`), enabled: tab === "maintenance" && can("maintenance:read") });
  const trips = useQuery({ queryKey: ["vtrips", id], queryFn: () => get("/trips", { vehicle_id: id, limit: 50 }), enabled: tab === "trips" });
  const m = useMutation({ mutationFn: () => post(`/vehicles/${id}/status`, st), onSuccess: () => { qc.invalidateQueries({ queryKey: ["vehicle", id] }); setStatusModal(false); toast("Status updated"); } });
  if (v.isLoading) return <Loading />;
  if (v.error) return <ErrorBox error={v.error} />;
  const x = v.data;
  return (
    <div>
      <PageHeader kicker="Vehicle" title={<span className="flex items-center gap-3">{x.fleet_code}<Status value={x.status} /></span>} subtitle={`${x.registration_number} · ${x.make} ${x.model} ${x.year ?? ""} · ${label(x.category)}`}
        actions={can("fleet:manage") && <Button variant="secondary" onClick={() => setStatusModal(true)}>Change availability</Button>} />
      <Tabs value={tab} onChange={setTab} tabs={["overview", "trips", "documents", "inspections", "maintenance", "history"].map((t) => ({ id: t, label: label(t) }))} />
      {tab === "overview" && (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card title="Specification"><KV items={[["Capacity", `${num(x.capacity_kg)} kg${x.capacity_m3 ? ` · ${x.capacity_m3} m³` : ""}`], ["Fuel", x.fuel_type], ["Tank", x.tank_capacity_l ? `${x.tank_capacity_l} L` : "—"],
            ["Ownership", label(x.ownership)], ["Odometer", `${num(x.odometer_km)} km`], ["Home base", x.home_city], ["Restrictions", x.restrictions.join(", ") || "None"], ["Driver", x.current_driver?.full_name]]} /></Card>
          <Card title="Compliance"><KV items={[["Registration expiry", date(x.registration_expiry)], ["Insurance", `${x.insurance_policy_number ?? "—"} · ${date(x.insurance_expiry)}`],
            ["Fitness certificate", date(x.fitness_expiry)], ["Route permit", date(x.route_permit_expiry)],
            ["Expiring ≤ 30 days", x.documents_expiring.length ? <Badge key="e" tone="amber">{x.documents_expiring.join(", ")}</Badge> : "None"],
            ["Last position", x.position ? `${dt(x.position.recorded_at)} · ${x.position.source}` : "—"]]} /></Card>
        </div>
      )}
      {tab === "trips" && <Card padded={false}><Table head={["Trip", "Route", "Status", "Planned", "Delivered"]}>{(trips.data ?? []).map((t: any) => <tr key={t.id}><td className="td"><Link className="text-brand-700" to={`/trips/${t.id}`}>{t.reference}</Link></td><td className="td">{t.shipment.pickup_city} → {t.shipment.delivery_city}</td><td className="td"><Status value={t.status} /></td><td className="td">{dt(t.planned_start_at)}</td><td className="td">{dt(t.actual_delivery_at)}</td></tr>)}</Table></Card>}
      {tab === "documents" && <Card padded={false}><Table head={["Type", "Number", "Issued", "Expires", "File"]}>{(docs.data ?? []).map((d: any) => <tr key={d.id}><td className="td">{label(d.doc_type)}</td><td className="td">{d.number}</td><td className="td">{date(d.issued_at)}</td><td className="td">{date(d.expires_at)}</td><td className="td">{d.file_name ?? "—"}</td></tr>)}</Table></Card>}
      {tab === "inspections" && <Card padded={false}><Table head={["When", "Kind", "Result", "Defects", "Odometer"]}>{(insp.data ?? []).map((i: any) => <tr key={i.id}><td className="td">{dt(i.inspected_at)}</td><td className="td">{label(i.kind)}</td><td className="td"><Status value={i.result} /></td><td className="td">{i.defects ?? "—"}</td><td className="td">{num(i.odometer_km)}</td></tr>)}</Table></Card>}
      {tab === "history" && <Card padded={false}><Table head={["When", "From", "To", "Reason"]}>{(hist.data ?? []).map((h: any, i: number) => <tr key={i}><td className="td">{dt(h.created_at)}</td><td className="td"><Status value={h.from_status} /></td><td className="td"><Status value={h.to_status} /></td><td className="td whitespace-normal">{h.reason}</td></tr>)}</Table></Card>}
      {tab === "maintenance" && maint.data && (
        <div className="space-y-4">
          <Card title="Schedules" padded={false}><Table head={["Service", "Interval", "Remaining", "State"]}>{maint.data.schedules.map((s: any) => <tr key={s.id}><td className="td">{label(s.service_type)}</td><td className="td">{s.interval_km ? `${num(s.interval_km)} km` : ""} {s.interval_days ? `${s.interval_days} d` : ""}</td><td className="td">{s.km_remaining != null && `${num(s.km_remaining)} km`} {s.days_remaining != null && `${s.days_remaining} d`}</td><td className="td"><Status value={s.state} /></td></tr>)}</Table></Card>
          <Card title="Work orders" padded={false}><Table head={["Ref", "Kind", "Status", "Total", "Completed"]}>{maint.data.orders.map((o: any) => <tr key={o.id}><td className="td">{o.reference}</td><td className="td">{label(o.kind)}</td><td className="td"><Status value={o.status} /></td><td className="td">{num(o.total_amount)}</td><td className="td">{dt(o.completed_at)}</td></tr>)}</Table></Card>
        </div>
      )}
      <Modal open={statusModal} onClose={() => setStatusModal(false)} title="Change availability">
        <div className="space-y-3">
          <Field label="Status"><select className="input" value={st.status} onChange={(e) => setSt({ ...st, status: e.target.value })}>{["AVAILABLE", "MAINTENANCE", "OUT_OF_SERVICE"].map((s) => <option key={s} value={s}>{label(s)}</option>)}</select></Field>
          <Field label="Reason"><input className="input" value={st.reason} onChange={(e) => setSt({ ...st, reason: e.target.value })} /></Field>
          <p className="text-xs text-slate-500">Active trips on this vehicle are flagged to dispatch with reassignment options — nothing is reassigned automatically.</p>
          <ErrorBox error={m.error} />
          <div className="flex justify-end"><Button loading={m.isPending} onClick={() => m.mutate()}>Save</Button></div>
        </div>
      </Modal>
    </div>
  );
}

export function Drivers() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [sel, setSel] = useState<string | null>(null);
  const list = useQuery({ queryKey: ["drivers", q], queryFn: () => get("/drivers", { q }) });
  const detail = useQuery({ queryKey: ["driver", sel], queryFn: () => get(`/drivers/${sel}`), enabled: !!sel });
  const [f, setF] = useState<any>({ employee_code: "", full_name: "", phone: "", licence_number: "", licence_category: "HTV", licence_expiry: "", home_city: "", login_email: "", login_password: "" });
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  const create = useMutation({
    mutationFn: () => post("/drivers", { employee_code: f.employee_code, full_name: f.full_name, phone: f.phone, licence_number: f.licence_number, licence_category: f.licence_category,
      licence_expiry: f.licence_expiry, home_city: f.home_city || null, login: f.login_email ? { email: f.login_email, password: f.login_password } : null }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["drivers"] }); setOpen(false); },
  });
  const upd = useMutation({ mutationFn: (body: any) => patch(`/drivers/${sel}`, body), onSuccess: () => qc.invalidateQueries() });
  return (
    <div>
      <PageHeader title="Drivers" subtitle="Licences, availability, performance and app access."
        actions={can("drivers:manage") && <Button onClick={() => setOpen(true)}><Plus className="h-4 w-4" />Add driver</Button>} />
      <div className="grid gap-4 lg:grid-cols-[1fr_380px]">
        <Card padded={false} title={<input className="input w-64" placeholder="Search name or code" value={q} onChange={(e) => setQ(e.target.value)} />}>
          {list.isLoading ? <Loading /> : (
            <Table head={["Driver", "Licence", "Expiry", "Employment", "Availability", "App"]}>
              {(list.data ?? []).map((d: any) => (
                <tr key={d.id} onClick={() => setSel(d.id)} className={`cursor-pointer hover:bg-slate-50 ${sel === d.id ? "bg-brand-50" : ""}`}>
                  <td className="td"><div className="font-medium">{d.full_name}</div><div className="text-xs text-slate-400">{d.employee_code} · {d.phone}</div></td>
                  <td className="td">{d.licence_category} · {d.licence_number}</td>
                  <td className="td">{date(d.licence_expiry)} {d.licence_expiring_soon && <Badge tone="amber">soon</Badge>}</td>
                  <td className="td"><Status value={d.employment_status} /></td><td className="td"><Status value={d.availability} /></td>
                  <td className="td">{d.user_id ? <Badge tone="green">enabled</Badge> : "—"}</td>
                </tr>
              ))}
            </Table>
          )}
        </Card>
        <Card title="Driver profile">
          {!sel ? <Empty title="Select a driver" /> : detail.isLoading ? <Loading /> : detail.data && (
            <div className="space-y-4">
              <KV items={[["Name", detail.data.full_name], ["National ID", detail.data.national_id_masked], ["Licence", `${detail.data.licence_category} · exp. ${date(detail.data.licence_expiry)}`], ["Home city", detail.data.home_city]]} />
              <div className="grid grid-cols-2 gap-3 text-sm">
                {Object.entries(detail.data.performance).map(([k, v]) => <div key={k} className="rounded-md bg-slate-50 p-2"><div className="text-xs text-slate-500">{label(k)}</div><div className="font-semibold">{(v as any) ?? "—"}</div></div>)}
              </div>
              {can("drivers:manage") && (
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" variant="secondary" onClick={() => upd.mutate({ availability: detail.data.availability === "OFF_DUTY" ? "AVAILABLE" : "OFF_DUTY" })}>{detail.data.availability === "OFF_DUTY" ? "Mark available" : "Mark off duty"}</Button>
                  <Button size="sm" variant="secondary" onClick={() => upd.mutate({ employment_status: detail.data.employment_status === "SUSPENDED" ? "ACTIVE" : "SUSPENDED" })}>{detail.data.employment_status === "SUSPENDED" ? "Reinstate" : "Suspend"}</Button>
                </div>
              )}
              <ErrorBox error={upd.error} />
            </div>
          )}
        </Card>
      </div>
      <Modal open={open} onClose={() => setOpen(false)} title="Add driver" wide>
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Employee code"><input className="input" value={f.employee_code} onChange={set("employee_code")} /></Field>
          <Field label="Full name"><input className="input" value={f.full_name} onChange={set("full_name")} /></Field>
          <Field label="Phone"><input className="input" value={f.phone} onChange={set("phone")} /></Field>
          <Field label="Licence no."><input className="input" value={f.licence_number} onChange={set("licence_number")} /></Field>
          <Field label="Licence class"><select className="input" value={f.licence_category} onChange={set("licence_category")}><option>HTV</option><option>LTV</option><option>PSV</option></select></Field>
          <Field label="Licence expiry"><input className="input" type="date" value={f.licence_expiry} onChange={set("licence_expiry")} /></Field>
          <Field label="Home city"><input className="input" value={f.home_city} onChange={set("home_city")} /></Field>
          <Field label="Driver app e-mail (optional)"><input className="input" value={f.login_email} onChange={set("login_email")} /></Field>
          <Field label="Initial password"><input className="input" type="password" value={f.login_password} onChange={set("login_password")} /></Field>
        </div>
        <div className="mt-3"><ErrorBox error={create.error} /></div>
        <div className="mt-4 flex justify-end"><Button loading={create.isPending} onClick={() => create.mutate()}>Add driver</Button></div>
      </Modal>
    </div>
  );
}
