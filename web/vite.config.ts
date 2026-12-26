// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { execSync } from "node:child_process";
import { fileURLToPath } from "node:url";

// Dev-channel stamp: 0.0.0-dev-<short-sha>, matching the image tagging
// convention (treaty §19.5). Release images bake the bare SemVer via
// VITE_APP_VERSION instead; local dev falls back to the git hash here.
function devStamp(): string {
  try {
    return `0.0.0-dev-${execSync("git rev-parse --short HEAD", { encoding: "utf8" }).trim()}`;
  } catch {
    return "0.0.0-dev";
  }
}

// Dev server proxies the Pilot API to the FastAPI backend on :8000, so the
// UI is developed against the real service (same pattern as NereidLink/web).
export default defineConfig({
  define: {
    "import.meta.env.VITE_APP_VERSION": JSON.stringify(
      process.env.VITE_APP_VERSION ?? devStamp(),
    ),
  },
  plugins: [react()],
  resolve: {
    alias: {
      "@": fileURLToPath(new URL("./src", import.meta.url)),
    },
  },
  server: {
    host: "0.0.0.0",
    port: 5173,
    // API under /api only, so SPA routes (/dashboard, /audit, ...) are
    // not proxied. The rewrite strips the prefix on the backend.
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
      // Non-SPA API surfaces (metrics, docs) also proxied directly.
      "/metrics": { target: "http://127.0.0.1:8000" },
      "/docs": { target: "http://127.0.0.1:8000" },
      "/redoc": { target: "http://127.0.0.1:8000" },
      "/openapi.yaml": { target: "http://127.0.0.1:8000" },
      "/openapi.json": { target: "http://127.0.0.1:8000" },
    },
  },
});
