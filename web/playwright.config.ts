import { defineConfig } from "@playwright/test";

// One site per run, because Vite allows one preview per project:
//   site        as it is deployed, from `npm run build`
//   evaluation  with an invented evaluation, from `npm run build:invented`
const invented = process.env.E2E_SITE === "evaluation";
const port = 4173;

export default defineConfig({
  testDir: "e2e",
  testMatch: invented ? "evaluation.spec.ts" : "site.spec.ts",
  fullyParallel: true,
  workers: 2,
  forbidOnly: !!process.env.CI,
  reporter: "list",
  use: {
    baseURL: `http://localhost:${port}`,
    // For a machine with a browser of its own, such as "msedge".
    channel: process.env.E2E_CHANNEL,
  },
  webServer: {
    command: `npm run preview -- --outDir ${invented ? "dist-invented" : "dist"} --port ${port} --strictPort`,
    port,
  },
});
