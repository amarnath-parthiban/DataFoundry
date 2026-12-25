import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The page reaches `datafoundry serve` through this proxy, so it is same-origin with the API.
// The browser's own Host header is passed on, so the API's DNS-rebinding check sees it. CORS
// stays off, so no other origin can read the API through this server (ticket 019).
const proxy = { "/api": { target: "http://127.0.0.1:8000" } };
// No other page may frame this one and trick a click into a Verdict, which is permanent.
const headers = { "X-Frame-Options": "DENY", "Content-Security-Policy": "frame-ancestors 'none'" };
const local = { host: "127.0.0.1", strictPort: true, cors: false, headers, proxy };
// The page imports the report kit's stylesheet from packages/report_kit (ADR 0012); the dev
// server may read that one folder outside this app and nothing else.
const fs = { allow: [".", "../../packages/report_kit/src/report_kit/templates"] };

export default defineConfig({
  plugins: [react()],
  // The built page is committed (ADR 0025), so it carries its libraries' licences.
  build: { license: { fileName: "licenses.md" } },
  server: { ...local, fs },
  preview: local,
});
