import type { components } from "../types/api";

export type IncidentOut = components["schemas"]["IncidentOut"];
export type IncidentDetailOut = components["schemas"]["IncidentDetailOut"];
export type IncidentListResponse = components["schemas"]["IncidentListResponse"];
export type IncidentStatus = components["schemas"]["IncidentStatus"];
export type Severity = components["schemas"]["Severity"];
export type ServiceOut = components["schemas"]["ServiceOut"];
export type SmokeServiceStatus = components["schemas"]["SmokeServiceStatus"];
export type InvestigationCreateOut =
  components["schemas"]["InvestigationCreateOut"];
export type InvestigationDetailOut =
  components["schemas"]["InvestigationDetailOut"];
export type InvestigationHypothesisDetail =
  components["schemas"]["InvestigationHypothesisDetail"];
export type InvestigationEvidenceOut =
  components["schemas"]["InvestigationEvidenceOut"];
export type InvestigationListResponse =
  components["schemas"]["InvestigationListResponse"];
export type InvestigationOut = components["schemas"]["InvestigationOut"];
export type InvestigationStatus =
  components["schemas"]["InvestigationStatus"];

/**
 * Base URL for API calls. Empty by default so the browser talks to the same
 * origin: the Vite dev server proxies `/api`, and the production web image
 * ships an nginx config that proxies `/api/` to the `api` service.
 */
const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? "").replace(
  /\/+$/,
  "",
);

const DEFAULT_TIMEOUT_MS = 15_000;

type ErrorEnvelope = {
  error?: {
    code?: string;
    message?: string;
    request_id?: string;
  };
};

type ErrorInit = {
  code: string;
  status: number;
  requestId?: string | null;
};

/** Error surfaced by the API with the backend's error envelope parsed. */
export class ApiError extends Error {
  readonly code: string;
  readonly status: number;
  readonly requestId: string | null;

  constructor(message: string, init: ErrorInit) {
    super(message);
    this.name = "ApiError";
    this.code = init.code;
    this.status = init.status;
    this.requestId = init.requestId ?? null;
  }
}

/** Human-readable message for an error thrown by the API client or fetch. */
export function describeError(error: unknown): string {
  if (error instanceof ApiError) {
    return `${error.code}: ${error.message}`;
  }
  if (error instanceof Error) {
    return error.message;
  }
  return "Unexpected error";
}

export function isAbortError(error: unknown): boolean {
  return (
    (error instanceof DOMException && error.name === "AbortError") ||
    (error instanceof Error && error.name === "AbortError")
  );
}

type RequestOptions = {
  method?: "GET" | "POST" | "PATCH";
  body?: unknown;
  signal?: AbortSignal;
  timeoutMs?: number;
};

async function request<T>(
  path: string,
  { method = "GET", body, signal, timeoutMs = DEFAULT_TIMEOUT_MS }: RequestOptions = {},
): Promise<T> {
  const controller = new AbortController();
  let timedOut = false;

  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  const forwardAbort = () => controller.abort();
  if (signal) {
    if (signal.aborted) {
      controller.abort();
    } else {
      signal.addEventListener("abort", forwardAbort, { once: true });
    }
  }

  try {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      method,
      headers:
        body === undefined
          ? { Accept: "application/json" }
          : { Accept: "application/json", "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: controller.signal,
    });

    const payload: unknown = await response.json().catch(() => null);

    if (!response.ok) {
      if (response.status === 401) window.location.assign("/login");
      const envelope = (payload as ErrorEnvelope | null)?.error;
      throw new ApiError(
        envelope?.message ?? `Request failed with status ${response.status}`,
        {
          code: envelope?.code ?? `HTTP_${response.status}`,
          status: response.status,
          requestId: envelope?.request_id ?? null,
        },
      );
    }

    return payload as T;
  } catch (error) {
    if (timedOut && isAbortError(error)) {
      throw new ApiError("The API did not respond in time", {
        code: "REQUEST_TIMEOUT",
        status: 0,
      });
    }
    throw error;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", forwardAbort);
  }
}

function query(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") {
      search.set(key, String(value));
    }
  }
  const encoded = search.toString();
  return encoded ? `?${encoded}` : "";
}

export type IncidentQuery = {
  status?: IncidentStatus | "";
  severity?: Severity | "";
  serviceId?: string;
  limit?: number;
  offset?: number;
};

export function listIncidents(
  params: IncidentQuery = {},
  signal?: AbortSignal,
): Promise<IncidentListResponse> {
  return request<IncidentListResponse>(
    `/api/v1/incidents${query({
      status: params.status,
      severity: params.severity,
      service_id: params.serviceId,
      limit: params.limit,
      offset: params.offset,
    })}`,
    { signal },
  );
}

export function getIncident(
  incidentId: string,
  signal?: AbortSignal,
): Promise<IncidentDetailOut> {
  return request<IncidentDetailOut>(
    `/api/v1/incidents/${encodeURIComponent(incidentId)}`,
    { signal },
  );
}

export function listServices(signal?: AbortSignal): Promise<ServiceOut[]> {
  return request<ServiceOut[]>("/api/v1/services", { signal });
}

export function getSmokeStatus(signal?: AbortSignal): Promise<SmokeServiceStatus[]> {
  return request<SmokeServiceStatus[]>("/api/v1/smoke/status", { signal });
}

export function runSmokeCheck(service: SmokeServiceStatus): Promise<SmokeServiceStatus> {
  return request<SmokeServiceStatus>("/api/v1/smoke/run", {
    method: "POST",
    body: { service_name: service.name, environment: service.environment },
  });
}

export function acknowledgeIncident(
  incidentId: string,
  signal?: AbortSignal,
): Promise<IncidentDetailOut> {
  return request<IncidentDetailOut>(
    `/api/v1/incidents/${encodeURIComponent(incidentId)}/acknowledge`,
    { method: "PATCH", signal },
  );
}

export function resolveIncident(
  incidentId: string,
  note?: string,
  signal?: AbortSignal,
): Promise<IncidentDetailOut> {
  return request<IncidentDetailOut>(
    `/api/v1/incidents/${encodeURIComponent(incidentId)}/resolve`,
    {
      method: "PATCH",
      signal,
      body: { actor: "web", note: note ?? null },
    },
  );
}

export function startInvestigation(
  incidentId: string,
  signal?: AbortSignal,
): Promise<InvestigationCreateOut> {
  return request<InvestigationCreateOut>(
    `/api/v1/incidents/${encodeURIComponent(incidentId)}/investigations`,
    { method: "POST", signal },
  );
}

export function listIncidentInvestigations(
  incidentId: string,
  signal?: AbortSignal,
): Promise<InvestigationListResponse> {
  return request<InvestigationListResponse>(
    `/api/v1/incidents/${encodeURIComponent(incidentId)}/investigations`,
    { signal },
  );
}

export function getInvestigation(
  investigationId: string,
  signal?: AbortSignal,
): Promise<InvestigationDetailOut> {
  return request<InvestigationDetailOut>(
    `/api/v1/investigations/${encodeURIComponent(investigationId)}`,
    { signal },
  );
}
