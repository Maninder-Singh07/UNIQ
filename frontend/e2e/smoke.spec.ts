import { test, expect } from "@playwright/test";

// Smoke E2E: the regressions that actually bit UniQ (headline overflow,
// mobile horizontal scroll, dead routes) as repeatable checks.
test("home loads with UniQ title", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveTitle(/UniQ/);
});

for (const width of [1280, 390]) {
  test(`no horizontal overflow at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/");
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow).toBeLessThanOrEqual(1);
  });
}

test("compare route loads", async ({ page }) => {
  const res = await page.goto("/compare");
  expect(res?.status()).toBe(200);
});
