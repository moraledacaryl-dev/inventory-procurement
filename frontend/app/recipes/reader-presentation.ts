// Palette is presentation only; never infer access or authorization from label text.
export function statusTone(label?: string, approved = false) {
  if (approved) return "approved";
  if (/\b(?:hold|held)\b/i.test(label ?? "")) return "hold";
  if (/\b(?:trial|working|draft|test)\b/i.test(label ?? "")) return "trial";
  return "reference";
}
