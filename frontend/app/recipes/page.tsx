"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../../lib/api";
import { OfflineActor, offlineApi, offlineState, rememberOfflineActor, verifyOfflineActor } from "../../lib/offlineCounts";
import { RecipeCard, RecipePack, prepareRecipeShell, pruneRecipeCopies, recipeCopies, removeRecipe, storeRecipe, storePlaybook } from "../../lib/offlineRecipes";
import styles from "./reader.module.css";
import { statusTone } from "./reader-presentation";
import TicketLinks from "./ticket-links";
import { CookCard } from "./cook-card";
import { RecipeChangeInbox, SuggestRecipeChange } from "./recipe-changes";

export default function RecipeLibrary() {
  const [actor, setActor] = useState<OfflineActor | null>(null);
  const [cards, setCards] = useState<RecipeCard[]>([]);
  const [libraryActor, setLibraryActor] = useState("");
  const [copies, setCopies] = useState<RecipePack[]>([]);
  const copiesRef = useRef<RecipePack[]>([]);
  const [selected, setSelected] = useState("");
  const [pack, setPack] = useState<RecipePack | null>(null);
  const [query, setQuery] = useState("");
  const [batch, setBatch] = useState(false);
  const [mode, setMode] = useState("default");
  const [station, setStation] = useState("");
  const [canPublish, setCanPublish] = useState(false);
  const [bookState, setBookState] = useState("");
  const [bookBusy, setBookBusy] = useState(false);
  const [showTools, setShowTools] = useState(false);
  const [showChanges, setShowChanges] = useState(false);
  const [privateFile, setPrivateFile] = useState<File | null>(null);
  const [online, setOnline] = useState(true);
  const [loading, setLoading] = useState(true);
  const [reading, setReading] = useState(false);
  const [error, setError] = useState("");
  const [saveStatus, setSaveStatus] = useState("");
  const [revision, setRevision] = useState(0);
  const request = useRef(0);
  const sheet = useRef<HTMLElement>(null);
  const search = useRef<HTMLInputElement>(null);
  useEffect(() => { copiesRef.current = copies; }, [copies]);

  const local = useCallback(async () => {
    const { actor: current } = await offlineState();
    const saved = current ? await recipeCopies(current.id) : [];
    setActor(current); setCopies(saved); return { current, saved };
  }, []);
  const load = useCallback(async () => {
    request.current++;
    setReading(false);
    setSaveStatus(status => status === "Saving for offline viewing…" ? "Not saved offline: checking the current recipe. Retry after reconnecting if needed." : status);
    setLoading(true); setError(""); setCanPublish(false);
    try {
      await verifyOfflineActor();
      const library = await offlineApi<{ actor: OfflineActor; rows: RecipeCard[]; playbook_manage_allowed?: boolean }>("/recipe-library");
      const current = (await offlineState()).actor;
      if (current?.id !== library.actor.id) throw new Error("Your account changed. Reload the recipe library.");
      await pruneRecipeCopies(library.actor.id, library.rows.map(row => row.key));
      await local(); setCards(library.rows); setCanPublish(!!library.playbook_manage_allowed); setLibraryActor(library.actor.id); setOnline(true); setRevision(value => value + 1);
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) { await rememberOfflineActor(null).catch(() => undefined); setError("Sign in while connected to reopen your recipe copies. They remain on this device."); }
      else if (e instanceof TypeError) setOnline(false);
      else setError((e as Error).message);
      await local().catch(() => undefined);
    } finally { setLoading(false); }
  }, [local]);
  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("batch") === "1") { setBatch(true); setMode("playbook"); }
    const key = new URLSearchParams(window.location.search).get("recipe") || "";
    setSelected(key); if (key.startsWith("source:")) setMode("review"); else if (key.startsWith("live:")) setMode("approved"); else if (key.startsWith("playbook:")) setMode("playbook");
    setOnline(navigator.onLine);
    if (navigator.onLine) void load(); else { void local().catch(e => setError("Offline recipe storage is unavailable: " + (e as Error).message)); setLoading(false); }
    const connection = () => { setOnline(navigator.onLine); if (navigator.onLine) void load(); };
    const back = () => setSelected(new URLSearchParams(window.location.search).get("recipe") || "");
    const changed = () => { void local().catch(() => undefined); };
    const visible = () => { if (document.visibilityState === "visible") { changed(); if (navigator.onLine) void load(); } };
    const channel = typeof BroadcastChannel === "undefined" ? null : new BroadcastChannel("hidden-oasis-offline-counts-v1");
    if (channel) channel.onmessage = changed;
    const expiryCheck = window.setInterval(() => { if (!navigator.onLine) changed(); }, 15000);
    window.addEventListener("online", connection); window.addEventListener("offline", connection); window.addEventListener("popstate", back); window.addEventListener("inventory:offline-counts-changed", changed); document.addEventListener("visibilitychange", visible);
    const cancelRequests = () => { request.current++; };
    return () => { window.clearInterval(expiryCheck); channel?.close(); window.removeEventListener("online", connection); window.removeEventListener("offline", connection); window.removeEventListener("popstate", back); window.removeEventListener("inventory:offline-counts-changed", changed); document.removeEventListener("visibilitychange", visible); cancelRequests(); };
  }, [load, local]);
  useEffect(() => {
    const sequence = ++request.current;
    const cached = copiesRef.current.find(copy => copy.actor.id === actor?.id && copy.recipe.key === selected);
    // Keep the same account and recipe mounted while refreshing its online copy.
    // Different accounts/recipes still reset immediately; a changed content hash
    // will still reset the version-bound prep form in CookCard.
    setPack(current => current?.actor.id === actor?.id && current?.recipe.key === selected ? current : cached || null);
    setSaveStatus(cached ? "Saved on this device" : "");
    if (!selected || !actor) { setReading(false); return; }
    if (!online) { setReading(false); if (!cached) setError("This recipe has not been saved on this device. Reconnect once and open it while signed in."); return; }
    setReading(true); setError("");
    void (async () => {
      try {
        const fresh = await offlineApi<RecipePack>("/recipe-library/" + encodeURIComponent(selected));
        if (sequence !== request.current || fresh.actor.id !== actor.id) return;
        setPack(fresh); setReading(false); setSaveStatus("Saving for offline viewing…");
        try {
          await prepareRecipeShell(); await storeRecipe(fresh, () => sequence === request.current);
          if (sequence !== request.current) return;
          setCopies(await recipeCopies(actor.id)); setSaveStatus("Saved on this device");
        } catch (e) { if (sequence === request.current) setSaveStatus("Not saved offline: " + (e as Error).message); }
      } catch (e) {
        if (sequence !== request.current) return;
        if (e instanceof ApiError && [403, 404, 410].includes(e.status)) { await removeRecipe(actor.id, selected); setCopies(await recipeCopies(actor.id)); setPack(null); setError((e as Error).message); }
        else if (e instanceof ApiError && e.status === 401) { await rememberOfflineActor(null).catch(() => undefined); setPack(null); setError("Your sign-in expired. Sign in with the same account while connected."); }
        else { if (e instanceof TypeError) setOnline(false); if (cached) setError("The current version could not be checked. Showing the saved copy with its original version and approval status."); else setError((e as Error).message); }
      } finally { if (sequence === request.current) setReading(false); }
    })();
  }, [selected, actor?.id, online, revision]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!pack || pack.actor.id !== actor?.id) return;
    const frame = requestAnimationFrame(() => { sheet.current?.scrollIntoView({ behavior: "instant", block: "start" }); sheet.current?.querySelector<HTMLElement>("h2")?.focus({ preventScroll: true }); });
    return () => cancelAnimationFrame(frame);
  }, [pack?.recipe.key, actor?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  function choose(key: string) {
    setError(""); setSelected(key); if (key) setShowTools(false);
    window.history.pushState(null, "", (batch ? "/recipes?batch=1" : "/recipes") + (key ? (batch ? "&" : "?") + "recipe=" + encodeURIComponent(key) : ""));
    if (!key) requestAnimationFrame(() => { search.current?.focus({ preventScroll: true }); search.current?.scrollIntoView({ block: "center", behavior: "instant" }); });
  }
  const ownCopies = copies.filter(copy => copy.actor.id === actor?.id);
  const available = online && actor?.id === libraryActor ? cards : ownCopies.map(copy => copy.recipe);
  const bookRows = available.filter(row => row.kind === "playbook");
  const activeMode = mode === "default" ? (bookRows.length ? "playbook" : "approved") : mode;
  const countApproved = available.filter(row => row.status === "approved").length;
  const countReview = available.length - countApproved - bookRows.length;
  const stations = Array.from(new Set(bookRows.flatMap(row => row.station ? [row.station] : []))).sort();
  const savedKeys = new Set(ownCopies.map(copy => copy.recipe.key));
  const savedBookCount = bookRows.filter(row => savedKeys.has(row.key)).length;
  const searchedTerms = query.toLocaleLowerCase().trim().split(/\s+/).filter(Boolean);
  const matchesText = (row: RecipeCard) => {
    const words = [row.name, row.code, row.version, row.station, row.source_status].join(" ").toLocaleLowerCase();
    return searchedTerms.every(term => words.includes(term));
  };
  const filtered = available.filter(row =>
    (activeMode === "saved" ? savedKeys.has(row.key) : activeMode === "playbook" ? row.kind === "playbook" :
      activeMode === "approved" ? row.status === "approved" : row.status !== "approved" && row.kind !== "playbook")
    && (activeMode !== "playbook" || !station || row.station === station) && matchesText(row));
  const hasFilters = searchedTerms.length > 0 || (activeMode === "playbook" && !!station);
  const otherMatches = searchedTerms.length ? available.filter(matchesText).length : filtered.length;
  function clearFilters() { setQuery(""); setStation(""); search.current?.focus(); }
  async function saveEntirePlaybook() {
    if (!actor || bookBusy) return;
    setBookBusy(true); setBookState("Downloading cook cards and batch pages…");
    try {
      const current = await verifyOfflineActor();
      if (current.id !== actor.id) throw new Error("Your account changed; reopen the library.");
      const bundle = await offlineApi<{ actor: OfflineActor; edition: string; copies: RecipePack[] }>("/recipe-library/playbook");
      if (bundle.actor.id !== actor.id) throw new Error("This edition was requested by a different account.");
      await prepareRecipeShell();
      await storePlaybook(actor.id, bundle.copies);
      const saved = await local();
      if (saved.current?.id !== actor.id) throw new Error("Your account changed; reopen the library.");
      setBookState(`${bundle.copies.length} playbook cards saved on this device.`);
    } catch (e) { setBookState("Playbook not saved: " + (e as Error).message); }
    finally { setBookBusy(false); }
  }
  async function publishPrivateFile() {
    if (!privateFile || bookBusy || !canPublish || actor?.id !== libraryActor) return;
    if (privateFile.size > 9000000) { setBookState("Choose a private recipe package under 9 MB."); return; }
    if (!window.confirm("Replace the current kitchen playbook with this private edition? This does not change recipes, BOMs or stock.")) return;
    setBookBusy(true); setBookState("Publishing private playbook…");
    try {
      const published = await offlineApi<{ edition: string; count: number }>("/recipe-library/playbook", { method: "PUT", body: await privateFile.text() });
      setPrivateFile(null); setStation(""); setMode("playbook"); setShowTools(false);
      await load();
      setBookState(`Published ${published.count} cards • ${published.edition}. Save this edition for offline use.`);
    } catch (e) { setBookState("Playbook not published: " + (e as Error).message); }
    finally { setBookBusy(false); }
  }
  const detail = pack?.recipe.key === selected && pack.actor.id === actor?.id ? pack : null;
  const focusView = selected.startsWith("playbook:");
  const libraryView = !selected;

  return <main className={styles.reader + (libraryView ? " " + styles.libraryPage : "")}>
    <header className={styles.header + (detail?.recipe.cook_view ? " " + styles.compactHeader : "")}>
      <div><Link href="/counts" prefetch={false}>← Inventory &amp; counts</Link>
        <p className={styles.eyebrow}>Hidden Oasis · Kitchen field guide</p>
        <h1>{batch ? "Batch Prep" : "Recipe library"}</h1>{batch && <p>Choose a recipe. Check the part you want to make.</p>}
      </div>
      <div className={styles.connection}>
        <strong role="status" data-online={online}>{online ? "Connected" : "Offline · saved copies"}</strong>
        <button aria-label="Check connection / refresh" onClick={() => void load()} disabled={loading}>Refresh</button>
      </div>
    </header>
    <div className={styles.accountLine}>{actor
      ? <p>Viewing as <strong>{actor.label}</strong><span className={libraryView && bookRows.length > 0 ? "sr-only" : undefined}> · {ownCopies.length} recipe copies saved on this device</span></p>
      : <p><Link href="/login?next=%2Frecipes" prefetch={false}>Sign in</Link> while connected to open your recipes.</p>}</div>
    {error ? <p role="alert" className={styles.warning}>{error}</p> : null}
    <div className={styles.layout + (selected ? " " + styles.hasSelection : "") + (focusView ? " " + styles.focusView : "")}>
      <section className={styles.catalogue} aria-label="Recipe catalogue">
        <div className={styles.findControls}>
          <label>Search recipes<input ref={search} type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Name or code" /></label>
          {activeMode === "playbook" && stations.length ? <label>Station<select value={station} onChange={e => setStation(e.target.value)}><option value="">All stations</option>{stations.map(value => <option key={value}>{value}</option>)}</select></label> : null}
        </div>
        <div className={styles.filters} aria-label="Recipe categories">
          {[...(bookRows.length ? [["playbook", "Playbook (" + bookRows.length + ")"]] : []), ["approved", "Approved (" + countApproved + ")"], ["saved", "Saved on device (" + ownCopies.length + ")"], ...(countReview ? [["review", "Drafts & references (" + countReview + ")"]] : [])].map(([value, label]) =>
            <button key={value} aria-label={label} aria-pressed={activeMode === value} onClick={() => setMode(value)}>
              <span className={value === "saved" || value === "review" ? styles.longTab : undefined}>{label}</span>
              {value === "saved" || value === "review" ? <span className={styles.shortTab} aria-hidden="true">{value === "saved" ? `Saved (${ownCopies.length})` : `Drafts (${countReview})`}</span> : null}
            </button>)}
        </div>
        <div className={styles.indexLine}>
          <div className={styles.indexCount}>
            {actor && (!loading || filtered.length > 0) ? <span className={styles.resultCount} aria-live="polite">{filtered.length} {filtered.length === 1 ? "recipe" : "recipes"}</span> : null}
            {hasFilters && filtered.length ? <button onClick={clearFilters}>Clear filters</button> : null}
          </div>
          {actor && (bookRows.length > 0 || (online && canPublish && actor.id === libraryActor)) ? <div className={styles.indexActions} aria-label="Kitchen playbook tools">
            {bookRows.length ? <span className={styles.offlineTally}>{online ? `${savedBookCount}/${bookRows.length} saved offline` : "Saved copies only"}</span> : null}
            {online && bookRows.length > 0 ? <button aria-label="Save all playbook cards offline" disabled={bookBusy} onClick={() => void saveEntirePlaybook()}>Save all offline</button> : null}
            {online && actor.id === libraryActor && <button type="button" aria-expanded={showChanges} onClick={() => setShowChanges(value => !value)}>{canPublish ? "Approvals" : "Suggestions"}</button>}
            <button className={styles.moreTools} type="button" aria-expanded={showTools} aria-controls="recipe-library-tools" onClick={() => setShowTools(value => !value)}><span aria-hidden="true">···</span><span className="sr-only">Offline and library settings</span></button>
          </div> : null}
        </div>
        <div id="recipe-library-tools" hidden={!showTools}>
          {actor ? <section className={styles.playbookTools} aria-label="Offline and edition settings">
            <div className={styles.playbookOptions}>
              {online && canPublish && actor.id === libraryActor && <TicketLinks />}
              <details><summary>About offline copies</summary><p>Use the same device, browser and account. Private tabs and clearing browser data can erase copies. After a layout change or a new edition, reopen online and save the playbook again.</p></details>
              {online && canPublish && actor.id === libraryActor ? <details><summary>Install a private playbook edition</summary><p>Upload the owner’s playbook JSON. It is not added to Git or production BOMs.</p><label>Private playbook file<input type="file" accept=".json,application/json" onChange={e => setPrivateFile(e.target.files?.[0] || null)}/></label><button disabled={!privateFile || bookBusy} onClick={() => void publishPrivateFile()}>Publish to kitchen library</button></details> : null}
            </div>
          </section> : null}
        </div>
        {showChanges && online && actor && actor.id === libraryActor && <RecipeChangeInbox key={actor.id} owner={canPublish} onApproved={() => void load()} />}
        {bookState ? <p role="status" className={styles.downloadStatus}>{bookState}</p> : null}
        {loading ? <p role="status" className={filtered.length ? "sr-only" : undefined}>Checking the recipe library…</p> : null}
        {!filtered.length && !loading ? <div className={styles.emptyResults}>
          <h3>{hasFilters ? "No matches in this view" : activeMode === "saved" ? "No recipes saved yet" : activeMode === "approved" ? "No approved recipes yet" : "No recipe references here"}</h3>
          <p>{hasFilters ? (otherMatches ? "Try a different recipe category or station." : "Check the spelling or try a shorter search.") : activeMode === "saved" ? "Open a recipe online to save it automatically, or save the whole playbook." : activeMode === "approved" ? "Only released recipes appear here. Check the playbook for clearly marked kitchen trials." : "Try another recipe category."}</p>
          {hasFilters ? <button onClick={clearFilters}>Clear search and station</button> : null}
        </div> : null}
        <ul className={styles.cards}>{filtered.map(row => {
          const label = row.kind === "playbook" ? row.source_status : row.status === "approved" ? "Approved kitchen recipe" : row.formulation_role === "control_reference" || row.formulation_role === "control" ? "Original control · not released" : "Draft / trial · not released";
          return <li key={row.key}><button aria-current={selected === row.key ? "true" : undefined} onClick={() => choose(row.key)}>
            <span className={styles.cardMeta}>{row.code}{row.kind === "recipe" ? " · version " + row.version : row.kind === "playbook" && row.station ? " · " + row.station : row.kind === "source" ? " · Source reference" : ""}</span>
            <strong>{row.name}</strong>
            <span className={styles.cardBottom}><span className={styles.statusBadge} data-tone={statusTone(label, row.kind === "recipe" && row.status === "approved")}>{label}</span>
              {savedKeys.has(row.key) && activeMode !== "saved" && (activeMode !== "playbook" || savedBookCount !== bookRows.length) ? <small>Saved on this device</small> : null}</span>
            <span className={styles.indexArrow} aria-hidden="true">→</span>
          </button></li>;
        })}</ul>
      </section>
      <section className={styles.sheet} ref={sheet} aria-label="Recipe reading area">
        {selected && !detail?.recipe.cook_view ? <button className={styles.back} onClick={() => choose("")}>← All recipes</button> : null}
        {reading ? <p role="status">Checking this recipe version…</p> : null}
        {detail?.recipe.cook_view ? <>
          <p role="status" className={styles.storageNote}>{saveStatus}{!online ? " · Offline snapshot" : ""}</p>
          {saveStatus.startsWith("Not saved") && online ? <button onClick={() => setRevision(value => value + 1)}>Retry offline save</button> : null}
          {online && actor?.id === libraryActor && !reading && <SuggestRecipeChange key={detail.actor.id + ":" + detail.recipe.code} code={detail.recipe.code} />}
          <CookCard pack={detail} choose={choose} />
        </> : detail ? <>
          <div className={detail.recipe.status === "approved" ? styles.approved : styles.draft}><strong>{detail.recipe.status === "approved" ? "Approved recipe snapshot" : "Draft reference — not production approved"}</strong><p>{detail.recipe.status === "approved" ? "Use the recorded version. Reconnect before production to verify it is still current." : "For source review and controlled kitchen trials only. Viewing or saving does not approve or activate it."}</p></div>
          <h2 tabIndex={-1}>{detail.recipe.name}</h2><p>{detail.recipe.code}{detail.recipe.kind === "recipe" ? " · version " + detail.recipe.version : " · R15 source reference"} · {detail.recipe.formulation_role.replaceAll("_", " ")}</p>
          <div className={styles.saveState}><strong role="status">{saveStatus}</strong><p>Last checked {new Date(detail.saved_at).toLocaleString()} · {detail.recipe.source_status || detail.recipe.status}</p>{saveStatus.startsWith("Not saved") && online ? <button onClick={() => setRevision(value => value + 1)}>Retry offline save</button> : null}{ownCopies.some(copy => copy.recipe.key === detail.recipe.key) ? <button onClick={() => { if (window.confirm("Remove this recipe copy from this device? The online recipe and inventory counts stay unchanged.")) void removeRecipe(detail.actor.id, detail.recipe.key).then(async () => { setCopies(await recipeCopies(detail.actor.id)); setSaveStatus("Offline copy removed"); if (!online) setPack(null); }).catch(e => setError((e as Error).message)); }}>Remove device copy</button> : null}</div>
          <h3>Batch yield</h3><p>{detail.recipe.yield.quantity !== null ? detail.recipe.yield.quantity + " " + (detail.recipe.yield.unit || "unit not recorded") : "Not verified"} · {detail.recipe.yield.source}</p>
          {detail.recipe.status !== "approved" && /stock|broth|knorr|bouillon/i.test(detail.recipe.name + " " + detail.recipe.ingredients.map(line => line.name).join(" ")) ? <p className={styles.warning}>Commercial Knorr stock bases are the current direction. Homemade-stock passages remain historical references; no unverified dilution or stock formulation is released here.</p> : null}
          <h3>Ingredients for this version</h3>{detail.recipe.ingredients.length ? <div className={styles.tableWrap} tabIndex={0} role="region" aria-label="Recipe ingredients — scroll horizontally"><table><thead><tr><th>Ingredient</th><th>Quantity / unit</th><th>Version or review note</th></tr></thead><tbody>{detail.recipe.ingredients.map((line, index) => <tr key={index}><td>{line.name}</td><td>{line.quantity || "Unresolved"} {line.unit || "unit not recorded"}{line.optional ? " · optional / unresolved selection" : ""}</td><td>{line.component ? <button onClick={() => choose(line.component!)}>Open selected component version</button> : "Immediate ingredient"}{line.issues.length ? <p>{line.issues.join(" · ").replaceAll("_", " ").toLowerCase()}</p> : null}{line.waste_factor && Number(line.waste_factor) > 0 ? <p>Recorded waste factor: {line.waste_factor}</p> : null}</td></tr>)}</tbody></table></div> : <p>No complete ingredient formulation is recorded. Obtain the source before preparation.</p>}
          <h3>Preparation notes</h3><p className={styles.notes}>{detail.recipe.notes || "No preparation method is recorded in this recipe. Check the original source or ask the supervisor."}</p><p>{detail.recipe.guidance}</p>
          <h3>Allergen check</h3><p>{detail.recipe.allergen_note}</p>
          {detail.recipe.release_blockers.length ? <details className={styles.holds}><summary>Unresolved release checks ({detail.recipe.release_blockers.length})</summary><ul>{detail.recipe.release_blockers.map(hold => <li key={hold}>{hold.replaceAll("_", " ").toLowerCase()}</li>)}</ul></details> : null}
          {detail.recipe.source_evidence.length ? <section><h3>Original source pages and method</h3><p>These complete source pages preserve the original layout. A page may contain other recipes or historical versions. Match this recipe code and follow its release status.</p>{detail.recipe.source_evidence.map(source => <details key={source.sha256} className={styles.source}><summary>{source.label} · saved with this recipe</summary><div className={styles.sourceImage} tabIndex={0} role="region" aria-label={source.label + " — scroll sideways for original layout"}>
            {/* Source photographs/layouts are supplied evidence, not optimized public assets. */}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={source.image} alt={"Original recipe source: " + source.label} />
          </div>{source.text ? <details><summary>Read extracted source text</summary><pre>{source.text}</pre></details> : null}</details>)}</section> : null}
          {detail.recipe.source ? <p className={styles.sourceLabel}>Source: {detail.recipe.source}</p> : null}
        </> : selected && !reading ? <div className={styles.emptyResults}><h2>Recipe not open</h2><p>Return to the library to choose an available or saved copy.</p></div> : null}
      </section>
    </div>
  </main>;
}
