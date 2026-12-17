/** API client: bearer token + active organisation header, transparent refresh-token rotation, typed errors. */
export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public details: any = {}, public correlationId?: string) {
    super(message);
  }
}

const KEY = "roados.session";
type Session = { access: string; refresh: string; orgId: string | null };

let session: Session | null = (() => {
  try {
    return JSON.parse(localStorage.getItem(KEY) || "null");
  } catch {
    return null;
  }
})();
const listeners = new Set<() => void>();

export const auth = {
  get: () => session,
  set(s: Session | null) {
    session = s;
    if (s) localStorage.setItem(KEY, JSON.stringify(s));
    else localStorage.removeItem(KEY);
    listeners.forEach((l) => l());
  },
  setOrg(orgId: string) {
    if (session) auth.set({ ...session, orgId });
  },
  subscribe(l: () => void) {
    listeners.add(l);
    return () => listeners.delete(l);
  },
};

// Keep tabs in step: when another tab rotates the tokens (or signs out), adopt its session.
if (typeof window !== "undefined") {
  window.addEventListener("storage", (e) => {
    if (e.key !== KEY) return;
    try {
      session = JSON.parse(e.newValue || "null");
    } catch {
      session = null;
    }
    listeners.forEach((l) => l());
  });
}

function stored(): Session | null {
  try {
    return JSON.parse(localStorage.getItem(KEY) || "null");
  } catch {
    return null;
  }
}

let refreshing: Promise<boolean> | null = null;
/** Rotate the refresh token. Serialised across tabs with the Web Locks API: refresh tokens are single-use and reusing
 *  a rotated one revokes the whole session family, so two tabs refreshing at once would sign the user out. A tab that
 *  waited for the lock first checks whether another tab already rotated, and adopts that session instead. */
async function refresh(): Promise<boolean> {
  if (!session?.refresh) return false;
  const mine = session.refresh;
  const doRefresh = async (): Promise<boolean> => {
    const latest = stored();
    if (latest?.refresh && latest.refresh !== mine) {
      session = latest;
      return true;
    }
    const r = await fetch("/api/v1/auth/refresh", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: mine }),
    });
    if (!r.ok) return false;
    const j = await r.json();
    auth.set({ access: j.access_token, refresh: j.refresh_token, orgId: session?.orgId ?? null });
    return true;
  };
  refreshing ??= (navigator.locks ? navigator.locks.request("roados-token-refresh", doRefresh) : doRefresh())
    .catch(() => false)
    .finally(() => setTimeout(() => (refreshing = null), 0));
  return refreshing;
}

type Opts = { method?: string; body?: unknown; params?: Record<string, any>; form?: FormData; headers?: Record<string, string>; auth?: boolean };

export async function api<T = any>(path: string, opts: Opts = {}, retried = false): Promise<T> {
  const url = new URL(path.startsWith("/api") ? path : `/api/v1${path}`, location.origin);
  for (const [k, v] of Object.entries(opts.params ?? {})) {
    if (v === undefined || v === null || v === "") continue;
    if (Array.isArray(v)) v.forEach((x) => url.searchParams.append(k, String(x)));
    else url.searchParams.set(k, String(v));
  }
  const headers: Record<string, string> = { ...(opts.headers ?? {}) };
  if (opts.auth !== false && session?.access) headers.Authorization = `Bearer ${session.access}`;
  if (opts.auth !== false && session?.orgId) headers["X-Org-Id"] = session.orgId;
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  const res = await fetch(url, { method: opts.method ?? (body ? "POST" : "GET"), headers, body });
  if (res.status === 401 && !retried && opts.auth !== false) {
    const j = await res.clone().json().catch(() => ({}));
    if (j?.error?.code === "TOKEN_EXPIRED" && (await refresh())) return api<T>(path, opts, true);
    if (["TOKEN_EXPIRED", "SESSION_REVOKED", "TOKEN_INVALID", "REFRESH_REUSED"].includes(j?.error?.code)) auth.set(null);
  }
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) {
    const e = data?.error ?? {};
    throw new ApiError(res.status, e.code ?? "HTTP_ERROR", e.message ?? res.statusText, e.details, data?.correlation_id);
  }
  return data as T;
}

export const get = <T = any>(p: string, params?: Record<string, any>) => api<T>(p, { params });
export const post = <T = any>(p: string, body?: unknown, headers?: Record<string, string>) => api<T>(p, { method: "POST", body: body ?? {}, headers });
export const put = <T = any>(p: string, body?: unknown) => api<T>(p, { method: "PUT", body });
export const patch = <T = any>(p: string, body?: unknown) => api<T>(p, { method: "PATCH", body });
export const del = <T = any>(p: string) => api<T>(p, { method: "DELETE" });
export const newKey = () => (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`);
