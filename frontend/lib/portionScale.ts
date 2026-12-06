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
