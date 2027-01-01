import { defineConfig } from "@playwright/test";
import { FOLDER } from "./e2e/folder";

// One site per run, because Vite allows one preview per project:
//   site        as it is deployed, from `npm run build`
//   evaluation  with an invented evaluation, from `npm run build:invented`
//   attempts    every attempt of the evaluation: the real one if dist/ has it, else the invented one
const site = process.env.E2E_SITE || "site";
const folder = { site: "dist", evaluation: "dist-invented", attempts: FOLDER }[site];
if (!folder) throw new Error(`there is no site called ${site}`);
const port = 4173;

export default defineConfig({
  testDir: "e2e",
  testMatch: `${site}.spec.ts`,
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
    command: `npm run preview -- --outDir ${folder} --port ${port} --strictPort`,
    port,
  },
});
