// Scale only explicit quantities. Ratios, cook temperatures, package notes and
// unknown wording remain as written; nothing is inferred from instructions.
const fractions: Record<string, number> = {
  "¼": 1/4, "½": 1/2, "¾": 3/4, "⅓": 1/3, "⅔": 2/3,
  "⅛": 1/8, "⅜": 3/8, "⅝": 5/8, "⅞": 7/8,
};
const atom = "(?:\\d{1,3}(?:,\\d{3})+(?:\\.\\d+)?|\\d+(?:\\.\\d+)?)[" + Object.keys(fractions).join("") + "]?|[" + Object.keys(fractions).join("") + "]";
const quantity = new RegExp("^((?:about |up to |≤|~)?)(?:(?:" + atom + ")(?:[–-](?:" + atom + "))?)(?: (kg|g|mL|ml|L|l|tbsp|tsp|cups?|pcs?|cloves?|cobs?|leaves|scoops?|slices?|eggs?))?( each| cooked| to start|, halved)?$");
const numberPattern = new RegExp(atom, "g");
const fmt = new Intl.NumberFormat("en-PH", { maximumFractionDigits: 3 });

export function scaleIngredient(source: string, factor: number): string | null {
  if (!Number.isFinite(factor) || factor <= 0) return null;
  // Slash-separated figures are parallel ingredients. The caller separately
  // excludes section-wide variants and ingredient ratios from the portion basis.
  const pieces = source.trim().split(/\s+\/\s+/);
  const matches = pieces.map(piece => piece.match(quantity));
  if (matches.some(m => !m) || !matches.at(-1)?.[2] || matches.some((m,i) => !m?.[2] && i < matches.length-1 && m?.[3])) return null;
  let tooSmall = false;
  const result = pieces.map(piece => piece.replace(numberPattern, amount => {
    const f = fractions[amount.at(-1) ?? ""] ?? 0;
    const n = (Number((f ? amount.slice(0,-1) : amount).replaceAll(",","")) + f) * factor;
    if ((n > 0 && n < .001) || n > 1e7 || !Number.isFinite(n)) tooSmall = true;
    return fmt.format(n);
  })).join(" / ");
  return tooSmall ? null : result;
}

// Some doughs have a documented flour weight but no fixed yield. Require
// both the stated baseline and matching weighed flour in the two dough groups.
export function flourBatchBasis(intro: string, groups: [string, [string, string][]][]) {
  const declared = Number(intro.match(/^(\d+) g total flour\b/i)?.[1]);
  if (!Number.isSafeInteger(declared) || declared < 50 || declared > 10000) return null;
  const groupsToScale = groups.map(([title, rows]) => {
    if (!/^(?:tangzhong|main dough)$/i.test(title)) return null;
    const flour = rows.filter(([name]) => /^bread flour(?:\s+\/|$)/i.test(name));
    if (flour.length !== 1) return null;
    const weight = Number(flour[0][1].match(/^(\d+(?:\.\d+)?) g(?:\s+\/|$)/)?.[1]);
    if (!(weight > 0) || rows.some(([, amount]) => scaleIngredient(amount, 1) === null)) return null;
    return weight;
  });
  if (groupsToScale.filter(weight => weight !== null).length !== 2 ||
      !["tangzhong", "main dough"].every(title => groups.some(([name], i) => name.toLowerCase() === title && groupsToScale[i] !== null)) ||
      groupsToScale.reduce<number>((total, weight) => total + (weight ?? 0), 0) !== declared) return null;
  return { grams: declared, groups: groupsToScale.map(weight => weight === null ? null : declared) };
}
