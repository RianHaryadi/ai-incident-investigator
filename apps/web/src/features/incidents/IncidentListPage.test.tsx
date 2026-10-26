import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { IncidentListPage } from "./IncidentListPage";
import type {
  IncidentListResponse,
  IncidentOut,
  ServiceOut,
} from "../../lib/api";

const INCIDENT: IncidentOut = {
  id: "11111111-1111-1111-1111-111111111111",
  title: "DB pool exhaustion on checkout-api",
  severity: "critical",
  status: "open",
  service: { name: "checkout-api", environment: "demo" },
  rule_id: "db_pool_exhaustion",
  started_at: "2026-10-22T23:00:00Z",
  resolved_at: null,
  last_detected_at: "2026-10-22T23:05:00Z",
  occurrence_count: 3,
  evidence_count: 12,
  created_at: "2026-10-22T23:00:00Z",
  updated_at: "2026-10-22T23:05:00Z",
};

const SECOND_INCIDENT: IncidentOut = {
  ...INCIDENT,
  id: "33333333-3333-3333-3333-333333333333",
  title: "Error rate spike on payments-api",
  severity: "error",
  status: "investigating",
  service: { name: "payments-api", environment: "demo" },
  rule_id: "error_rate_spike",
};

function makePage(
  items: IncidentOut[],
  total = items.length,
  offset = 0,
  limit = 20,
): IncidentListResponse {
  return { items, total, limit, offset };
}

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  } as unknown as Response;
}

function isServicesUrl(input: RequestInfo | URL): boolean {
  return String(input).startsWith("/api/v1/services");
}

function renderPage() {
  return render(
    <MemoryRouter>
      <IncidentListPage />
    </MemoryRouter>,
  );
}

const fetchMock = vi.fn<
  (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>
>();

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("IncidentListPage", () => {
  it("renders incident rows and pagination info", async () => {
    fetchMock.mockImplementation((input) => {
      if (isServicesUrl(input)) {
        return Promise.resolve(jsonResponse([]));
      }
      return Promise.resolve(
        jsonResponse(makePage([INCIDENT, SECOND_INCIDENT], 2)),
      );
    });

    renderPage();

    expect(
      await screen.findByText(INCIDENT.title),
    ).toBeInTheDocument();
    expect(screen.getByText(SECOND_INCIDENT.title)).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: INCIDENT.title }),
    ).toHaveAttribute("href", `/incidents/${INCIDENT.id}`);
    expect(screen.getByText("Showing 1–2 of 2")).toBeInTheDocument();
    expect(screen.getByText("db_pool_exhaustion")).toBeInTheDocument();
  });

  it("renders the empty state", async () => {
    fetchMock.mockImplementation((input) => {
      if (isServicesUrl(input)) {
        return Promise.resolve(jsonResponse([]));
      }
      return Promise.resolve(jsonResponse(makePage([], 0)));
    });

    renderPage();

    expect(await screen.findByText("No incidents found")).toBeInTheDocument();
    expect(screen.getByText("No results")).toBeInTheDocument();
  });

  it("shows an error with retry and does not loop on failure", async () => {
    let incidentCalls = 0;
    fetchMock.mockImplementation((input) => {
      if (isServicesUrl(input)) {
        return Promise.resolve(jsonResponse([]));
      }
      incidentCalls += 1;
      if (incidentCalls === 1) {
        return Promise.resolve(
          jsonResponse(
            {
              error: {
                code: "INTERNAL_ERROR",
                message: "database unavailable",
                request_id: "req-1",
              },
            },
            500,
          ),
        );
      }
      return Promise.resolve(jsonResponse(makePage([INCIDENT], 1)));
    });

    renderPage();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("INTERNAL_ERROR: database unavailable");
    expect(incidentCalls).toBe(1);

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    expect(await screen.findByText(INCIDENT.title)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(incidentCalls).toBe(2);
  });

  it("requests the next offset when paging forward", async () => {
    const urls: string[] = [];
    const pageTwo = { ...INCIDENT, id: "page-two", title: "Page two incident" };

    fetchMock.mockImplementation((input) => {
      const url = String(input);
      if (isServicesUrl(input)) {
        return Promise.resolve(jsonResponse([]));
      }
      urls.push(url);
      if (url.includes("offset=20")) {
        return Promise.resolve(jsonResponse(makePage([pageTwo], 45, 20, 20)));
      }
      return Promise.resolve(jsonResponse(makePage([INCIDENT], 45, 0, 20)));
    });

    renderPage();

    expect(
      await screen.findByText("Showing 1–1 of 45"),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Next" }));

    expect(await screen.findByText("Page two incident")).toBeInTheDocument();
    expect(screen.getByText("Showing 21–21 of 45")).toBeInTheDocument();
    expect(urls.some((url) => url.includes("offset=20"))).toBe(true);
  });

  it("sends status and severity filters and resets the offset", async () => {
    const urls: string[] = [];
    fetchMock.mockImplementation((input) => {
      if (isServicesUrl(input)) {
        return Promise.resolve(jsonResponse([] as ServiceOut[]));
      }
      const url = String(input);
      urls.push(url);
      return Promise.resolve(jsonResponse(makePage([INCIDENT], 45, 20, 20)));
    });

    renderPage();
    await screen.findByText(INCIDENT.title);

    fireEvent.change(screen.getByLabelText("Status"), {
      target: { value: "open" },
    });
    fireEvent.change(screen.getByLabelText("Severity"), {
      target: { value: "critical" },
    });

    expect(
      await screen.findByText(INCIDENT.title),
    ).toBeInTheDocument();
    const lastUrl = urls[urls.length - 1] ?? "";
    expect(lastUrl).toContain("status=open");
    expect(lastUrl).toContain("severity=critical");
    expect(lastUrl).toContain("offset=0");
  });
});
