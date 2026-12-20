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
  const desk = page.getByRole("region", { name: "Choose a task" });
  await expect(desk.getByRole("button", { name: "Count stock" })).toBeVisible();
  await expect(desk.getByRole("button", { name: "Receive a delivery", exact: true })).toHaveCount(1);
  await desk.getByRole("button", { name: "Receive a delivery", exact: true }).click();
  await expect(desk.getByText("Does it have a purchase order?")).toBeVisible();
  await expect(desk.getByRole("link", { name: /Yes, match the PO/ })).toHaveCount(1);
  await expect(desk.getByRole("link", { name: /No, record a direct receipt/ })).toHaveCount(1);
  for (const viewport of [{width: 390, height: 844}, {width: 1024, height: 768}, {width: 768, height: 1024}]) {
    await page.setViewportSize(viewport);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 2)).toBeTruthy();
  }

  await desk.getByRole("button", { name: "Reorder tasks" }).click();
  const earlier = desk.getByRole("button", { name: "Move Record waste earlier" });
  await earlier.focus();
  await page.keyboard.press("Enter");
  await expect(desk.getByRole("status").filter({ hasText: /moved/ })).toContainText("Record waste moved");
  await desk.getByRole("button", { name: "Done" }).click();
  const order = await desk.locator("[data-shortcut-id]").evaluateAll(rows => rows.map(row => row.getAttribute("data-shortcut-id")));
  await page.reload();
  await expect.poll(() => desk.locator("[data-shortcut-id]").evaluateAll(rows => rows.map(row => row.getAttribute("data-shortcut-id")))).toEqual(order);

  await desk.getByRole("button", { name: "Receive a delivery", exact: true }).click();
  await desk.getByRole("link", { name: /No, record a direct receipt/ }).click();
  await expect(page.locator("#no-po-receipt")).toHaveAttribute("open", "");
  await expect(page.locator("#no-po-receipt select").first()).toHaveValue("receipt");
  await page.goto("/dashboard");
  await desk.getByRole("button", { name: "Record waste", exact: true }).click();
  await desk.getByRole("link", { name: /Open waste form/ }).click();
  await expect(page.locator("#waste-and-spoilage")).toHaveAttribute("open", "");
  expect(writes).toEqual([]);
});

test("existing count goes straight to its location instead of starting a second count", async ({ page }) => {
  const response = await page.request.post("/api/v1/auth/login", {
    headers: { "X-Requested-With": "HiddenOasisInventory" },
    data: { email, password },
  });
  expect(response.ok()).toBeTruthy();
  await page.route("**/api/v1/counts/workspace?*", route => route.fulfill({json:{
    rows:[{id:"fixture-count-kitchen",status:"open",count_number:"COUNT-DEMO",location_name:"Kitchen",progress:{counted_lines:3,total_lines:8}}],
    pagination:{has_next:false},
  }}));
  await page.goto("/dashboard");
  const desk = page.getByRole("region", { name: "Choose a task" });
  await expect(desk.getByRole("heading", { name: "Resume a count" })).toBeVisible();
  await expect(desk.getByRole("link", { name: /Kitchen.*3\/8 counted.*Continue/ })).toHaveAttribute("href","/counts/fixture-count-kitchen");
  await expect(desk.getByRole("link", { name: "Start a new count" })).toHaveCount(0);
});

test("kitchen prep opens the non-posting review queue", async ({ page }) => {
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
  await page.goto("/dashboard");
  const desk = page.getByRole("region", { name: "Choose a task" });
  await desk.getByRole("button", { name: "Kitchen prep", exact: true }).click();
  await expect(desk.getByText("Choose a recipe and record the actual yield. Stock stays the same.")).toBeVisible();
  await expect(desk.getByRole("link", { name: /^Log what you made/ })).toHaveAttribute("href", "/recipes");
  await desk.getByRole("link", { name: /^Review logged prep/ }).click();
  await expect(page.getByRole("region", { name: "Kitchen prep review" })).toBeVisible();
  await expect(page.getByText("Stock is unchanged.")).toBeVisible();
  expect(writes).toEqual([]);
});
