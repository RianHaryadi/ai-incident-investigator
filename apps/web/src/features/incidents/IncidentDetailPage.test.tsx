import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { IncidentDetailPage } from "./IncidentDetailPage";
import type {
  IncidentDetailOut,
  InvestigationDetailOut,
  InvestigationHypothesisDetail,
  InvestigationOut,
} from "../../lib/api";

const INCIDENT_ID = "11111111-1111-1111-1111-111111111111";
const INVESTIGATION_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
const EVIDENCE_ID = "22222222-2222-2222-2222-222222222222";

const INCIDENT: IncidentDetailOut = {
  id: INCIDENT_ID,
  title: "DB pool exhaustion on checkout-api",
  severity: "critical",
  status: "open",
  service: { name: "checkout-api", environment: "demo" },
  rule_id: "db_pool_exhaustion",
  started_at: "2026-10-22T23:00:00Z",
  resolved_at: null,
  last_detected_at: "2026-10-22T23:05:00Z",
  occurrence_count: 3,
  evidence_count: 2,
  created_at: "2026-10-22T23:00:00Z",
  updated_at: "2026-10-22T23:05:00Z",
  fingerprint: "checkout-api:demo:db_pool_exhaustion",
};

const HYPOTHESIS: InvestigationHypothesisDetail = {
  id: "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
  rank: 1,
  cause: "Connection pool exhausted after deployment",
  confidence: 0.82,
  rationale: "Pool usage hit the limit while errors spiked.",
  next_checks: ["Check pool size configuration", "Compare deploy time"],
  supporting_evidence_ids: [EVIDENCE_ID],
  contradicting_evidence_ids: [],
};

const COMPLETED: InvestigationOut = {
  id: INVESTIGATION_ID,
  incident_id: INCIDENT_ID,
  status: "completed",
  provider: "mock",
  model: "mock-model",
  prompt_version: "v1",
  summary: "The evidence points to connection pool exhaustion.",
  conclusion: "likely_cause",
  requires_human_review: true,
  error_code: null,
  latency_ms: 123,
  usage: { prompt_tokens: 100, completion_tokens: 50 },
  created_at: "2026-10-22T23:06:00Z",
};

const REPORT: InvestigationDetailOut = {
  ...COMPLETED,
  hypotheses: [HYPOTHESIS],
  evidence: [
    {
      id: EVIDENCE_ID,
      type: "metric",
      summary: "db_pool_used reached 100 of 100 connections",
      timestamp: "2026-10-22T23:02:00Z",
      relevance_reason: "Saturation immediately before the error spike",
    },
    {
      id: "44444444-4444-4444-4444-444444444444",
      type: "log",
      summary: "timeout acquiring connection from pool",
      timestamp: "2026-10-22T23:03:00Z",
      relevance_reason: null,
    },
  ],
};

const RUNNING_INVESTIGATION: InvestigationOut = {
  ...COMPLETED,
  status: "running",
  summary: null,
  conclusion: null,
  requires_human_review: false,
  error_code: null,
  latency_ms: null,
  usage: null,
};

const RUNNING_REPORT: InvestigationDetailOut = {
  ...RUNNING_INVESTIGATION,
  hypotheses: [],
  evidence: REPORT.evidence,
};

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  } as unknown as Response;
}

const fetchMock = vi.fn<
  (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>
>();

function renderDetail() {
  return render(
    <MemoryRouter initialEntries={[`/incidents/${INCIDENT_ID}`]}>
      <Routes>
        <Route path="/incidents/:id" element={<IncidentDetailPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

async function flushTimers() {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(0);
  });
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("IncidentDetailPage", () => {
  it("renders evidence, hypotheses, and citations from the report", async () => {
    fetchMock.mockImplementation((input) => {
      const url = String(input);
      if (url === `/api/v1/incidents/${INCIDENT_ID}`) {
        return Promise.resolve(jsonResponse(INCIDENT));
      }
      if (url === `/api/v1/incidents/${INCIDENT_ID}/investigations`) {
        return Promise.resolve(
          jsonResponse({ items: [COMPLETED], total: 1 }),
        );
      }
      if (url === `/api/v1/investigations/${INVESTIGATION_ID}`) {
        return Promise.resolve(jsonResponse(REPORT));
      }
      throw new Error(`Unexpected request: ${url}`);
    });

    renderDetail();

    expect(
      await screen.findByText("db_pool_used reached 100 of 100 connections"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("timeout acquiring connection from pool"),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", {
        name: /#1 Connection pool exhausted after deployment/,
      }),
    ).toBeInTheDocument();
    expect(screen.getByText("Confidence 82%")).toBeInTheDocument();
    expect(screen.getByText("Human review required")).toBeInTheDocument();
    expect(screen.getByText("Check pool size configuration")).toBeInTheDocument();
    // The summary is intentionally rendered in both the history item and the
    // report, so scope the assertion to the report section.
    const reportSection = screen.getByRole("region", { name: "Report" });
    expect(
      within(reportSection).getByText(
        "The evidence points to connection pool exhaustion.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("likely_cause")).toBeInTheDocument();
    expect(screen.getByText("2 correlated items")).toBeInTheDocument();

    const citation = screen.getByRole("link", {
      name: "Supporting evidence: evidence 22222222",
    });
    expect(citation).toHaveAttribute("href", `#evidence-${EVIDENCE_ID}`);
    fireEvent.click(citation);
    expect(citation).toBeInTheDocument();
  });

  it("posts an investigation, shows running, polls to completed, then stops", async () => {
    let detailCalls = 0;
    const calls: Array<{ url: string; method: string }> = [];

    fetchMock.mockImplementation((input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      calls.push({ url, method });

      if (url === `/api/v1/incidents/${INCIDENT_ID}`) {
        return Promise.resolve(jsonResponse(INCIDENT));
      }
      if (
        url === `/api/v1/incidents/${INCIDENT_ID}/investigations` &&
        method === "POST"
      ) {
        return Promise.resolve(
          jsonResponse(
            { id: INVESTIGATION_ID, status: "queued" },
            202,
          ),
        );
      }
      if (url === `/api/v1/incidents/${INCIDENT_ID}/investigations`) {
        return Promise.resolve(jsonResponse({ items: [], total: 0 }));
      }
      if (url === `/api/v1/investigations/${INVESTIGATION_ID}`) {
        detailCalls += 1;
        return Promise.resolve(
          jsonResponse(detailCalls === 1 ? RUNNING_REPORT : REPORT),
        );
      }
      throw new Error(`Unexpected request: ${method} ${url}`);
    });

    renderDetail();
    await screen.findByRole("heading", { name: INCIDENT.title });

    vi.useFakeTimers();
    fireEvent.click(screen.getByRole("button", { name: "Investigate" }));

    await flushTimers();
    await flushTimers();

    expect(
      calls.some(
        (call) =>
          call.method === "POST" &&
          call.url === `/api/v1/incidents/${INCIDENT_ID}/investigations`,
      ),
    ).toBe(true);
    expect(
      screen.getByText(/Investigation running — polling every 2 seconds/),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Investigating…" })).toBeDisabled();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_000);
    });

    expect(
      screen.getByRole("heading", {
        name: /Connection pool exhausted after deployment/,
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Latest investigation status: completed."),
    ).toBeInTheDocument();

    const callsAtCompletion = fetchMock.mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(6_000);
    });
    expect(fetchMock.mock.calls.length).toBe(callsAtCompletion);
  });

  it("treats a 409 in-progress response as a status, not a fatal error", async () => {
    let historyCalls = 0;

    fetchMock.mockImplementation((input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";

      if (url === `/api/v1/incidents/${INCIDENT_ID}`) {
        return Promise.resolve(jsonResponse(INCIDENT));
      }
      if (
        url === `/api/v1/incidents/${INCIDENT_ID}/investigations` &&
        method === "POST"
      ) {
        return Promise.resolve(
          jsonResponse(
            {
              error: {
                code: "INVESTIGATION_IN_PROGRESS",
                message: "An investigation is already queued or running",
                request_id: "req-409",
              },
            },
            409,
          ),
        );
      }
      if (url === `/api/v1/incidents/${INCIDENT_ID}/investigations`) {
        historyCalls += 1;
        return Promise.resolve(
          jsonResponse({
            items: historyCalls === 1 ? [] : [RUNNING_INVESTIGATION],
            total: historyCalls === 1 ? 0 : 1,
          }),
        );
      }
      if (url === `/api/v1/investigations/${INVESTIGATION_ID}`) {
        return Promise.resolve(jsonResponse(RUNNING_REPORT));
      }
      throw new Error(`Unexpected request: ${method} ${url}`);
    });

    renderDetail();
    await screen.findByRole("heading", { name: INCIDENT.title });

    fireEvent.click(screen.getByRole("button", { name: "Investigate" }));

    expect(
      await screen.findByText(
        "An investigation is already in progress for this incident.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(/INTERNAL_ERROR/),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Investigating…" }),
    ).toBeDisabled();
  });

  it("clears the polling timer on unmount", async () => {
    fetchMock.mockImplementation((input) => {
      const url = String(input);
      if (url === `/api/v1/incidents/${INCIDENT_ID}`) {
        return Promise.resolve(jsonResponse(INCIDENT));
      }
      if (url === `/api/v1/incidents/${INCIDENT_ID}/investigations`) {
        return Promise.resolve(
          jsonResponse({ items: [RUNNING_INVESTIGATION], total: 1 }),
        );
      }
      if (url === `/api/v1/investigations/${INVESTIGATION_ID}`) {
        return Promise.resolve(jsonResponse(RUNNING_REPORT));
      }
      throw new Error(`Unexpected request: ${url}`);
    });

    vi.useFakeTimers();
    const { unmount } = renderDetail();
    await flushTimers();
    await flushTimers();

    expect(
      screen.getByText(/Investigation running — polling every 2 seconds/),
    ).toBeInTheDocument();

    const callsBeforeUnmount = fetchMock.mock.calls.length;
    unmount();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5_000);
    });

    expect(fetchMock.mock.calls.length).toBe(callsBeforeUnmount);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("does not show a human-review verdict while the report is running", async () => {
    fetchMock.mockImplementation((input) => {
      const url = String(input);
      if (url === `/api/v1/incidents/${INCIDENT_ID}`) {
        return Promise.resolve(jsonResponse(INCIDENT));
      }
      if (url === `/api/v1/incidents/${INCIDENT_ID}/investigations`) {
        return Promise.resolve(
          jsonResponse({ items: [RUNNING_INVESTIGATION], total: 1 }),
        );
      }
      if (url === `/api/v1/investigations/${INVESTIGATION_ID}`) {
        return Promise.resolve(jsonResponse(RUNNING_REPORT));
      }
      throw new Error(`Unexpected request: ${url}`);
    });

    renderDetail();
    fireEvent.click(await screen.findByRole("button", { name: "View report" }));

    expect(await screen.findByText(/still running/)).toBeInTheDocument();
    expect(screen.queryByText("No human review required")).not.toBeInTheDocument();
    expect(screen.queryByText("Human review required")).not.toBeInTheDocument();
  });

  it("acknowledges an incident and updates its status badge", async () => {
    const acknowledged = { ...INCIDENT, status: "investigating" as const };
    fetchMock.mockImplementation((input, init) => {
      const url = String(input);
      if (url === `/api/v1/incidents/${INCIDENT_ID}`) {
        return Promise.resolve(jsonResponse(INCIDENT));
      }
      if (url === `/api/v1/incidents/${INCIDENT_ID}/investigations`) {
        return Promise.resolve(jsonResponse({ items: [], total: 0 }));
      }
      if (
        url === `/api/v1/incidents/${INCIDENT_ID}/acknowledge` &&
        init?.method === "PATCH"
      ) {
        return Promise.resolve(jsonResponse(acknowledged));
      }
      throw new Error(`Unexpected request: ${init?.method ?? "GET"} ${url}`);
    });

    renderDetail();
    fireEvent.click(
      await screen.findByRole("button", { name: "Acknowledge" }),
    );

    expect(
      await screen.findByText("Acknowledged — status investigating."),
    ).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      `/api/v1/incidents/${INCIDENT_ID}/acknowledge`,
      expect.objectContaining({ method: "PATCH" }),
    );
    expect(
      within(screen.getByRole("banner") ?? document.body).queryByText("open"),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Acknowledge" })).toBeNull();
  });

  it("resolves an incident and updates its status badge", async () => {
    const resolved = {
      ...INCIDENT,
      status: "resolved" as const,
      resolved_at: "2026-10-22T23:10:00Z",
    };
    fetchMock.mockImplementation((input, init) => {
      const url = String(input);
      if (url === `/api/v1/incidents/${INCIDENT_ID}`) {
        return Promise.resolve(jsonResponse(INCIDENT));
      }
      if (url === `/api/v1/incidents/${INCIDENT_ID}/investigations`) {
        return Promise.resolve(jsonResponse({ items: [], total: 0 }));
      }
      if (
        url === `/api/v1/incidents/${INCIDENT_ID}/resolve` &&
        init?.method === "PATCH"
      ) {
        return Promise.resolve(jsonResponse(resolved));
      }
      throw new Error(`Unexpected request: ${init?.method ?? "GET"} ${url}`);
    });

    renderDetail();
    fireEvent.click(await screen.findByRole("button", { name: "Resolve" }));

    expect(
      await screen.findByText(`Resolved ${INCIDENT_ID.slice(0, 8)}.`),
    ).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      `/api/v1/incidents/${INCIDENT_ID}/resolve`,
      expect.objectContaining({ method: "PATCH" }),
    );
    expect(screen.queryByRole("button", { name: "Resolve" })).toBeNull();
  });

  it("shows a resolve error to the user when the API rejects", async () => {
    fetchMock.mockImplementation((input, init) => {
      const url = String(input);
      if (url === `/api/v1/incidents/${INCIDENT_ID}`) {
        return Promise.resolve(jsonResponse(INCIDENT));
      }
      if (url === `/api/v1/incidents/${INCIDENT_ID}/investigations`) {
        return Promise.resolve(jsonResponse({ items: [], total: 0 }));
      }
      if (
        url === `/api/v1/incidents/${INCIDENT_ID}/resolve` &&
        init?.method === "PATCH"
      ) {
        return Promise.resolve(
          jsonResponse(
            {
              error: {
                code: "CONFLICT",
                message: "Incident already resolved",
                request_id: "req-1",
              },
            },
            409,
          ),
        );
      }
      throw new Error(`Unexpected request: ${init?.method ?? "GET"} ${url}`);
    });

    renderDetail();
    fireEvent.click(await screen.findByRole("button", { name: "Resolve" }));

    expect(
      await screen.findByText("CONFLICT: Incident already resolved"),
    ).toBeInTheDocument();
  });
});
