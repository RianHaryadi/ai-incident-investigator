import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Vitest `globals` is disabled, so Testing Library cannot register its own
// auto-cleanup. Unmount every rendered tree after each test to keep the DOM
// isolated between tests.
afterEach(() => {
  cleanup();
});
