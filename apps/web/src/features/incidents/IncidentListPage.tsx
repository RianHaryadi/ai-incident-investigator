import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { IncidentStatusBadge, SeverityBadge } from "../../components/badges";
import {
  describeError,
  isAbortError,
  listIncidents,
  listServices,
  type IncidentListResponse,
  type IncidentStatus,
  type Severity,
  type ServiceOut,
} from "../../lib/api";
import { formatDateTime } from "../../lib/format";

const STATUS_OPTIONS: IncidentStatus[] = [
  "open",
  "investigating",
  "resolved",
  "closed",
];

const SEVERITY_OPTIONS: Severity[] = [
  "debug",
  "info",
  "warning",
  "error",
  "critical",
];

const PAGE_SIZES = [10, 20, 50];

export function IncidentListPage() {
  const [status, setStatus] = useState<IncidentStatus | "">("");
  const [severity, setSeverity] = useState<Severity | "">("");
  const [serviceId, setServiceId] = useState("");
  const [limit, setLimit] = useState(20);
  const [offset, setOffset] = useState(0);
  const [refreshKey, setRefreshKey] = useState(0);

  const [data, setData] = useState<IncidentListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [services, setServices] = useState<ServiceOut[]>([]);

  useEffect(() => {
    const timer = window.setInterval(() => setRefreshKey((key) => key + 1), 15_000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    listServices(controller.signal)
      .then((items) => {
        setServices(Array.isArray(items) ? items : []);
      })
      .catch(() => {
        // The service filter is a convenience; a failure must not block the
        // incident list.
        setServices([]);
      });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    setLoading(true);
    setError(null);

    listIncidents(
      {
        status,
        severity,
        serviceId: serviceId || undefined,
        limit,
        offset,
      },
      controller.signal,
    )
      .then((response) => {
        if (!active) {
          return;
        }
        setData(response);
        setLoading(false);
      })
      .catch((cause: unknown) => {
        if (!active || isAbortError(cause)) {
          return;
        }
        setError(describeError(cause));
        setLoading(false);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [status, severity, serviceId, limit, offset, refreshKey]);

  const total = data?.total ?? 0;
  const pageStart = data && data.items.length > 0 ? data.offset + 1 : 0;
  const pageEnd = data ? Math.min(data.offset + data.items.length, total) : 0;
  const hasPrevious = offset > 0;
  const hasNext = data ? data.offset + data.limit < data.total : false;

  function updateFilter<T>(setter: (value: T) => void) {
    return (value: T) => {
      setter(value);
      setOffset(0);
    };
  }

  return (
    <div className="space-y-6">
      <header>
        <p className="text-xs font-medium uppercase tracking-[0.3em] text-slate-500">
          Detection
        </p>
        <div className="mt-2 flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">Incidents</h1>
            <p className="mt-1 max-w-2xl text-sm text-slate-400">
              Incidents raised by deterministic detection rules, with correlated
              evidence and optional AI investigation.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setRefreshKey((key) => key + 1)}
            className="rounded-md border border-slate-700 bg-slate-900 px-3 py-2 text-sm font-medium text-slate-200 hover:bg-slate-800"
          >
            Refresh
          </button>
        </div>
      </header>

      <form
        aria-label="Incident filters"
        className="grid gap-4 rounded-xl border border-slate-800 bg-slate-900/50 p-4 sm:grid-cols-2 lg:grid-cols-4"
        onSubmit={(event) => event.preventDefault()}
      >
        <div>
          <label
            htmlFor="filter-status"
            className="block text-xs font-medium uppercase tracking-wide text-slate-400"
          >
            Status
          </label>
          <select
            id="filter-status"
            value={status}
            onChange={(event) =>
              updateFilter<IncidentStatus | "">(setStatus)(
                event.target.value as IncidentStatus | "",
              )
            }
            className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-sky-500 focus:outline-none"
          >
            <option value="">All statuses</option>
            {STATUS_OPTIONS.map((option) => (
              <option key={option} value={option}>
                {option}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label
            htmlFor="filter-severity"
            className="block text-xs font-medium uppercase tracking-wide text-slate-400"
          >
            Severity
          </label>
          <select
            id="filter-severity"
            value={severity}
            onChange={(event) =>
              updateFilter<Severity | "">(setSeverity)(
                event.target.value as Severity | "",
              )
            }
            className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-sky-500 focus:outline-none"
          >
            <option value="">All severities</option>
            {SEVERITY_OPTIONS.map((option) => (
              <option key={option} value={option}>
                {option}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label
            htmlFor="filter-service"
            className="block text-xs font-medium uppercase tracking-wide text-slate-400"
          >
            Service
          </label>
          <select
            id="filter-service"
            value={serviceId}
            onChange={(event) =>
              updateFilter<string>(setServiceId)(event.target.value)
            }
            className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-sky-500 focus:outline-none"
          >
            <option value="">All services</option>
            {services.map((service) => (
              <option key={service.id} value={service.id}>
                {service.name} ({service.environment})
              </option>
            ))}
          </select>
        </div>

        <div>
          <label
            htmlFor="filter-limit"
            className="block text-xs font-medium uppercase tracking-wide text-slate-400"
          >
            Page size
          </label>
          <select
            id="filter-limit"
            value={limit}
            onChange={(event) => {
              setLimit(Number(event.target.value));
              setOffset(0);
            }}
            className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-sky-500 focus:outline-none"
          >
            {PAGE_SIZES.map((size) => (
              <option key={size} value={size}>
                {size}
              </option>
            ))}
          </select>
        </div>
      </form>

      <div aria-live="polite" role="status" className="min-h-5 text-sm">
        {loading && !data ? (
          <p className="text-slate-400">Loading incidents…</p>
        ) : null}
        {error ? (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-red-900 bg-red-950/40 px-4 py-3 text-red-200"
          >
            <span>Could not load incidents. {error}</span>
            <button
              type="button"
              onClick={() => setRefreshKey((key) => key + 1)}
              className="rounded-md border border-red-700 bg-red-900/40 px-3 py-1.5 text-sm font-medium text-red-100 hover:bg-red-900/70"
            >
              Retry
            </button>
          </div>
        ) : null}
      </div>

      {!loading && !error && data && data.items.length === 0 ? (
        <section className="rounded-xl border border-dashed border-slate-700 bg-slate-900/40 p-10 text-center">
          <h2 className="text-lg font-medium">No incidents found</h2>
          <p className="mt-2 text-sm text-slate-400">
            No incidents match the current filters. Try a wider time range or
            clear the filters.
          </p>
        </section>
      ) : null}

      {data && data.items.length > 0 ? (
        <div
          className={`overflow-x-auto rounded-xl border border-slate-800 bg-slate-900/40 ${
            loading ? "opacity-60" : ""
          }`}
          aria-busy={loading}
        >
          <table className="min-w-full divide-y divide-slate-800 text-left text-sm">
            <caption className="sr-only">Incident list</caption>
            <thead className="bg-slate-900/80 text-xs uppercase tracking-wide text-slate-400">
              <tr>
                <th scope="col" className="px-4 py-3 font-medium">
                  Incident
                </th>
                <th scope="col" className="px-4 py-3 font-medium">
                  Severity
                </th>
                <th scope="col" className="px-4 py-3 font-medium">
                  Status
                </th>
                <th scope="col" className="px-4 py-3 font-medium">
                  Service
                </th>
                <th scope="col" className="px-4 py-3 font-medium">
                  Started
                </th>
                <th scope="col" className="px-4 py-3 font-medium">
                  Occurrences
                </th>
                <th scope="col" className="px-4 py-3 font-medium">
                  Evidence
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800">
              {data.items.map((incident) => (
                <tr key={incident.id} className="hover:bg-slate-900/60">
                  <td className="px-4 py-3">
                    <Link
                      to={`/incidents/${incident.id}`}
                      className="font-medium text-sky-300 hover:text-sky-200 hover:underline"
                    >
                      {incident.title}
                    </Link>
                    <p className="mt-0.5 text-xs text-slate-500">
                      {incident.rule_id}
                    </p>
                  </td>
                  <td className="px-4 py-3">
                    <SeverityBadge severity={incident.severity} />
                  </td>
                  <td className="px-4 py-3">
                    <IncidentStatusBadge status={incident.status} />
                  </td>
                  <td className="px-4 py-3 text-slate-300">
                    {incident.service.name}
                    <p className="text-xs text-slate-500">
                      {incident.service.environment}
                    </p>
                  </td>
                  <td className="px-4 py-3 text-slate-400">
                    {formatDateTime(incident.started_at)}
                  </td>
                  <td className="px-4 py-3 text-slate-400">
                    {incident.occurrence_count}
                  </td>
                  <td className="px-4 py-3 text-slate-400">
                    {incident.evidence_count}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      <div className="flex flex-wrap items-center justify-between gap-3 text-sm">
        <p className="text-slate-400">
          {total === 0
            ? "No results"
            : `Showing ${pageStart}–${pageEnd} of ${total}`}
        </p>
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={!hasPrevious || loading}
            onClick={() => setOffset((value) => Math.max(0, value - limit))}
            className="rounded-md border border-slate-700 bg-slate-900 px-3 py-1.5 font-medium text-slate-200 hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Previous
          </button>
          <button
            type="button"
            disabled={!hasNext || loading}
            onClick={() => setOffset((value) => value + limit)}
            className="rounded-md border border-slate-700 bg-slate-900 px-3 py-1.5 font-medium text-slate-200 hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Next
          </button>
        </div>
      </div>
    </div>
  );
}
