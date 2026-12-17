import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent, type ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, auth } from "../lib/api";
import { Button, ErrorBox, Field } from "../components/ui";

function Shell({ title, subtitle, children }: { title: string; subtitle?: string; children: ReactNode }) {
  return (
    <div className="grid min-h-screen lg:grid-cols-2">
      <div className="relative hidden flex-col justify-between overflow-hidden bg-ink-950 p-10 text-white lg:flex">
        <div className="flex items-center gap-3">
          <img src="/favicon.svg" className="h-10 w-10" alt="" />
          <div>
            <div className="text-lg font-semibold">RoadOS</div>
            <div className="text-xs uppercase tracking-widest text-slate-400">Intelligent Freight, Fleet &amp; Roadside Operations</div>
          </div>
        </div>
        <div className="max-w-md">
          <h2 className="text-3xl font-semibold leading-tight">One operating system for every load, truck and roadside job.</h2>
          <p className="mt-4 text-slate-400">Book freight, dispatch trucks, track trips, recover from breakdowns and invoice — on one platform built for Pakistan's freight corridors.</p>
          <ul className="mt-8 space-y-2 text-sm text-slate-300">
            <li>· Freight marketplace with comparable quotations</li>
            <li>· Dispatch with double-booking protection and explainable matching</li>
            <li>· Live control tower, deviation and delay alerts</li>
            <li>· Roadside assistance with verified providers</li>
          </ul>
        </div>
        <div className="text-xs text-slate-500">Demo deployment · simulated GPS and payments are labelled as such.</div>
      </div>
      <div className="flex items-center justify-center p-6">
        <div className="w-full max-w-sm">
          <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
          {subtitle && <p className="mt-1 text-sm text-slate-500">{subtitle}</p>}
          <div className="mt-6">{children}</div>
        </div>
      </div>
    </div>
  );
}

function storeTokens(j: any) {
  auth.set({ access: j.access_token, refresh: j.refresh_token, orgId: null });
}

export function Login() {
  const nav = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const m = useMutation({
    mutationFn: () => api("/auth/login", { method: "POST", body: { email, password }, auth: false }),
    onSuccess: (j) => { storeTokens(j); nav("/"); },
  });
  const submit = (e: FormEvent) => { e.preventDefault(); m.mutate(); };
  return (
    <Shell title="Sign in" subtitle="Welcome back to RoadOS">
      <form onSubmit={submit} className="space-y-4">
        <Field label="E-mail"><input className="input" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required /></Field>
        <Field label="Password"><input className="input" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required /></Field>
        <ErrorBox error={m.error} />
        <Button type="submit" className="w-full" loading={m.isPending}>Sign in</Button>
      </form>
      <div className="mt-6 flex justify-between text-sm">
        <Link to="/register" className="text-brand-700 hover:underline">Create an account</Link>
        <Link to="/forgot-password" className="text-slate-500 hover:underline">Forgot password?</Link>
      </div>
      <details className="mt-8 rounded-md border border-dashed border-slate-300 p-3 text-xs text-slate-500">
        <summary className="cursor-pointer font-medium">Demo accounts (seeded data)</summary>
        <p className="mt-2">Password for all: <code>RoadOS-Demo-2026!</code></p>
        <ul className="mt-1 space-y-0.5">
          {["admin@roados.demo", "owner@indus.roados.demo", "dispatcher@indus.roados.demo", "driver1@indus.roados.demo", "logistics@blue.roados.demo", "ops@highway-rescue-karachi.roados.demo"].map((e) => (
            <li key={e}><button type="button" className="hover:text-brand-700" onClick={() => { setEmail(e); setPassword("RoadOS-Demo-2026!"); }}>{e}</button></li>
          ))}
        </ul>
      </details>
    </Shell>
  );
}

export function Register() {
  const nav = useNavigate();
  const [f, setF] = useState({ full_name: "", email: "", password: "", phone: "", org_name: "", org_type: "SHIPPER", city: "Karachi", reg: "" });
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  const m = useMutation({
    mutationFn: () => api("/auth/register", { method: "POST", auth: false, body: {
      full_name: f.full_name, email: f.email, password: f.password, phone: f.phone || null,
      organization: { name: f.org_name, type: f.org_type, city: f.city, registration_number: f.reg || null } } }),
    onSuccess: (j) => { storeTokens(j); nav("/"); },
  });
  return (
    <Shell title="Create your RoadOS account" subtitle="Your organisation is reviewed by a RoadOS administrator before it can transact.">
      <form onSubmit={(e) => { e.preventDefault(); m.mutate(); }} className="space-y-3">
        <Field label="I am a">
          <select className="input" value={f.org_type} onChange={set("org_type")}>
            <option value="SHIPPER">Business that ships goods</option>
            <option value="CARRIER">Trucking company / owner-operator</option>
            <option value="ROADSIDE_PROVIDER">Roadside service provider</option>
          </select>
        </Field>
        <Field label="Organisation name"><input className="input" value={f.org_name} onChange={set("org_name")} required /></Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="City"><input className="input" value={f.city} onChange={set("city")} required /></Field>
          <Field label="NTN / SECP no."><input className="input" value={f.reg} onChange={set("reg")} /></Field>
        </div>
        <Field label="Your name"><input className="input" value={f.full_name} onChange={set("full_name")} required /></Field>
        <Field label="E-mail"><input className="input" type="email" value={f.email} onChange={set("email")} required /></Field>
        <Field label="Password" hint="At least 10 characters mixing upper/lower case, digits or symbols"><input className="input" type="password" value={f.password} onChange={set("password")} required /></Field>
        <ErrorBox error={m.error} />
        <Button type="submit" className="w-full" loading={m.isPending}>Create account</Button>
      </form>
      <p className="mt-6 text-sm">Already registered? <Link to="/login" className="text-brand-700 hover:underline">Sign in</Link></p>
    </Shell>
  );
}

export function ForgotPassword() {
  const [email, setEmail] = useState("");
  const m = useMutation({ mutationFn: () => api("/auth/password-reset/request", { method: "POST", body: { email }, auth: false }) });
  return (
    <Shell title="Reset your password">
      {m.isSuccess ? <p className="text-sm text-slate-600">If an account exists for {email}, a reset link is on its way. The link is valid for 30 minutes.</p> : (
        <form onSubmit={(e) => { e.preventDefault(); m.mutate(); }} className="space-y-4">
          <Field label="E-mail"><input className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required /></Field>
          <Button type="submit" className="w-full" loading={m.isPending}>Send reset link</Button>
        </form>
      )}
      <p className="mt-6 text-sm"><Link to="/login" className="text-brand-700 hover:underline">Back to sign in</Link></p>
    </Shell>
  );
}

export function ResetPassword() {
  const [sp] = useSearchParams();
  const [pw, setPw] = useState("");
  const m = useMutation({ mutationFn: () => api("/auth/password-reset/confirm", { method: "POST", body: { token: sp.get("token"), new_password: pw }, auth: false }) });
  return (
    <Shell title="Choose a new password">
      {m.isSuccess ? <p className="text-sm">Password updated. All other sessions were signed out. <Link to="/login" className="text-brand-700">Sign in</Link></p> : (
        <form onSubmit={(e) => { e.preventDefault(); m.mutate(); }} className="space-y-4">
          <Field label="New password"><input className="input" type="password" value={pw} onChange={(e) => setPw(e.target.value)} required /></Field>
          <ErrorBox error={m.error} />
          <Button type="submit" className="w-full" loading={m.isPending}>Update password</Button>
        </form>
      )}
    </Shell>
  );
}

export function VerifyEmail() {
  const [sp] = useSearchParams();
  const m = useMutation({ mutationFn: () => api("/auth/verify-email", { method: "POST", body: { token: sp.get("token") }, auth: false }) });
  return (
    <Shell title="Verify e-mail">
      {m.isSuccess ? <p className="text-sm">Your e-mail address is verified. <Link className="text-brand-700" to="/">Continue</Link></p> : (
        <>
          <ErrorBox error={m.error} />
          <Button className="mt-2 w-full" onClick={() => m.mutate()} loading={m.isPending}>Confirm my e-mail address</Button>
        </>
      )}
    </Shell>
  );
}

export function AcceptInvite() {
  const [sp] = useSearchParams();
  const nav = useNavigate();
  const [f, setF] = useState({ full_name: "", password: "" });
  const m = useMutation({
    mutationFn: () => api("/invitations/accept", { method: "POST", body: { token: sp.get("token"), ...f } }),
    onSuccess: (j) => { storeTokens(j); nav("/"); },
  });
  return (
    <Shell title="Join your team on RoadOS" subtitle="Already have an account? Sign in first, then open the invitation link again.">
      <form onSubmit={(e) => { e.preventDefault(); m.mutate(); }} className="space-y-4">
        <Field label="Your name"><input className="input" value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></Field>
        <Field label="Password"><input className="input" type="password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></Field>
        <ErrorBox error={m.error} />
        <Button type="submit" className="w-full" loading={m.isPending}>Accept invitation</Button>
      </form>
    </Shell>
  );
}
