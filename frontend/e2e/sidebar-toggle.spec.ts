import { expect, test, type Page } from "@playwright/test";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
const email = process.env.E2E_OWNER_EMAIL, password = process.env.E2E_OWNER_PASSWORD;
test.skip(!email || !password, "Explicit isolated acceptance credentials required");
async function login(page: Page) {
  await page.goto("/login"); await page.getByLabel("Email address").fill(email!);
  await page.locator('input[name="password"]').fill(password!); await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/dashboard$/);
}
async function capture(page: Page, name: string) {
  if (!process.env.SIDEBAR_EVIDENCE_DIR) return;
  await mkdir(process.env.SIDEBAR_EVIDENCE_DIR, { recursive: true });
  await writeFile(path.join(process.env.SIDEBAR_EVIDENCE_DIR, `${name}.png`), await page.screenshot({ fullPage: true }));
}
test("sidebar collapses and expands with usable navigation and a remembered desktop preference", async ({ page, isMobile }, info) => {
  await login(page);
  const sidebar = page.locator("aside.sidebar"), shell = page.locator(".app-shell");
  if (isMobile) {
    const opener = page.getByRole("button", { name: "Open navigation", exact: true });
    await opener.click(); await expect(sidebar).toHaveClass(/is-open/);
    await expect(opener).toHaveAttribute("aria-expanded", "true");
    await capture(page, `${info.project.name}-open-navigation`);
    await page.getByRole("button", { name: "Close navigation", exact: true }).click();
    await expect(sidebar).not.toHaveClass(/is-open/); await expect(opener).toBeFocused();
    await opener.click(); await page.keyboard.press("Escape"); await expect(sidebar).not.toHaveClass(/is-open/);
    await opener.click(); await page.getByRole("link", { name: "Inventory", exact: true }).click();
    await expect(page).toHaveURL(/\/items$/); await expect(sidebar).not.toHaveClass(/is-open/);
  } else {
    await expect(page.getByRole("button", { name: "Collapse navigation", exact: true })).toBeVisible();
    await expect(sidebar).toBeVisible();
    const full = await sidebar.evaluate(node => node.getBoundingClientRect().width);
    expect(full).toBeGreaterThan(150);
    await page.getByRole("button", { name: "Collapse navigation", exact: true }).click();
    await expect(shell).toHaveClass(/sidebar-collapsed/);
    await expect.poll(() => sidebar.evaluate(node => node.getBoundingClientRect().width)).toBeLessThan(full);
    await expect.poll(() => page.locator("main").evaluate(node => node.getBoundingClientRect().x)).toBeLessThan(full);
    await capture(page, `${info.project.name}-collapsed-navigation`);
    await page.getByRole("link", { name: "Inventory", exact: true }).click(); await expect(page).toHaveURL(/\/items$/);
    await expect(page.getByRole("button", { name: "Expand navigation", exact: true })).toBeVisible();
    await page.reload(); await expect(shell).toHaveClass(/sidebar-collapsed/);
    await page.getByRole("button", { name: "Expand navigation", exact: true }).click();
    await expect(shell).not.toHaveClass(/sidebar-collapsed/);
    await expect.poll(() => sidebar.evaluate(node => node.getBoundingClientRect().width)).toBe(full);
    await page.reload(); await expect(shell).not.toHaveClass(/sidebar-collapsed/);
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 2)).toBeTruthy();
});
test("desktop collapse stays reversible across mobile resizing and unavailable preference storage", async ({ page }) => {
  await page.addInitScript(() => {
    const original = Storage.prototype.setItem;
    Storage.prototype.setItem = function (key, value) {
      if (key === "hidden-oasis:sidebar-collapsed") throw new DOMException("Synthetic storage unavailable", "SecurityError");
      return original.call(this, key, value);
    };
  });
  await page.setViewportSize({ width: 1280, height: 800 }); await login(page);
  await page.getByRole("button", { name: "Collapse navigation", exact: true }).click();
  await page.getByRole("link", { name: "Inventory", exact: true }).click(); await expect(page).toHaveURL(/\/items$/);
  await expect(page.getByRole("button", { name: "Expand navigation", exact: true })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "Open navigation", exact: true }).click();
  await expect(page.locator("aside.sidebar")).toHaveClass(/is-open/);
  expect((await page.locator("aside.sidebar").boundingBox())!.width).toBeGreaterThan(200);
  await expect(page.getByRole("link", { name: "Inventory", exact: true })).toBeVisible();
  await page.setViewportSize({ width: 1280, height: 800 });
  await expect(page.locator("aside.sidebar")).not.toHaveClass(/is-open/);
  await expect(page.locator("body")).not.toHaveCSS("overflow", "hidden");
  await page.getByRole("button", { name: "Expand navigation", exact: true }).click();
  await expect(page.locator(".app-shell")).not.toHaveClass(/sidebar-collapsed/);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 2)).toBeTruthy();
});
