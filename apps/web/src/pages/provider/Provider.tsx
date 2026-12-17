import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, get, post, put } from "../../lib/api";
import { ago, dt, label, money } from "../../lib/format";
import { MapView } from "../../components/MapView";
import { Badge, Button, Card, Empty, ErrorBox, Field, KV, Loading, Modal, PageHeader, Status, Tabs, useToast } from "../../components/ui";

const GROUPS: Record<string, string[]> = {
  incoming: ["OFFERED"], active: ["ACCEPTED", "AWAITING_APPROVAL", "APPROVED", "EN_ROUTE", "ARRIVED", "IN_PROGRESS"], history: ["COMPLETED", "DECLINED", "WITHDRAWN", "CANCELLED"],
};
const NEXT: Record<string, string> = { APPROVED: "EN_ROUTE", EN_ROUTE: "ARRIVED", ARRIVED: "IN_PROGRESS" };

export function ProviderJobs() {
  const qc = useQueryClient();
  const toast = useToast();
  const [tab, setTab] = useState("incoming");
  const [accept, setAccept] = useState<any>(null);
  const [complete, setComplete] = useState<any>(null);
  const [a, setA] = useState({ eta_minutes: "40", quoted_amount: "" });
  const [c, setC] = useState({ work_summary: "", labour_amount: "", other_amount: "0", part: "", part_price: "", outcome: "REPAIRED", vehicle_operational: true });
  const q = useQuery({ queryKey: ["jobs", tab], queryFn: () => get("/provider/jobs", { status: GROUPS[tab] }), refetchInterval: 10000 });
  const act = useMutation({ mutationFn: ({ path, body }: any) => post(path, body), onSuccess: () => { qc.invalidateQueries(); setAccept(null); setComplete(null); toast("Updated"); }, onError: (e: any) => toast(e.message, "err") });
  const upload = useMutation({ mutationFn: ({ job, file }: any) => { const f = new FormData(); f.append("kind", "PHOTO"); f.append("assignment_id", job.id); f.append("file", file); return api(`/incidents/${job.incident.id}/evidence`, { method: "POST", form: f }); }, onSuccess: () => toast("Evidence uploaded") });
  return (
    <div>
      <PageHeader title="Jobs" subtitle="Accept requests with your ETA and quote, then update progress on site." />
      <Tabs value={tab} onChange={setTab} tabs={Object.keys(GROUPS).map((g) => ({ id: g, label: label(g) }))} />
      {q.isLoading ? <Loading /> : (q.data ?? []).length === 0 ? <Card><Empty title="No jobs" /></Card> : (
        <div className="grid gap-4 lg:grid-cols-2">
          {q.data.map((j: any) => (
            <Card key={j.id} title={<span className="flex items-center gap-2">{j.incident.reference}<Status value={j.incident.severity} /></span>} actions={<Status value={j.status} />}>
              <div className="grid gap-4 sm:grid-cols-2">
                <KV items={[["Service", label(j.request.service_category)], ["Problem", label(j.incident.category)], ["Vehicle", `${j.vehicle?.make} ${j.vehicle?.model} · ${j.vehicle?.registration_number}`],
                  ["Distance", `${j.distance_km} km`], ["Reported", ago(j.incident.reported_at)], ["Notes", j.incident.description], ["Your quote", money(j.quoted_amount)], ["Approved", money(j.approved_amount)]]} />
                {j.incident.location && <MapView className="h-48 w-full rounded-md" fit={[[j.incident.location.lat, j.incident.location.lon]]} markers={[{ id: "i", kind: "incident", lat: j.incident.location.lat, lon: j.incident.location.lon }]} />}
              </div>
              {j.incident.injuries_reported && <p className="mt-2 text-sm font-medium text-red-600">Injuries reported — coordinate with emergency services (1122).</p>}
              <div className="mt-4 flex flex-wrap gap-2">
                {j.status === "OFFERED" && <><Button onClick={() => setAccept(j)}>Accept job</Button><Button variant="secondary" onClick={() => { const r = prompt("Reason for declining"); if (r) act.mutate({ path: `/provider/jobs/${j.id}/decline`, body: { reason: r } }); }}>Decline</Button></>}
                {j.status === "AWAITING_APPROVAL" && <Badge tone="amber">Waiting for the carrier to approve your quote</Badge>}
                {NEXT[j.status] && <Button onClick={() => act.mutate({ path: `/provider/jobs/${j.id}/progress`, body: { status: NEXT[j.status] } })}>Mark {label(NEXT[j.status])}</Button>}
                {j.status === "IN_PROGRESS" && <Button onClick={() => setComplete(j)}>Complete &amp; submit charges</Button>}
                {GROUPS.active.includes(j.status) && <label className="inline-flex cursor-pointer items-center rounded-md border border-slate-300 px-3 py-2 text-sm hover:bg-slate-50">Upload photo<input type="file" accept="image/*" className="hidden" onChange={(e) => e.target.files?.[0] && upload.mutate({ job: j, file: e.target.files[0] })} /></label>}
                {j.repair_order && <span className="text-sm">Charges {money(j.repair_order.total_amount)} <Status value={j.repair_order.status} /></span>}
              </div>
            </Card>
          ))}
        </div>
      )}
      <Modal open={!!accept} onClose={() => setAccept(null)} title="Accept job">
        <div className="space-y-3">
          <Field label="ETA (minutes)"><input className="input" type="number" value={a.eta_minutes} onChange={(e) => setA({ ...a, eta_minutes: e.target.value })} /></Field>
          <Field label="Quote (PKR)" hint="Quotes above the carrier's approval limit require their approval before you set off"><input className="input" type="number" value={a.quoted_amount} onChange={(e) => setA({ ...a, quoted_amount: e.target.value })} /></Field>
          <ErrorBox error={act.error} />
          <div className="flex justify-end"><Button onClick={() => act.mutate({ path: `/provider/jobs/${accept.id}/accept`, body: a })}>Accept</Button></div>
        </div>
      </Modal>
      <Modal open={!!complete} onClose={() => setComplete(null)} title="Complete job">
        <div className="space-y-3">
          <Field label="Work performed"><textarea className="input" rows={3} value={c.work_summary} onChange={(e) => setC({ ...c, work_summary: e.target.value })} /></Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Labour (PKR)"><input className="input" type="number" value={c.labour_amount} onChange={(e) => setC({ ...c, labour_amount: e.target.value })} /></Field>
            <Field label="Call-out / other (PKR)"><input className="input" type="number" value={c.other_amount} onChange={(e) => setC({ ...c, other_amount: e.target.value })} /></Field>
            <Field label="Part"><input className="input" value={c.part} onChange={(e) => setC({ ...c, part: e.target.value })} /></Field>
            <Field label="Part price (PKR)"><input className="input" type="number" value={c.part_price} onChange={(e) => setC({ ...c, part_price: e.target.value })} /></Field>
          </div>
          <Field label="Outcome"><select className="input" value={c.outcome} onChange={(e) => setC({ ...c, outcome: e.target.value })}><option value="REPAIRED">Repaired</option><option value="TOWED">Towed</option><option value="NOT_REPAIRABLE">Not repairable</option></select></Field>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={c.vehicle_operational} onChange={(e) => setC({ ...c, vehicle_operational: e.target.checked })} />Vehicle can continue the journey</label>
          <p className="text-xs text-slate-500">Approved amount: {money(complete?.approved_amount)}. Charges above it need the carrier's approval.</p>
          <ErrorBox error={act.error} />
          <div className="flex justify-end"><Button onClick={() => act.mutate({ path: `/provider/jobs/${complete.id}/complete`, body: {
            work_summary: c.work_summary, labour_amount: c.labour_amount || 0, other_amount: c.other_amount || 0, outcome: c.outcome, vehicle_operational: c.vehicle_operational,
            parts: c.part ? [{ description: c.part, quantity: 1, unit_price: c.part_price || 0 }] : [] } })}>Submit</Button></div>
        </div>
      </Modal>
    </div>
  );
}

export function ProviderProfile() {
  const qc = useQueryClient();
  const toast = useToast();
  const q = useQuery({ queryKey: ["provider-profile"], queryFn: () => get("/provider/profile") });
  const [f, setF] = useState<any>(null);
  useEffect(() => {
    if (q.isSuccess && !f) setF(q.data ? { ...q.data, base_location: q.data.base_location, services: q.data.services } :
      { display_name: "", base_city: "", base_location: { lat: 25.39, lon: 68.36 }, coverage_radius_km: 100, phone: "", operating_hours: "24/7", services: [{ category: "MECHANICAL", callout_fee: 5000, per_km_fee: 100 }] });
  }, [q.isSuccess, q.data, f]);
  const save = useMutation({ mutationFn: () => put("/provider/profile", { display_name: f.display_name, base_city: f.base_city, base_location: f.base_location, coverage_radius_km: f.coverage_radius_km,
    phone: f.phone, operating_hours: f.operating_hours, services: f.services.map((s: any) => ({ category: s.category, callout_fee: s.callout_fee, per_km_fee: s.per_km_fee })) }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["provider-profile"] }); toast("Profile saved"); } });
  const avail = useMutation({ mutationFn: (v: boolean) => post(`/provider/availability?available=${v}`), onSuccess: () => qc.invalidateQueries({ queryKey: ["provider-profile"] }) });
  if (q.isLoading || !f) return <Loading />;
  const p = q.data;
  return (
    <div className="max-w-4xl">
      <PageHeader title="Profile & availability" actions={p && <>
        {p.verified ? <Badge tone="green">Verified by RoadOS</Badge> : <Badge tone="amber">Awaiting verification</Badge>}
        <Button variant={p.is_available ? "secondary" : "primary"} onClick={() => avail.mutate(!p.is_available)}>{p.is_available ? "Go unavailable" : "Go available"}</Button></>} />
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Business">
          <div className="space-y-3">
            <Field label="Display name"><input className="input" value={f.display_name} onChange={(e) => setF({ ...f, display_name: e.target.value })} /></Field>
            <div className="grid grid-cols-2 gap-3"><Field label="Base city"><input className="input" value={f.base_city} onChange={(e) => setF({ ...f, base_city: e.target.value })} /></Field>
              <Field label="Phone"><input className="input" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} /></Field>
              <Field label="Latitude"><input className="input" type="number" value={f.base_location.lat} onChange={(e) => setF({ ...f, base_location: { ...f.base_location, lat: Number(e.target.value) } })} /></Field>
              <Field label="Longitude"><input className="input" type="number" value={f.base_location.lon} onChange={(e) => setF({ ...f, base_location: { ...f.base_location, lon: Number(e.target.value) } })} /></Field>
              <Field label="Coverage radius (km)"><input className="input" type="number" value={f.coverage_radius_km} onChange={(e) => setF({ ...f, coverage_radius_km: e.target.value })} /></Field>
              <Field label="Operating hours"><input className="input" value={f.operating_hours ?? ""} onChange={(e) => setF({ ...f, operating_hours: e.target.value })} /></Field></div>
          </div>
        </Card>
        <Card padded={false}><MapView className="h-full min-h-[280px] w-full rounded-lg" fit={[[f.base_location.lat, f.base_location.lon]]} markers={[{ id: "b", kind: "provider", lat: f.base_location.lat, lon: f.base_location.lon }]} /></Card>
      </div>
      <Card title="Services & pricing" className="mt-4" actions={<Button size="sm" variant="secondary" onClick={() => setF({ ...f, services: [...f.services, { category: "TIRE", callout_fee: 3000, per_km_fee: 80 }] })}>Add service</Button>}>
        <div className="space-y-2">{f.services.map((s: any, i: number) => (
          <div key={i} className="grid grid-cols-4 items-end gap-2">
            <Field label="Category"><select className="input" value={s.category} onChange={(e) => { const x = [...f.services]; x[i] = { ...s, category: e.target.value }; setF({ ...f, services: x }); }}>{["MECHANICAL", "TIRE", "BATTERY", "FUEL_DELIVERY", "TOWING", "ELECTRICAL", "EMERGENCY_RECOVERY"].map((c) => <option key={c} value={c}>{label(c)}</option>)}</select></Field>
            <Field label="Call-out fee"><input className="input" type="number" value={s.callout_fee} onChange={(e) => { const x = [...f.services]; x[i] = { ...s, callout_fee: e.target.value }; setF({ ...f, services: x }); }} /></Field>
            <Field label="Per km"><input className="input" type="number" value={s.per_km_fee} onChange={(e) => { const x = [...f.services]; x[i] = { ...s, per_km_fee: e.target.value }; setF({ ...f, services: x }); }} /></Field>
            <Button variant="ghost" onClick={() => setF({ ...f, services: f.services.filter((_: any, k: number) => k !== i) })}>Remove</Button>
          </div>))}</div>
        <ErrorBox error={save.error} />
        <div className="mt-4 flex justify-end"><Button loading={save.isPending} onClick={() => save.mutate()}>Save profile</Button></div>
      </Card>
      <p className="mt-2 text-xs text-slate-500">Last updated {dt(p?.created_at)}</p>
    </div>
  );
}
