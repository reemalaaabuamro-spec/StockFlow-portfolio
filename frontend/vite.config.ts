import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  // One fixed address: the API allows exactly this origin (FRONTEND_ORIGIN).
  server: { host: "127.0.0.1", port: 5173, strictPort: true },
  test: { environment: "jsdom", env: { VITE_DEMO_ACCOUNTS: "true" }, testTimeout: 15_000 }, // some take 7 s on a laptop
});
