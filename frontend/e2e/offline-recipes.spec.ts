import { passwordFor, finishTemporaryPassword } from "./helpers/temporaryPassword";
import { expect, test, type Page } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { offlineOrigin } from "./helpers/offlineOrigin";

const email = process.env.E2E_OWNER_EMAIL, password = process.env.E2E_OWNER_PASSWORD;
const application = process.env.PLAYWRIGHT_BASE_URL || "http://127.0.0.1:3300";
test.skip(!email || !password, "Explicit isolated acceptance credentials required");
test.use({ extraHTTPHeaders: { "X-Requested-With": "HiddenOasisInventory" } });
async function login(page: Page, user = email!, secret = password!, origin = application) {
  await page.goto(origin + "/login"); await page.getByLabel("Email address").fill(user); await page.locator('input[name="password"]').fill(passwordFor(user,secret));
  await page.getByRole("button", { name: "Sign in", exact: true }).click(); await finishTemporaryPassword(page,user,secret); await expect(page).toHaveURL(/\/(dashboard|counts)$/);
}
async function fixture(page: Page, origin = application) {
  await login(page, email!, password!, origin); const run = randomUUID().slice(0, 8), secret = randomUUID() + randomUUID();
  const owner = await (await page.request.post("/api/v1/auth/login", { data: { email, password } })).json();
  const location = await (await page.request.post("/api/v1/locations", { data: { code: "READER-" + run, name: "Synthetic recipe area " + run } })).json();
  const category = await (await page.request.post("/api/v1/categories", { data: { name: "Synthetic recipe reader " + run } })).json();
  const units = await (await page.request.get("/api/v1/units")).json();
  async function item(suffix: string, kind: string) {
    const response = await page.request.post("/api/v1/items", { data: { sku: "READER-" + run + suffix, name: "Synthetic " + suffix + " " + run, category_id: category.id, base_unit_id: units[0].id, material_kind: kind } });
    expect(response.status()).toBe(201); return response.json();
  }
  const ingredient = await item("ingredient", "purchased"), output = await item("output", "semi_finished");
  const manager = "reader-manager-" + run + "@example.com", counter = "reader-counter-" + run + "@example.com";
  for (const [user, role] of [[manager, "inventory_manager"], [counter, "counter"]]) expect((await page.request.post("/api/v1/users", { data: { email: user, full_name: "Synthetic recipe " + role, password: secret, role, location_ids: [location.id] } })).status()).toBe(201);
  await login(page, manager, secret, origin);
  const response = await page.request.post("/api/v1/recipes", { data: { code: "READER-" + run, name: "Synthetic approved reader " + run, output_item_id: output.id, yield_quantity: "4", formulation_role: "control", notes: "Synthetic method: combine the recorded ingredients.", lines: [{ ingredient_item_id: ingredient.id, quantity: "2.5", waste_factor: "0" }] } });
  expect(response.status()).toBe(201); const recipe = await response.json();
  await login(page, email!, password!, origin);
  expect((await page.request.post("/api/v1/recipes/" + recipe.id + "/approve")).status()).toBe(200);
  await login(page, counter, secret, origin);
  return { key: "live:" + recipe.id, recipe, counter, secret, ownerToken: owner.access_token };
}
async function open(page: Page, key: string, origin = application) {
  await page.goto(origin + "/recipes?recipe=" + encodeURIComponent(key));
  await expect(page.getByRole("status").filter({ hasText: /^Saved on this device$/ })).toBeVisible({ timeout: 60000 });
}

test("opening a permitted recipe automatically saves its version and method for offline reload", async ({ page, context, browserName }) => {
  test.setTimeout(150000); const proxy = browserName === "webkit" ? await offlineOrigin(application) : null;
  try {
    const origin = proxy?.url || application, { key, recipe } = await fixture(page, origin);
    await open(page, key, origin);
    await expect(page.getByRole("heading", { name: recipe.name, exact: true })).toBeVisible();
    if (proxy) await proxy.stop(); else await context.setOffline(true);
    await page.reload(); await expect(page.getByText("Offline · saved copies", { exact: true })).toBeVisible();
    await expect(page.getByText("Synthetic method: combine the recorded ingredients.", { exact: true })).toBeVisible();
    await expect(page.getByText("Approved recipe snapshot", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "All recipes" }).click();
    await page.getByRole("button", { name: /Saved on device \(1\)/ }).click();
    await page.getByRole("button", { name: new RegExp(recipe.name) }).click();
    await expect(page.getByRole("heading", { name: recipe.name })).toBeVisible();
    const cached = await page.evaluate(async () => (await Promise.all((await caches.keys()).map(async key => (await (await caches.open(key)).keys()).map(request => new URL(request.url).pathname)))).flat());
    expect(cached.every(path => path === "/recipes" || path.startsWith("/_next/static/"))).toBe(true);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 2)).toBe(true);
  } finally { await proxy?.stop(); }
});

test("draft source pages retain their original layout, quantities and release holds offline", async ({ page, context, browserName }) => {
  test.setTimeout(120000); const proxy = browserName === "webkit" ? await offlineOrigin(application) : null;
  try {
    const origin = proxy?.url || application; await login(page, email!, password!, origin); await open(page, "source:M-GAR-01-V1", origin);
    await expect(page.getByText("Draft reference — not production approved", { exact: true })).toBeVisible();
    await page.getByText("R14 handbook · PDF page 11 · saved with this recipe", { exact: true }).click();
    const image = page.getByRole("img", { name: "Original recipe source: R14 handbook · PDF page 11", exact: true });
    await expect.poll(() => image.evaluate(node => (node as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);
    if (proxy) await proxy.stop(); else await context.setOffline(true);
    await page.reload();
    await expect(page.getByText("Draft reference — not production approved", { exact: true })).toBeVisible();
    await page.getByText("R14 handbook · PDF page 11 · saved with this recipe", { exact: true }).click();
    await expect.poll(() => image.evaluate(node => (node as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);
    await page.getByText("Unresolved release checks", { exact: false }).click();
    await expect(page.getByText("owner kitchen approval required", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Approve recipe", exact: true })).toHaveCount(0);
  } finally { await proxy?.stop(); }
});

test("account changes hide other users' saved drafts and failed storage never claims success", async ({ page }) => {
  test.setTimeout(150000); const { counter, secret } = await fixture(page);
  await login(page); await open(page, "source:M-GAR-01-V1");
  await login(page, counter, secret); await page.goto("/recipes");
  await expect(page.getByText(/0 recipe copies saved on this device/)).toBeVisible();
  await expect(page.getByRole("button", { name: /Drafts & references/ })).toHaveCount(0);
  await login(page); await page.goto("/recipes?recipe=source%3AM-GAR-01-V1");
  await expect(page.getByRole("status").filter({ hasText: /^Saved on this device$/ })).toBeVisible({ timeout: 60000 });
  await page.evaluate(() => { const original = IDBObjectStore.prototype.put; IDBObjectStore.prototype.put = function (...args) { if (this.name === "recipes") throw new DOMException("Synthetic full device", "QuotaExceededError"); return original.apply(this, args as Parameters<typeof original>); }; });
  await page.goto("/recipes?recipe=source%3AM-ONI-01-V1");
  // Navigation reload removes the injected fault; inject before clicking a new recipe.
  await expect(page.getByRole("status").filter({ hasText: /^Saved on this device$/ })).toBeVisible({ timeout: 60000 });
  await page.getByRole("button", { name: "All recipes" }).click();
  await page.getByRole("button", { name: /Drafts & references/ }).click();
  await page.getByLabel("Search recipes", { exact: true }).fill("M-CHK-01");
  await page.evaluate(() => { const original = IDBObjectStore.prototype.put; IDBObjectStore.prototype.put = function (...args) { if (this.name === "recipes") throw new DOMException("Synthetic full device", "QuotaExceededError"); return original.apply(this, args as Parameters<typeof original>); }; });
  await page.getByRole("button", { name: /M-CHK-01/ }).first().click();
  await expect(page.getByRole("status").filter({ hasText: /^Not saved offline:/ })).toBeVisible({ timeout: 60000 });
  await expect(page.getByRole("heading", { level: 2 }).filter({ hasText: /boneless|thigh|chicken/i }).first()).toBeVisible();
});

test("retired recipes are removed on reconnect instead of presented as a current approved copy", async ({ page }) => {
  test.setTimeout(150000); const { key, recipe, ownerToken } = await fixture(page); await open(page, key);
  expect((await page.request.post("/api/v1/recipes/" + recipe.id + "/retire", { headers: { Authorization: "Bearer " + ownerToken } })).status()).toBe(200);
  await page.getByRole("button", { name: "Check connection / refresh", exact: true }).click();
  await expect(page.getByText("Approved recipe snapshot", { exact: true })).toHaveCount(0);
  await expect(page.getByText(/0 recipe copies saved on this device/)).toBeVisible();
});

test("staff can save a full synthetic cook playbook and open a never-viewed hold offline", async ({ page, context, browserName }) => {
  test.setTimeout(150000);
  const proxy = browserName === "webkit" ? await offlineOrigin(application) : null;
  try {
    const origin = proxy?.url || application;
    await login(page, email!, password!, origin);
    const token = randomUUID().slice(0, 6);
    const common = { station: "Synthetic wok", intro: "Synthetic portions for browser QA.",
      ingredients: [["One demo batch", [["Test item", "25 g"], ["Test split", "5 / 10 g"], ["Test range", "2–3 g"], ["Test unmeasured", "to taste"]]], ["Other batch", [["Unscaled stock", "80 ml"]]]], portion_bases: [2, null], setup: [], note: "Synthetic reference only.",
      method: [["Service", ["Use the test step for 2 min."]], ["Batch prep", ["Weigh the ingredient."]], ["Storage", ["Label the covered container."]]], flow: ["CHECK"], related: null, visual: null, pages: [] };
    const first = "Synthetic meal " + token, second = "Synthetic hold " + token, bread = "Synthetic bread " + token;
    const edition = { schema_version: 1, edition: "Browser test " + token, references: [], cards: [
      { ...common, code: "X01", name: first, label: "WORKING TRIAL", ingredients: [["Measured batch", [["Test item", "25 g"], ["Test second", "10 g"]]]], portion_bases: [2] },
      { ...common, code: "X02", name: second, label: "HOLD • SYNTHETIC", visual: "lava" },
      { ...common, code: "X03", name: bread, label: "WORKING TRIAL",
        intro: "400 g total flour. Synthetic bakery batch.", portion_bases: undefined, visual: "proof",
        ingredients: [["Tangzhong", [["Bread flour / milk", "20 g / 60 g"]]],
          ["Main dough", [["Bread flour", "380 g"], ["Sugar / other", "25 g / 15 g"]]],
          ["Egg wash trial", [["Egg wash", "30 g"]]]]
      }
    ] };
    await page.goto(origin + "/recipes");
    await page.getByRole("button", { name: "Offline and library settings", exact: true }).click();
    await page.getByText("Install a private playbook edition", { exact: true }).click();
    await page.getByLabel("Private playbook file").setInputFiles({
      name: "synthetic-playbook.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(edition))
    });
    page.once("dialog", dialog => void dialog.accept());
    await page.getByRole("button", { name: "Publish to kitchen library", exact: true }).click();
    await expect(page.getByText(/Published 3 cards/)).toBeVisible();
    const search = page.getByRole("searchbox", { name: "Search recipes", exact: true });
    await search.fill(token + " hold");
    const catalogue = page.getByRole("region", { name: "Recipe catalogue" });
    const firstRecipe = catalogue.getByRole("button", { name: new RegExp(second) });
    // A cold reader should see a recipe, not scroll past configuration.
    await expect(page.getByRole("button", { name: "Offline and library settings", exact: true })).toHaveAttribute("aria-expanded", "false");
    await expect(firstRecipe).toBeInViewport();
    expect(await firstRecipe.evaluate(e => e.getBoundingClientRect().top < innerHeight * 0.62)).toBe(true);
    await expect(catalogue.getByRole("button", { name: new RegExp(second) })).toBeVisible();
    await expect(catalogue.getByRole("button", { name: new RegExp(first) })).toHaveCount(0);
    await search.fill("no matching title");
    await expect(page.getByRole("heading", { name: "No matches in this view" })).toBeVisible();
    await page.getByRole("button", { name: "Clear search and station" }).click();
    await expect(search).toHaveValue("");
    // A real zero is an actual-use decision, not a valid proportional anchor.
    // Staff must be able to unlink immediately rather than enter fictional use.
    let prepPosts=0;
    page.on("request", request => { if(request.method()==="POST" && request.url().includes("/prep-planning/") && request.url().includes("/observations")) prepPosts++; });
    await catalogue.getByRole("button", { name: new RegExp(first) }).click();
    const planner=page.locator("#cook-prep-planning");
    await planner.getByRole("button",{name:"Record Batch Prep",exact:true}).click();
    const keep=planner.getByRole("checkbox",{name:"Keep proportions"});
    const firstAmount=planner.getByLabel("Test item (g)",{exact:true});
    const secondAmount=planner.getByLabel("Test second (g)",{exact:true});
    await expect(firstAmount).toHaveValue("25");
    await expect(secondAmount).toHaveValue("10");
    await firstAmount.fill("0");
    await expect(planner.getByRole("alert")).toContainText("Check the amount");
    await expect(planner.getByRole("button",{name:"Save actual prep"})).toBeDisabled();
    await expect(keep).toBeEnabled();
    await keep.uncheck();
    await expect(planner.getByRole("alert")).toHaveCount(0);
    await expect(firstAmount).toHaveValue("0");
    await expect(secondAmount).toHaveValue("10");
    await expect(planner.getByText("Estimated: 2 portions")).toBeVisible();
    expect(prepPosts).toBe(0);
    await keep.check();
    await expect(firstAmount).toHaveValue("25");
    await expect(secondAmount).toHaveValue("10");
    await planner.getByRole("button",{name:"Cancel",exact:true}).click();
    await page.getByRole("navigation",{name:"Jump within recipe"}).getByRole("button",{name:"← All recipes"}).click();
    await page.getByRole("button", { name: "Save all playbook cards offline" }).click();
    await expect(page.getByText("3 playbook cards saved on this device.")).toBeVisible({ timeout: 60000 });
    if (proxy) await proxy.stop(); else await context.setOffline(true);
    await page.reload();
    await expect(page.getByText("Offline · saved copies", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: new RegExp(second) }).click();
    await expect(page.getByRole("heading", { name: second, exact: true })).toBeVisible();
    await expect(page.getByText("Ganache placement", { exact: true })).toBeVisible();
    await expect(page.getByText("HOLD • SYNTHETIC", { exact: true }).last()).toBeVisible();
    await page.getByRole("navigation", { name: "Jump within recipe" }).getByRole("button", { name: "Ingredients", exact: true }).click();
    await page.getByLabel("Target portions").press("6");
    await expect(page.getByText("75 g", { exact: true })).toBeVisible();
    await expect(page.getByText("15 / 30 g", { exact: true })).toBeVisible();
    await expect(page.getByText("6–9 g", { exact: true })).toBeVisible();
    await expect(page.getByText("80 ml", { exact: true })).toBeVisible();
    await expect(page.getByText("Original · check", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Reset", exact: true }).click();
    await expect(page.getByText("25 g", { exact: true })).toBeVisible();
    const nav = page.getByRole("navigation", { name: "Jump within recipe" });
    await nav.getByRole("button", { name: "Prep", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Prep", exact: true })).toBeFocused();
    const prep = page.getByRole("region", { name: "Prep", exact: true });
    const service = page.getByRole("region", { name: "Service", exact: true });
    await expect(prep).toContainText("Weigh the ingredient.");
    await expect(service).toContainText("Use the test step for 2 min.");
    await expect(page.getByRole("region", { name: "Storage & holding" })).toContainText("Label the covered container.");
    await page.getByRole("button", { name: "Jump to first step", exact: true }).click();
    await expect(prep.getByRole("checkbox")).toBeFocused();
    await service.getByRole("checkbox").check();
    await expect(page.getByText("1 of 3", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Next unchecked step", exact: true }).click();
    await expect(prep.getByRole("checkbox")).toBeFocused();
    await expect(prep.getByRole("checkbox")).not.toBeChecked();
    await page.getByRole("button", { name: "Reset steps" }).click();
    await expect(service.getByRole("checkbox")).not.toBeChecked();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 2)).toBe(true);
    await nav.getByRole("button", { name: "← All recipes" }).click();
    await page.getByRole("button", { name: new RegExp(bread) }).click();
    const proof = page.locator("#cook-visual");
    await expect(prep.locator("#cook-visual")).toContainText("Puffy and ready");
    await expect(proof).toHaveCount(1);
    await page.getByRole("button", { name: "Diagram", exact: true }).click();
    await expect(proof).toBeFocused();
    const flour = page.getByLabel("Target total flour (g)");
    await expect(flour).toBeVisible();
    await expect(page.getByLabel("Target portions")).toHaveCount(0);
    await flour.fill("800");
    await expect(page.getByText("40 g / 120 g", { exact: true })).toBeVisible();
    await expect(page.getByText("760 g", { exact: true })).toBeVisible();
    await expect(page.getByText("50 g / 30 g", { exact: true })).toBeVisible();
    await expect(page.getByText("30 g", { exact: true })).toBeVisible();
    await flour.fill("0");
    await expect(flour).toHaveAttribute("aria-invalid", "true");
    await expect(page.getByText("25 g / 15 g", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Reset", exact: true }).click();
    await expect(flour).toHaveValue("");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 2)).toBe(true);
  } finally { await proxy?.stop(); }
});

test("staff proposes a recipe and only owner can publish the changed portion", async ({ page }) => {
  test.setTimeout(120000);
  await login(page);
  const token = randomUUID().slice(0, 8), staff = "recipe-change-" + token + "@example.com", secret = randomUUID() + randomUUID();
  const location = await (await page.request.post("/api/v1/locations", { data: { code: "CHANGE-" + token, name: "Synthetic change area " + token } })).json();
  expect((await page.request.post("/api/v1/users", { data: { email: staff, full_name: "Synthetic cook " + token, password: secret, role: "counter", location_ids: [location.id] } })).status()).toBe(201);
  const card = { code:"X10", name:"Synthetic review recipe", station:"Synthetic", label:"WORKING TRIAL", intro:"Synthetic reference.", ingredients:[["One order",[["Ingredient","2 g"]]]], portion_bases:[1], setup:[], method:[["Service",["Cook and plate."]]], note:"Synthetic only.", flow:["CHECK"], related:null, visual:null, pages:[] };
  expect((await page.request.put("/api/v1/recipe-library/playbook",{data:{schema_version:1,edition:"Change review " + token,cards:[card],references:[],ticket_links:[]}})).status()).toBe(200);
  await login(page, staff, secret);
  await open(page,"playbook:X10");
  await page.getByRole("button",{name:"Suggest a change"}).click();
  await page.getByLabel("Quantity & unit",{exact:true}).fill("3 g");
  await page.getByLabel("Why should we change this?").fill("Verified trial amount.");
  await page.getByRole("button",{name:"Send for approval"}).click();
  await expect(page.getByText("Sent to the owner. Keep using the current recipe until approved.")).toBeVisible();
  expect((await page.request.get("/api/v1/recipe-library/playbook:X10")).ok()).toBe(true);
  await login(page);
  await page.goto("/recipes");
  await page.getByRole("button",{name:"Approvals",exact:true}).click();
  await page.getByRole("button",{name:"View requests"}).click();
  await page.getByText("X10 · Awaiting approval · Synthetic cook " + token,{exact:true}).click();
  await page.getByLabel("Review note").fill("Verified in kitchen.");
  await page.getByRole("button",{name:"Approve & publish"}).click();
  await expect(page.getByText("X10 · Approved · Synthetic cook " + token,{exact:true})).toBeVisible();
  const current = await (await page.request.get("/api/v1/recipe-library/playbook:X10")).json();
  expect(current.recipe.cook_view.ingredients[0][1][0][1]).toBe("3 g");
});
