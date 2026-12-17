import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Circle, Copy, FileUp, Plus } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, get, newKey, post } from "../lib/api";
import { useAuth } from "../lib/auth";
import { dt, label, money, num } from "../lib/format";
import { MapView } from "../components/MapView";
import { Badge, Button, Card, Empty, ErrorBox, Field, KV, Loading, Modal, PageHeader, Status, Table, Tabs, useToast } from "../components/ui";

const GROUPS: Record<string, string[]> = {
  all: [],
  planning: ["DRAFT", "REQUESTED", "QUOTATION_PENDING", "OFFER_ACCEPTED"],
  dispatch: ["BOOKED", "AWAITING_ASSIGNMENT", "ASSIGNED", "DRIVER_ACCEPTED"],
  moving: ["READY_FOR_PICKUP", "ARRIVED_AT_PICKUP", "LOADING", "PICKED_UP", "IN_TRANSIT", "ARRIVED_AT_DESTINATION", "UNLOADING"],
  exceptions: ["DELAYED", "INCIDENT_REPORTED", "DISPUTED"],
  delivered: ["DELIVERED", "POD_PENDING_REVIEW", "COMPLETED"],
  cancelled: ["CANCELLED"],
};

export function ShipmentList() {
  const { can } = useAuth();
  const [group, setGroup] = useState("all");
  const [q, setQ] = useState("");
  const query = useQuery({ queryKey: ["shipments", group, q], queryFn: () => get("/shipments", { status: GROUPS[group], q, limit: 200 }) });
  return (
    <div>
      <PageHeader title="Shipments" subtitle="Every shipment you ship or carry, with its live lifecycle status."
        actions={can("shipments:create") && <Link to="/shipments/new"><Button><Plus className="h-4 w-4" />New shipment</Button></Link>} />
      <Tabs value={group} onChange={setGroup} tabs={Object.keys(GROUPS).map((g) => ({ id: g, label: label(g) }))} />
      <Card padded={false} title={<input className="input w-72" placeholder="Search reference, city, cargo" value={q} onChange={(e) => setQ(e.target.value)} />}
        actions={<span className="text-xs text-slate-500">{query.data?.total ?? 0} shipments</span>}>
        {query.isLoading ? <Loading /> : (
          <Table head={["Reference", "Route", "Cargo", "Carrier / shipper", "Status", "Price", "Deadline"]}
            empty={<Empty title="No shipments" hint="Create a shipment to request quotations from verified carriers." />}>
            {(query.data?.items ?? []).map((s: any) => (
              <tr key={s.id} className="hover:bg-slate-50">
                <td className="td"><Link to={`/shipments/${s.id}`} className="font-medium text-brand-700 hover:underline">{s.reference}</Link></td>
                <td className="td">{s.pickup_city} → {s.delivery_city}<div className="text-xs text-slate-400">{s.route_distance_km ? `${num(s.route_distance_km)} km` : ""}</div></td>
                <td className="td max-w-[220px] truncate">{s.cargo_description}<div className="text-xs text-slate-400">{num(s.weight_kg)} kg · {label(s.vehicle_category_required)}</div></td>
                <td className="td">{s.carrier_name ?? <span className="text-slate-400">—</span>}<div className="text-xs text-slate-400">{s.shipper_name}</div></td>
                <td className="td"><Status value={s.status} /></td>
                <td className="td tabular-nums">{money(s.agreed_price ?? s.budget_amount)}</td>
                <td className="td">{dt(s.delivery_deadline)}</td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </div>
  );
}

const MILESTONES = ["BOOKED", "ASSIGNED", "PICKED_UP", "IN_TRANSIT", "DELIVERED", "COMPLETED"];
const ORDER = ["DRAFT", "REQUESTED", "QUOTATION_PENDING", "OFFER_ACCEPTED", "BOOKED", "AWAITING_ASSIGNMENT", "ASSIGNED", "DRIVER_ACCEPTED", "READY_FOR_PICKUP",
  "ARRIVED_AT_PICKUP", "LOADING", "PICKED_UP", "IN_TRANSIT", "DELAYED", "INCIDENT_REPORTED", "ARRIVED_AT_DESTINATION", "UNLOADING", "DELIVERED", "POD_PENDING_REVIEW", "COMPLETED"];

function Progress({ status }: { status: string }) {
  const idx = ORDER.indexOf(status);
  return (
    <div className="flex items-center gap-1">
      {MILESTONES.map((m, i) => {
        const done = idx >= ORDER.indexOf(m) && status !== "CANCELLED";
        return (
          <div key={m} className="flex flex-1 items-center gap-1">
            {done ? <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-500" /> : <Circle className="h-5 w-5 shrink-0 text-slate-300" />}
            <span className={done ? "text-xs font-medium text-slate-700" : "text-xs text-slate-400"}>{label(m)}</span>
            {i < MILESTONES.length - 1 && <div className={`h-px flex-1 ${done ? "bg-emerald-300" : "bg-slate-200"}`} />}
          </div>
        );
      })}
    </div>
  );
}

export function ShipmentDetail() {
  const { id } = useParams();
  const { me, can } = useAuth();
  const qc = useQueryClient();
  const toast = useToast();
  const nav = useNavigate();
  const [tab, setTab] = useState("timeline");
  const [modal, setModal] = useState<string | null>(null);
  const s = useQuery({ queryKey: ["shipment", id], queryFn: () => get(`/shipments/${id}`), refetchInterval: 15000 });
  const tl = useQuery({ queryKey: ["timeline", id], queryFn: () => get(`/shipments/${id}/timeline`), refetchInterval: 15000 });
  const docs = useQuery({ queryKey: ["docs", id], queryFn: () => get(`/shipments/${id}/documents`) });
  const charges = useQuery({ queryKey: ["charges", id], queryFn: () => get(`/shipments/${id}/charges`) });
  const pod = useQuery({ queryKey: ["pod", id], queryFn: () => get(`/shipments/${id}/pod`), retry: false });
  const trip = useQuery({ queryKey: ["trip", s.data?.active_trip_id], queryFn: () => get(`/trips/${s.data.active_trip_id}`), enabled: !!s.data?.active_trip_id && can("dispatch:read"), retry: false });
  const refresh = () => ["shipment", "timeline", "docs", "charges", "pod"].forEach((k) => qc.invalidateQueries({ queryKey: [k, id] }));
  const act = useMutation({
    mutationFn: ({ path, body, headers }: any) => post(path, body, headers),
    onSuccess: () => { refresh(); setModal(null); toast("Saved"); },
    onError: (e: any) => toast(e.message, "err"),
  });
  if (s.isLoading) return <Loading />;
  if (s.error) return <ErrorBox error={s.error} />;
  const x = s.data;
  const acts: string[] = x.allowed_actions;
  const isShipper = me?.active_org_id === x.shipper_org_id;
  const lines = trip.data?.routes?.filter((r: any) => r.is_active).map((r: any) => ({ id: r.id, coords: r.coordinates, color: "#2563eb", opacity: 0.6 })) ?? [];
  return (
    <div>
      <PageHeader kicker="Shipment" title={<span className="flex items-center gap-3">{x.reference}<Status value={x.status} /></span>}
        subtitle={`${x.pickup_city} → ${x.delivery_city} · ${x.cargo_description} · ${num(x.weight_kg)} kg`}
        actions={<>
          {acts.includes("publish") && <Button onClick={() => act.mutate({ path: "/freight-requests", body: { shipment_id: x.id, quote_deadline_hours: 48 } })} loading={act.isPending}>Publish to marketplace</Button>}
          {x.freight_request_id && <Link to={`/marketplace/${x.freight_request_id}`}><Button variant="secondary">{isShipper ? "Compare quotations" : "Marketplace listing"}</Button></Link>}
          {x.status === "AWAITING_ASSIGNMENT" && can("dispatch:assign") && <Button onClick={() => nav(`/dispatch?shipment=${x.id}`)}>Assign truck</Button>}
          {acts.includes("review_pod") && <Button onClick={() => setModal("pod")}>Review proof of delivery</Button>}
          {acts.includes("dispute") && <Button variant="secondary" onClick={() => setModal("dispute")}>Raise dispute</Button>}
          {acts.includes("cancel") && <Button variant="secondary" onClick={() => setModal("cancel")}>Cancel</Button>}
        </>} />
      <Card className="mb-4"><Progress status={x.status} /></Card>
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <Card padded={false}>
            <MapView className="h-72 w-full rounded-t-lg" lines={lines} fit={lines.length ? "lines" : "markers"}
              markers={[{ id: "p", kind: "pickup", lat: x.pickup_location.lat, lon: x.pickup_location.lon, title: x.pickup_address },
                { id: "d", kind: "delivery", lat: x.delivery_location.lat, lon: x.delivery_location.lon, title: x.delivery_address },
                ...(trip.data?.position ? [{ id: "t", kind: "truck" as const, lat: trip.data.position.lat, lon: trip.data.position.lon, heading: trip.data.position.heading, label: trip.data.vehicle.fleet_code }] : [])]} />
          </Card>
          <Card padded={false}>
            <div className="px-4 pt-3"><Tabs value={tab} onChange={setTab} tabs={[{ id: "timeline", label: "Timeline" }, { id: "documents", label: `Documents (${docs.data?.length ?? 0})` }, { id: "charges", label: "Charges" }, { id: "pod", label: "Proof of delivery" }]} /></div>
            <div className="px-4 pb-4">
              {tab === "timeline" && (
                <ol className="relative ml-2 border-l border-slate-200">
                  {(tl.data ?? []).map((e: any) => (
                    <li key={e.id} className="mb-4 ml-4">
                      <span className={`absolute -left-1.5 mt-1.5 h-3 w-3 rounded-full border-2 border-white ${e.kind === "EXCEPTION" ? "bg-red-500" : e.kind === "STATUS" ? "bg-brand-500" : "bg-slate-300"}`} />
                      <div className="flex flex-wrap items-center gap-2 text-sm"><span className="font-medium text-slate-800">{e.title}</span>{e.to_status && <Status value={e.to_status} />}</div>
                      {e.note && <p className="text-sm text-slate-600">{e.note}</p>}
                      <p className="text-xs text-slate-400">{dt(e.occurred_at)}{e.location && ` · ${e.location.lat.toFixed(3)}, ${e.location.lon.toFixed(3)}`}</p>
                    </li>
                  ))}
                </ol>
              )}
              {tab === "documents" && <Documents shipmentId={x.id} docs={docs.data ?? []} onDone={refresh} />}
              {tab === "charges" && (
                <div>
                  {x.carrier_org_id === me?.active_org_id && x.status !== "COMPLETED" && <Button size="sm" variant="secondary" className="mb-3" onClick={() => setModal("charge")}>Propose additional charge</Button>}
                  <Table head={["Type", "Description", "Amount", "Status", ""]} empty={<Empty title="No additional charges" />}>
                    {(charges.data ?? []).map((c: any) => (
                      <tr key={c.id}><td className="td">{label(c.charge_type)}</td><td className="td">{c.description}</td><td className="td">{money(c.amount)}</td><td className="td"><Status value={c.status} /></td>
                        <td className="td">{isShipper && c.status === "PROPOSED" && <div className="flex gap-1">
                          <Button size="sm" onClick={() => act.mutate({ path: `/shipments/${x.id}/charges/${c.id}/decision`, body: { approve: true } })}>Approve</Button>
                          <Button size="sm" variant="secondary" onClick={() => act.mutate({ path: `/shipments/${x.id}/charges/${c.id}/decision`, body: { approve: false } })}>Reject</Button></div>}</td></tr>
                    ))}
                  </Table>
                </div>
              )}
              {tab === "pod" && (pod.data ? <KV items={[["Received by", pod.data.received_by_name], ["Status", <Status key="s" value={pod.data.status} />], ["Delivered at", dt(pod.data.delivered_at)],
                ["Notes", pod.data.notes], ["Photos", `${pod.data.document_ids.length} attached (see Documents)`], ["Review note", pod.data.review_note]]} /> : <Empty title="No proof of delivery yet" hint="The driver uploads it from the driver app at delivery." />)}
            </div>
          </Card>
        </div>
        <div className="space-y-4">
          <Card title="Commercial">
            <KV items={[["Agreed price", money(x.agreed_price)], ["Budget", x.budget_amount ? money(x.budget_amount) : "—"], ["Carrier", x.carrier_name], ["Shipper", x.shipper_name], ["Booked", dt(x.booked_at)]]} />
          </Card>
          {trip.data && (
            <Card title="Trip" actions={<Link className="text-xs text-brand-700" to={`/trips/${trip.data.id}`}>{trip.data.reference}</Link>}>
              <KV items={[["Vehicle", `${trip.data.vehicle.fleet_code} · ${trip.data.vehicle.registration_number}`], ["Driver", trip.data.driver?.full_name], ["ETA", dt(trip.data.eta_at)], ["Progress", `${Number(trip.data.progress_pct ?? 0).toFixed(0)}%`]]} />
            </Card>
          )}
          <Card title="Pickup & delivery">
            <KV items={[["Pickup", x.pickup_address], ["Window", `${dt(x.pickup_window_start)} – ${dt(x.pickup_window_end)}`], ["Pickup contact", [x.pickup_contact_name, x.pickup_contact_phone].filter(Boolean).join(" · ")],
              ["Delivery", x.delivery_address], ["Deadline", dt(x.delivery_deadline)], ["Recipient", [x.recipient_name, x.recipient_email].filter(Boolean).join(" · ")]]} />
            {x.tracking_url && (
              <button className="mt-3 flex items-center gap-1 text-xs text-brand-700 hover:underline" onClick={() => { navigator.clipboard.writeText(x.tracking_url); toast("Recipient tracking link copied"); }}>
                <Copy className="h-3.5 w-3.5" />Copy recipient tracking link
              </button>
            )}
          </Card>
          <Card title="Cargo">
            <KV items={[["Category", label(x.cargo_category)], ["Vehicle", label(x.vehicle_category_required)], ["Weight", `${num(x.weight_kg)} kg`], ["Volume", x.volume_m3 ? `${x.volume_m3} m³` : "—"],
              ["Packages", x.package_count], ["Handling", [x.hazardous && "Hazardous", x.temperature_controlled && "Temperature controlled"].filter(Boolean).join(", ") || "Standard"],
              ["Loading", x.loading_requirements], ["Instructions", x.special_instructions]]} />
          </Card>
        </div>
      </div>
      <ActionModals modal={modal} setModal={setModal} x={x} act={act} />
    </div>
  );
}

function ActionModals({ modal, setModal, x, act }: any) {
  const [text, setText] = useState("");
  const [cat, setCat] = useState("DAMAGE");
  const [amount, setAmount] = useState("");
  const [ctype, setCtype] = useState("DETENTION");
  const close = () => { setModal(null); setText(""); };
  return (
    <>
      <Modal open={modal === "cancel"} onClose={close} title="Cancel shipment">
        <Field label="Reason"><textarea className="input" rows={3} value={text} onChange={(e) => setText(e.target.value)} /></Field>
        <ErrorBox error={act.error} />
        <div className="mt-4 flex justify-end"><Button variant="danger" loading={act.isPending} onClick={() => act.mutate({ path: `/shipments/${x.id}/cancel`, body: { reason: text } })}>Cancel shipment</Button></div>
      </Modal>
      <Modal open={modal === "dispute"} onClose={close} title="Raise a dispute">
        <div className="space-y-3">
          <Field label="Category"><select className="input" value={cat} onChange={(e) => setCat(e.target.value)}>{["DAMAGE", "SHORTAGE", "LATE_DELIVERY", "BILLING", "OTHER"].map((c) => <option key={c}>{c}</option>)}</select></Field>
          <Field label="Describe the problem"><textarea className="input" rows={4} value={text} onChange={(e) => setText(e.target.value)} /></Field>
          <p className="text-xs text-slate-500">Open invoices for this shipment are put on hold until a RoadOS administrator resolves the dispute.</p>
          <ErrorBox error={act.error} />
          <div className="flex justify-end"><Button loading={act.isPending} onClick={() => act.mutate({ path: `/shipments/${x.id}/disputes`, body: { category: cat, description: text } })}>Submit dispute</Button></div>
        </div>
      </Modal>
      <Modal open={modal === "pod"} onClose={close} title="Review proof of delivery">
        <p className="mb-3 text-sm text-slate-600">Accepting confirms delivery and completes the shipment; the carrier's invoice is then issued automatically.</p>
        <Field label="Note (required to reject)"><textarea className="input" rows={3} value={text} onChange={(e) => setText(e.target.value)} /></Field>
        <ErrorBox error={act.error} />
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="secondary" loading={act.isPending} onClick={() => act.mutate({ path: `/shipments/${x.id}/pod/review`, body: { accept: false, note: text } })}>Reject</Button>
          <Button loading={act.isPending} onClick={() => act.mutate({ path: `/shipments/${x.id}/pod/review`, body: { accept: true, note: text || null } })}>Accept delivery</Button>
        </div>
      </Modal>
      <Modal open={modal === "charge"} onClose={close} title="Propose additional charge">
        <div className="space-y-3">
          <Field label="Type"><select className="input" value={ctype} onChange={(e) => setCtype(e.target.value)}>{["DETENTION", "LOADING", "UNLOADING", "TOLL", "WAITING", "OTHER"].map((c) => <option key={c}>{c}</option>)}</select></Field>
          <Field label="Description"><input className="input" value={text} onChange={(e) => setText(e.target.value)} /></Field>
          <Field label="Amount (PKR)"><input className="input" type="number" value={amount} onChange={(e) => setAmount(e.target.value)} /></Field>
          <ErrorBox error={act.error} />
          <div className="flex justify-end"><Button loading={act.isPending} onClick={() => act.mutate({ path: `/shipments/${x.id}/charges`, body: { charge_type: ctype, description: text, amount } })}>Submit for approval</Button></div>
        </div>
      </Modal>
    </>
  );
}

function Documents({ shipmentId, docs, onDone }: { shipmentId: string; docs: any[]; onDone: () => void }) {
  const [type, setType] = useState("BILL_OF_LADING");
  const toast = useToast();
  const up = useMutation({
    mutationFn: (file: File) => { const f = new FormData(); f.append("doc_type", type); f.append("file", file); return api(`/shipments/${shipmentId}/documents`, { method: "POST", form: f }); },
    onSuccess: () => { onDone(); toast("Document uploaded"); }, onError: (e: any) => toast(e.message, "err"),
  });
  const open = async (d: any) => { const r = await get(`/shipments/${shipmentId}/documents/${d.id}/url`); window.open(r.url, "_blank", "noopener"); };
  return (
    <div>
      <div className="mb-3 flex items-center gap-2">
        <select className="input w-52" value={type} onChange={(e) => setType(e.target.value)}>{["BILL_OF_LADING", "PACKING_LIST", "COMMERCIAL_INVOICE", "PERMIT", "WEIGHT_SLIP", "PICKUP_PHOTO", "OTHER"].map((t) => <option key={t} value={t}>{label(t)}</option>)}</select>
        <label className="inline-flex cursor-pointer items-center gap-2 rounded-md border border-slate-300 bg-white px-3 py-2 text-sm shadow-sm hover:bg-slate-50">
          <FileUp className="h-4 w-4" />{up.isPending ? "Uploading…" : "Upload PDF / image"}
          <input type="file" className="hidden" accept="application/pdf,image/png,image/jpeg,image/webp" onChange={(e) => e.target.files?.[0] && up.mutate(e.target.files[0])} />
        </label>
        <span className="text-xs text-slate-500">Max 10 MB · validated server-side</span>
      </div>
      <Table head={["Type", "File", "Size", "Uploaded"]} empty={<Empty title="No documents" />}>
        {docs.map((d) => <tr key={d.id}><td className="td">{label(d.doc_type)}</td><td className="td"><button className="text-brand-700 hover:underline" onClick={() => open(d)}>{d.file_name}</button></td><td className="td">{Math.ceil(d.size_bytes / 1024)} KB</td><td className="td">{dt(d.created_at)}</td></tr>)}
      </Table>
    </div>
  );
}

const CATS = ["GENERAL", "FMCG", "TEXTILES", "ELECTRONICS", "CONSTRUCTION", "AGRICULTURE", "FROZEN_FOOD", "PHARMACEUTICALS", "CHEMICALS", "PETROLEUM", "AUTOMOTIVE", "MACHINERY", "CONTAINERIZED", "OTHER"];
const VEH = ["PICKUP", "SMALL_TRUCK", "MEDIUM_TRUCK", "HEAVY_TRUCK", "FLATBED", "CONTAINER_CARRIER", "REFRIGERATED", "TANKER", "SPECIALIZED"];

export function CreateShipment() {
  const nav = useNavigate();
  const { me } = useAuth();
  const isCarrier = me?.active_org_type === "CARRIER";
  const cities = useQuery({ queryKey: ["cities"], queryFn: () => get("/reference/cities") });
  const customers = useQuery({ queryKey: ["customers"], queryFn: () => get("/customers"), enabled: isCarrier });
  const tomorrow = new Date(Date.now() + 86400000);
  const iso = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  const [f, setF] = useState<any>({
    pickup_city: "Karachi", pickup_address: "", delivery_city: "Lahore", delivery_address: "", pickup_window_start: iso(tomorrow),
    pickup_window_end: iso(new Date(tomorrow.getTime() + 6 * 3600000)), delivery_deadline: iso(new Date(tomorrow.getTime() + 3 * 86400000)),
    cargo_category: "GENERAL", cargo_description: "", weight_kg: "", volume_m3: "", package_count: "", vehicle_category_required: "HEAVY_TRUCK",
    budget_amount: "", loading_requirements: "", special_instructions: "", hazardous: false, temperature_controlled: false,
    recipient_name: "", recipient_phone: "", recipient_email: "", customer_id: "", agreed_price: "", publish: true,
  });
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const m = useMutation({
    mutationFn: async () => {
      const t = (v: string) => (v ? new Date(v).toISOString() : null);
      const o = (v: any) => (v === "" ? null : v);
      const s = await post("/shipments", {
        pickup: { city: f.pickup_city, address: f.pickup_address }, delivery: { city: f.delivery_city, address: f.delivery_address },
        pickup_window_start: t(f.pickup_window_start), pickup_window_end: t(f.pickup_window_end), delivery_deadline: t(f.delivery_deadline),
        cargo_category: f.cargo_category, cargo_description: f.cargo_description, weight_kg: f.weight_kg, volume_m3: o(f.volume_m3),
        package_count: o(f.package_count), vehicle_category_required: f.vehicle_category_required, budget_amount: o(f.budget_amount),
        loading_requirements: o(f.loading_requirements), special_instructions: o(f.special_instructions), hazardous: f.hazardous,
        temperature_controlled: f.temperature_controlled, recipient_name: o(f.recipient_name), recipient_phone: o(f.recipient_phone),
        recipient_email: o(f.recipient_email), customer_id: isCarrier ? o(f.customer_id) : null, agreed_price: isCarrier ? o(f.agreed_price) : null,
      }, { "Idempotency-Key": newKey() });
      if (!isCarrier && f.publish) await post("/freight-requests", { shipment_id: s.id, quote_deadline_hours: 48 });
      return s;
    },
    onSuccess: (s) => nav(`/shipments/${s.id}`),
  });
  const cityOpts = (cities.data ?? []).map((c: any) => <option key={c.code} value={c.name}>{c.name}</option>);
  return (
    <div className="max-w-4xl">
      <PageHeader title={isCarrier ? "Direct booking" : "Create shipment"} subtitle={isCarrier ? "Book a load for one of your customers (contract rate or agreed price)." : "Describe the load; verified carriers serving the pickup area are notified to quote."} />
      <form onSubmit={(e) => { e.preventDefault(); m.mutate(); }} className="space-y-4">
        {isCarrier && (
          <Card title="Customer">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Customer"><select className="input" value={f.customer_id} onChange={set("customer_id")} required><option value="">Select…</option>{(customers.data ?? []).map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></Field>
              <Field label="Agreed price (PKR)" hint="Leave blank to apply the customer's contract rate"><input className="input" type="number" value={f.agreed_price} onChange={set("agreed_price")} /></Field>
            </div>
          </Card>
        )}
        <Card title="Route">
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Pickup city"><select className="input" value={f.pickup_city} onChange={set("pickup_city")}>{cityOpts}</select></Field>
            <Field label="Delivery city"><select className="input" value={f.delivery_city} onChange={set("delivery_city")}>{cityOpts}</select></Field>
            <Field label="Pickup address"><input className="input" value={f.pickup_address} onChange={set("pickup_address")} required /></Field>
            <Field label="Delivery address"><input className="input" value={f.delivery_address} onChange={set("delivery_address")} required /></Field>
            <Field label="Pickup window start"><input className="input" type="datetime-local" value={f.pickup_window_start} onChange={set("pickup_window_start")} /></Field>
            <Field label="Pickup window end"><input className="input" type="datetime-local" value={f.pickup_window_end} onChange={set("pickup_window_end")} /></Field>
            <Field label="Delivery deadline"><input className="input" type="datetime-local" value={f.delivery_deadline} onChange={set("delivery_deadline")} /></Field>
          </div>
        </Card>
        <Card title="Cargo & vehicle">
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="Category"><select className="input" value={f.cargo_category} onChange={set("cargo_category")}>{CATS.map((c) => <option key={c} value={c}>{label(c)}</option>)}</select></Field>
            <Field label="Vehicle required"><select className="input" value={f.vehicle_category_required} onChange={set("vehicle_category_required")}>{VEH.map((c) => <option key={c} value={c}>{label(c)}</option>)}</select></Field>
            <Field label="Weight (kg)"><input className="input" type="number" value={f.weight_kg} onChange={set("weight_kg")} required /></Field>
            <Field label="Volume (m³)"><input className="input" type="number" value={f.volume_m3} onChange={set("volume_m3")} /></Field>
            <Field label="Packages"><input className="input" type="number" value={f.package_count} onChange={set("package_count")} /></Field>
            {!isCarrier && <Field label="Budget (PKR, private)"><input className="input" type="number" value={f.budget_amount} onChange={set("budget_amount")} /></Field>}
          </div>
          <div className="mt-3 grid gap-3">
            <Field label="Description"><input className="input" value={f.cargo_description} onChange={set("cargo_description")} required /></Field>
            <Field label="Loading requirements"><input className="input" value={f.loading_requirements} onChange={set("loading_requirements")} placeholder="e.g. forklift available, tail-lift required" /></Field>
            <Field label="Special handling instructions"><textarea className="input" rows={2} value={f.special_instructions} onChange={set("special_instructions")} /></Field>
            <div className="flex gap-6 text-sm"><label className="flex items-center gap-2"><input type="checkbox" checked={f.hazardous} onChange={set("hazardous")} />Hazardous</label>
              <label className="flex items-center gap-2"><input type="checkbox" checked={f.temperature_controlled} onChange={set("temperature_controlled")} />Temperature controlled</label></div>
          </div>
        </Card>
        <Card title="Recipient (receives a tracking link)">
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="Name"><input className="input" value={f.recipient_name} onChange={set("recipient_name")} /></Field>
            <Field label="Phone"><input className="input" value={f.recipient_phone} onChange={set("recipient_phone")} /></Field>
            <Field label="E-mail"><input className="input" type="email" value={f.recipient_email} onChange={set("recipient_email")} /></Field>
          </div>
        </Card>
        <ErrorBox error={m.error} />
        <div className="flex items-center justify-end gap-4">
          {!isCarrier && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.publish} onChange={set("publish")} />Publish to marketplace now</label>}
          <Button type="submit" size="lg" loading={m.isPending}>{isCarrier ? "Create booking" : f.publish ? "Create & request quotations" : "Save draft"}</Button>
        </div>
      </form>
      <Badge className="hidden">.</Badge>
    </div>
  );
}
