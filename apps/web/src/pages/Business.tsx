import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Printer } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { del, get, newKey, post, put } from "../lib/api";
import { useAuth } from "../lib/auth";
import { date, dt, label, money } from "../lib/format";
import { Badge, Button, Card, Empty, ErrorBox, Field, KV, Loading, Modal, PageHeader, Stat, Status, Table, Tabs, useToast } from "../components/ui";

export function Finance() {
  const { me } = useAuth();
  const [tab, setTab] = useState("invoices");
  const summary = useQuery({ queryKey: ["fin-summary"], queryFn: () => get("/finance/summary", { days: 30 }) });
  const inv = useQuery({ queryKey: ["invoices"], queryFn: () => get("/invoices") });
  const ledger = useQuery({ queryKey: ["ledger"], queryFn: () => get("/finance/ledger"), enabled: tab === "ledger" });
  const settl = useQuery({ queryKey: ["settlements"], queryFn: () => get("/settlements"), enabled: tab === "settlements" });
  const s = summary.data;
  return (
    <div>
      <PageHeader title="Finance" subtitle={s?.note} />
      {s && (
        <div className="mb-4 grid grid-cols-2 gap-4 lg:grid-cols-5">
          <Stat label="Invoiced (30d)" value={money(s.invoiced)} hint={`${s.invoice_count} invoices`} />
          <Stat label="Collected (30d)" value={money(s.collected)} tone="green" />
          <Stat label="Receivables" value={money(s.receivables_outstanding)} tone={Number(s.receivables_outstanding) ? "amber" : undefined} />
          <Stat label="Payables" value={money(s.payables_outstanding)} />
          <Stat label="Ledger" value={s.ledger_balanced ? "Balanced" : "UNBALANCED"} tone={s.ledger_balanced ? "green" : "red"} hint="Σ debits = Σ credits" />
        </div>
      )}
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "invoices", label: "Invoices" }, { id: "settlements", label: "Settlements" }, { id: "ledger", label: "Ledger" }]} />
      {tab === "invoices" && (
        <Card padded={false}>
          {inv.isLoading ? <Loading /> : (
            <Table head={["Invoice", "Kind", "From → To", "Shipment", "Total", "Balance", "Status", "Due"]} empty={<Empty title="No invoices yet" hint="Invoices are issued automatically when a delivery is confirmed." />}>
              {(inv.data ?? []).map((i: any) => (
                <tr key={i.id} className="hover:bg-slate-50">
                  <td className="td"><Link to={`/finance/invoices/${i.id}`} className="font-medium text-brand-700 hover:underline">{i.number}</Link>
                    <div className="text-xs text-slate-400">{i.org_id === me?.active_org_id ? "issued" : "received"}</div></td>
                  <td className="td">{label(i.kind)}</td><td className="td">{i.issuer_name} → {i.bill_to_name ?? "—"}</td><td className="td">{i.shipment_reference ?? "—"}</td>
                  <td className="td tabular-nums">{money(i.total)}</td><td className="td tabular-nums">{money(i.balance_due)}</td>
                  <td className="td"><Status value={i.status} />{i.overdue && <Badge tone="red" className="ml-1">overdue</Badge>}</td><td className="td">{date(i.due_at)}</td>
                </tr>
              ))}
            </Table>
          )}
        </Card>
      )}
      {tab === "settlements" && (
        <Card padded={false}><Table head={["Source", "Amount", "Direction", "Status", "Paid", "Reference"]} empty={<Empty title="No settlements" hint="Approved roadside charges create a provider settlement." />}>
          {(settl.data ?? []).map((x: any) => <tr key={x.id}><td className="td">{label(x.source_type)}</td><td className="td">{money(x.amount)}</td><td className="td">{x.payer_org_id === me?.active_org_id ? "payable" : "receivable"}</td>
            <td className="td"><Status value={x.status} />{x.is_simulated && <Badge tone="violet" className="ml-1">simulated</Badge>}</td><td className="td">{dt(x.paid_at)}</td><td className="td">{x.reference ?? "—"}</td></tr>)}
        </Table></Card>
      )}
      {tab === "ledger" && ledger.data && (
        <div className="grid gap-4 lg:grid-cols-[360px_1fr]">
          <Card title="Account balances" padded={false}><Table head={["Account", "Type", "Balance"]}>{ledger.data.accounts.map((a: any) => <tr key={a.code}><td className="td">{a.name}<div className="text-xs text-slate-400">{a.code}</div></td><td className="td">{label(a.type)}</td><td className="td tabular-nums">{money(a.balance)}</td></tr>)}</Table></Card>
          <Card title="Journal" padded={false}><Table head={["When", "Entry", "Lines"]}>{ledger.data.transactions.map((t: any) => (
            <tr key={t.id}><td className="td">{dt(t.occurred_at)}</td><td className="td">{t.description}<div className="text-xs text-slate-400">{label(t.kind)}</div></td>
              <td className="td text-xs">{t.entries.map((e: any, i: number) => <div key={i} className="tabular-nums">{Number(e.debit) ? `Dr ${e.account} ${money(e.debit)}` : `Cr ${e.account} ${money(e.credit)}`}</div>)}</td></tr>))}</Table></Card>
        </div>
      )}
    </div>
  );
}

export function InvoiceDetail() {
  const { id } = useParams();
  const { me, can } = useAuth();
  const qc = useQueryClient();
  const toast = useToast();
  const [pay, setPay] = useState(false);
  const [p, setP] = useState({ amount: "", method: "BANK_TRANSFER", reference: "" });
  const q = useQuery({ queryKey: ["invoice", id], queryFn: () => get(`/invoices/${id}`) });
  const m = useMutation({ mutationFn: () => post("/payments", { invoice_id: id, ...p, reference: p.reference || null }, { "Idempotency-Key": newKey() }),
    onSuccess: (r: any) => { qc.invalidateQueries(); setPay(false); toast(r.is_simulated ? `Simulated payment ${r.reference} recorded` : "Payment recorded"); } });
  if (q.isLoading) return <Loading />;
  if (q.error) return <ErrorBox error={q.error} />;
  const i = q.data;
  const payer = i.bill_to_org_id === me?.active_org_id;
  return (
    <div className="max-w-4xl">
      <PageHeader kicker="Invoice" title={<span className="flex items-center gap-3">{i.number}<Status value={i.status} /></span>}
        actions={<>
          <Button variant="secondary" onClick={() => window.print()}><Printer className="h-4 w-4" />Print</Button>
          {can("payments:record") && ["ISSUED", "PARTIALLY_PAID"].includes(i.status) && <Button onClick={() => { setP({ amount: i.balance_due, method: payer ? "SIMULATED_GATEWAY" : "BANK_TRANSFER", reference: "" }); setPay(true); }}>{payer ? "Pay (simulated)" : "Record payment"}</Button>}
        </>} />
      <Card>
        <div className="flex flex-wrap justify-between gap-6 border-b pb-4">
          <div><div className="label">From</div><div className="font-semibold">{i.issuer_name}</div></div>
          <div><div className="label">Bill to</div><div className="font-semibold">{i.bill_to_name ?? "—"}</div></div>
          <div><KV items={[["Issued", date(i.issued_at)], ["Due", date(i.due_at)], ["Shipment", i.shipment_reference ?? "—"]]} /></div>
        </div>
        <Table head={["Description", "Qty", "Unit price", "Amount"]}>{i.items.map((x: any, k: number) => <tr key={k}><td className="td whitespace-normal">{x.description}</td><td className="td">{Number(x.quantity)}</td><td className="td">{money(x.unit_price, i.currency)}</td><td className="td">{money(x.amount, i.currency)}</td></tr>)}</Table>
        <div className="ml-auto mt-4 w-64 space-y-1 text-sm">
          <div className="flex justify-between"><span>Subtotal</span><span>{money(i.subtotal, i.currency)}</span></div>
          <div className="flex justify-between"><span>Tax ({(Number(i.tax_rate) * 100).toFixed(1)}%)</span><span>{money(i.tax_amount, i.currency)}</span></div>
          <div className="flex justify-between border-t pt-1 font-semibold"><span>Total</span><span>{money(i.total, i.currency)}</span></div>
          <div className="flex justify-between text-slate-500"><span>Paid</span><span>{money(i.amount_paid, i.currency)}</span></div>
          {Number(i.amount_refunded) > 0 && <div className="flex justify-between text-slate-500"><span>Refunded</span><span>{money(i.amount_refunded, i.currency)}</span></div>}
          <div className="flex justify-between font-semibold"><span>Balance due</span><span>{money(i.balance_due, i.currency)}</span></div>
        </div>
        {i.hold_reason && <p className="mt-3 text-sm text-amber-700">On hold: {i.hold_reason}</p>}
      </Card>
      <Card title="Payments" className="mt-4" padded={false}>
        <Table head={["When", "Kind", "Amount", "Method", "Reference", "Status"]} empty={<Empty title="No payments yet" />}>
          {i.payments.map((x: any) => <tr key={x.id}><td className="td">{dt(x.received_at)}</td><td className="td">{label(x.kind)}</td><td className="td">{money(x.amount)}</td><td className="td">{label(x.method)}</td><td className="td">{x.reference}</td>
            <td className="td"><Status value={x.status} />{x.is_simulated && <Badge tone="violet" className="ml-1">simulated</Badge>}</td></tr>)}
        </Table>
      </Card>
      <Modal open={pay} onClose={() => setPay(false)} title={payer ? "Pay invoice (simulated gateway)" : "Record payment received"}>
        <div className="space-y-3">
          {payer && <p className="rounded-md bg-violet-50 p-3 text-sm text-violet-800">No real payment provider is integrated. This records a <b>simulated</b> settlement for demonstration.</p>}
          <Field label="Amount (PKR)"><input className="input" type="number" value={p.amount} onChange={(e) => setP({ ...p, amount: e.target.value })} /></Field>
          {!payer && <Field label="Method"><select className="input" value={p.method} onChange={(e) => setP({ ...p, method: e.target.value })}><option>BANK_TRANSFER</option><option>CHEQUE</option><option>CASH</option></select></Field>}
          {!payer && <Field label="Bank / cheque reference"><input className="input" value={p.reference} onChange={(e) => setP({ ...p, reference: e.target.value })} /></Field>}
          <ErrorBox error={m.error} />
          <div className="flex justify-end"><Button loading={m.isPending} onClick={() => m.mutate()}>Confirm</Button></div>
        </div>
      </Modal>
    </div>
  );
}

export function Customers() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const [sel, setSel] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [f, setF] = useState<any>({ code: "", name: "", billing_email: "", city: "", credit_limit: "0", payment_terms_days: 30 });
  const [ct, setCt] = useState<any>({ name: "Standard rate", rate_per_km: "", minimum_charge: "0", valid_from: new Date().toISOString().slice(0, 10) });
  const list = useQuery({ queryKey: ["customers"], queryFn: () => get("/customers") });
  const d = useQuery({ queryKey: ["customer", sel], queryFn: () => get(`/customers/${sel}`), enabled: !!sel });
  const contracts = useQuery({ queryKey: ["contracts", sel], queryFn: () => get(`/customers/${sel}/contracts`), enabled: !!sel });
  const m = useMutation({ mutationFn: ({ path, body }: any) => post(path, body), onSuccess: () => { qc.invalidateQueries(); setOpen(false); } });
  return (
    <div>
      <PageHeader title="Customers" subtitle="Accounts, credit limits and customer-specific pricing." actions={can("customers:manage") && <Button onClick={() => setOpen(true)}><Plus className="h-4 w-4" />New customer</Button>} />
      <div className="grid gap-4 lg:grid-cols-[1fr_420px]">
        <Card padded={false}><Table head={["Customer", "City", "Credit limit", "Terms", "Status", "Source"]}>
          {(list.data ?? []).map((c: any) => <tr key={c.id} className={`cursor-pointer hover:bg-slate-50 ${sel === c.id ? "bg-brand-50" : ""}`} onClick={() => setSel(c.id)}>
            <td className="td"><div className="font-medium">{c.name}</div><div className="text-xs text-slate-400">{c.code}</div></td><td className="td">{c.city ?? "—"}</td><td className="td">{money(c.credit_limit)}</td>
            <td className="td">{c.payment_terms_days} days</td><td className="td"><Status value={c.status} /></td><td className="td">{c.linked_org_id ? <Badge tone="blue">RoadOS member</Badge> : <Badge>offline</Badge>}</td></tr>)}
        </Table></Card>
        <Card title="Account">
          {!sel ? <Empty title="Select a customer" /> : d.data && (
            <div className="space-y-4">
              <KV items={[["Shipments", d.data.shipment_count], ["Active", d.data.active_shipments], ["Billed", money(d.data.total_billed)], ["Outstanding", money(d.data.outstanding_balance)], ["Available credit", money(d.data.available_credit)], ["Billing e-mail", d.data.billing_email]]} />
              <div><div className="label">Contracts</div>
                <ul className="space-y-1 text-sm">{(contracts.data ?? []).map((c: any) => <li key={c.id}>{c.name}: {money(c.rate_per_km)}/km, min {money(c.minimum_charge)} {c.vehicle_category && `(${label(c.vehicle_category)})`} · from {date(c.valid_from)}</li>)}</ul>
                {(contracts.data ?? []).length === 0 && <p className="text-sm text-slate-500">No contract — direct bookings need an agreed price.</p>}
              </div>
              {can("customers:manage") && <div className="grid grid-cols-2 gap-2">
                <input className="input" placeholder="Rate PKR/km" value={ct.rate_per_km} onChange={(e) => setCt({ ...ct, rate_per_km: e.target.value })} />
                <input className="input" placeholder="Minimum PKR" value={ct.minimum_charge} onChange={(e) => setCt({ ...ct, minimum_charge: e.target.value })} />
                <Button size="sm" variant="secondary" className="col-span-2" onClick={() => m.mutate({ path: `/customers/${sel}/contracts`, body: ct })}>Add contract rate</Button></div>}
            </div>
          )}
        </Card>
      </div>
      <Modal open={open} onClose={() => setOpen(false)} title="New customer">
        <div className="grid gap-3 sm:grid-cols-2">
          {[["code", "Code"], ["name", "Name"], ["billing_email", "Billing e-mail"], ["city", "City"], ["credit_limit", "Credit limit (PKR)"], ["payment_terms_days", "Payment terms (days)"]].map(([k, l]) => (
            <Field key={k} label={l}><input className="input" value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></Field>))}
        </div>
        <div className="mt-3"><ErrorBox error={m.error} /></div>
        <div className="mt-4 flex justify-end"><Button onClick={() => m.mutate({ path: "/customers", body: { ...f, billing_email: f.billing_email || null } })}>Create</Button></div>
      </Modal>
    </div>
  );
}

export function Disputes() {
  const q = useQuery({ queryKey: ["disputes"], queryFn: () => get("/disputes") });
  return (
    <div>
      <PageHeader title="Disputes" subtitle="Disputes are reviewed by RoadOS administrators; related invoices are on hold meanwhile." />
      <Card padded={false}><Table head={["Opened", "Shipment", "Category", "Description", "Status", "Resolution"]} empty={<Empty title="No disputes" />}>
        {(q.data ?? []).map((d: any) => <tr key={d.id}><td className="td">{dt(d.created_at)}</td><td className="td"><Link className="text-brand-700" to={`/shipments/${d.shipment_id}`}>open</Link></td><td className="td">{label(d.category)}</td>
          <td className="td max-w-md whitespace-normal">{d.description}</td><td className="td"><Status value={d.status} /></td><td className="td whitespace-normal">{d.resolution ?? "—"}</td></tr>)}
      </Table></Card>
    </div>
  );
}

export function Settings() {
  const { me, can } = useAuth();
  const qc = useQueryClient();
  const toast = useToast();
  const [tab, setTab] = useState("organization");
  const org = useQuery({ queryKey: ["org"], queryFn: () => get("/organizations/me") });
  const members = useQuery({ queryKey: ["members"], queryFn: () => get("/organizations/me/members"), enabled: tab === "team" });
  const settings = useQuery({ queryKey: ["org-settings"], queryFn: () => get("/organizations/me/settings"), enabled: tab === "thresholds" });
  const areas = useQuery({ queryKey: ["areas"], queryFn: () => get("/organizations/me/service-areas"), enabled: tab === "areas" });
  const keys = useQuery({ queryKey: ["api-keys"], queryFn: () => get("/api-keys"), enabled: tab === "integrations" });
  const prefs = useQuery({ queryKey: ["prefs"], queryFn: () => get("/notifications/preferences"), enabled: tab === "notifications" });
  const sessions = useQuery({ queryKey: ["sessions"], queryFn: () => get("/auth/sessions"), enabled: tab === "security" });
  const [invite, setInvite] = useState({ email: "", role: "DISPATCHER" });
  const [area, setArea] = useState({ city: "", radius_km: "150" });
  const [newKeyRaw, setNewKeyRaw] = useState<string | null>(null);
  const [edits, setEdits] = useState<Record<string, any>>({});
  const act = useMutation({ mutationFn: ({ fn }: any) => fn(), onSuccess: () => { qc.invalidateQueries(); toast("Saved"); }, onError: (e: any) => toast(e.message, "err") });
  const t = me?.active_org_type;
  const roles = t === "CARRIER" ? ["ORG_ADMIN", "DISPATCHER", "FLEET_MANAGER", "DRIVER", "FINANCE"] : t === "SHIPPER" ? ["ORG_ADMIN", "SHIPPER_USER", "FINANCE"] : ["ORG_ADMIN", "TECHNICIAN", "FINANCE"];
  const tabs = [{ id: "organization", label: "Organisation" }, { id: "team", label: "Team" }, ...(t !== "SHIPPER" ? [{ id: "areas", label: "Service areas" }] : []),
    { id: "thresholds", label: "Rules & thresholds" }, ...(t === "CARRIER" ? [{ id: "integrations", label: "Integrations" }] : []), { id: "notifications", label: "Notifications" }, { id: "security", label: "Security" }];
  return (
    <div className="max-w-5xl">
      <PageHeader title="Settings" />
      <Tabs value={tab} onChange={setTab} tabs={tabs} />
      {tab === "organization" && org.data && <Card><KV items={[["Name", org.data.name], ["Type", label(org.data.type)], ["Status", <Status key="s" value={org.data.status} />], ["Registration no.", org.data.registration_number], ["City", org.data.city], ["Currency", org.data.default_currency], ["Approved", date(org.data.approved_at)], ["Demo", org.data.is_demo ? "Yes" : "No"]]} /></Card>}
      {tab === "team" && (
        <Card padded={false} title="Members" actions={can("members:manage") && <div className="flex gap-2">
          <input className="input w-56 py-1.5" placeholder="colleague@company.pk" value={invite.email} onChange={(e) => setInvite({ ...invite, email: e.target.value })} />
          <select className="input w-40 py-1.5" value={invite.role} onChange={(e) => setInvite({ ...invite, role: e.target.value })}>{roles.map((r) => <option key={r} value={r}>{label(r)}</option>)}</select>
          <Button size="sm" onClick={() => act.mutate({ fn: () => post("/organizations/me/invitations", { email: invite.email, roles: [invite.role] }) })}>Invite</Button></div>}>
          <Table head={["Member", "Roles", "Status", "Since"]}>{(members.data ?? []).map((m: any) => <tr key={m.id}><td className="td">{m.full_name}<div className="text-xs text-slate-400">{m.email}</div></td><td className="td">{m.roles.map((r: string) => <Badge key={r} className="mr-1">{label(r)}</Badge>)}</td><td className="td"><Status value={m.status} /></td><td className="td">{date(m.created_at)}</td></tr>)}</Table>
        </Card>
      )}
      {tab === "areas" && (
        <Card title="Service areas" actions={can("org:manage") && <div className="flex gap-2"><input className="input w-40 py-1.5" placeholder="City" value={area.city} onChange={(e) => setArea({ ...area, city: e.target.value })} />
          <input className="input w-24 py-1.5" value={area.radius_km} onChange={(e) => setArea({ ...area, radius_km: e.target.value })} /><Button size="sm" onClick={() => act.mutate({ fn: () => post("/organizations/me/service-areas", area) })}>Add</Button></div>}>
          <p className="mb-3 text-sm text-slate-500">Marketplace requests with a pickup inside these areas are matched to you (when you also own a capable vehicle).</p>
          <ul className="space-y-1 text-sm">{(areas.data ?? []).map((a: any) => <li key={a.id} className="flex justify-between"><span>{a.city} · {Number(a.radius_km)} km radius</span>{can("org:manage") && <button className="text-xs text-red-600" onClick={() => act.mutate({ fn: () => del(`/organizations/me/service-areas/${a.id}`) })}>remove</button>}</li>)}</ul>
        </Card>
      )}
      {tab === "thresholds" && settings.data && (
        <Card title="Rules & thresholds" actions={can("org:manage") && <Button size="sm" onClick={() => act.mutate({ fn: () => put("/organizations/me/settings", { settings: edits }) })}>Save changes</Button>}>
          <div className="grid gap-3 sm:grid-cols-3">
            {Object.entries(settings.data.settings).filter(([, v]) => typeof v !== "object").map(([k, v]) => (
              <Field key={k} label={label(k)}>{typeof v === "boolean" ? <select className="input" value={String(edits[k] ?? v)} onChange={(e) => setEdits({ ...edits, [k]: e.target.value === "true" })}><option value="true">Yes</option><option value="false">No</option></select>
                : <input className="input" value={edits[k] ?? (v as any)} onChange={(e) => setEdits({ ...edits, [k]: e.target.value })} disabled={!can("org:manage")} />}</Field>))}
          </div>
          <p className="mt-3 text-xs text-slate-500">Used by route-deviation, stationary, GPS-loss and delay detection, roadside charge approval, marketplace offer validity and fleet alert rules.</p>
        </Card>
      )}
      {tab === "integrations" && (
        <Card title="Integration keys (telematics / GPS simulator)" actions={can("org:manage") && <Button size="sm" onClick={() => act.mutate({ fn: async () => setNewKeyRaw((await post("/api-keys", { name: "Telematics gateway", scopes: ["tracking:ingest", "simulation:read"] })).key) })}>Create key</Button>}>
          {newKeyRaw && <div className="mb-3 rounded-md bg-amber-50 p-3 text-sm">Copy this key now — it is shown only once:<code className="mt-1 block break-all font-mono text-xs">{newKeyRaw}</code></div>}
          <Table head={["Name", "Prefix", "Scopes", "Last used", "Expires", ""]}>{(keys.data ?? []).map((k: any) => <tr key={k.id}><td className="td">{k.name}</td><td className="td font-mono text-xs">{k.prefix}…</td><td className="td text-xs">{k.scopes.join(", ")}</td><td className="td">{dt(k.last_used_at)}</td><td className="td">{date(k.expires_at)}</td>
            <td className="td">{k.revoked_at ? <Badge>revoked</Badge> : <button className="text-xs text-red-600" onClick={() => act.mutate({ fn: () => del(`/api-keys/${k.id}`) })}>Revoke</button>}</td></tr>)}</Table>
        </Card>
      )}
      {tab === "notifications" && prefs.data && (
        <Card title="Notification preferences">
          <p className="mb-3 text-sm text-slate-500">In-app notifications are on for every event. E-mail is on by default for: {prefs.data.email_defaults.map(label).join(", ")}. Push notifications are not configured on this deployment.</p>
          <div className="flex items-center gap-3 text-sm">
            <Button size="sm" variant="secondary" onClick={() => act.mutate({ fn: () => put("/notifications/preferences", { event_type: "*", channel: "EMAIL", enabled: false }) })}>Turn off all e-mail</Button>
            <Button size="sm" variant="secondary" onClick={() => act.mutate({ fn: () => put("/notifications/preferences", { event_type: "*", channel: "EMAIL", enabled: true }) })}>E-mail me everything</Button>
          </div>
          <ul className="mt-3 text-xs text-slate-500">{prefs.data.preferences.map((x: any, i: number) => <li key={i}>{x.event_type} · {x.channel}: {x.enabled ? "on" : "off"}</li>)}</ul>
        </Card>
      )}
      {tab === "security" && (
        <Card title="Active sessions" padded={false}>
          <Table head={["Device", "IP", "Signed in", "Last refreshed", ""]}>{(sessions.data ?? []).map((s: any) => <tr key={s.id}><td className="td max-w-xs truncate">{s.user_agent ?? "—"}{s.current && <Badge tone="green" className="ml-1">this device</Badge>}</td><td className="td">{s.ip_address}</td><td className="td">{dt(s.created_at)}</td><td className="td">{dt(s.last_used_at)}</td>
            <td className="td">{!s.current && <button className="text-xs text-red-600" onClick={() => act.mutate({ fn: () => del(`/auth/sessions/${s.id}`) })}>Sign out</button>}</td></tr>)}</Table>
        </Card>
      )}
    </div>
  );
}
