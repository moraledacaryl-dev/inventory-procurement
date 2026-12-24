import { api as trainingApi } from "../../../../lib/api";

export async function api<T>(path:string, init:RequestInit):Promise<T> {
  if (process.env.NEXT_PUBLIC_INVENTORY_TRAINING !== "1" ||
      process.env.NEXT_PUBLIC_INVENTORY_IDENTITY_DRAFT !== "1" ||
      !["/items/identity-import/preview","/items/identity-import/apply"].includes(path) ||
      init.method!=="POST" || typeof init.body!=="string") {
    throw Error("Open this exercise in Inventory Training.");
  }
  // Reject unrelated files locally, before any request leaves the browser.
  const {rows} = JSON.parse(init.body);
  const valid = rows.every((r:Record<string,unknown>) =>
    r && Object.keys(r).sort().join(",")==="category,name,sku,source_reference,unit" &&
    typeof r.sku==="string" && /^HO-ING-DEMO-(RICE-G|OIL-ML)-[A-F0-9]{6}$/.test(r.sku) &&
    ((r.name==="Demo rice" && r.unit==="G" && r.category==="Grains" && r.source_reference==="Practice 01") ||
     (r.name==="Demo oil" && r.unit==="ML" && r.category==="Oils" && r.source_reference==="Practice 02")));
  if (!valid) throw Error("Choose the sample JSON from this lesson.");
  return trainingApi<T>("/training/owner-ingredient-identities/"+path.split("/").pop(), init);
}
