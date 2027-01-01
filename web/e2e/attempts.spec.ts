// Opens every attempt of the evaluation. Before a deploy, its names must start with "dist:", which
// means the real evaluation. Until that exists they start with "dist-invented:".
import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";
import type { Index } from "../src/types";
import { OUTCOME } from "../src/words";
import { FOLDER } from "./folder";
import { axe, DESKTOP, open, PHONE, sideways } from "./page";

const index: Index = JSON.parse(readFileSync(`${FOLDER}/data/evaluation/index.json`, "utf-8"));
const LABEL = FOLDER === "dist" ? "Evaluation run" : "Invented data, not a result";

for (const a of index.attempts) {
  test(`${FOLDER}: ${a.attempt_id}`, async ({ page }) => {
    test.slow();
    const seen = await open(page, `#/attempt/${a.attempt_id}`, PHONE);

    await expect(page.getByRole("note")).toHaveText(LABEL);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(new RegExp(`^${OUTCOME[a.outcome]}`));
    await expect(page.locator(".ticks i")).toHaveCount(a.calls);
    await page.evaluate(() => document.querySelectorAll("details").forEach((d) => (d.open = true)));
    expect(await sideways(page), "phone").toBe(0);
    expect(await axe(page)).toEqual([]);

    await page.setViewportSize(DESKTOP);
    expect(await sideways(page), "desktop").toBe(0);
    // Each file of the patch gets its own editor as it comes into view.
    const files = page.locator("section").filter({ has: page.getByRole("heading", { name: /patch/, level: 2 }) }).locator("figure.file");
    for (let i = 0; i < (await files.count()); i++) {
      await files.nth(i).scrollIntoViewIfNeeded();
      await expect(files.nth(i).locator(".monaco-diff-editor, .plain").first()).toBeVisible({ timeout: 20_000 });
    }
    expect(seen.errors).toEqual([]);
  });
}
