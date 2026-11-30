import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: [
      // Tests read the source of truth, never the synced copy (scripts/sync-contests.mjs).
      { find: "@/content/co-2026.json", replacement: fileURLToPath(new URL("../shared/contests/co-2026.json", import.meta.url)) },
      { find: "@/content/co-county-clerks.json", replacement: fileURLToPath(new URL("../shared/contests/co-county-clerks.json", import.meta.url)) },
      { find: "@", replacement: fileURLToPath(new URL("./src", import.meta.url)) },
    ],
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./vitest.setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
