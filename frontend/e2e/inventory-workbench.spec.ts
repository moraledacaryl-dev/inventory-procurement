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

test("reviewed draft links to recipe and material verification without writing stock", async ({ page }) => {
  const response = await page.request.post("/api/v1/auth/login", {
    headers: { "X-Requested-With": "HiddenOasisInventory" },
    data: { email, password },
  });
  expect(response.ok()).toBeTruthy();
  const writes: string[] = [];
  let catalogueAttempts = 0;
  const actuals = {actual_servings: 12, ingredients: [{name:"Cream", quantity:600, unit:"mL"}], lot_evidence:"", notes:""};
  await page.route("**/api/v1/**", route => {
    if (route.request().method() !== "GET") {
      writes.push(route.request().method());
      return route.abort();
    }
    const pathname = new URL(route.request().url()).pathname;
    if (pathname.endsWith("/recipes/item-options")) return route.fulfill({json:{ingredients:[{id:"cream-live",name:"Verified cream",sku:"CREAM-01",base_unit:"mL"}]}});
    if (pathname.endsWith("/recipes")) {
      catalogueAttempts++;
      if (catalogueAttempts === 1) return route.fulfill({status:503,json:{detail:"Test outage"}});
      return route.fulfill({json:[
        {id:"approved",code:"A39",name:"Reviewed Carbonara",version:3,status:"approved",lines:[{ingredient_item_id:"cream-live",quantity:"600"},{ingredient_item_id:"unknown",quantity:"1"}]},
        {id:"draft",code:"A39",name:"Draft-only Carbonara",version:4,status:"draft",lines:[]}
      ]});
    }
    if (pathname.endsWith("/review/fixture-prep/production-draft")) {
      return route.fulfill({json:{id:"draft-1",name:"Carbonara",source_code:"A39",source_edition:"Test",batch_label:"Trial 1",
        location_name:"Kitchen",prepared_at:"2026-12-21T01:00:00Z",logged_by:"Cook",actuals,original:actuals,correction:null,
        expected_servings:12,draft_created_by:"Manager",draft_created_at:"2026-12-21T01:10:00Z",
        review:{reviewer:"Manager",reviewed_at:"2026-12-21T01:09:00Z"}}});
    }
    return route.continue();
  });
  const url = "/production/prep-review/draft/fixture-prep";
  await page.setViewportSize({width:768,height:1024});
  await page.goto(url);
  await expect(page.getByRole("heading",{name:"Carbonara"})).toBeVisible();
  await expect(page.getByText("This draft records reviewed prep only. It cannot post stock.")).toBeVisible();
  await expect(page.getByText("No lot notes were recorded for this batch.")).toBeVisible();
  await expect(page.getByText("Could not load recipe and stock options. Your saved prep draft is unchanged.")).toBeVisible();
  await page.getByRole("button",{name:"Retry loading options"}).click();
  const preview = page.getByLabel("Preview an approved recipe version");
  await expect(preview.locator("option")).toHaveCount(2);
  await preview.selectOption("approved");
  await expect(page.getByText("Verified cream · 600 mL")).toBeVisible();
  await expect(page.getByRole("heading",{name:"Logged prep ingredients"})).toBeVisible();
  await expect(page.getByRole("heading",{name:"Approved recipe stock items"})).toBeVisible();
  await expect(page.getByText("Stock item unavailable in this catalogue")).toBeVisible();
  await expect(page.getByText("Preview only. No recipe selection or ingredient match is saved here.")).toBeVisible();
  for (const viewport of [{width:768,height:1024},{width:1024,height:768},{width:390,height:844}]) {
    await page.setViewportSize(viewport);
    const link = page.getByRole("link",{name:"Review recipes"});
    await expect(link).toBeVisible();
    const box = await link.boundingBox();
    expect(box?.height).toBeGreaterThanOrEqual(44);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 2)).toBeTruthy();
  }
  await page.getByRole("link",{name:"Review recipes"}).click();
  await expect(page.locator("#recipe-catalogue")).toBeVisible();
  await page.goto(url);
  await page.getByRole("link",{name:"Review materials"}).click();
  const materialReviews = page.getByRole("region",{name:"Saved reviews"});
  await expect(materialReviews).toBeVisible();
  await materialReviews.getByRole("link",{name:/Back to Production draft/}).click();
  await expect(page.getByRole("heading",{name:"Carbonara"})).toBeVisible();
  expect(writes).toEqual([]);
});
