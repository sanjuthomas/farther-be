import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

const coverage = {
  provider: "v8" as const,
  reporter: ["text", "lcov"] as string[],
  include: ["src/**/*.{ts,tsx}"],
  exclude: [
    // Entrypoints / type-only modules — not behavior under test.
    "src/server/index.ts",
    "src/client/main.tsx",
    "src/shared/types.ts",
  ],
  thresholds: {
    lines: 80,
    functions: 80,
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
