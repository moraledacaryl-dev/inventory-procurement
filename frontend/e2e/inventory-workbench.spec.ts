import { expect, test } from "@playwright/test";

const email = process.env.E2E_OWNER_EMAIL;
const password = process.env.E2E_OWNER_PASSWORD;
test.skip(!email || !password, "Isolated acceptance credentials required");

test("tablet workbench keeps saved shortcut order and opens existing forms without posting", async ({ page }) => {
  const response = await page.request.post("/api/v1/auth/login", {
    headers: { "X-Requested-With": "HiddenOasisInventory" },
    data: { email, password },
  });
  expect(response.ok()).toBeTruthy();
  const writes: string[] = [];
  await page.route("**/api/v1/**", route => {
    if (route.request().method() === "GET") return route.continue();
    writes.push(route.request().method());
    return route.abort();
  });

  await page.setViewportSize({ width: 768, height: 1024 });
  await page.goto("/dashboard");
  const desk = page.getByRole("region", { name: "Operations desk" });
  await expect(desk.getByRole("link", { name: /Open counts/ })).toBeVisible();
  await expect(desk.getByRole("link", { name: /Receive against a PO/ })).toHaveCount(1);
  await expect(desk.getByRole("link", { name: /Receive without a PO/ })).toHaveCount(1);
  for (const viewport of [{width: 390, height: 844}, {width: 1024, height: 768}, {width: 768, height: 1024}]) {
    await page.setViewportSize(viewport);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 2)).toBeTruthy();
  }

  await desk.getByRole("button", { name: "Customize shortcuts" }).click();
  const earlier = desk.getByRole("button", { name: "Move Waste & spoilage earlier" });
  await earlier.focus();
  await page.keyboard.press("Enter");
  await expect(desk.getByRole("status")).toContainText("Waste & spoilage moved");
  await desk.getByRole("button", { name: "Done" }).click();
  const order = await desk.locator("[data-shortcut-id]").evaluateAll(rows => rows.map(row => row.getAttribute("data-shortcut-id")));
  await page.reload();
  await expect.poll(() => desk.locator("[data-shortcut-id]").evaluateAll(rows => rows.map(row => row.getAttribute("data-shortcut-id")))).toEqual(order);

  await desk.getByRole("link", { name: /Receive without a PO/ }).click();
  await expect(page.locator("#no-po-receipt")).toHaveAttribute("open", "");
  await expect(page.locator("#no-po-receipt select").first()).toHaveValue("receipt");
  await page.goto("/dashboard");
  await desk.getByRole("link", { name: /Waste & spoilage/ }).click();
  await expect(page.locator("#waste-and-spoilage")).toHaveAttribute("open", "");
  expect(writes).toEqual([]);
});
