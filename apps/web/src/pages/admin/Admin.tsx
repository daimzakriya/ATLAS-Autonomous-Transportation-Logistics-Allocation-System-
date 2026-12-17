import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, XCircle } from "lucide-react";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { get, post } from "../../lib/api";
import { ago, dt, label } from "../../lib/format";
import { Badge, Button, Card, Empty, ErrorBox, Field, Loading, Modal, PageHeader, Stat, Status, Table, Tabs, useToast } from "../../components/ui";

export function AdminOrganizations() {
  const [sp, setSp] = useSearchParams();
  const qc = useQueryClient();
  const toast = useToast();
  const status = sp.get("status") ?? "";
  const q = useQuery({ queryKey: ["admin-orgs", status], queryFn: () => get("/admin/organizations", { status }) });
  const [decision, setDecision] = useState<{ org: any; d: string } | null>(null);
  const [reason, setReason] = useState("");
  const m = useMutation({ mutationFn: () => post(`/admin/organizations/${decision!.org.id}/${decision!.d}`, { reason: reason || null }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["admin-orgs"] }); setDecision(null); setReason(""); toast("Organisation updated"); } });
  return (
    <div>
      <PageHeader title="Organisations" subtitle="Verify businesses, carriers and roadside providers; suspend non-compliant accounts." />
      <Tabs value={status} onChange={(v) => setSp(v ? { status: v } : {})} tabs={[{ id: "", label: "All" }, { id: "PENDING_VERIFICATION", label: "Pending" }, { id: "ACTIVE", label: "Active" }, { id: "SUSPENDED", label: "Suspended" }, { id: "REJECTED", label: "Rejected" }]} />
      <Card padded={false}>
        {q.isLoading ? <Loading /> : (
          <Table head={["Organisation", "Type", "City", "Registration", "Status", "Registered", ""]} empty={<Empty title="No organisations" />}>
            {(q.data ?? []).map((o: any) => (
              <tr key={o.id}>
                <td className="td font-medium">{o.name}{o.is_demo && <Badge tone="violet" className="ml-2">demo</Badge>}<div className="text-xs font-normal text-slate-400">{o.email}</div></td>
                <td className="td">{label(o.type)}</td><td className="td">{o.city}</td><td className="td">{o.registration_number ?? "—"}</td>
                <td className="td"><Status value={o.status} />{o.suspended_reason && <div className="max-w-[200px] truncate text-xs text-slate-400">{o.suspended_reason}</div>}</td>
                <td className="td">{ago(o.created_at)}</td>
                <td className="td"><div className="flex gap-1">
                  {["PENDING_VERIFICATION", "REJECTED"].includes(o.status) && <Button size="sm" onClick={() => setDecision({ org: o, d: "approve" })}>Approve</Button>}
                  {o.status === "PENDING_VERIFICATION" && <Button size="sm" variant="secondary" onClick={() => setDecision({ org: o, d: "reject" })}>Reject</Button>}
                  {o.status === "ACTIVE" && <Button size="sm" variant="secondary" onClick={() => setDecision({ org: o, d: "suspend" })}>Suspend</Button>}
                  {o.status === "SUSPENDED" && <Button size="sm" onClick={() => setDecision({ org: o, d: "reactivate" })}>Reactivate</Button>}
                </div></td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
      <Modal open={!!decision} onClose={() => setDecision(null)} title={`${label(decision?.d)} ${decision?.org.name ?? ""}`}>
        <Field label={decision?.d === "approve" || decision?.d === "reactivate" ? "Note (optional)" : "Reason (required)"}><textarea className="input" rows={3} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
        <p className="mt-2 text-xs text-slate-500">The decision is recorded in the audit log and the organisation's owners are notified.</p>
        <ErrorBox error={m.error} />
        <div className="mt-4 flex justify-end"><Button loading={m.isPending} onClick={() => m.mutate()}>Confirm</Button></div>
      </Modal>
    </div>
  );
}

export function AdminUsers() {
  const [q, setQ] = useState("");
  const qc = useQueryClient();
  const users = useQuery({ queryKey: ["admin-users", q], queryFn: () => get("/admin/users", { q: q || undefined }) });
  const m = useMutation({ mutationFn: ({ id, active }: any) => post(`/admin/users/${id}/active?active=${active}`), onSuccess: () => qc.invalidateQueries({ queryKey: ["admin-users"] }) });
  return (
    <div>
      <PageHeader title="Users" />
      <Card padded={false} title={<input className="input w-72" placeholder="Search e-mail or name" value={q} onChange={(e) => setQ(e.target.value)} />}>
        <Table head={["User", "Memberships", "Verified", "Last login", "Status", ""]}>
          {(users.data ?? []).map((u: any) => (
            <tr key={u.id}><td className="td">{u.full_name}<div className="text-xs text-slate-400">{u.email}</div></td>
              <td className="td text-xs">{u.memberships.map((m: any, i: number) => <div key={i}>{m.org} · {(m.roles ?? []).map(label).join(", ")}</div>)}</td>
              <td className="td">{u.email_verified_at ? <CheckCircle2 className="h-4 w-4 text-emerald-500" /> : <XCircle className="h-4 w-4 text-slate-300" />}</td>
              <td className="td">{dt(u.last_login_at)}</td><td className="td">{u.is_active ? <Badge tone="green">active</Badge> : <Badge tone="red">disabled</Badge>}</td>
              <td className="td"><Button size="sm" variant="ghost" onClick={() => m.mutate({ id: u.id, active: !u.is_active })}>{u.is_active ? "Disable" : "Enable"}</Button></td></tr>
          ))}
        </Table>
      </Card>
      <ErrorBox error={m.error} />
    </div>
  );
}

export function AdminProviders() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["admin-providers"], queryFn: () => get("/admin/service-providers") });
  const m = useMutation({ mutationFn: ({ id, v }: any) => post(`/admin/service-providers/${id}/verify?verified=${v}`), onSuccess: () => qc.invalidateQueries({ queryKey: ["admin-providers"] }) });
  return (
    <div>
      <PageHeader title="Roadside service providers" subtitle="Only verified, available providers are offered to carriers." />
      <Card padded={false}>
        <Table head={["Provider", "Base", "Coverage", "Services", "Available", "Verified", ""]}>
          {(q.data ?? []).map((p: any) => (
            <tr key={p.id}><td className="td font-medium">{p.display_name}<div className="text-xs text-slate-400">{p.phone}</div></td><td className="td">{p.base_city}</td><td className="td">{Number(p.coverage_radius_km)} km</td>
              <td className="td text-xs">{p.services.map((s: any) => label(s.category)).join(", ")}</td><td className="td">{p.is_available ? "Yes" : "No"}</td>
              <td className="td">{p.verified ? <Badge tone="green">verified</Badge> : <Badge tone="amber">unverified</Badge>}</td>
              <td className="td"><Button size="sm" variant={p.verified ? "ghost" : "primary"} onClick={() => m.mutate({ id: p.id, v: !p.verified })}>{p.verified ? "Revoke" : "Verify"}</Button></td></tr>
          ))}
        </Table>
      </Card>
    </div>
  );
}

export function AdminDisputes() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["disputes-admin"], queryFn: () => get("/disputes") });
  const [sel, setSel] = useState<any>(null);
  const [f, setF] = useState({ outcome: "REJECTED", resolution: "" });
  const m = useMutation({ mutationFn: () => post(`/admin/disputes/${sel.id}/resolve`, f), onSuccess: () => { qc.invalidateQueries({ queryKey: ["disputes-admin"] }); setSel(null); } });
  return (
    <div>
      <PageHeader title="Disputes" />
      <Card padded={false}>
        <Table head={["Opened", "Category", "Description", "Previous status", "Status", ""]} empty={<Empty title="No disputes" />}>
          {(q.data ?? []).map((d: any) => <tr key={d.id}><td className="td">{dt(d.created_at)}</td><td className="td">{label(d.category)}</td><td className="td max-w-md whitespace-normal">{d.description}</td>
            <td className="td"><Status value={d.previous_shipment_status} /></td><td className="td"><Status value={d.status} /></td>
            <td className="td">{["OPEN", "UNDER_REVIEW"].includes(d.status) && <Button size="sm" onClick={() => setSel(d)}>Resolve</Button>}</td></tr>)}
        </Table>
      </Card>
      <Modal open={!!sel} onClose={() => setSel(null)} title="Resolve dispute">
        <div className="space-y-3">
          <Field label="Outcome"><select className="input" value={f.outcome} onChange={(e) => setF({ ...f, outcome: e.target.value })}><option value="UPHELD">Upheld (in favour of the claimant)</option><option value="REJECTED">Rejected</option></select></Field>
          <Field label="Resolution"><textarea className="input" rows={3} value={f.resolution} onChange={(e) => setF({ ...f, resolution: e.target.value })} /></Field>
          <ErrorBox error={m.error} />
          <div className="flex justify-end"><Button loading={m.isPending} onClick={() => m.mutate()}>Resolve</Button></div>
        </div>
      </Modal>
    </div>
  );
}

export function AuditLogs() {
  const [f, setF] = useState({ action: "", entity_type: "" });
  const q = useQuery({ queryKey: ["audit", f], queryFn: () => get("/audit-logs", { ...f, limit: 200 }) });
  return (
    <div>
      <PageHeader title="Audit logs" subtitle="Every mutation, with actor, IP and correlation ID (append-only)." />
      <Card padded={false} title={<div className="flex gap-2"><input className="input w-48" placeholder="Action prefix (e.g. dispatch.)" value={f.action} onChange={(e) => setF({ ...f, action: e.target.value })} />
        <input className="input w-40" placeholder="Entity type" value={f.entity_type} onChange={(e) => setF({ ...f, entity_type: e.target.value })} /></div>}>
        {q.isLoading ? <Loading /> : (
          <Table head={["When", "Actor", "Action", "Entity", "Changes", "IP", "Correlation"]}>
            {(q.data ?? []).map((a: any) => <tr key={a.id}><td className="td">{dt(a.occurred_at)}</td><td className="td">{a.actor}</td><td className="td font-mono text-xs">{a.action}</td>
              <td className="td text-xs">{a.entity_type}<div className="text-slate-400">{a.entity_id?.slice(0, 8)}</div></td>
              <td className="td max-w-sm truncate font-mono text-xs" title={JSON.stringify(a.changes)}>{a.changes ? JSON.stringify(a.changes) : "—"}</td><td className="td text-xs">{a.ip_address}</td>
              <td className="td font-mono text-xs">{a.correlation_id?.slice(0, 8)}</td></tr>)}
          </Table>
        )}
      </Card>
    </div>
  );
}

export function SystemHealth() {
  const qc = useQueryClient();
  const h = useQuery({ queryKey: ["health"], queryFn: () => get("/admin/system-health"), refetchInterval: 10000 });
  const dl = useQuery({ queryKey: ["dead-letters"], queryFn: () => get("/admin/dead-letters"), refetchInterval: 15000 });
  const replay = useMutation({ mutationFn: (x: any) => post(`/admin/dead-letters/${x.consumer}/${x.event_id}/replay`), onSuccess: () => qc.invalidateQueries() });
  const retry = useMutation({ mutationFn: (id: string) => post(`/admin/notification-deliveries/${id}/retry`), onSuccess: () => qc.invalidateQueries() });
  if (h.isLoading) return <Loading />;
  if (h.error) return <ErrorBox error={h.error} />;
  const x = h.data;
  const ok = (b: any) => (b ? <Badge tone="green">healthy</Badge> : b === null ? <Badge>n/a</Badge> : <Badge tone="red">down</Badge>);
  return (
    <div>
      <PageHeader title="System health" subtitle="Data plane, event pipeline and background processing. Infrastructure metrics are in Grafana." />
      <div className="mb-4 grid grid-cols-2 gap-4 lg:grid-cols-6">
        <Stat label="Database" value={ok(x.database)} /><Stat label="Redis" value={ok(x.redis)} />
        <Stat label="Event bus" value={x.event_bus} hint={x.kafka.configured ? (x.kafka.reachable ? "Kafka reachable" : "Kafka unreachable") : "in-process (dev)"} />
        <Stat label="Outbox backlog" value={x.outbox.backlog} tone={x.outbox.backlog > 100 ? "amber" : undefined} hint={`oldest ${x.outbox.oldest_unpublished_seconds}s`} />
        <Stat label="Dead letters" value={x.consumer_failures.DEAD ?? 0} tone={x.consumer_failures.DEAD ? "red" : undefined} hint={`${x.consumer_failures.RETRYING ?? 0} retrying`} />
        <Stat label="Simulation" value={x.simulation.simulation_active ? "active" : "off"} hint={`${x.simulation.simulated_vehicles_last_5_min} simulated vehicles`} />
      </div>
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Notification deliveries"><ul className="space-y-1 text-sm">{Object.entries(x.notification_deliveries).map(([k, v]) => <li key={k} className="flex justify-between"><Status value={k} /><b>{v as number}</b></li>)}</ul></Card>
        <Card title="Sagas"><ul className="space-y-1 text-sm">{Object.entries(x.sagas).map(([k, v]) => <li key={k} className="flex justify-between"><Status value={k} /><b>{v as number}</b></li>)}</ul></Card>
        <Card title="Routing"><ul className="space-y-1 text-sm"><li>OSRM configured: {String(x.routing.osrm_configured)}</li><li>OSRM reachable: {String(x.routing.osrm_reachable)}</li><li>Fallback: {x.routing.fallback}</li><li>ETA basis: {x.routing.eta_basis}</li><li>Live traffic: no</li></ul>
          <div className="mt-2 text-xs text-slate-500">GPS partitions: {x.gps_partitions.join(", ")}</div></Card>
      </div>
      <Card title="Dead-lettered & retrying events" className="mt-4" padded={false}>
        <Table head={["Consumer", "Event", "Status", "Attempts", "Last error", "Next retry", ""]} empty={<Empty title="No failed events" />}>
          {(dl.data?.events ?? []).map((e: any) => <tr key={e.id}><td className="td">{e.consumer}</td><td className="td">{e.event_type}</td><td className="td"><Status value={e.status} /></td><td className="td">{e.attempts}</td>
            <td className="td max-w-xs truncate text-xs" title={e.last_error}>{e.last_error}</td><td className="td">{dt(e.next_attempt_at)}</td>
            <td className="td">{e.status === "DEAD" && <Button size="sm" onClick={() => replay.mutate(e)}>Replay</Button>}</td></tr>)}
        </Table>
      </Card>
      <Card title="Failed notification deliveries" className="mt-4" padded={false}>
        <Table head={["Channel", "Destination", "Status", "Attempts", "Last error", ""]} empty={<Empty title="No failed deliveries" />}>
          {(dl.data?.notifications ?? []).map((n: any) => <tr key={n.id}><td className="td">{n.channel}</td><td className="td">{n.destination}</td><td className="td"><Status value={n.status} /></td><td className="td">{n.attempts}</td>
            <td className="td max-w-xs truncate text-xs">{n.last_error}</td><td className="td">{n.status === "DEAD" && <Button size="sm" onClick={() => retry.mutate(n.id)}>Retry</Button>}</td></tr>)}
        </Table>
      </Card>
    </div>
  );
}
