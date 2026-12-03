import { expect, test, type Page } from "@playwright/test";

const email = process.env.E2E_OWNER_EMAIL, password = process.env.E2E_OWNER_PASSWORD;
async function signIn(page: Page) {
  await page.getByLabel("Email address").fill(email!);
  await page.locator('input[name="password"]').fill(password!);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
}

test.describe("sign-in cannot fall back to a credential URL", () => {
  test.use({ javaScriptEnabled: false });
  test("unhydrated login explains the problem, disables submission and uses POST even for a forced native submit", async ({ page, request }) => {
    await page.goto("/login");
    await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeDisabled();
    await expect(page.locator('noscript [role="alert"]')).toBeVisible();
    await expect(page.locator('noscript [role="alert"]')).toContainText("JavaScript is required to sign in and count stock.");
    await expect(page.locator("form")).toHaveAttribute("method", "post");
    const stale = await request.get("/login?email=synthetic%40example.com&password=synthetic-not-a-real-password", { maxRedirects: 0 });
    expect(stale.status()).toBe(307);
    expect(new URL(stale.headers().location, page.url()).pathname).toBe("/login");
    expect(new URL(stale.headers().location, page.url()).search).toBe("");
    expect(stale.headers()["cache-control"]).toContain("no-store");
    const requests: { method: string; search: string }[] = [];
    await page.route("**/login", route => {
      requests.push({ method: route.request().method(), search: new URL(route.request().url()).search });
      return route.fulfill({ contentType: "text/html", body: "<p>Isolated fallback captured</p>" });
    });
    await page.getByLabel("Email address").fill("synthetic@example.com");
    await page.locator('input[name="password"]').fill("synthetic-not-a-real-password");
    await page.evaluate(() => (document.querySelector("form") as HTMLFormElement).submit());
    await expect.poll(() => requests.length).toBe(1);
    expect(requests).toEqual([{ method: "POST", search: "" }]);
  });
});

test("missing session cookie keeps the filled form and explains why sign-in did not persist", async ({ page }) => {
  await page.route("**/api/v1/auth/login", route => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ user: { id: "synthetic-unsaved-session", role: "counter" } }) }));
  await page.goto("/login");
  await page.getByLabel("Email address").fill("synthetic@example.com");
  await page.locator('input[name="password"]').fill("synthetic-not-a-real-password");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.locator('.notice[role="alert"]')).toContainText("Your browser did not save your sign-in");
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByLabel("Email address")).toHaveValue("synthetic@example.com");
  await expect(page.locator('input[name="password"]')).toHaveValue("synthetic-not-a-real-password");
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
});

test.describe("session verification", () => {
  test.skip(!email || !password, "Explicit isolated acceptance credentials required");
  test("denied legacy local storage cannot stop Safari sign-in", async ({ page }) => {
    const errors: string[] = []; page.on("pageerror", error => errors.push(error.message));
    await page.addInitScript(() => { Object.defineProperty(window, "localStorage", { get() { throw new DOMException("Synthetic storage denied", "SecurityError"); } }); });
    await page.goto("/login"); await signIn(page); await expect(page).toHaveURL(/\/dashboard$/);
    await expect(page.locator("main#main-content")).toBeVisible();
    // WebKit reports aborted dashboard fetches as access-control errors on
    // navigation. Finish the page's initial requests before checking Counts.
    await page.waitForLoadState("networkidle");
    await page.goto("/counts");
    await page.getByText("Browse all 344 ingredient and prepared-stock names", { exact: true }).click();
    await expect(page.getByRole("region", { name: "Ingredient counting checklist" }).getByText("344 names available", { exact: true })).toBeVisible();
    expect(errors).toEqual([]);
  });
  test("a temporary session-check failure retains input and allows a successful retry", async ({ page }) => {
    await page.route("**/api/v1/auth/me", route => route.fulfill({ status: 503, contentType: "application/json", body: '{"detail":"Synthetic temporary failure"}' }));
    await page.goto("/login"); await signIn(page);
    await expect(page.locator('.notice[role="alert"]')).toContainText("Your sign-in could not be verified");
    await expect(page.getByLabel("Email address")).toHaveValue(email!);
    await page.unroute("**/api/v1/auth/me");
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page).toHaveURL(/\/dashboard$/);
  });
});
