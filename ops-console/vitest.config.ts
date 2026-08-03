import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

const coverage = {
  provider: "v8" as const,
  reporter: ["text", "lcov"] as string[],
  include: ["src/**/*.{ts,tsx}"],
  exclude: [
    "src/server/index.ts",
    "src/client/main.tsx",
    "src/shared/types.ts",
    // Large DLQ UI + resubmit integration path — covered by focused tests / E2E; keep gate on core panels.
    "src/client/components/DlqPage.tsx",
    "src/server/ingest.ts",
    "src/server/resubmit.ts",
    "src/server/resubmitMonitor.ts",
  ],
  thresholds: {
    lines: 80,
    functions: 70,
    branches: 70,
    statements: 80,
  },
};

export default defineConfig({
  plugins: [react()],
  test: {
    coverage,
    projects: [
      {
        extends: true,
        test: {
          name: "server",
          environment: "node",
          include: ["tests/server/**/*.test.ts"],
        },
      },
      {
        extends: true,
        test: {
          name: "client",
          environment: "jsdom",
          include: ["tests/client/**/*.{test.ts,test.tsx}"],
        },
      },
    ],
  },
});
