import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { index } from "../src/fixtures";

const ATTEMPTS = index().attempts.map((a) => a.attempt_id);
const SQLGLOT = "tobymao__sqlglot-6389__P__1";
const PHONE = { width: 390, height: 844 };
const SMALL = { width: 320, height: 640 };
const DESKTOP = { width: 1280, height: 800 };
const MONACO = /monaco|editor\.worker/i;

/** Opens a page, and collects what must stay empty or be looked at. */
async function open(page: Page, hash: string, size: { width: number; height: number }) {
  const errors: string[] = [];
  const monaco: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("request", (r) => MONACO.test(r.url()) && monaco.push(r.url()));
  await page.setViewportSize(size);
  await page.goto(`/${hash}`);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  return { errors, monaco };
}

async function openEverything(page: Page) {
  await page.evaluate(() => document.querySelectorAll("details").forEach((d) => (d.open = true)));
}

const sideways = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

async function axe(page: Page) {
  const { violations } = await new AxeBuilder({ page }).analyze();
  return violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(" | ")}`);
}

/** Pairs of texts in the track that cover each other. */
const collisions = (page: Page) =>
  page.evaluate(() => {
    const texts = [...document.querySelectorAll(".track .name, .track .count, .track .end")].map((node) => {
      const range = document.createRange();
      range.selectNodeContents(node);
      return { text: node.textContent, box: range.getBoundingClientRect() };
    });
    return texts.flatMap((a, i) =>
      texts.slice(i + 1).filter(({ box: b }) =>
        Math.min(a.box.right, b.right) - Math.max(a.box.left, b.left) > 1 &&
        Math.min(a.box.bottom, b.bottom) - Math.max(a.box.top, b.top) > 1,
      ).map((b) => `${a.text} / ${b.text}`),
    );
  });

for (const [name, size] of [["phone", PHONE], ["desktop", DESKTOP]] as const) {
  test(`overview, ${name}`, async ({ page }) => {
    const seen = await open(page, "", size);

    expect(await sideways(page)).toBe(0);
    expect(await axe(page)).toEqual([]);
    expect(seen).toEqual({ errors: [], monaco: [] });
    await page.screenshot({ path: `screenshots/${name}-overview.png` });
    await page.setViewportSize(SMALL);
    expect(await sideways(page), "320 px").toBe(0);
  });
}

for (const id of ATTEMPTS) {
  test(`${id}, phone`, async ({ page }) => {
    const seen = await open(page, `#/attempt/${id}`, PHONE);
    await openEverything(page);
    await page.locator(".plain").last().scrollIntoViewIfNeeded();

    expect(await sideways(page)).toBe(0);
    expect(await collisions(page)).toEqual([]);
    expect(await axe(page)).toEqual([]);
    await page.setViewportSize(SMALL);
    expect(await sideways(page), "320 px").toBe(0);
    expect(await collisions(page), "320 px").toEqual([]);
    expect(await page.locator(".plain .added").count()).toBeGreaterThan(0);
    expect(seen).toEqual({ errors: [], monaco: [] });
  });

  test(`${id}, desktop`, async ({ page }) => {
    const seen = await open(page, `#/attempt/${id}`, DESKTOP);
    expect(await collisions(page)).toEqual([]);
    expect(seen.monaco).toEqual([]);

    const files = page.locator("figure.file:has(.monaco-diff-editor)");
    const diffs = page.locator("section").filter({ has: page.getByRole("heading", { name: /patch/ }) }).locator("figure.file");
    for (let i = 0; i < (await diffs.count()); i++) {
      const path = await diffs.nth(i).locator("figcaption code").textContent();
      await diffs.nth(i).scrollIntoViewIfNeeded();
      for (const side of ["before", "after"]) {
        await expect(diffs.nth(i).getByRole("textbox", { name: `${path} ${side} the patch` })).toBeAttached();
      }
    }
    await expect(files).toHaveCount(await diffs.count());
    expect(seen.monaco.length).toBeGreaterThan(0);

    await openEverything(page);
    expect(await sideways(page)).toBe(0);
    expect(await axe(page)).toEqual([]);
    expect(seen.errors).toEqual([]);
  });
}

test("the track's labels never collide, whatever the width", async ({ page }) => {
  await open(page, `#/attempt/${SQLGLOT}`, DESKTOP);
  for (const width of [360, 819, 820, 900, 1024, 1280, 1600]) {
    await page.setViewportSize({ width, height: 800 });
    expect(await collisions(page), `${width} px`).toEqual([]);
    expect(await sideways(page), `${width} px`).toBe(0);
  }
});

for (const [name, size] of [["phone", PHONE], ["desktop", DESKTOP]] as const) {
  test(`pictures, ${name}`, async ({ page }) => {
    await open(page, `#/attempt/${SQLGLOT}`, size);
    await page.screenshot({ path: `screenshots/${name}-attempt.png` });
    const refused = page.locator(".step", { hasText: "Refused:" }).first();
    if (await refused.count()) {
      await refused.evaluate((n) => n.scrollIntoView({ block: "center" }));
      await page.screenshot({ path: `screenshots/${name}-refused.png` });
    }
    await page.locator("#gate").evaluate((n) => n.scrollIntoView());
    await page.screenshot({ path: `screenshots/${name}-test-and-gate.png` });
    await page.getByRole("heading", { name: "The submitted patch" }).evaluate((n) => n.scrollIntoView());
    await page.locator(name === "phone" ? ".plain .added" : ".monaco-diff-editor .line-insert").first().waitFor();
    await page.waitForTimeout(500);
    await page.screenshot({ path: `screenshots/${name}-diff.png` });
  });
}
