import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { describeError, getSmokeStatus, isAbortError, runSmokeCheck, type SmokeServiceStatus } from "../lib/api";
import { formatDateTime } from "../lib/format";

export function SmokePage() {
  const [services, setServices] = useState<SmokeServiceStatus[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [running, setRunning] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    const load = () => getSmokeStatus(controller.signal)
      .then((items) => { if (active) { setServices(items); setError(null); } })
      .catch((cause: unknown) => { if (active && !isAbortError(cause)) setError(describeError(cause)); });
    void load();
    const timer = window.setInterval(load, 15_000);
    return () => { active = false; controller.abort(); window.clearInterval(timer); };
  }, []);

  async function check(service: SmokeServiceStatus) {
    setRunning(`${service.name}/${service.environment}`);
    setError(null);
    try {
      const result = await runSmokeCheck(service);
      setServices((current) => current?.map((item) => item.name === result.name && item.environment === result.environment ? result : item) ?? [result]);
    } catch (cause) {
      setError(describeError(cause));
    } finally {
      setRunning(null);
    }
  }

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight">Monitoring</h1>
        <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-400">
          Availability and page checks. Confirmed failures create incidents; investigations and recovery run automatically.
        </p>
        <Link to="/incidents" className="mt-3 inline-block text-sm text-sky-400 hover:text-sky-300">View incidents</Link>
      </header>
      {error && <p role="alert" className="rounded-lg border border-red-900 bg-red-950/40 p-4 text-sm text-red-200">{error}</p>}
      {services === null && !error && <p role="status" className="text-slate-400">Loading monitoring status…</p>}
      {services?.length === 0 && <p className="text-slate-400">No services registered.</p>}
      {services?.map((service) => {
        const key = `${service.name}/${service.environment}`;
        return (
          <section key={key} className="rounded-xl border border-slate-800 bg-slate-900/50 p-5">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <h2 className="text-lg font-semibold">{service.name}</h2>
                <p className="mt-1 text-sm text-slate-400">{service.environment} · every {service.interval_seconds} seconds</p>
              </div>
              <button type="button" disabled={running !== null} onClick={() => void check(service)}
                className="min-h-11 rounded-lg bg-sky-500 px-4 py-2 text-sm font-semibold text-slate-950 hover:bg-sky-400 disabled:cursor-wait disabled:opacity-60">
                {running === key ? "Checking…" : "Check now"}
              </button>
            </div>
            <ul className="mt-5 divide-y divide-slate-800">
              {service.checks.map((item) => (
                <li key={item.name} className="flex flex-wrap items-start justify-between gap-3 py-4">
                  <div>
                    <p className="font-medium">{item.name} <span className="ml-2 text-sm font-normal text-slate-400">{item.path}</span></p>
                    <p className="mt-1 text-xs text-slate-500">{item.checked_at ? formatDateTime(item.checked_at) : "Not checked yet"}</p>
                    {item.status_code !== null && <p className="mt-1 text-xs text-slate-400">HTTP {item.status_code}{item.duration_ms !== null ? ` · ${item.duration_ms} ms` : ""}</p>}
                    {item.reason && item.passed === false && <p className="mt-1 text-xs text-red-300">{item.reason}</p>}
                  </div>
                  <span className={`rounded-full px-3 py-1 text-xs font-medium ${item.passed === true ? "bg-emerald-950 text-emerald-300" : item.passed === false ? "bg-red-950 text-red-300" : "bg-slate-800 text-slate-300"}`}>
                    {item.passed === true ? "Healthy" : item.passed === false ? "Failing" : "No recent result"}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </div>
  );
}
