"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError } from "../../../lib/api";
import { CountCandidate, OfflineEntry, OfflinePack, ObservationDraft, offlineApi, offlineState, packKey, prepareOfflineShell, queueObservation, readObservationDraft, rememberOfflineActor, removeUnsentEntry, saveOfflinePack, storeObservationDraft, syncOfflineEntries, verifyOfflineActor } from "../../../lib/offlineCounts";
import styles from "./workspace.module.css";

type CountOption = { id: string; count_number: string; location_name: string; status: string };
const stockForms = ["Purchased / raw", "Prepared: form to verify", "Prepared: raw or marinated", "Prepared: cooked", "Prepared: sauce or mixture", "Prepared: dough or baked", "Packaging / supplies", "Unclear — supervisor check"];

export default function OfflineCounting() {
  const [state, setState] = useState<Awaited<ReturnType<typeof offlineState>> | null>(null);
  const [countOptions, setCountOptions] = useState<CountOption[]>([]);
  const [countListReady, setCountListReady] = useState(false);
  const [online, setOnline] = useState(true);
  const [selectedId, setSelectedId] = useState("");
  const [prepareId, setPrepareId] = useState("");
  const [form, setForm] = useState<ObservationDraft | null>(null);
  const [search, setSearch] = useState("");
  const [kind, setKind] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [draftStatus, setDraftStatus] = useState("");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const prepareSelect = useRef<HTMLSelectElement>(null);
  const entrySection = useRef<HTMLElement>(null);
  const searchSection = useRef<HTMLElement>(null);
  const [showSetup, setShowSetup] = useState(true);
  const pack = state?.packs.find(p => p.count.id === selectedId) || null;
  const entries = state?.entries.filter(e => e.countId === selectedId).sort((a, b) => b.savedAt.localeCompare(a.savedAt)) || [];
  const pending = entries.filter(e => e.state === "pending");
  const refresh = useCallback(async () => { const next = await offlineState(); setState(next); return next; }, []);

  const loadOnline = useCallback(async () => {
    setCountListReady(false);
    try {
      await verifyOfflineActor();
      const result = await offlineApi<{ rows: CountOption[] }>("/counts/workspace?page=1&page_size=100&view=open");
      setCountOptions(result.rows.filter(c => c.status === "open")); await refresh();
      setCountListReady(true);
      setOnline(true); setError("");
    } catch (e) {
      if (!(e instanceof ApiError)) { setOnline(false); await refresh().catch(() => undefined); return; }
      if (e instanceof ApiError && e.status === 401) await rememberOfflineActor(null).catch(() => undefined);
      setError(e instanceof ApiError && e.status === 401 ? "Sign in while connected to reopen your saved counts. Your entries remain on this device." : (e as Error).message);
      await refresh().catch(() => undefined);
    }
  }, [refresh]);
  useEffect(() => {
    setOnline(navigator.onLine);
    const initial = navigator.onLine ? loadOnline().then(()=>offlineState()) : offlineState();
    void initial.then(next => { setState(next); const requested = new URLSearchParams(window.location.search).get("count"); setSelectedId(requested || next.packs[0]?.count.id || ""); setPrepareId(requested || ""); }).catch(e => setError(`Offline saving is unavailable: ${(e as Error).message}. Stay connected or use a paper count.`));
    const connection = () => { setOnline(navigator.onLine); if (navigator.onLine) void loadOnline(); };
    const changed = () => { void refresh().catch(e => setError((e as Error).message)); };
    const expiryCheck = window.setInterval(() => { if (!navigator.onLine) changed(); }, 15000);
    window.addEventListener("online", connection); window.addEventListener("offline", connection); window.addEventListener("inventory:offline-counts-changed", changed);
    const channel = typeof BroadcastChannel !== "undefined" ? new BroadcastChannel("hidden-oasis-offline-counts-v1") : null;
    if (channel) channel.onmessage = changed;
    return () => { window.clearInterval(expiryCheck); window.removeEventListener("online", connection); window.removeEventListener("offline", connection); window.removeEventListener("inventory:offline-counts-changed", changed); channel?.close(); };
  }, [loadOnline, refresh]);
  useEffect(() => {
    setForm(null); setDraftStatus("");
    if (!pack) { setShowSetup(true); return; }
    setShowSetup(false);
    let active = true;
    void readObservationDraft(pack.actor.id, pack.count.id).then(value => { if (active) setForm(value); }).catch(e => setError((e as Error).message));
    return () => { active = false; };
  }, [pack?.actor.id, pack?.count.id]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!form || !pack || form.actor_id !== pack.actor.id || form.count_id !== pack.count.id) return;
    setDraftStatus("Saving form on this device…");
    timer.current = setTimeout(() => {
      void storeObservationDraft(pack.actor.id, pack.count.id, form).then(() => setDraftStatus("Form saved on this device")).catch(e => { setDraftStatus("Form not saved"); setError((e as Error).message); });
    }, 300);
    return () => { if (timer.current) clearTimeout(timer.current); };
  }, [form, pack]);
  useEffect(() => {
    if (!form || draftStatus === "Form saved on this device") return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault(); window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [form, draftStatus]);

  useEffect(() => {
    if (!form) return;
    const frame = requestAnimationFrame(() => { const section = entrySection.current; if (!section || section.contains(document.activeElement)) return; section.scrollIntoView({ behavior: "instant", block: "start" }); section.querySelector<HTMLInputElement>('input[inputmode="decimal"]')?.focus({ preventScroll: true }); });
    return () => cancelAnimationFrame(frame);
  }, [form?.request_key]); // eslint-disable-line react-hooks/exhaustive-deps

  const candidates = useMemo(() => pack?.catalogue.rows.filter(row => (!kind || row.kind === kind) && `${row.name} ${row.category}`.toLowerCase().includes(search.toLowerCase())) || [], [pack, kind, search]);
  async function prepare(event: FormEvent) {
    event.preventDefault(); const id = prepareSelect.current?.value; if (!id) return;
    setBusy(true); setError(""); setMessage("");
    try {
      const copy = await offlineApi<OfflinePack>(`/counts/${id}/offline-pack`);
      await prepareOfflineShell(); await saveOfflinePack(copy); await refresh(); setSelectedId(copy.count.id);
      setMessage(`${copy.count.number} is ready for offline counting on this device.`);
    } catch (e) { setError(`The offline copy is not ready: ${(e as Error).message}`); } finally { setBusy(false); }
  }
  async function choose(row?: CountCandidate) {
    if (!pack) return;
    if (form && !window.confirm("Discard the current entry form? Saved observations will be kept.")) return;
    setError(""); setMessage("");
    setForm({ actor_id: pack.actor.id, count_id: pack.count.id, request_key: crypto.randomUUID(), review_key: row?.review_key || "", name: row?.name || "", category: row?.category || "", quantity: "", unit: "", area: "", brand: "", stock_form: row?.kind === "RAW_PURCHASED" ? stockForms[0] : row?.kind === "PACKAGING" ? stockForms[6] : row ? stockForms[1] : stockForms[7], batch: "", lot: "", expiry: "", note: "" });
  }
  function field(key: keyof ObservationDraft, value: string) { setForm(current => current ? { ...current, [key]: value } : current); }
  async function save(event: FormEvent) {
    event.preventDefault(); if (!pack || !form || busy || form.actor_id !== pack.actor.id || form.count_id !== pack.count.id) return;
    if (form.quantity !== "" && !/^\d{1,14}(?:\.\d{1,4})?$/.test(form.quantity)) { setError("Enter a nonnegative quantity with at most four decimal places, or leave it blank if unknown."); return; }
    setBusy(true); setError(""); if (timer.current) clearTimeout(timer.current);
    try {
      await queueObservation(pack, { offline_actor_id: pack.actor.id, request_key: form.request_key, item_name: form.name.trim(), category: form.category.trim(), brand_pack: form.brand.trim() || "Label not verified", observed_unit: form.unit.trim() || "Unit not identified", count_note: `Shelf/area: ${form.area.trim()}. ${form.note.trim()}`,
        physical_observation: { ...(form.review_key ? { review_key: form.review_key, catalogue_sha256: pack.catalogue.sha256 } : {}), quantity: form.quantity === "" ? null : form.quantity, stock_form: form.stock_form, batch_label: form.batch.trim() || null, lot_number: form.lot.trim() || null, expiry_date: form.expiry || null, captured_at: new Date().toISOString() } });
      setForm(null); setDraftStatus(""); await refresh(); setMessage(`${form.name}: saved on this device, waiting to sync. You can keep counting without internet.`);
      requestAnimationFrame(() => { if (entrySection.current) return; searchSection.current?.scrollIntoView({ behavior: "instant", block: "start" }); searchSection.current?.querySelector("input")?.focus({ preventScroll: true }); });
    } catch (e) { setError(`Not saved: ${(e as Error).message}. Keep this form open.`); } finally { setBusy(false); }
  }
  async function sync() {
    if (!pack) return; setBusy(true); setError(""); setMessage("");
    try { const total = await syncOfflineEntries(pack.actor.id, pack.count.id, () => { void refresh(); }); await refresh(); setMessage(`${total} observation(s) saved online for supervisor review. No stock was posted.`); }
    catch (e) { setError(e instanceof ApiError && e.status === 401 ? "Your sign-in expired. Sign in with the same staff account, then return here and tap Sync. Your entries remain on this device." : `Sync stopped: ${(e as Error).message}. Unsynced entries remain on this device.`); await refresh(); }
    finally { setBusy(false); }
  }
  function backup() {
    if (!pack) return;
    const blob = new Blob([JSON.stringify({ count: pack.count, recorded_by: pack.actor.label, exported_at: new Date().toISOString(), observations: entries.map(e => ({ state: e.state, ...e.body })) }, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob), link = document.createElement("a"); link.href = url; link.download = `${pack.count.number}-device-copy.json`; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return <main className={styles.workspace}>
    <header className={styles.header}><div><Link href="/counts">← Online count sessions</Link><h1>Offline counting</h1><p>Prepare on WiFi, count on this device, then reconnect and sync.</p></div><div><span className={styles.connection} role="status">{online ? "Connected · sync is available" : "Offline · save on this device"}</span>{!online ? <button type="button" className={styles.secondary} disabled={busy} onClick={() => void loadOnline()}>Check connection</button> : null}</div></header>
    {error ? <div className={styles.error} role="alert">{error} <a href="/login?next=%2Fcounts%2Foffline">Sign in</a></div> : null}
    {message ? <p className={styles.success} role="status">{message}</p> : null}
    <section className={styles.card}><details open={showSetup} onToggle={event => setShowSetup(event.currentTarget.open)}><summary className={styles.setupSummary}>Prepare this device on WiFi</summary><p>Start a count online for your actual storage area. Choose that count below and prepare a copy on the device you will carry. Keep using the same staff account.</p>
      {state?.actor ? <p>Counting as <strong>{state.actor.label}</strong></p> : <p>Sign in while connected to prepare or reopen your saved counts.</p>}
      {online && countListReady && !countOptions.length ? <p role="status"><strong>No open counts to prepare.</strong> Start a count online first. Any copies already on this device stay below.</p> : null}
      <form onSubmit={event => void prepare(event)} className={styles.toolbar}><label>Open count to prepare<select ref={prepareSelect} required value={prepareId} onChange={e => setPrepareId(e.target.value)}><option value="">Choose an open count</option>{countOptions.map(c => <option key={c.id} value={c.id}>{c.count_number} · {c.location_name}</option>)}</select></label><button disabled={!online || busy || !countOptions.length}>{busy ? "Please wait…" : "Prepare offline copy"}</button><Link href="/counts">Start or find a count</Link></form>
    </details></section>
    {(state?.packs.length || 0) > 1 ? <section className={styles.card}><label>Prepared count on this device<select value={selectedId} onChange={e => setSelectedId(e.target.value)}>{!pack ? <option value="">Choose a saved count</option> : null}{state?.packs.map(p => <option key={p.count.id} value={p.count.id}>{p.count.number} · {p.count.location_label}</option>)}</select></label></section> : null}
    {pack ? <>
      <section className={styles.card}><div className={styles.sectionHeading}><div><h2>{pack.count.number}</h2><p>Counting as <strong>{pack.actor.label}</strong> · {pack.count.location_label}</p><p>{pack.catalogue.total} ingredient and preparation names · prepared {new Date(pack.prepared_at).toLocaleString()}</p></div><div><strong>{pending.length} waiting to sync</strong><p>{entries.filter(e => e.state === "synced").length} saved online</p></div></div>
        <div className={styles.toolbar}><button type="button" onClick={() => void sync()} disabled={!online || busy || !pending.length}>{busy ? "Please wait…" : "Sync saved counts"}</button><button type="button" className={styles.secondary} onClick={backup} disabled={!entries.length}>Download a backup copy</button>{online && entries.length && !pending.length ? <Link href={`/counts/${pack.count.id}`}>Open online count for review handoff</Link> : null}</div>
        <p>Entries stay on this device until synced. Do not clear Safari data or switch devices before syncing. Your supervisor reviews these observations before any stock adjustment.</p>
      </section>
      <section className={styles.card} ref={searchSection}><h2>Find what you are counting</h2><div className={styles.toolbar}><label>Search ingredients<input value={search} onChange={e => setSearch(e.target.value)} placeholder="Type a product or preparation" /></label><label>Stock type<select value={kind} onChange={e => setKind(e.target.value)}><option value="">All stock types</option><option value="RAW_PURCHASED">Purchased ingredients</option><option value="STOCKED_SEMI">Prepared stock</option><option value="PACKAGING">Packaging</option></select></label><button className={styles.secondary} type="button" onClick={() => void choose()}>Record an unlisted item</button></div>
        <p>{candidates.length} matching names{candidates.length > 30 ? " · refine your search to see more" : ""}</p><div className={styles.candidates}>{candidates.slice(0, 30).map(row => <button type="button" key={row.review_key} onClick={() => void choose(row)} aria-label={`Record ${row.name}`}><strong>{row.name}</strong><span>{row.category} · {row.kind === "STOCKED_SEMI" ? "Prepared stock" : row.kind === "PACKAGING" ? "Packaging" : "Purchased"}</span></button>)}</div>
      </section>
      {form && form.actor_id === pack.actor.id && form.count_id === pack.count.id ? <section className={styles.card} ref={entrySection}><h2>Record {form.name || "an unlisted item"}</h2><form onSubmit={event => void save(event)} className={styles.entryForm}>
        <label>Item or preparation name<input required maxLength={180} value={form.name} onChange={e => field("name", e.target.value)} /></label><label>Category<input required maxLength={120} value={form.category} onChange={e => field("category", e.target.value)} /></label>
        <label>Observed quantity · leave blank if unknown<input type="number" min="0" step="0.0001" inputMode="decimal" value={form.quantity} onChange={e => field("quantity", e.target.value)} /></label><label>Actual count unit<input required={form.quantity !== "" && Number(form.quantity) > 0} maxLength={80} placeholder="kg, g, L, pieces, or the actual pack label" value={form.unit} onChange={e => field("unit", e.target.value)} /></label>
        <label>Actual shelf or area<input required maxLength={120} value={form.area} onChange={e => field("area", e.target.value)} /></label><label>Brand and pack label, if known<input maxLength={180} value={form.brand} onChange={e => field("brand", e.target.value)} /></label>
        <label>Physical stock form<select value={form.stock_form} onChange={e => field("stock_form", e.target.value)}>{stockForms.map(s => <option key={s}>{s}</option>)}</select></label><label>Actual batch label · current or trial<input maxLength={100} value={form.batch} onChange={e => field("batch", e.target.value)} /></label>
        <label>Lot number, if printed<input maxLength={100} value={form.lot} onChange={e => field("lot", e.target.value)} /></label><label>Expiry date, if printed<input type="date" value={form.expiry} onChange={e => field("expiry", e.target.value)} /></label>
        <label className={styles.wide}>Note or uncertainty<textarea maxLength={350} value={form.note} onChange={e => field("note", e.target.value)} /></label>
        <p className={styles.wide}>Only enter zero after physically checking. Use separate entries for different batches, brands or units; do not repeat stock already counted elsewhere.</p>
        <div className={styles.toolbar}><button disabled={busy}>{busy ? "Saving…" : "Save on this device"}</button><span role="status">{draftStatus}</span></div>
      </form></section> : null}
      <section className={styles.card}><h2>Saved observations on this device</h2>{!entries.length ? <p>No observations saved yet. Find an ingredient above to begin.</p> : <ul className={styles.entries}>{entries.map(entry => <li key={entry.id}><div><strong>{entry.body.item_name}</strong><p>{entry.body.physical_observation.quantity ?? "Quantity unknown"} {entry.body.observed_unit} · {entry.body.physical_observation.stock_form}</p><p>{entry.body.count_note}</p><small>Device time: {new Date(entry.body.physical_observation.captured_at).toLocaleString()}</small></div><div><strong>{entry.state === "synced" ? "Saved online" : entry.error ? "Waiting · check sync message" : "Saved on device · waiting to sync"}</strong>{entry.error ? <p>{entry.error}</p> : null}{!entry.attempted && entry.state === "pending" ? <button type="button" className={styles.secondary} onClick={() => { if (window.confirm("Remove this unsent observation from this device?")) void removeUnsentEntry(entry.id).then(refresh).catch(e => setError((e as Error).message)); }}>Remove unsent entry</button> : null}</div></li>)}</ul>}</section>
    </> : null}
  </main>;
}
