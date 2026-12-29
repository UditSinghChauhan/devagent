import { defineConfig } from "@playwright/test";

const port = 4173;

export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  workers: 2,
  forbidOnly: !!process.env.CI,
  reporter: "list",
  use: {
    baseURL: `http://localhost:${port}`,
    // For a machine with a browser of its own, such as "msedge".
    channel: process.env.E2E_CHANNEL,
  },
  // The build in dist/: run `npm run build` first.
  webServer: { command: `npm run preview -- --port ${port} --strictPort`, port },
});
