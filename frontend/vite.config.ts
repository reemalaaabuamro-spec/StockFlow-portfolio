import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  // One fixed address: the API allows exactly this origin (FRONTEND_ORIGIN).
  server: { host: "127.0.0.1", port: 5173, strictPort: true },
  test: { environment: "jsdom", env: { VITE_DEMO_ACCOUNTS: "true" } },
});
