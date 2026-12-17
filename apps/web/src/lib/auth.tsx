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

type Ctx = { me: Me | undefined; loading: boolean; can: (p: string) => boolean; org: Membership | undefined; switchOrg: (id: string) => void; logout: () => void };
const AuthCtx = createContext<Ctx>(null as any);

export function useSession() {
  return useSyncExternalStore(auth.subscribe, auth.get);
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const session = useSession();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["me", session?.orgId, !!session], queryFn: () => api<Me>("/auth/me"), enabled: !!session, retry: false });
  useEffect(() => {
    if (q.data && session && !session.orgId && q.data.active_org_id) auth.setOrg(q.data.active_org_id);
  }, [q.data, session]);
  const value: Ctx = {
    me: session ? q.data : undefined,
    loading: !!session && q.isLoading,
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
