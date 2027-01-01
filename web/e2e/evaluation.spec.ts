// The site with an invented evaluation: the build in dist-invented/.
import { expect, test } from "@playwright/test";
import { inventedCheck, inventedIndex } from "../src/invented";
import { axe, DESKTOP, open, PHONE, sideways, SMALL } from "./page";

const OLD_LINKS = {
  "tobymao__sqlglot-6389__P__1": "Submitted a wrong patch",
  "django-guardian__django-guardian-904__P__1": "Fixed the issue",
};

for (const [name, size] of [["phone", PHONE], ["desktop", DESKTOP]] as const) {
  test(`evaluation, ${name}`, async ({ page }) => {
    const seen = await open(page, "", size);

    await expect(page.getByRole("note")).toHaveText("Invented data, not a result");
    await expect(page.getByRole("heading", { name: "The result" })).toBeVisible();
    expect(await sideways(page)).toBe(0);
    expect(await axe(page)).toEqual([]);
    expect(seen).toEqual({ errors: [], monaco: [] });
    await page.screenshot({ path: `screenshots/${name}-evaluation.png`, fullPage: true });
    await page.setViewportSize(SMALL);
    expect(await sideways(page), "320 px").toBe(0);
  });

  test(`development replays beside it, ${name}`, async ({ page }) => {
    await open(page, "", size);
    await page.getByRole("link", { name: "Development replays" }).click();

    await expect(page.getByRole("note")).toHaveText("Development run, not a result");
    await expect(page.locator(".attempts li")).toHaveCount(10);
    expect(await sideways(page)).toBe(0);
    expect(await axe(page)).toEqual([]);
  });
}

test("on a desktop, the three attempts at an issue are on one line", async ({ page }) => {
  await open(page, "", DESKTOP);
  const boxes = await Promise.all([0, 1, 2].map((n) => page.locator(".tasks tbody tr").first().locator("td").nth(n).boundingBox()));
  expect(new Set(boxes.map((b) => b!.y)).size).toBe(1);
  expect(boxes[0]!.x).toBeLessThan(boxes[1]!.x);
  expect(boxes[1]!.x).toBeLessThan(boxes[2]!.x);
});

for (const [id, heading] of Object.entries(OLD_LINKS)) {
  test(`the old link to ${id} still works`, async ({ page }) => {
    const { errors } = await open(page, `#/attempt/${id}`, DESKTOP);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(heading);
    await expect(page.getByRole("note")).toHaveText("Development run, not a result");
    expect(errors).toEqual([]);
  });
}

for (const [name, size] of [["phone", PHONE], ["desktop", DESKTOP]] as const) {
  test(`the check without exposed issues, both cases, ${name}`, async ({ page }) => {
    await open(page, "", size);
    const check = page.locator("#check");
    await expect(check.locator("table")).toHaveCount(1);
    await check.evaluate((n) => n.scrollIntoView());
    await page.screenshot({ path: `screenshots/${name}-exposed.png` });

    await page.route("**/without_exposed.json", (r) => r.fulfill({ json: inventedCheck(false) }));
    await page.reload();
    await expect(check).toContainText("No scored attempt");
    await expect(check.locator("table")).toHaveCount(0);
    expect(await sideways(page)).toBe(0);
    expect(await axe(page)).toEqual([]);
    await check.evaluate((n) => n.scrollIntoView({ block: "end" }));
    await page.screenshot({ path: `screenshots/${name}-not-exposed.png` });
  });
}

for (const label of ["Invented data, not a result", "Evaluation run"]) {
  test(`the harness names stay in view over the rows, under the label "${label}"`, async ({ page }) => {
    const real = { ...inventedIndex(), label, invented: undefined };
    if (label === "Evaluation run") await page.route("**/evaluation/index.json", (r) => r.fulfill({ json: real }));
    await open(page, "", DESKTOP);
    for (const row of [5, 15, 28]) {
      await page.locator(".tasks tbody tr").nth(row).evaluate((n) => n.scrollIntoView({ block: "center" }));
      for (const name of ["B0, the reference", "B1, one agent", "P, the pipeline"]) {
        // What is really on top at the middle of the column name.
        const seen = await page.locator(".tasks thead th", { hasText: name }).evaluate((n) => {
          const box = n.getBoundingClientRect();
          return { y: box.y, top: document.elementFromPoint(box.x + 20, box.y + box.height / 2)?.textContent };
        });
        expect(seen.top).toBe(name);
        expect(seen.y).toBeLessThan(50);
      }
    }
    if (label === "Evaluation run") await page.screenshot({ path: "screenshots/desktop-rows.png" });
  });
}

test("B0's page, phone", async ({ page }) => {
  await open(page, "#/attempt/example__invented-1__B0__1", PHONE);
  await expect(page.locator(".plain .added")).toHaveCount(1); // the diff was read, not shown as raw text
  await page.screenshot({ path: "screenshots/phone-b0.png", fullPage: true });
});
