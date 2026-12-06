import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The page reaches `datafoundry serve` through this proxy, so it is same-origin with the API.
// changeOrigin sends the API's own Host, which its DNS-rebinding check accepts. CORS stays off,
// so no other origin can read the API through this server (ticket 019).
const proxy = { "/api": { target: "http://127.0.0.1:8000", changeOrigin: true } };

export default defineConfig({
  plugins: [react()],
  server: { host: "127.0.0.1", cors: false, proxy },
  preview: { host: "127.0.0.1", cors: false, proxy },
});
