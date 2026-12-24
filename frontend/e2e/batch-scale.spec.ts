import { expect, test } from "@playwright/test";
import { carbonaraControl, exactIngredient, planFactor, planPrep } from "../lib/prepPlanning";

test("scale one part using compatible units and a known yield", () => {
  const base = { name: "Practice", servings: 6, ingredients: [
    { name: "Cream", quantity: 600, unit: "mL" },
    { name: "Flour", quantity: 300, unit: "g" },
  ] };
  expect(planFactor(base, 4 / 6)?.ingredients[0].quantity).toBe(400);
  expect(planPrep(base, 0, 1, "L")?.servings).toBe(10);
  expect(planPrep(base, 1, 1, "kg")?.ingredients[0].quantity).toBe(2000);
  expect(planPrep(base, 0, 1, "kg")).toBeNull();
  expect(planPrep(base, 1, 1, "L")).toBeNull();
  for (const n of [NaN, Infinity, 0, -1, 1e10, 1e-12]) expect(planFactor(base, n)).toBeNull();
  expect(planPrep(carbonaraControl, 0, 1, "L")?.servings).toBeNull();
  expect(exactIngredient("Test", "1,000 g")?.quantity).toBe(1000);
  for (const qty of ["1,00 g", "1–2 g", "5 / 10 g", "to taste"]) expect(exactIngredient("Test", qty)).toBeNull();
});
