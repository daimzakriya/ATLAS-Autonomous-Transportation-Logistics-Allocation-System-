import { useMutation, useQuery } from "@tanstack/react-query";
import { CheckCircle2, Package } from "lucide-react";
import { useState } from "react";
import { useParams } from "react-router-dom";
import { api } from "../lib/api";
import { ago, dt, label } from "../lib/format";
import { MapView } from "../components/MapView";
import { Button, ErrorBox, Loading, Status } from "../components/ui";

/** Recipient view: limited fields only (no fleet, driver, price or contact data). */
export function PublicTrack() {
  const { token } = useParams();
  const q = useQuery({ queryKey: ["track", token], queryFn: () => api(`/public/track/${token}`, { auth: false }), refetchInterval: 30000 });
  const [name, setName] = useState("");
  const [problem, setProblem] = useState("");
  const confirm = useMutation({ mutationFn: () => api(`/public/track/${token}/confirm`, { method: "POST", body: { received_by_name: name }, auth: false }) });
  const report = useMutation({ mutationFn: () => api(`/public/track/${token}/problem`, { method: "POST", body: { description: problem }, auth: false }) });
  if (q.isLoading) return <Loading />;
  if (q.error) return <div className="p-6"><ErrorBox error={q.error} /></div>;
  const t = q.data;
  return (
    <div className="mx-auto max-w-xl p-4">
      <div className="flex items-center gap-2 py-4"><img src="/favicon.svg" className="h-7 w-7" alt="" /><span className="font-semibold">RoadOS shipment tracking</span></div>
      <div className="rounded-xl border bg-white p-5 shadow-card">
        <div className="flex items-center justify-between"><span className="text-sm text-slate-500">{t.reference}</span><Status value={t.status} /></div>
        <h1 className="mt-2 text-2xl font-semibold">{t.status_label}</h1>
        <p className="text-slate-600">{t.pickup_city} → {t.delivery_city}{t.carrier_name && ` · carried by ${t.carrier_name}`}</p>
        <div className="mt-3 grid grid-cols-2 gap-3 text-sm">
          <div><div className="label">Estimated arrival</div>{dt(t.eta_at)}<div className="text-xs text-slate-400">{t.eta_basis ? `${label(t.eta_basis)}, no live traffic` : ""}</div></div>
          <div><div className="label">Delivery deadline</div>{dt(t.delivery_deadline)}</div>
        </div>
      </div>
      {t.last_position && (
        <div className="mt-4 overflow-hidden rounded-xl border bg-white">
          <MapView className="h-60 w-full" fit={[[t.last_position.lat, t.last_position.lon]]} markers={[{ id: "t", kind: "truck", lat: t.last_position.lat, lon: t.last_position.lon }]} />
          <p className="px-4 py-2 text-xs text-slate-500">Last position {ago(t.last_position_at)} · source: {label(t.position_source)}</p>
        </div>
      )}
      <ol className="mt-4 space-y-3 rounded-xl border bg-white p-5">
        {t.timeline.map((e: any, i: number) => <li key={i} className="flex gap-3"><Package className="mt-0.5 h-4 w-4 text-brand-600" /><div><p className="text-sm font-medium">{e.title}</p><p className="text-xs text-slate-400">{dt(e.occurred_at)}</p></div></li>)}
      </ol>
      {t.can_confirm_delivery && (
        <div className="mt-4 space-y-2 rounded-xl border bg-white p-5">
          {confirm.isSuccess ? <p className="flex items-center gap-2 text-emerald-700"><CheckCircle2 className="h-5 w-5" />Thank you — receipt confirmed.</p> : <>
            <p className="font-medium">Received your goods?</p>
            <input className="input" placeholder="Your name" value={name} onChange={(e) => setName(e.target.value)} />
            <Button onClick={() => confirm.mutate()} disabled={name.length < 2}>Confirm receipt</Button></>}
        </div>
      )}
      <div className="mt-4 space-y-2 rounded-xl border bg-white p-5">
        {report.isSuccess ? <p className="text-sm text-slate-600">Your report was sent to the shipper and carrier.</p> : <>
          <p className="font-medium">Report a delivery problem</p>
          <textarea className="input" rows={3} value={problem} onChange={(e) => setProblem(e.target.value)} placeholder="Damage, shortage, wrong address…" />
          <Button variant="secondary" onClick={() => report.mutate()} disabled={problem.length < 5}>Send report</Button></>}
      </div>
    </div>
  );
}
