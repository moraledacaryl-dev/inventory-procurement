"use client";

import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../lib/api";
import { CountObservation } from "./CountExceptionsPanel";
import { combineCount } from "./CountQuantityHelper";
import { Can } from "./SessionContext";
import styles from "./IngredientCountChecklist.module.css";

type Candidate = { review_key: string; name: string; kind: string; category: string };
type Checklist = { version: string; sha256: string; total: number; counts: Record<string, number>; rows: Candidate[] };
const types: Record<string, string> = { RAW_PURCHASED: "Purchased ingredient", STOCKED_SEMI: "Prepared stock", PACKAGING: "Packaging" };
const PAGE_SIZE = 20;

function starterUnit(row: Candidate) {
  if (row.name === "Whole shell eggs") return "pieces";
  if (row.review_key === "RM-066" && /^(?:Dairy )?all-purpose cream$/i.test(row.name)) return "mL";
  if (row.category === "Produce" && /\b(?:carrots?|onions?|tomatoes?|tomato|lettuce|cucumber|potatoes?|potato|cabbage|cauliflower|broccoli|eggplants?|peppers?|celery|okra|garlic|ginger|shallots?|leeks?|beans?|pechay|chili|chilies|chillies|herbs?|basil|parsley|cilantro|coriander|dill|mint)\b/i.test(row.name)) return "g";
  return "";
}
function printedUnit(label: string) {
  const reported = Array.from(label.matchAll(/\b[0-9]+(?:[.,][0-9]+)?\s*(kilograms?|kg|grams?|g|milliliters?|millilitres?|ml|liters?|litres?|l|pieces?|pcs?)\b/gi))
    .map(match => {const u=match[1].toLowerCase();return /^(kg|kilo)/.test(u)?"kg":/^(g|gram)/.test(u)?"g":/^(ml|milli)/.test(u)?"mL":/^l/.test(u)?"L":"pieces"});
  const units=Array.from(new Set(reported));
  return units.length===1 ? units[0] : "";
}
const metricOptions: Record<string,[string,string]> = {g:["kg","0.001"],kg:["g","1000"],ml:["L","0.001"],l:["mL","1000"]};
function converted(quantity: string, unit: string) {
  const other=metricOptions[unit.trim().toLowerCase()];
  if (quantity && other) {
    try { return combineCount(quantity,other[1],"") + " " + other[0]; } catch { return ""; }
  }
  return "";
}
function packSummary(count: string, printed: string, unit: string) {
  if (!/^[1-9][0-9]{0,6}$/.test(count) || !/^[0-9]{1,8}(?:\.[0-9]{1,4})?$/.test(printed) || Number(printed)<=0) return "";
  try { return "Sealed packs: " + count + " × " + printed + " " + unit + " from label; total " + combineCount(count,printed,"") + " " + unit + "."; }
  catch { return ""; }
}

export function IngredientCountChecklist({ countId, observations = [], open = false, unsaved = false, onSaved, onDirtyChange }: {
  countId?: string; observations?: CountObservation[]; open?: boolean; unsaved?: boolean; onSaved?: () => Promise<void>; onDirtyChange?: (dirty: boolean) => void;
}) {
  const [catalogue, setCatalogue] = useState<Checklist | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [search, setSearch] = useState("");
  const [kind, setKind] = useState("");
  const [category, setCategory] = useState("");
  const [recorded, setRecorded] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Candidate | null>(null);
  const [quantity, setQuantity] = useState("");
  const [lastShelf,setLastShelf] = useState("");
  const [unit,setUnit] = useState("");
  const [label,setLabel] = useState("");
  const [packCount,setPackCount] = useState("");
  const [packSize,setPackSize] = useState("");
  const [packUnit,setPackUnit] = useState("g");
  const [evidence,setEvidence] = useState("");
  const draftEvidence=packSummary(packCount,packSize,packUnit);
  const labelUnit=printedUnit(label);
  const unitSuggestion=labelUnit||(selected?starterUnit(selected):"");
  const equivalent=converted(quantity,unit);
  const [busy, setBusy] = useState(false);
  const [requestKey, setRequestKey] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const entryRef = useRef<HTMLFormElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  useEffect(() => { if (!selected) return; const frame = requestAnimationFrame(() => { if (entryRef.current?.contains(document.activeElement)) return; entryRef.current?.scrollIntoView({ behavior: "instant", block: "start" }); entryRef.current?.querySelector<HTMLInputElement>('input[name="quantity"]')?.focus({ preventScroll: true }); }); return () => cancelAnimationFrame(frame); }, [selected]);
  useEffect(() => { let active = true; api<Checklist>("/counts/ingredient-checklist").then(value => { if (active) setCatalogue(value); }).catch(e => { if (active) setError((e as Error).message); }); return () => { active = false; }; }, []);
  useEffect(() => { if (!dirty) return; const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); }; window.addEventListener("beforeunload", warn); return () => window.removeEventListener("beforeunload", warn); }, [dirty]);
  useEffect(() => { onDirtyChange?.(dirty); }, [dirty, onDirtyChange]);
  const saved = useMemo(() => {
    const entries = new Map<string, CountObservation[]>();
    for (const row of observations) {
      const key = row.physical_observation?.review_key;
      if (key && row.status !== "excluded") entries.set(key, [...(entries.get(key) ?? []), row]);
    }
    return entries;
  }, [observations]);
  const available = (catalogue?.rows ?? []).filter(row => !kind || row.kind === kind);
  const groups = new Map<string, number>();
  for (const row of available) groups.set(row.category, (groups.get(row.category) ?? 0) + 1);
  const categories = Array.from(groups.keys()).sort((a, b) => a.localeCompare(b));
  const preferred = ["Produce", "Dairy & eggs", "Kitchen preparation", "Sauces & oils"];
  const quick = [...preferred.filter(name=>groups.has(name)),...categories.filter(name=>!preferred.includes(name))].slice(0,4);
  const inCategory = available.filter(row => !category || row.category === category);
  const recordedInCategory = inCategory.filter(row => saved.has(row.review_key)).length;
  const term = search.trim().toLowerCase();
  const visible = inCategory.filter(row => `${row.name} ${row.category}`.toLowerCase().includes(term) && (!recorded || (recorded === "yes" ? saved.has(row.review_key) : !saved.has(row.review_key))));
  function filterCategory(value: string) { setCategory(value); setPage(1); }
  const pages = Math.max(1, Math.ceil(visible.length / PAGE_SIZE));
  const currentPage = Math.min(page, pages);
  function choose(row: Candidate) { if (dirty && !window.confirm("Discard this unsaved observation?")) return; setSelected(row); setQuantity(""); setUnit(starterUnit(row)); setLabel(""); setPackCount(""); setPackSize(""); setPackUnit("g"); setEvidence(""); setRequestKey(null); setDirty(false); setError(""); setMessage(""); }
  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault(); if (!selected || !catalogue || !countId) return;
    const data = new FormData(e.currentTarget);
    const area = String(data.get("area") ?? "").trim();
    const note = String(data.get("note") ?? "").trim();
    const countNote=[`Shelf/area: ${area}.`,evidence,note].filter(Boolean).join(" ");
    if (countNote.length > 500) { setError("Shorten the note so the shelf and package evidence can be saved."); return; }
    const key = requestKey ?? crypto.randomUUID(); setRequestKey(key); setBusy(true); setError(""); setMessage("");
    try {
      await api(`/counts/${countId}/exceptions`, { method: "POST", body: JSON.stringify({
        request_key: key, item_name: String(data.get("name") ?? "").trim() || selected.name, category: selected.category,
        brand_pack: String(data.get("brand_pack") ?? "").trim() || "Label not verified",
        observed_unit: String(data.get("unit") ?? "").trim() || "Unit not identified",
        count_note: countNote,
        physical_observation: { review_key: selected.review_key, catalogue_sha256: catalogue.sha256,
          quantity: quantity === "" ? null : quantity, stock_form: data.get("stock_form"),
          batch_label: data.get("batch_label") || null, lot_number: data.get("lot_number") || null, expiry_date: data.get("expiry_date") || null },
      }) });
      const name = selected.name;
      setLastShelf(area);
      setDirty(false); setSelected(null); setQuantity(""); setRequestKey(null);
      await onSaved?.(); requestAnimationFrame(() => { if (entryRef.current) return; searchRef.current?.scrollIntoView({ behavior: "instant", block: "center" }); searchRef.current?.focus({ preventScroll: true }); }); setMessage(`${name}: observation saved. You can leave and resume this count.`);
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  return <section className={`card section-gap ingredient-count-checklist ${styles.picker}`} aria-label="Ingredient counting checklist">
    <header className={styles.header}><div><h2>Ingredient and prepared-stock checklist</h2><p>Choose a category or search for a name.</p></div>
      {countId && open ? <Can permission="counts.create"><a href="#report-count-observation" onClick={() => {
        const target=document.getElementById("report-count-observation");
        if(target instanceof HTMLDetailsElement){target.open=true; target.querySelector("summary")?.focus({preventScroll:true});}
      }}>Report a missing item or unclear count</a></Can> : null}
    </header>
    {error ? <p role="alert" className="field-error">{error}</p> : null}
    {message ? <p role="status">{message}</p> : null}
    {!catalogue ? <p>{error ? "The checklist could not be loaded. Reload this page to retry." : "Loading ingredient names…"}</p> : <>
      <div className={styles.stats}><strong>{catalogue.total} names available</strong>{countId ? <span>{recordedInCategory} of {inCategory.length} recorded{category ? ` · ${category}` : ""}</span> : null}</div>
      <div className={styles.filters}>
        <label>Search ingredients and preparations<input ref={searchRef} type="search" autoComplete="off" placeholder={category ? `Search ${category}` : "Search all names"} value={search} onChange={e => { setSearch(e.target.value); setPage(1); }} /></label>
        <label>Ingredient category<select value={category} onChange={e=>filterCategory(e.target.value)}><option value="">All categories</option>{categories.map(name=><option key={name}>{name}</option>)}</select></label>
        <label>Stock type<select value={kind} onChange={e => { setKind(e.target.value); filterCategory(""); }}><option value="">All stock types</option>{Object.entries(types).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
        {countId ? <label>Recorded in this count<select value={recorded} onChange={e => { setRecorded(e.target.value); setPage(1); }}><option value="">All names</option><option value="no">Not yet recorded</option><option value="yes">Recorded</option></select></label> : null}
      </div>
      {quick.length ? <div className={styles.quick} role="group" aria-label="Quick ingredient categories"><button type="button" aria-pressed={!category} onClick={()=>filterCategory("")}>All categories</button>{quick.map(name=><button type="button" key={name} aria-pressed={category===name} onClick={()=>filterCategory(name)}>{name}</button>)}</div>:null}
      <p className={styles.progress} role="status">{visible.length} matching names{category ? ` in ${category}` : ""} · page {currentPage} of {pages}</p>
      {selected && open ? <form ref={entryRef} key={selected.review_key} onSubmit={e => void save(e)} onChange={() => setDirty(true)} className={`count-observation-form ingredient-observation-form ${styles.entry}`}>
        <h3>Record: {selected.name}</h3>
        <p>Leave quantity blank if unknown. Enter 0 only if you checked and found none.</p>
        <div className={styles.twoFields}>
        <label>Observed quantity (blank if unknown)<input name="quantity" type="number" min="0" step="0.0001" inputMode="decimal" value={quantity} onChange={e => setQuantity(e.target.value)} /></label>
        <label>Actual count unit<input name="unit" value={unit} onChange={e=>setUnit(e.target.value)} required={quantity !== "" && Number(quantity) > 0} maxLength={80} placeholder="g, kg, L, pieces, or packs" /></label></div>
        {unitSuggestion && unit && (!labelUnit || labelUnit===unit) ? <small>Suggested: {unitSuggestion}. Use the actual unit you measured.</small> : null}
        {labelUnit && labelUnit!==unit ? <div><button type="button" className="secondary" disabled={quantity!==""} onClick={()=>{setUnit(labelUnit);setDirty(true);}}>Use label unit: {labelUnit}</button><small> {quantity!==""?"Change the quantity and unit together if needed.": "Use only if it matches what you counted."}</small></div> : null}
        {equivalent ? <p><output>{equivalent}</output> equivalent. Your actual quantity and unit won’t change.</p> : null}
        <div className={styles.twoFields}><label>Actual shelf or area<input name="area" defaultValue={lastShelf} required maxLength={120} /></label>
        <label>Brand and pack label, if known<input name="brand_pack" value={label} onChange={e=>setLabel(e.target.value)} maxLength={180} placeholder="Copy the actual label; leave blank if unknown" /></label></div>
        <details><summary>Record sealed pack size and count</summary>
          <p>Use identical sealed packs and the net amount printed on the label. Enter the full observed amount above; the pack details only explain it. Do not add these packs a second time. Record any opened stock separately.</p>
          <label>Number of sealed packs<input inputMode="numeric" value={packCount} onChange={e=>setPackCount(e.target.value)}/></label>
          <label>Printed net amount per pack<input inputMode="decimal" value={packSize} onChange={e=>setPackSize(e.target.value)}/></label>
          <label>Printed unit per pack<select value={packUnit} onChange={e=>setPackUnit(e.target.value)}><option>g</option><option>kg</option><option>mL</option><option>L</option><option>pieces</option></select></label>
          {draftEvidence ? <p><output>{draftEvidence}</output></p> : null}
          <button type="button" className="secondary" disabled={!draftEvidence || busy} onClick={()=>{setEvidence(draftEvidence);setDirty(true);}}>Keep pack evidence</button>
        </details>
        {evidence ? <p>{evidence} <button type="button" className="text-button" disabled={busy} onClick={()=>{setEvidence("");setDirty(true);}}>Remove pack evidence</button></p> : null}
        <label>Physical stock form<select name="stock_form" defaultValue={selected.kind === "RAW_PURCHASED" ? "Purchased / raw" : selected.kind === "PACKAGING" ? "Packaging / supplies" : "Prepared: form to verify"}><option>Purchased / raw</option><option>Prepared: form to verify</option><option>Prepared: raw or marinated</option><option>Prepared: cooked</option><option>Prepared: sauce or mixture</option><option>Prepared: dough or baked</option><option>Packaging / supplies</option></select></label>
        <label>Actual batch label / current or trial<input name="batch_label" maxLength={100} placeholder="Copy the label; do not guess" /></label>
        <details><summary>Optional product name, lot, expiry or note</summary>
        <label>Physical product or preparation name<input name="name" defaultValue={selected.name} maxLength={180} /></label>
        <label>Lot number, if printed<input name="lot_number" maxLength={100} /></label>
        <label>Expiry date, if printed<input name="expiry_date" type="date" /></label>
        <label>Note or uncertainty<textarea name="note" maxLength={350} placeholder="Unidentified label, packs plus loose remainder, or what needs checking" /></label>
        </details>
        <p>Use another observation for a different batch, brand or unit. If this product was already counted under the verified worksheet, do not repeat it here.</p>
        <div className="count-actions"><button className="primary" disabled={busy || unsaved}>{busy ? "Saving observation…" : "Save ingredient observation"}</button><button type="button" className="secondary" disabled={busy} onClick={() => { if (!dirty || window.confirm("Discard this unsaved observation?")) { setSelected(null); setDirty(false); } }}>Close entry</button></div>
        {unsaved ? <p>Save the verified worksheet entries before adding this observation.</p> : null}
      </form> : null}
      {countId && open ? <ul className={styles.results} aria-label="Ingredient names">{visible.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE).map(row => <li key={row.review_key}><Can permission="counts.create"><button type="button" disabled={busy || unsaved} onClick={() => choose(row)} aria-label={"Record " + row.name}><span className={styles.item}><strong>{row.name}</strong><span>{row.category}</span></span><span className={styles.action}>{saved.has(row.review_key) ? saved.get(row.review_key)!.length + " saved · Add another" : "Record"}</span></button></Can></li>)}</ul> : <>      <div className="table-wrap count-table-wrap"><table><thead><tr><th>Name</th><th>Stock type</th><th>Recorded</th>{countId && open ? <th>Next step</th> : null}</tr></thead><tbody>{visible.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE).map(row => <tr key={row.review_key}>
        <td data-label="Name">{row.name}<small className="count-base-unit">{row.category}</small></td><td data-label="Stock type">{types[row.kind]}</td>
        <td data-label="Recorded">{saved.has(row.review_key) ? `${saved.get(row.review_key)!.length} saved` : "Not recorded"}</td>
        {countId && open ? <td data-label="Next step"><Can permission="counts.create"><button className="secondary" disabled={busy || unsaved} onClick={() => choose(row)} aria-label={`Record ${row.name}`}>{saved.has(row.review_key) ? "Add another batch or unit" : "Record count"}</button></Can></td> : null}
      </tr>)}</tbody></table></div></>}

      {!visible.length ? <div><p>No names match these filters.</p>{term||kind||category||recorded?<button type="button" className="secondary" onClick={()=>{setSearch("");setKind("");setRecorded("");filterCategory("");searchRef.current?.focus();}}>Clear filters</button>:null}</div> : null}
      {pages > 1 ? <div className="count-actions"><button type="button" className="secondary" disabled={currentPage <= 1} onClick={() => setPage(currentPage - 1)}>Previous ingredient names</button><button className="secondary" disabled={currentPage >= pages} onClick={() => setPage(currentPage + 1)}>Next ingredient names</button></div> : null}
    </>}
  </section>;
}
