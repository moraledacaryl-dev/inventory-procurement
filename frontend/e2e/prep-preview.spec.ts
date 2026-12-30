import { expect, test } from "@playwright/test";

test.use({ viewport: { width: 820, height: 1024 }, serviceWorkers: "block", video: "off" });

for (const scenario of ["servings", "ingredient", "saved baseline"]) {
  test(`delayed Record Batch Prep uses the correct amounts for ${scenario}`, async ({ page }) => {
    const saved = scenario === "saved baseline";
    const actor = { id: "test-cook", label: "Practice cook", validUntil: Math.floor(Date.now()/1000) + 3600 };
    const card = { key: "playbook:F01", code: "F01", name: "Practice soup", kind: "playbook", version: "v1",
      status: "approved", formulation_role: "batch", station: "Kitchen", source_status: "Current" };
    const recipe = { ...card, source_evidence: [], release_blockers: [], cook_view: {
      intro: "", ingredients: [["Soup", [["Flour", "25 g"], ["Water", "10 ml"]]]], portion_bases: [2],
      setup: [], method: [], note: "", flow: [], related: null, visual: null,
    }};
    let release!: () => void;
    const delay = new Promise<void>(resolve => { release = resolve; });
    const writes: string[] = [];
    await page.route("**/api/**", async route => {
      const path = new URL(route.request().url()).pathname;
      if (route.request().method() !== "GET") {
        writes.push(path);
        return route.abort();
      }
      if (path.endsWith("/auth/me")) return route.fulfill({ json: {
        id: actor.id, full_name: actor.label, offline_valid_until: actor.validUntil, permissions: [],
      }});
      if (path.endsWith("/recipe-library")) return route.fulfill({ json: { actor, rows: [card] } });
      if (path.includes("/recipe-library/")) return route.fulfill({ json: { actor, recipe, sha256: "sample", saved_at: new Date().toISOString() } });
      if (path.includes("/prep-planning/")) {
        await delay;
        return route.fulfill({ json: { actor_id: actor.id, edition: card.version, baseline: saved ? {
          name: "Soup", servings: 3, ingredients: [
            { name: "Flour", quantity: 30, unit: "g" }, { name: "Herbs", quantity: 0, unit: "g" },
          ],
        } : null,
          can_log: true, can_edit: false, locations: [], entries: [] } });
      }
      return route.fulfill({ json: [] });
    });
    await page.goto("/recipes?batch=1");
    await page.getByRole("region", { name: "Recipe catalogue" }).getByRole("button", { name: /Practice soup/ }).click();
    const planner = page.locator("#cook-prep-planning");
    if (scenario === "ingredient") {
      await planner.getByRole("button", { name: "Ingredient", exact: true }).click();
      await planner.getByLabel("Scale by ingredient").selectOption({ label: "Water" });
      await planner.getByRole("combobox", { name: "Unit" }).selectOption("L");
      await planner.getByLabel("Amount on hand").fill("0.025");
    } else {
      await planner.getByRole("button", { name: "Servings", exact: true }).click();
      await planner.getByLabel("How many servings?").fill("5");
    }
    await expect(planner.getByText("62.5 g", { exact: true })).toBeVisible();
    release();
    await planner.getByRole("button", { name: "Record Batch Prep", exact: true }).click();
    const flour = planner.getByLabel("Flour (g)", { exact: true });
    await expect(flour).toHaveValue(saved ? "30" : "62.5");
    if (saved) {
      await expect(planner.getByLabel("Herbs (g)", { exact: true })).toHaveValue("0");
    } else {
      const water = planner.getByLabel("Water (ml)", { exact: true });
      await expect(water).toHaveValue("25");
      await flour.fill("75");
      await expect(water).toHaveValue("30");
      const keep = planner.getByRole("checkbox", { name: "Keep proportions" });
      await keep.uncheck();
      await water.fill("0");
      await expect(flour).toHaveValue("75");
      await keep.check();
      await expect(flour).toHaveValue("62.5");
      await expect(water).toHaveValue("25");
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    expect(writes).toEqual([]);
  });
}
