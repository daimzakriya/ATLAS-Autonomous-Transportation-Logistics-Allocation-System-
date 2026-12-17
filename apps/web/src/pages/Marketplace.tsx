import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Star, Trophy } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { get, newKey, post } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago, dt, label, money, num } from "../lib/format";
import { MapView } from "../components/MapView";
import { Badge, Button, Card, Empty, ErrorBox, Field, KV, Loading, Modal, PageHeader, Status, Table, useToast } from "../components/ui";

export function Marketplace() {
  const { me } = useAuth();
  const carrier = me?.active_org_type === "CARRIER";
  const admin = me?.active_org_type === "PLATFORM";
  const [f, setF] = useState({ pickup_city: "", delivery_city: "", vehicle_category: "", eligible_only: carrier });
  const q = useQuery({
    queryKey: ["freight", f, me?.active_org_id],
    queryFn: () => get("/freight-requests", { scope: carrier ? "market" : admin ? "all" : "mine", ...f, limit: 200 }),
    refetchInterval: 20000,
  });
  return (
    <div>
      <PageHeader title={carrier ? "Freight marketplace" : admin ? "Marketplace (all tenants)" : "My freight requests & quotations"}
        subtitle={carrier ? "Open loads you can quote on. Shippers never see competing carriers' prices, and neither do you." : "Compare quotations side by side and accept the best offer."} />
      {carrier && (
        <Card className="mb-4">
          <div className="flex flex-wrap items-end gap-3">
            <Field label="Pickup city"><input className="input w-40" value={f.pickup_city} onChange={(e) => setF({ ...f, pickup_city: e.target.value })} /></Field>
            <Field label="Delivery city"><input className="input w-40" value={f.delivery_city} onChange={(e) => setF({ ...f, delivery_city: e.target.value })} /></Field>
            <Field label="Vehicle"><select className="input w-44" value={f.vehicle_category} onChange={(e) => setF({ ...f, vehicle_category: e.target.value })}>
              <option value="">Any</option>{["PICKUP", "SMALL_TRUCK", "MEDIUM_TRUCK", "HEAVY_TRUCK", "FLATBED", "CONTAINER_CARRIER", "REFRIGERATED", "TANKER"].map((v) => <option key={v} value={v}>{label(v)}</option>)}</select></Field>
            <label className="mb-2 flex items-center gap-2 text-sm"><input type="checkbox" checked={f.eligible_only} onChange={(e) => setF({ ...f, eligible_only: e.target.checked })} />Matched to my fleet & service areas</label>
          </div>
        </Card>
      )}
      <Card padded={false}>
        {q.isLoading ? <Loading /> : (
          <Table head={["Shipment", "Lane", "Load", "Vehicle", "Window", carrier ? "My quotation" : "Quotations", carrier ? "Match" : "Lowest", "Status"]}
            empty={<Empty title="No freight requests" hint={carrier ? "New loads in your service areas appear here and you are notified." : "Create a shipment and publish it to receive quotations."} />}>
            {(q.data?.items ?? []).map((r: any) => (
              <tr key={r.id} className="hover:bg-slate-50">
                <td className="td"><Link to={`/marketplace/${r.id}`} className="font-medium text-brand-700 hover:underline">{r.shipment.reference}</Link><div className="text-xs text-slate-400">{r.shipper_name} · {ago(r.published_at)}</div></td>
                <td className="td">{r.shipment.pickup_city} → {r.shipment.delivery_city}<div className="text-xs text-slate-400">{r.shipment.route_distance_km ? `${num(r.shipment.route_distance_km)} km` : ""}</div></td>
                <td className="td max-w-[200px] truncate">{r.shipment.cargo_description}<div className="text-xs text-slate-400">{num(r.shipment.weight_kg)} kg</div></td>
                <td className="td">{label(r.shipment.vehicle_category_required)}</td>
                <td className="td">{dt(r.shipment.pickup_window_start)}</td>
                <td className="td">{carrier ? (r.my_offer ? <span>{money(r.my_offer.amount)} <Status value={r.my_offer.status} /></span> : <span className="text-slate-400">—</span>) : r.offer_count}</td>
                <td className="td">{carrier ? (r.is_eligible ? <Badge tone="green">Matched</Badge> : <Badge>Open</Badge>) : money(r.lowest_offer)}</td>
                <td className="td"><Status value={r.status} /></td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </div>
  );
}

export function FreightRequestDetail() {
  const { id } = useParams();
  const { me } = useAuth();
  const qc = useQueryClient();
  const toast = useToast();
  const nav = useNavigate();
  const carrier = me?.active_org_type === "CARRIER";
  const [quote, setQuote] = useState(false);
  const [counter, setCounter] = useState<any>(null);
  const [form, setForm] = useState({ amount: "", vehicle_category: "", notes: "", estimated_pickup_at: "", estimated_delivery_at: "" });
  const [ctr, setCtr] = useState({ amount: "", message: "" });
  const q = useQuery({ queryKey: ["freight-request", id], queryFn: () => get(`/freight-requests/${id}`), refetchInterval: 15000 });
  const refresh = () => qc.invalidateQueries({ queryKey: ["freight-request", id] });
  const act = useMutation({
    mutationFn: ({ path, body, headers }: any) => post(path, body, headers),
    onSuccess: (r: any, v: any) => {
      refresh(); setQuote(false); setCounter(null);
      if (v.path.endsWith("/accept")) { toast(`Booking ${r.booking.reference} confirmed`); nav(`/shipments/${r.shipment_id}`); } else toast("Saved");
    },
    onError: (e: any) => toast(e.message, "err"),
  });
  if (q.isLoading) return <Loading />;
  if (q.error) return <ErrorBox error={q.error} />;
  const r = q.data;
  const s = r.shipment;
  const open = r.status === "OPEN";
  const live = (o: any) => ["SUBMITTED", "COUNTERED"].includes(o.status);
  return (
    <div>
      <PageHeader kicker="Freight request" title={<span className="flex items-center gap-3">{s.reference}<Status value={r.status} /></span>}
        subtitle={`${s.pickup_city} → ${s.delivery_city} · quotations close ${dt(r.quote_deadline)} · ${r.eligible_carrier_count} matched carrier(s) notified`}
        actions={carrier && open && <Button onClick={() => { setForm({ ...form, vehicle_category: s.vehicle_category_required, amount: r.my_offer?.amount ?? "" }); setQuote(true); }}>{r.my_offer && live(r.my_offer) ? "Revise quotation" : "Submit quotation"}</Button>} />
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          {!carrier && (
            <Card title={`Quotations (${r.offer_count})`} padded={false}>
              <Table head={["Carrier", "Price", "Vehicle", "Pickup / delivery ETA", "Valid until", "Status", ""]} empty={<Empty title="No quotations yet" hint="Matched carriers have been notified." />}>
                {(r.offers ?? []).map((o: any) => (
                  <tr key={o.id} className={o.is_lowest ? "bg-emerald-50/50" : ""}>
                    <td className="td"><div className="font-medium">{o.carrier_name}</div><div className="flex items-center gap-1 text-xs text-slate-500"><Star className="h-3 w-3" />{o.carrier_rating ?? "new"} · {o.carrier_completed_shipments} completed</div></td>
                    <td className="td font-semibold tabular-nums">{money(o.amount)} {o.is_lowest && <Trophy className="ml-1 inline h-3.5 w-3.5 text-emerald-600" />}
                      {o.counter_amount && <div className="text-xs font-normal text-amber-700">countered at {money(o.counter_amount)}</div>}</td>
                    <td className="td">{label(o.vehicle_category)}</td>
                    <td className="td text-xs">{dt(o.estimated_pickup_at)}<br />{dt(o.estimated_delivery_at)}</td>
                    <td className="td">{dt(o.valid_until)}</td>
                    <td className="td"><Status value={o.status} />{o.revision > 1 && <span className="ml-1 text-xs text-slate-400">rev {o.revision}</span>}</td>
                    <td className="td">{open && live(o) && (
                      <div className="flex gap-1">
                        <Button size="sm" loading={act.isPending} onClick={() => act.mutate({ path: `/offers/${o.id}/accept`, body: {}, headers: { "Idempotency-Key": newKey() } })}>Accept</Button>
                        {o.status === "SUBMITTED" && <Button size="sm" variant="secondary" onClick={() => setCounter(o)}>Counter</Button>}
                        <Button size="sm" variant="ghost" onClick={() => act.mutate({ path: `/offers/${o.id}/reject`, body: {} })}>Reject</Button>
                      </div>)}</td>
                  </tr>
                ))}
              </Table>
            </Card>
          )}
          {carrier && r.my_offer && (
            <Card title="My quotation" actions={live(r.my_offer) && <Button size="sm" variant="ghost" onClick={() => act.mutate({ path: `/offers/${r.my_offer.id}/withdraw`, body: {} })}>Withdraw</Button>}>
              <KV items={[["Price", money(r.my_offer.amount)], ["Status", <Status key="s" value={r.my_offer.status} />], ["Vehicle", label(r.my_offer.vehicle_category)], ["Valid until", dt(r.my_offer.valid_until)],
                ["Shipper counter-offer", r.my_offer.counter_amount ? money(r.my_offer.counter_amount) : "—"]]} />
              <div className="mt-4"><div className="label">Negotiation history</div>
                <ul className="mt-1 space-y-1 text-sm">{r.my_offer.history.map((h: any) => <li key={h.id}><Status value={h.kind} /> {h.amount && money(h.amount)} <span className="text-slate-500">{h.message}</span> <span className="text-xs text-slate-400">{dt(h.created_at)}</span></li>)}</ul>
              </div>
            </Card>
          )}
          <Card padded={false}>
            <MapView className="h-64 w-full rounded-lg" fit="markers" markers={[{ id: "p", kind: "pickup", lat: s.pickup_location.lat, lon: s.pickup_location.lon }, { id: "d", kind: "delivery", lat: s.delivery_location.lat, lon: s.delivery_location.lon }]} />
          </Card>
        </div>
        <Card title="Load details">
          <KV items={[["Cargo", s.cargo_description], ["Category", label(s.cargo_category)], ["Weight", `${num(s.weight_kg)} kg`], ["Volume", s.volume_m3 ? `${s.volume_m3} m³` : "—"],
            ["Packages", s.package_count], ["Vehicle", label(s.vehicle_category_required)], ["Distance", s.route_distance_km ? `${num(s.route_distance_km)} km (routing estimate)` : "—"],
            ["Pickup window", `${dt(s.pickup_window_start)} – ${dt(s.pickup_window_end)}`], ["Deadline", dt(s.delivery_deadline)], ["Loading", s.loading_requirements],
            ["Handling", [s.hazardous && "Hazardous", s.temperature_controlled && "Temperature controlled"].filter(Boolean).join(", ") || "Standard"],
            ...(r.budget_amount ? [["Your budget (private)", money(r.budget_amount)] as [string, string]] : []), ["Notes", r.notes]]} />
        </Card>
      </div>
      <Modal open={quote} onClose={() => setQuote(false)} title="Quotation">
        <div className="space-y-3">
          <Field label="Price (PKR, all-inclusive)"><input className="input" type="number" value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} /></Field>
          <Field label="Vehicle category"><input className="input" value={form.vehicle_category} onChange={(e) => setForm({ ...form, vehicle_category: e.target.value })} /></Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Estimated pickup"><input className="input" type="datetime-local" value={form.estimated_pickup_at} onChange={(e) => setForm({ ...form, estimated_pickup_at: e.target.value })} /></Field>
            <Field label="Estimated delivery"><input className="input" type="datetime-local" value={form.estimated_delivery_at} onChange={(e) => setForm({ ...form, estimated_delivery_at: e.target.value })} /></Field>
          </div>
          <Field label="Notes"><textarea className="input" rows={2} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></Field>
          <ErrorBox error={act.error} />
          <div className="flex justify-end"><Button loading={act.isPending} onClick={() => act.mutate({ path: `/freight-requests/${id}/offers`, body: {
            amount: form.amount, vehicle_category: form.vehicle_category, notes: form.notes || null,
            estimated_pickup_at: form.estimated_pickup_at ? new Date(form.estimated_pickup_at).toISOString() : null,
            estimated_delivery_at: form.estimated_delivery_at ? new Date(form.estimated_delivery_at).toISOString() : null } })}>Submit</Button></div>
        </div>
      </Modal>
      <Modal open={!!counter} onClose={() => setCounter(null)} title={`Counter ${counter?.carrier_name ?? ""}`}>
        <div className="space-y-3">
          <Field label="Target price (PKR)"><input className="input" type="number" value={ctr.amount} onChange={(e) => setCtr({ ...ctr, amount: e.target.value })} /></Field>
          <Field label="Message"><input className="input" value={ctr.message} onChange={(e) => setCtr({ ...ctr, message: e.target.value })} /></Field>
          <ErrorBox error={act.error} />
          <div className="flex justify-end"><Button loading={act.isPending} onClick={() => act.mutate({ path: `/offers/${counter.id}/counter`, body: { counter_amount: ctr.amount, message: ctr.message || null } })}>Send counter-offer</Button></div>
        </div>
      </Modal>
    </div>
  );
}
