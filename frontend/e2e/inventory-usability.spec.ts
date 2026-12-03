import { expect, test } from "@playwright/test";
const email = process.env.E2E_OWNER_EMAIL, password = process.env.E2E_OWNER_PASSWORD;
test.skip(!email || !password, "Explicit isolated acceptance credentials required");
for (const width of [1440, 1024, 810, 390]) {
  test("inventory workspaces keep their full column and navigation at " + width + "px", async ({ page }) => {
    test.setTimeout(90000); await page.setViewportSize({ width, height: 900 });
    await page.goto("/login"); await page.getByLabel("Email address").fill(email!); await page.locator('input[name="password"]').fill(password!); await page.getByRole("button", { name: "Sign in", exact: true }).click(); await expect(page).toHaveURL(/\/dashboard$/);
    for (const route of ["/inventory-operations", "/items", "/counts", "/stock", "/locations", "/production"]) {
      await page.goto(route); await expect(page.locator(".main-area")).toBeVisible(); await page.waitForLoadState("networkidle");
      const box = await page.locator(".main-area").boundingBox();
      expect(box!.width, route).toBeGreaterThan(width <= 900 ? width - 2 : width - 300);
      expect(await page.evaluate(() => document.documentElement.scrollWidth), route).toBeLessThanOrEqual(width + 2);
    }
    if (width <= 900) await page.getByRole("button", { name: "Open navigation", exact: true }).click();
    const sidebar = page.locator(".sidebar"); expect((await sidebar.boundingBox())!.height).toBeCloseTo(900, 0);
    if (width <= 900) await page.getByRole("button", { name: "Close navigation", exact: true }).click();
    else {
      await page.getByRole("button", { name: "Collapse navigation", exact: true }).click();
      expect((await sidebar.boundingBox())!.width).toBeCloseTo(76, 0);
      expect((await page.locator(".main-area").boundingBox())!.x).toBeCloseTo(76, 0);
      await page.getByRole("button", { name: "Expand navigation", exact: true }).click();
    }
    await page.evaluate(() => { const long = document.createElement("div"); long.style.height = "5000px"; long.textContent = "Synthetic long-page fixture"; document.querySelector(".page-content")!.append(long); window.scrollTo({ top: document.documentElement.scrollHeight, behavior: "instant" }); });
    expect(await page.evaluate(() => scrollY)).toBeGreaterThan(3000);
    if (width > 900) { const box = await sidebar.boundingBox(); expect(box!.y).toBeCloseTo(0, 0); expect(box!.height).toBeCloseTo(900, 0); }
  });
}
