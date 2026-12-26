import { expect, test } from "@playwright/test";

for (const width of [320, 375]) {
  test(`Ask UniQ launcher is compact, draggable and tap-open at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 700 });
    await page.goto("/universities");
    const launcher = page.getByTestId("ask-uniq-launcher");
    await expect(launcher).toBeVisible();
    const box = await launcher.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.width).toBeLessThanOrEqual(54);
    expect(box!.height).toBeLessThanOrEqual(54);
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width).toBeLessThanOrEqual(width);

    // Drag to the right side: chat must not open, button snaps to edge.
    await page.mouse.move(box!.x + 26, box!.y + 26);
    await page.mouse.down();
    await page.mouse.move(width - 40, 300, { steps: 12 });
    await page.mouse.up();
    await expect(page.getByRole("dialog", { name: "Ask UniQ chat pilot" })).toHaveCount(0);
    const moved = await launcher.boundingBox();
    expect(moved!.x + moved!.width).toBeGreaterThan(width - 20);
    expect(moved!.y).toBeGreaterThan(200);
    expect(moved!.y).toBeLessThan(360);

    // Position survives reload.
    await page.reload();
    const restored = await page.getByTestId("ask-uniq-launcher").boundingBox();
    expect(Math.abs(restored!.x - moved!.x)).toBeLessThan(3);
    expect(Math.abs(restored!.y - moved!.y)).toBeLessThan(3);

    // Plain tap opens chat.
    await page.getByTestId("ask-uniq-launcher").click();
    await expect(page.getByRole("dialog", { name: "Ask UniQ chat pilot" })).toBeVisible();
  });
}
