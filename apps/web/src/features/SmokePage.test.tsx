import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";

import * as api from "../lib/api";
import { SmokePage } from "./SmokePage";

afterEach(() => vi.restoreAllMocks());

it("runs a registered check and displays its failed HTTP result", async () => {
  const service: api.SmokeServiceStatus = {
    name: "inventaris-filing",
    environment: "demo",
    interval_seconds: 30,
    checks: [{ name: "login", path: "/admin/login", passed: true, status_code: 200, duration_ms: 10, reason: null, checked_at: "2026-12-16T10:00:00Z" }],
  };
  vi.spyOn(api, "getSmokeStatus").mockResolvedValue([service]);
  vi.spyOn(api, "runSmokeCheck").mockResolvedValue({
    ...service,
    checks: [{ ...service.checks[0], passed: false, status_code: 503, reason: "bad_status" }],
  });
  render(<MemoryRouter><SmokePage /></MemoryRouter>);
  expect(await screen.findByText("Healthy")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Check now" }));
  expect(await screen.findByText("Failing")).toBeInTheDocument();
  expect(screen.getByText(/HTTP 503/)).toBeInTheDocument();
  expect(screen.getByText("/admin/login")).toBeInTheDocument();
});
