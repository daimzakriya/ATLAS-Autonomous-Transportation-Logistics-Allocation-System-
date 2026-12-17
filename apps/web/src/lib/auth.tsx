import { createContext, useContext, useEffect, useSyncExternalStore, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, auth } from "./api";

export type Membership = { org_id: string; org_name: string; org_type: string; org_status: string; roles: string[]; is_demo: boolean };
export type Me = {
  user: { id: string; email: string; full_name: string; email_verified_at: string | null };
  memberships: Membership[];
  active_org_id: string | null;
  active_org_type: string | null;
  roles: string[];
  permissions: string[];
};

type Ctx = { me: Me | undefined; loading: boolean; error: unknown; retry: () => void; can: (p: string) => boolean; org: Membership | undefined; switchOrg: (id: string) => void; logout: () => void };
const AuthCtx = createContext<Ctx>(null as any);

export function useSession() {
  return useSyncExternalStore(auth.subscribe, auth.get);
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const session = useSession();
  const qc = useQueryClient();
  // Retry transient failures (network, 5xx, 429) a few times; a 401 signs the user out via the API client.
  const q = useQuery({
    queryKey: ["me", session?.orgId, !!session], queryFn: () => api<Me>("/auth/me"), enabled: !!session,
    retry: (n, e: any) => e?.status !== 401 && e?.status !== 403 && n < 3,
    retryDelay: (n, e: any) => (e?.status === 429 ? 15000 : 1000 * 2 ** n),
  });
  useEffect(() => {
    if (q.data && session && !session.orgId && q.data.active_org_id) auth.setOrg(q.data.active_org_id);
  }, [q.data, session]);
  const value: Ctx = {
    me: session ? q.data : undefined,
    loading: !!session && q.isLoading,
    error: session ? q.error : null,
    retry: () => void q.refetch(),
    can: (p) => !!q.data?.permissions.includes(p),
    org: q.data?.memberships.find((m) => m.org_id === q.data?.active_org_id),
    switchOrg: (id) => {
      auth.setOrg(id);
      qc.clear();
    },
    logout: () => {
      api("/auth/logout", { method: "POST", body: {} }).catch(() => undefined);
      auth.set(null);
      qc.clear();
    },
  };
  return <AuthCtx.Provider value={value}>{children}</AuthCtx.Provider>;
}

export const useAuth = () => useContext(AuthCtx);
