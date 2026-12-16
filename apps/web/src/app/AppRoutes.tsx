import { Link, Navigate, Outlet, Route, Routes } from "react-router-dom";

import { Layout } from "../components/Layout";
import { LoginPage } from "../features/LoginPage";
import { SmokePage } from "../features/SmokePage";
import { IncidentDetailPage } from "../features/incidents/IncidentDetailPage";
import { IncidentListPage } from "../features/incidents/IncidentListPage";

function NotFoundPage() {
  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900/60 p-10 text-center">
      <h1 className="text-xl font-semibold">Page not found</h1>
      <p className="mt-2 text-sm text-slate-400">
        The page you requested does not exist.
      </p>
      <Link
        to="/incidents"
        className="mt-6 inline-block rounded-md bg-sky-600 px-4 py-2 text-sm font-medium text-white hover:bg-sky-500"
      >
        Back to incidents
      </Link>
    </section>
  );
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<Layout><Outlet /></Layout>}>
        <Route path="/" element={<Navigate to="/incidents" replace />} />
        <Route path="/incidents" element={<IncidentListPage />} />
        <Route path="/monitoring" element={<SmokePage />} />
        <Route path="/incidents/:id" element={<IncidentDetailPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
