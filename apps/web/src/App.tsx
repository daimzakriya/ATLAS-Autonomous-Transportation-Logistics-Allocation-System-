import type { ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { AppShell } from "./layouts/AppShell";
import { useAuth, useSession } from "./lib/auth";
import { Loading } from "./components/ui";
import { AcceptInvite, ForgotPassword, Login, Register, ResetPassword, VerifyEmail } from "./pages/Auth";
import { Customers, Disputes, Finance, InvoiceDetail, Settings } from "./pages/Business";
import { ControlTower } from "./pages/ControlTower";
import { Dashboard } from "./pages/Dashboard";
import { Dispatch, TripDetail, Trips } from "./pages/Dispatch";
import { Drivers, Fleet, VehicleDetail } from "./pages/Fleet";
import { IncidentDetail, Incidents, Maintenance } from "./pages/Incidents";
import { FreightRequestDetail, Marketplace } from "./pages/Marketplace";
import { PublicTrack } from "./pages/PublicTrack";
import { CreateShipment, ShipmentDetail, ShipmentList } from "./pages/Shipments";
import { AdminDisputes, AdminOrganizations, AdminProviders, AdminUsers, AuditLogs, SystemHealth } from "./pages/admin/Admin";
import { DriverHome, DriverJob, DriverReport } from "./pages/driver/Driver";
import { ProviderJobs, ProviderProfile } from "./pages/provider/Provider";

function RequireAuth({ children }: { children: ReactNode }) {
  const session = useSession();
  const { me, loading } = useAuth();
  const loc = useLocation();
  if (!session) return <Navigate to="/login" replace state={{ from: loc.pathname }} />;
  if (loading || !me) return <Loading text="Loading your workspace…" />;
  const driverOnly = me.permissions.includes("trips:drive") && !me.permissions.includes("dispatch:read");
  if (driverOnly && !loc.pathname.startsWith("/driver")) return <Navigate to="/driver" replace />;
  return <>{children}</>;
}

export default function App() {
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
