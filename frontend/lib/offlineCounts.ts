import { API, ApiError, formatApiError } from "./api";

export type OfflineActor = { id: string; label: string; validUntil?: number };
const validActor = (actor: OfflineActor | null | undefined) => actor && actor.validUntil && actor.validUntil * 1000 > Date.now() ? actor : null;
export type CountCandidate = { review_key: string; name: string; kind: string; category: string };
export type OfflinePack = { schema_version: 1; actor: OfflineActor; count: { id: string; number: string; location_id: string; location_label: string }; catalogue: { version: string; sha256: string; total: number; rows: CountCandidate[] }; prepared_at: string };
export type ObservationBody = { offline_actor_id: string; request_key: string; item_name: string; category: string; brand_pack: string; observed_unit: string; count_note: string; physical_observation: { quantity: string | null; stock_form: string; batch_label: string | null; lot_number: string | null; expiry_date: string | null; captured_at: string; review_key?: string; catalogue_sha256?: string } };
export type OfflineEntry = { id: string; actorId: string; countId: string; body: ObservationBody; state: "pending" | "synced"; attempted: boolean; savedAt: string; syncedAt?: string; error?: string };
export type ObservationDraft = { actor_id: string; count_id: string; request_key: string; review_key: string; name: string; category: string; quantity: string; unit: string; area: string; brand: string; stock_form: string; batch: string; lot: string; expiry: string; note: string };

const DB_NAME = "hidden-oasis-offline-counts-v1";
let opening: Promise<IDBDatabase> | null = null;
function database() {
  if (!opening) opening = new Promise<IDBDatabase>((resolve, reject) => {
    if (!window.indexedDB) { reject(new Error("Offline storage is unavailable in this browser.")); return; }
    const request = indexedDB.open(DB_NAME, 1);
    request.onupgradeneeded = () => {
      for (const store of ["meta", "packs", "entries", "drafts"]) request.result.createObjectStore(store, { keyPath: "id" });
    };
    request.onerror = () => { opening = null; reject(request.error); };
    request.onblocked = () => { opening = null; reject(new Error("Close older Inventory tabs and reload to prepare offline storage.")); };
    request.onsuccess = () => { const db = request.result; db.onversionchange = () => { db.close(); opening = null; }; resolve(db); };
  });
  return opening;
}
function transactionDone(tx: IDBTransaction) { const done = new Promise<void>((resolve, reject) => { tx.oncomplete = () => resolve(); tx.onerror = tx.onabort = () => reject(tx.error || new Error("The device could not save this entry. Keep this form open and try again.")); }); void done.catch(() => undefined); return done; }
function result<T>(request: IDBRequest<T>) { return new Promise<T>((resolve, reject) => { request.onsuccess = () => resolve(request.result); request.onerror = () => reject(request.error); }); }
function announce() { window.dispatchEvent(new Event("inventory:offline-counts-changed")); if (typeof BroadcastChannel !== "undefined") { const channel = new BroadcastChannel(DB_NAME); channel.postMessage("changed"); channel.close(); } }
export const packKey = (actorId: string, countId: string) => `${actorId}:${countId}`;

export async function rememberOfflineActor(actor: OfflineActor | null) {
  const db = await database(), tx = db.transaction("meta", "readwrite"), done = transactionDone(tx);
  tx.objectStore("meta").put({ id: "active-actor", actor }); await done; announce();
}
export async function offlineState() {
  const db = await database(), tx = db.transaction(["meta", "packs", "entries"], "readonly"), done = transactionDone(tx);
  const [meta, packs, entries] = await Promise.all([
    result(tx.objectStore("meta").get("active-actor")), result(tx.objectStore("packs").getAll()), result(tx.objectStore("entries").getAll()),
  ]); await done;
  const actor = validActor(meta?.actor);
  return { actor, packs: (packs as (OfflinePack & { id: string })[]).filter(p => p.actor.id === actor?.id), entries: (entries as OfflineEntry[]).filter(e => e.actorId === actor?.id) };
}
export async function saveOfflinePack(pack: OfflinePack) {
  const db = await database(), tx = db.transaction(["meta", "packs"], "readwrite"), done = transactionDone(tx);
  const request = tx.objectStore("meta").get("active-actor");
  request.onsuccess = () => { if (validActor(request.result?.actor)?.id !== pack.actor.id) { tx.abort(); return; } tx.objectStore("packs").put({ ...pack, id: packKey(pack.actor.id, pack.count.id) }); };
  await done; announce();
}
export async function readObservationDraft(actorId: string, countId: string): Promise<ObservationDraft | null> {
  const db = await database(), tx = db.transaction("drafts", "readonly"), done = transactionDone(tx);
  const row = await result(tx.objectStore("drafts").get(packKey(actorId, countId))); await done; return row?.form || null;
}
export async function storeObservationDraft(actorId: string, countId: string, form: ObservationDraft | null) {
  const db = await database(), tx = db.transaction(["drafts", "entries"], "readwrite"), done = transactionDone(tx);
  if (!form) tx.objectStore("drafts").delete(packKey(actorId, countId));
  else {
    const exists = tx.objectStore("entries").get(form.request_key);
    exists.onsuccess = () => { try { if (!exists.result) tx.objectStore("drafts").put({ id: packKey(actorId, countId), form }); } catch { tx.abort(); } };
  }
  await done;
}
export async function queueObservation(pack: OfflinePack, body: ObservationBody) {
  const db = await database(), tx = db.transaction(["meta", "entries", "drafts"], "readwrite"), done = transactionDone(tx);
  let conflict = false;
  const actor = tx.objectStore("meta").get("active-actor");
  actor.onsuccess = () => {
    if (validActor(actor.result?.actor)?.id !== pack.actor.id) { conflict = true; tx.abort(); return; }
    const request = tx.objectStore("entries").get(body.request_key);
    request.onsuccess = () => {
      try {
      if (request.result) { if (JSON.stringify(request.result.body) !== JSON.stringify(body)) { conflict = true; tx.abort(); } return; }
      tx.objectStore("entries").put({ id: body.request_key, actorId: pack.actor.id, countId: pack.count.id, body, state: "pending", attempted: false, savedAt: new Date().toISOString() } satisfies OfflineEntry);
      tx.objectStore("drafts").delete(packKey(pack.actor.id, pack.count.id));
      } catch { tx.abort(); }
    };
  };
  try { await done; } catch (error) { if (conflict) throw new Error("The account or this saved entry changed. Reopen your saved count before continuing."); throw error; }
  announce();
}
async function updateEntry(id: string, update: (entry: OfflineEntry) => OfflineEntry | null) {
  const db = await database(), tx = db.transaction("entries", "readwrite"), done = transactionDone(tx);
  const request = tx.objectStore("entries").get(id);
  request.onsuccess = () => { try { if (request.result) { const next = update(request.result); if (next) tx.objectStore("entries").put(next); else tx.objectStore("entries").delete(id); } } catch { tx.abort(); } };
  await done; announce();
}
export async function removeUnsentEntry(id: string) { let blocked = false; await updateEntry(id, entry => { if (entry.attempted || entry.state === "synced") { blocked = true; return entry; } return null; }); if (blocked) throw new Error("This entry has already been sent; keep it for server confirmation."); }

export async function offlineApi<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers); headers.set("X-Requested-With", "HiddenOasisInventory");
  if (init.body) headers.set("Content-Type", "application/json");
  const response = await fetch(`${API}${path}`, { ...init, headers, credentials: "include", cache: "no-store" });
  if (!response.ok) { const data = await response.json().catch(() => ({})); if (data?.detail?.code === "PASSWORD_CHANGE_REQUIRED" || response.status === 401) { await rememberOfflineActor(null).catch(() => undefined); if(data?.detail?.code === "PASSWORD_CHANGE_REQUIRED") window.location.replace("/change-password"); } throw new ApiError(formatApiError(data.detail, "The server could not save this entry."), response.status); }
  return response.json() as Promise<T>;
}
export async function verifyOfflineActor() {
  const user = await offlineApi<{ id: string; full_name: string; permissions: string[]; password_change_required?: boolean; offline_valid_until: number }>("/auth/me");
  if(user.password_change_required) { await rememberOfflineActor(null).catch(() => undefined); window.location.replace("/change-password"); throw new ApiError("Set your own password before viewing saved data.", 403); }
  await rememberOfflineActor({ id: user.id, label: user.full_name, validUntil: user.offline_valid_until }); return user;
}
export async function syncOfflineEntries(actorId: string, countId: string, progress: () => void) {
  const user = await verifyOfflineActor();
  if (user.id !== actorId) throw new Error("Sign in with the staff account that recorded these counts. Your saved entries are still on this device.");
  const state = await offlineState();
  const pending = state.entries.filter(e => e.countId === countId && e.state === "pending");
  let synced = 0;
  for (const entry of pending) {
    let sending = false;
    await updateEntry(entry.id, current => { if (current.state === "synced") return current; sending = true; return { ...current, attempted: true, error: undefined }; });
    if (!sending) continue;
    try {
      const response = await offlineApi<{ offline_ack?: { request_key: string; actor_id: string; count_id: string } }>(`/counts/${countId}/exceptions`, { method: "POST", body: JSON.stringify(entry.body) });
      const ack = response.offline_ack;
      if (!ack || ack.request_key !== entry.id || ack.actor_id !== actorId || ack.count_id !== countId) throw new Error("The server did not confirm this saved observation. Keep it on this device and retry sync.");
      await updateEntry(entry.id, current => ({ ...current, state: "synced", syncedAt: new Date().toISOString(), error: undefined }));
      synced++; progress();
    } catch (error) {
      await updateEntry(entry.id, current => current.state === "synced" ? current : { ...current, error: (error as Error).message });
      throw error;
    }
  }
  return synced;
}
export async function prepareOfflineShell() {
  if (!("serviceWorker" in navigator)) throw new Error("This browser cannot prepare an offline copy. Use an updated Safari or Chrome browser.");
  await navigator.serviceWorker.register("/count-offline-sw.js", { scope: "/counts/offline", updateViaCache: "none" });
  const registration = await navigator.serviceWorker.ready;
  if (!navigator.serviceWorker.controller) await new Promise<void>((resolve, reject) => {
    const changed = () => { if (navigator.serviceWorker.controller) { clearTimeout(timeout); navigator.serviceWorker.removeEventListener("controllerchange", changed); resolve(); } };
    const timeout = window.setTimeout(() => { navigator.serviceWorker.removeEventListener("controllerchange", changed); reject(new Error("Reload this page while connected to finish preparing the offline copy.")); }, 15000);
    navigator.serviceWorker.addEventListener("controllerchange", changed); changed();
  });
  await new Promise<void>((resolve, reject) => {
    const channel = new MessageChannel(); const timeout = window.setTimeout(() => reject(new Error("The offline page could not finish downloading. Reconnect and try Prepare again.")), 45000);
    channel.port1.onmessage = event => { clearTimeout(timeout); channel.port1.close(); if (event.data?.ok) resolve(); else reject(new Error(event.data?.error || "Offline page could not be prepared.")); };
    registration.active!.postMessage({ type: "PREPARE_COUNTS" }, [channel.port2]);
  });
  await navigator.storage?.persist?.().catch(() => false);
}
