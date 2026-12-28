import assert from "node:assert/strict";
import { test } from "node:test";
import { carbonaraControl, exactIngredient, planFactor, planPrep } from "../lib/prepPlanning.ts";

test("1 L scales the 600 mL Carbonara control, including independent ingredients and yield", () => {
  const scaled = planPrep({ ...carbonaraControl, servings: 6 }, 0, 1, "L")!;
  assert.ok(Math.abs(scaled.ingredients[0].quantity - 1000) < 1e-8);
  assert.ok(Math.abs(scaled.ingredients.find(row => row.name === "Bacon")!.quantity - 333.333333333) < 1e-6);
  assert.equal(scaled.servings, 10);
});

test("unknown yield stays unknown and mass/volume aren't interchangeable", () => {
  assert.equal(planPrep(carbonaraControl, 0, 1, "L")!.servings, null);
  assert.equal(planPrep(carbonaraControl, 0, 1, "kg"), null);
  assert.equal(planPrep(carbonaraControl, 0, 0, "L"), null);
  assert.equal(exactIngredient("Cream", "200–250 mL"), null);
  assert.deepEqual(exactIngredient("Cream", "200 mL"), { name: "Cream", quantity: 200, unit: "mL" });
});

test("a zero baseline stays visible and cannot drive proportional scaling", () => {
  const base = { name: "Fictional", servings: 4, ingredients: [
    { name: "Optional", unit: "g", quantity: 0 },
    { name: "Base", unit: "g", quantity: 500 },
  ] };
  assert.equal(planPrep(base, 0, 1, "g"), null);
  assert.deepEqual(planPrep(base, 1, 1, "kg")?.ingredients.map(row => row.quantity), [0, 1000]);
  assert.equal(planFactor(base, 2)?.servings, 8);
  assert.equal(planFactor({...base, ingredients: [base.ingredients[0]]}, 2), null);
  assert.equal(planFactor(base, 1e-10), null);
  assert.equal(base.ingredients[1].quantity, 500);
});
