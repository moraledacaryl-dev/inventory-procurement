import { offlineState } from "./offlineCounts";
export type RecipeCard = { key: string; code: string; name: string; version: string; status: string; formulation_role: string; kind: "recipe" | "source" | "playbook"; source_status?: string; station?: string };
export type CookView = { intro: string; ingredients: [string, [string, string][]][]; portion_bases?: (number | null)[]; setup: [string, string[]][]; method: [string, string[]][]; note: string; flow: string[]; related: string | null; visual: "proof" | "waterbath" | "lava" | "split" | null };
export type RecipePack = { schema_version: 1; actor: { id: string; label: string }; sha256: string; saved_at: string; recipe: RecipeCard & { cook_view?: CookView; source: string | null; notes: string | null; release_blockers: string[]; yield: { quantity: string | null; unit: string | null; source: string; verified: boolean }; ingredients: { name: string; quantity: string; unit: string | null; optional: boolean; issues: string[]; component: string | null; waste_factor?: string }[]; source_evidence: { label: string; sha256: string; text: string; image: string }[]; allergen_note: string; guidance: string } };
const DB = "hidden-oasis-offline-recipes-v1";
let opening: Promise<IDBDatabase> | null = null;
function database() {
  if (!opening) opening = new Promise((resolve, reject) => {
    const request = indexedDB.open(DB, 1);
    request.onupgradeneeded = () => request.result.createObjectStore("recipes", { keyPath: "id" });
    request.onerror = () => { opening = null; reject(request.error); };
    request.onblocked = () => { opening = null; reject(new Error("Close older recipe tabs and try again.")); };
    request.onsuccess = () => { const db = request.result; db.onversionchange = () => { db.close(); opening = null; }; resolve(db); };
  });
  return opening;
}
function done(tx: IDBTransaction) { return new Promise<void>((resolve, reject) => { tx.oncomplete = () => resolve(); tx.onabort = tx.onerror = () => reject(tx.error || new Error("The device could not save this recipe.")); }); }
export async function recipeCopies(actorId: string): Promise<RecipePack[]> {
  const db = await database(); const tx = db.transaction("recipes", "readonly"); const complete = done(tx);
  const rows = await new Promise<(RecipePack & { id: string })[]>((resolve, reject) => { const request = tx.objectStore("recipes").getAll(); request.onsuccess = () => resolve(request.result); request.onerror = () => reject(request.error); });
  await complete; return rows.filter(row => row.actor.id === actorId);
}
export async function storeRecipe(pack: RecipePack, stillCurrent: () => boolean = () => true) {
  const state = await offlineState(); if (state.actor?.id !== pack.actor.id) throw new Error("Your account changed. Reopen the recipe with the correct staff account.");
  const db = await database(); if (!stillCurrent()) return;
  const tx = db.transaction("recipes", "readwrite"); const complete = done(tx);
  try { tx.objectStore("recipes").put({ ...pack, id: `${pack.actor.id}:${pack.recipe.key}` }); } catch (error) { tx.abort(); await complete.catch(() => undefined); throw error; }
  await complete;
}
export async function storePlaybook(actorId: string, packs: RecipePack[]) {
  if (!packs.length || packs.some(pack => pack.actor.id !== actorId || pack.recipe.kind !== "playbook")) {
    throw new Error("This playbook does not match your signed-in account.");
  }
  const db = await database();
  if ((await offlineState()).actor?.id !== actorId) throw new Error("The account changed. Reopen the library.");
  const tx = db.transaction("recipes", "readwrite");
  const complete = done(tx);
  const store = tx.objectStore("recipes");
  const current = store.getAll();
  current.onsuccess = () => {
    try {
      const keys = new Set(packs.map(pack => pack.recipe.key));
      for (const row of current.result) {
        if (row.actor.id === actorId && row.recipe.kind === "playbook" && !keys.has(row.recipe.key)) store.delete(row.id);
      }
      for (const pack of packs) store.put({ ...pack, id: `${actorId}:${pack.recipe.key}` });
    } catch { tx.abort(); }
  };
  await complete;
}
export async function removeRecipe(actorId: string, key: string) {
  const db = await database(); const tx = db.transaction("recipes", "readwrite"); const complete = done(tx);
  tx.objectStore("recipes").delete(`${actorId}:${key}`); await complete;
}
export async function pruneRecipeCopies(actorId: string, keys: string[]) {
  const allowed = new Set(keys); const rows = await recipeCopies(actorId);
  for (const row of rows) if (!allowed.has(row.recipe.key)) await removeRecipe(actorId, row.recipe.key);
}
export async function prepareRecipeShell() {
  if (!("serviceWorker" in navigator)) throw new Error("This browser does not support offline recipe viewing.");
  const registration = await navigator.serviceWorker.register("/recipe-offline-sw.js", { scope: "/recipes", updateViaCache: "none" });
  let worker = registration.active;
  if (!worker) await new Promise<void>((resolve, reject) => {
    const pending = registration.installing || registration.waiting;
    if (!pending) { reject(new Error("Reconnect and reopen the recipe to prepare offline viewing.")); return; }
    const timeout = setTimeout(() => reject(new Error("The offline reader could not finish downloading. Try again while connected.")), 45000);
    const changed = () => { if (pending.state === "activated") { clearTimeout(timeout); pending.removeEventListener("statechange", changed); worker = pending; resolve(); } else if (pending.state === "redundant") { clearTimeout(timeout); pending.removeEventListener("statechange", changed); reject(new Error("The offline recipe files could not be downloaded.")); } };
    pending.addEventListener("statechange", changed); changed();
  });
  await new Promise<void>((resolve, reject) => {
    const channel = new MessageChannel(); const timeout = setTimeout(() => { channel.port1.close(); reject(new Error("Recipe page download timed out. Your online recipe is still available.")); }, 45000);
    channel.port1.onmessage = event => { clearTimeout(timeout); channel.port1.close(); if (event.data?.ok) resolve(); else reject(new Error(event.data?.error || "Offline recipe page is not ready.")); };
    worker!.postMessage({ type: "PREPARE_RECIPES" }, [channel.port2]);
  });
  if (!navigator.serviceWorker.controller?.scriptURL.endsWith("/recipe-offline-sw.js")) await new Promise<void>((resolve, reject) => {
    const changed = () => { if (navigator.serviceWorker.controller?.scriptURL.endsWith("/recipe-offline-sw.js")) { clearTimeout(timeout); navigator.serviceWorker.removeEventListener("controllerchange", changed); resolve(); } };
    const timeout = window.setTimeout(() => { navigator.serviceWorker.removeEventListener("controllerchange", changed); reject(new Error("Reload the recipe while connected to finish preparing offline viewing.")); }, 15000);
    navigator.serviceWorker.addEventListener("controllerchange", changed); changed();
  });
  await navigator.storage?.persist?.().catch(() => false);
}
