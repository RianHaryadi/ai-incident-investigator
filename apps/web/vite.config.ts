import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Local demo uses host port 8010 because port 8000 is often taken by another
// project on this machine. Override VITE_PROXY_API_URL when the API runs on a
// different port (for example the Compose default API_PORT=8000).
const apiProxyTarget =
  process.env.VITE_PROXY_API_URL ?? "http://localhost:8010";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: apiProxyTarget,
        changeOrigin: true,
      },
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    css: true,
  },
});
