// The site with an invented evaluation: the build in dist-invented/.
import { expect, test } from "@playwright/test";
import { axe, DESKTOP, open, PHONE, sideways, SMALL } from "./page";

const OLD_LINKS = {
  "tobymao__sqlglot-6389__P__1": "Submitted a wrong patch",
  "django-guardian__django-guardian-904__P__1": "Fixed the issue",
};
const ATTEMPTS = ["B0", "B1", "P"].flatMap((c) => [1, 2, 3, 4, 5].map((n) => `example__invented-${n}__${c}__1`));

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

for (const id of ATTEMPTS) {
  test(`${id}, phone`, async ({ page }) => {
    const { errors } = await open(page, `#/attempt/${id}`, PHONE);
    expect(await sideways(page)).toBe(0);
    expect(await axe(page)).toEqual([]);
    if (id.includes("-1__B0")) await expect(page.locator(".plain .added")).toHaveCount(1); // the diff is read
    if (id.includes("-1__B0")) await page.screenshot({ path: "screenshots/phone-b0.png", fullPage: true });
    expect(errors).toEqual([]);
  });
}
