import { lazy, Suspense, type ComponentType, type ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { AppShell } from "./layouts/AppShell";
import { useAuth, useSession } from "./lib/auth";
import { Loading } from "./components/ui";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { AcceptInvite, ForgotPassword, Login, Register, ResetPassword, VerifyEmail } from "./pages/Auth";

/** Route-level code splitting: each page module (and MapLibre, only on pages with a map) loads on first visit. */
function page<M extends Record<string, unknown>>(load: () => Promise<M>, name: keyof M & string) {
  return lazy(() => load().then((m) => ({ default: m[name] as ComponentType })));
}
const business = () => import("./pages/Business");
const dispatch = () => import("./pages/Dispatch");
const fleet = () => import("./pages/Fleet");
const incidents = () => import("./pages/Incidents");
const marketplace = () => import("./pages/Marketplace");
const shipments = () => import("./pages/Shipments");
const admin = () => import("./pages/admin/Admin");
const driver = () => import("./pages/driver/Driver");
const provider = () => import("./pages/provider/Provider");
const Customers = page(business, "Customers"), Disputes = page(business, "Disputes"), Finance = page(business, "Finance");
const InvoiceDetail = page(business, "InvoiceDetail"), Settings = page(business, "Settings");
const ControlTower = page(() => import("./pages/ControlTower"), "ControlTower");
const Dashboard = page(() => import("./pages/Dashboard"), "Dashboard");
const Dispatch = page(dispatch, "Dispatch"), TripDetail = page(dispatch, "TripDetail"), Trips = page(dispatch, "Trips");
const Drivers = page(fleet, "Drivers"), Fleet = page(fleet, "Fleet"), VehicleDetail = page(fleet, "VehicleDetail");
const IncidentDetail = page(incidents, "IncidentDetail"), Incidents = page(incidents, "Incidents");
const Maintenance = page(incidents, "Maintenance");
const FreightRequestDetail = page(marketplace, "FreightRequestDetail"), Marketplace = page(marketplace, "Marketplace");
const PublicTrack = page(() => import("./pages/PublicTrack"), "PublicTrack");
const CreateShipment = page(shipments, "CreateShipment"), ShipmentDetail = page(shipments, "ShipmentDetail");
const ShipmentList = page(shipments, "ShipmentList");
const AdminDisputes = page(admin, "AdminDisputes"), AdminOrganizations = page(admin, "AdminOrganizations");
const AdminProviders = page(admin, "AdminProviders"), AdminUsers = page(admin, "AdminUsers");
const AuditLogs = page(admin, "AuditLogs"), SystemHealth = page(admin, "SystemHealth");
const DriverHome = page(driver, "DriverHome"), DriverJob = page(driver, "DriverJob"), DriverReport = page(driver, "DriverReport");
const ProviderJobs = page(provider, "ProviderJobs"), ProviderProfile = page(provider, "ProviderProfile");

function RequireAuth({ children }: { children: ReactNode }) {
  const session = useSession();
  const { me, loading, error, retry, logout } = useAuth();
  const loc = useLocation();
  if (!session) return <Navigate to="/login" replace state={{ from: loc.pathname }} />;
  if (error && !me) {
    const e = error as { status?: number; message?: string };
    return (
      <div role="alert" className="mx-auto mt-24 max-w-sm rounded-xl border bg-white p-6 text-center shadow-sm">
        <h2 className="font-semibold">Couldn't load your workspace</h2>
        <p className="mt-2 text-sm text-slate-600">
          {e.status === 429 ? "Too many requests from this network right now. Wait a minute and try again." : e.message || "RoadOS isn't reachable."}
        </p>
        <div className="mt-4 flex justify-center gap-2">
          <button className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white" onClick={retry}>Try again</button>
          <button className="rounded-lg border px-4 py-2 text-sm" onClick={logout}>Sign out</button>
        </div>
      </div>
    );
  }
  if (loading || !me) return <Loading text="Loading your workspace…" />;
  const driverOnly = me.permissions.includes("trips:drive") && !me.permissions.includes("dispatch:read");
  if (driverOnly && !loc.pathname.startsWith("/driver")) return <Navigate to="/driver" replace />;
  return <>{children}</>;
}

export default function App() {
  return (
    <ErrorBoundary>
      <Suspense fallback={<Loading />}>
        <AppRoutes />
      </Suspense>
    </ErrorBoundary>
  );
}

function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />
      <Route path="/forgot-password" element={<ForgotPassword />} />
      <Route path="/reset-password" element={<ResetPassword />} />
      <Route path="/verify-email" element={<VerifyEmail />} />
      <Route path="/accept-invite" element={<AcceptInvite />} />
      <Route path="/track/:token" element={<PublicTrack />} />
      <Route path="/driver" element={<RequireAuth><DriverHome /></RequireAuth>} />
      <Route path="/driver/jobs/:id" element={<RequireAuth><DriverJob /></RequireAuth>} />
      <Route path="/driver/report" element={<RequireAuth><DriverReport /></RequireAuth>} />
      <Route element={<RequireAuth><AppShell /></RequireAuth>}>
        <Route index element={<Dashboard />} />
        <Route path="control-tower" element={<ControlTower />} />
        <Route path="dispatch" element={<Dispatch />} />
        <Route path="trips" element={<Trips />} />
        <Route path="trips/:id" element={<TripDetail />} />
        <Route path="marketplace" element={<Marketplace />} />
        <Route path="marketplace/:id" element={<FreightRequestDetail />} />
        <Route path="shipments" element={<ShipmentList />} />
        <Route path="shipments/new" element={<CreateShipment />} />
        <Route path="shipments/:id" element={<ShipmentDetail />} />
        <Route path="fleet" element={<Fleet />} />
        <Route path="fleet/:id" element={<VehicleDetail />} />
        <Route path="drivers" element={<Drivers />} />
        <Route path="incidents" element={<Incidents />} />
        <Route path="incidents/:id" element={<IncidentDetail />} />
        <Route path="maintenance" element={<Maintenance />} />
        <Route path="customers" element={<Customers />} />
        <Route path="finance" element={<Finance />} />
        <Route path="finance/invoices/:id" element={<InvoiceDetail />} />
        <Route path="disputes" element={<Disputes />} />
        <Route path="settings" element={<Settings />} />
        <Route path="provider/jobs" element={<ProviderJobs />} />
        <Route path="provider/profile" element={<ProviderProfile />} />
        <Route path="admin/organizations" element={<AdminOrganizations />} />
        <Route path="admin/users" element={<AdminUsers />} />
        <Route path="admin/providers" element={<AdminProviders />} />
        <Route path="admin/disputes" element={<AdminDisputes />} />
        <Route path="admin/audit" element={<AuditLogs />} />
        <Route path="admin/health" element={<SystemHealth />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
