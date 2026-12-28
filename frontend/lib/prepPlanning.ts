export type PrepIngredient = { name: string; quantity: number; unit: string };
export type PrepBaseline = { name: string; ingredients: PrepIngredient[]; servings: number | null };

export const carbonaraControl: PrepBaseline = {
  name: "Carbonara sauce · March 25 yolk control",
  servings: null,
  ingredients: [
    ["All-purpose cream", 600, "mL"], ["Evaporated milk", 400, "mL"],
    ["Bacon", 200, "g"], ["Unsalted butter", 150, "g"], ["Garlic", 12, "cloves"],
    ["Quickmelt cheese", 150, "g"], ["Parmesan (as written)", 100, "g"],
    ["Egg yolks", 4, "yolks"], ["Fine salt", 2, "tsp"], ["Ground black pepper", 2, "tsp"],
  ].map(([name, quantity, unit]) => ({ name: String(name), quantity: Number(quantity), unit: String(unit) })),
};

export function exactIngredient(name: string, amount: string): PrepIngredient | null {
  const match = amount.trim().match(/^((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s+(kg|g|mL|ml|L|l|tbsp|tsp|cups?|pcs?|cloves?|yolks?|eggs?|scoops?|slices?)$/);
  return match && Number(match[1].replaceAll(",", "")) > 0 ? { name, quantity: Number(match[1].replaceAll(",", "")), unit: match[2] } : null;
}

const units: Record<string, [string, number]> = { kg: ["mass", 1000], g: ["mass", 1], l: ["volume", 1000], ml: ["volume", 1] };
export function anchorUnits(unit: string) {
  const dimension = units[unit.toLowerCase()]?.[0];
  return dimension === "mass" ? ["g", "kg"] : dimension === "volume" ? ["mL", "L"] : [unit];
}

export function planPrep(baseline: PrepBaseline, index: number, amount: number, unit: string) {
  const item = baseline.ingredients[index];
  if (!item || item.quantity <= 0 || !Number.isFinite(amount) || amount <= 0 ||
      !anchorUnits(item.unit).some(value => value.toLowerCase() === unit.toLowerCase())) return null;
  const factor = amount * (units[unit.toLowerCase()]?.[1] ?? 1) /
    (item.quantity * (units[item.unit.toLowerCase()]?.[1] ?? 1));
  return planFactor(baseline, factor);
}

export function planFactor(baseline: PrepBaseline, factor: number) {
  if (!Number.isFinite(factor) || factor <= 0 || !baseline.ingredients.some(row => row.quantity > 0)) return null;
  const ingredients = baseline.ingredients.map(row => ({ ...row, quantity: row.quantity * factor }));
  const servings = baseline.servings !== null ? baseline.servings * factor : null;
  if (ingredients.some((row, i) => !Number.isFinite(row.quantity) || row.quantity > 1_000_000 ||
    (baseline.ingredients[i].quantity !== 0 && row.quantity < 0.000001)) || (servings !== null && (!Number.isFinite(servings) || servings < 0.000001 || servings > 1_000_000))) return null;
  return { factor, ingredients, servings };
}
