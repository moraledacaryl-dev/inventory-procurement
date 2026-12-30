import { passwordFor, finishTemporaryPassword } from "./helpers/temporaryPassword";
import { expect, test, type Page } from "@playwright/test";
import { randomUUID } from "node:crypto";

const email = process.env.E2E_OWNER_EMAIL, password = process.env.E2E_OWNER_PASSWORD;
async function signIn(page: Page, user = email!, secret = password!) {
  await page.getByLabel("Email address").fill(user);
  await page.locator('input[name="password"]').fill(passwordFor(user,secret));
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
}

test.describe("signed-out entry before JavaScript runs", () => {
  test.use({ javaScriptEnabled: false });
  test("home and protected links open login without rendering the dashboard; API stays JSON", async ({ page, request }) => {
    await page.goto("/"); await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeVisible();
    await expect(page.locator(".app-shell")).toHaveCount(0);
    for (const path of ["/dashboard", "/counts?status=draft", "/counts/synthetic-missing-id"]) {
      const response = await request.get(path, { maxRedirects: 0 });
      expect(response.status()).toBe(307);
      const destination = new URL(response.headers().location, page.url());
      expect(destination.pathname).toBe("/login"); expect(destination.searchParams.get("next")).toBe(path);
      expect(response.headers()["cache-control"]).toContain("no-store");
    }
    await page.goto("/dashboard"); await expect(page.locator(".app-shell")).toHaveCount(0);
    await expect(page.getByLabel("Email address")).toBeVisible();
    const unauthenticated = await request.get("/api/v1/auth/me");
    expect(unauthenticated.status()).toBe(401); expect(unauthenticated.headers()["content-type"]).toContain("application/json");
    expect((await request.get("/api/v1/health")).ok()).toBeTruthy();
  });
});

test.describe("signed-in destinations", () => {
  test.skip(!email || !password, "Explicit isolated acceptance credentials required");
  test.use({ extraHTTPHeaders: { "X-Requested-With": "HiddenOasisInventory" } });
  test("login returns to the requested count page and home remains the login entry", async ({ page }) => {
    await page.goto("/counts?status=draft"); await expect(page).toHaveURL(/\/login\?next=/);
    await signIn(page); await expect(page).toHaveURL(/\/counts\?status=draft$/);
    await expect(page.locator("main#main-content")).toBeVisible();
    await page.goto("/"); await expect(page).toHaveURL(/\/login$/);
    await signIn(page); await expect(page).toHaveURL(/\/dashboard$/);
    // API-level logout must not race session checks from the mounted dashboard.
    await page.goto("/login");
    expect((await page.request.post("/api/v1/auth/logout")).status()).toBe(204);
    await page.goto("/dashboard"); await expect(page).toHaveURL(/\/login\?next=/);
  });
  test("actual account menu sign-out revokes the original bearer", async ({ page }) => {
    await page.goto("/login");
    const loginResponse = page.waitForResponse(response => response.url().endsWith("/api/v1/auth/login") && response.request().method() === "POST");
    await signIn(page);
    const login = await (await loginResponse).json();
    expect(Boolean(login.access_token)).toBeTruthy();
    await expect(page).toHaveURL(/\/dashboard$/);
    await page.getByRole("button", {name: /Account menu for /}).click();
    await page.getByRole("menuitem", {name: "Sign out"}).click();
    await expect(page).toHaveURL(/\/login\?signed_out=1$/);
    expect((await page.request.get("/api/v1/auth/me")).status()).toBe(401);
    expect((await page.request.get("/api/v1/auth/me", {headers: {Authorization: "Bearer "+login.access_token}})).status()).toBe(401);
  });
  test("login rejects external destinations and return loops", async ({ page }) => {
    for (const next of ["//example.com", "/\\example.com", "/", "/login?next=/counts"]) {
      await page.goto(`/login?next=${encodeURIComponent(next)}`); await signIn(page);
      await expect(page).toHaveURL(/\/dashboard$/);
      expect(new URL(page.url()).origin).toBe(new URL(process.env.PLAYWRIGHT_BASE_URL || "http://127.0.0.1:3300").origin);
    }
  });
  test("a personal counter lands on Counts after login", async ({ page }) => {
    await page.goto("/login"); await signIn(page); await expect(page).toHaveURL(/\/dashboard$/);
    const run = randomUUID().slice(0, 8), secret = randomUUID() + randomUUID();
    const location = await page.request.post("/api/v1/locations", { data: { code: `ENTRY-${run}`, name: `Synthetic login area ${run}` } });
    expect(location.status()).toBe(201);
    const counter = `entry-${run}@example.com`;
    const created = await page.request.post("/api/v1/users", { data: { email: counter, full_name: "Synthetic entry counter", password: secret, role: "counter", location_ids: [(await location.json()).id] } });
    expect(created.status()).toBe(201);
    await page.goto("/"); await signIn(page, counter, secret); await expect(page).toHaveURL(/\/change-password/);
    expect((await page.request.get("/api/v1/counts")).status()).toBe(403);
    await finishTemporaryPassword(page,counter,secret); await expect(page).toHaveURL(/\/counts$/);
    const reference = page.locator("details.count-reference");
    await reference.locator("summary").filter({ hasText: "Browse ingredient and prepared-stock names" }).click();
    await expect(reference).toHaveAttribute("open", "");
    await expect(reference.getByRole("region", { name: "Ingredient counting checklist" })).toBeVisible();
    expect((await (await page.request.get("/api/v1/auth/me")).json()).role).toBe("counter");
  });
});
