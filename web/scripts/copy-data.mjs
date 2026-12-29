// Copies one export into public/data, so the site serves it as static files.
// VIEWER_EXPORT picks the week; the default is the only export there is.
import { cpSync, existsSync, rmSync } from "node:fs";
import { fileURLToPath } from "node:url";

const week = process.env.VIEWER_EXPORT ?? "w3";
const from = fileURLToPath(new URL(`../../experiments/${week}/viewer`, import.meta.url));
const to = fileURLToPath(new URL("../public/data", import.meta.url));

if (!existsSync(`${from}/index.json`)) {
  console.error(`no export at ${from}: run scripts/export_viewer.py`);
  process.exit(1);
}
rmSync(to, { recursive: true, force: true });
cpSync(from, to, { recursive: true });
