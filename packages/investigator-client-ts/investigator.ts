// Minimal forwarder: Next.js -> Incident Investigator ingest API.
// ponytail: no batching/retry yet; add queue (e.g. BullMQ) when volume grows.
//
// Usage in a route handler or middleware:
//   import { reportError, reportLatency } from "./investigator";
//   try { ... } catch (e) { await reportError(e); }
//   await reportLatency(route, ms, statusClass);
//
// Ingest auth (optional, default off): when the API runs with INGEST_API_KEY
// configured, set INGEST_API_KEY (or INVESTIGATOR_INGEST_KEY) in the app
// environment and it is sent as the X-Ingest-Key header.

const BASE_URL = (
  process.env.INVESTIGATOR_API_URL ?? "http://localhost:8000"
).replace(/\/+$/, "");
const ENABLED = (process.env.INVESTIGATOR_ENABLED ?? "1") === "1";
const SERVICE = process.env.INVESTIGATOR_SERVICE ?? "web";
const ENVIRONMENT = process.env.INVESTIGATOR_ENV ?? "prod";
const TIMEOUT_MS = Number(process.env.INVESTIGATOR_TIMEOUT_MS ?? 5000);
const INGEST_KEY =
  process.env.INGEST_API_KEY ?? process.env.INVESTIGATOR_INGEST_KEY ?? "";

async function post(path: string, payload: unknown): Promise<void> {
  if (!ENABLED) return;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    await fetch(`${BASE_URL}${path}`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(INGEST_KEY ? { "X-Ingest-Key": INGEST_KEY } : {}),
      },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
  } catch {
    // best-effort: never break the app because observability failed
  } finally {
    clearTimeout(timer);
  }
}

export async function reportError(
  err: unknown,
  opts: { route?: string; statusClass?: string } = {},
): Promise<void> {
  const message = err instanceof Error ? err.message : String(err);
  const attributes: Record<string, unknown> = {};
  if (opts.route) attributes.route = opts.route;
  if (opts.statusClass) attributes.status_class = opts.statusClass;
  await post("/api/v1/telemetry/logs", {
    events: [
      {
        service_name: SERVICE,
        environment: ENVIRONMENT,
        occurred_at: new Date().toISOString(),
        severity: "error",
        message: message.slice(0, 8000),
        attributes,
      },
    ],
  });
}

export async function reportLatency(
  route: string,
  durationMs: number,
  statusClass = "2xx",
): Promise<void> {
  const now = new Date().toISOString();
  await post("/api/v1/telemetry/metrics", {
    points: [
      {
        service_name: SERVICE,
        environment: ENVIRONMENT,
        metric_name: "http_request_duration_ms",
        value: durationMs,
        unit: "ms",
        recorded_at: now,
        labels: { route },
      },
      {
        service_name: SERVICE,
        environment: ENVIRONMENT,
        metric_name: "http_requests_total",
        value: 1,
        unit: "count",
        recorded_at: now,
        labels: { route, method: "GET", status_class: statusClass },
      },
    ],
  });
}

export async function reportDeployment(version: string): Promise<void> {
  await post("/api/v1/deployments", {
    service_name: SERVICE,
    environment: ENVIRONMENT,
    version,
    deployed_at: new Date().toISOString(),
    metadata: {},
  });
}
