import { expect, test } from "@playwright/test";

const email = process.env.E2E_OWNER_EMAIL || "owner@example.com";
const password = process.env.E2E_OWNER_PASSWORD || "password123";

test("dashboard links open real inventory workspaces rather than ignored filters", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Email address").fill(email);
  await page.locator('input[name="password"]').fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/dashboard$/);

  const overview = page.locator("details.dashboard-overview-details");
  await overview.locator("summary").filter({ hasText: "Stock and purchasing overview" }).click();
  await expect(overview).toHaveAttribute("open", "");
  const pendingPO = overview.getByRole("link", { name: /Pending POs/ });
  await expect(pendingPO).toBeVisible();
  await expect(pendingPO).toHaveAttribute("href", "/purchasing?view=source");
  await pendingPO.click();
  await expect(page).toHaveURL(/\/purchasing\?view=source$/);
  await expect(page.getByRole("heading", { name: "Quotation comparison" })).toBeVisible();

  await page.goto("/dashboard");
  const desk = page.getByRole("region", { name: "Choose a task" });
  await desk.getByRole("button", { name: "Plan a purchase", exact: true }).click();
  const directPending = desk.getByRole("link", { name: "Open pending purchase orders", exact: true });
  await expect(directPending).toHaveAttribute("href", "/purchasing?view=source");
  await expect(directPending).toBeVisible();
  await desk.getByRole("link", { name: "Open reorder planning", exact: true }).click();
  await expect(page).toHaveURL(/\/purchasing\?view=plan$/);
  await expect(page.getByRole("heading", { name: "Reorder planning" })).toBeVisible();
});
