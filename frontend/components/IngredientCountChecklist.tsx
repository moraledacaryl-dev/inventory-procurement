"use client";

import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../lib/api";
import { CountObservation } from "./CountExceptionsPanel";
import { Can } from "./SessionContext";

type Candidate = { review_key: string; name: string; kind: string; category: string };
type Checklist = { version: string; sha256: string; total: number; counts: Record<string, number>; rows: Candidate[] };
const types: Record<string, string> = { RAW_PURCHASED: "Purchased ingredient", STOCKED_SEMI: "Prepared stock", PACKAGING: "Packaging" };
const PAGE_SIZE = 20;

export function IngredientCountChecklist({ countId, observations = [], open = false, unsaved = false, onSaved, onDirtyChange }: {
  countId?: string; observations?: CountObservation[]; open?: boolean; unsaved?: boolean; onSaved?: () => Promise<void>; onDirtyChange?: (dirty: boolean) => void;
}) {
  const [catalogue, setCatalogue] = useState<Checklist | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [search, setSearch] = useState("");
  const [kind, setKind] = useState("");
  const [recorded, setRecorded] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Candidate | null>(null);
  const [quantity, setQuantity] = useState("");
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
  const visible = catalogue?.rows.filter(row => (!kind || row.kind === kind) && `${row.name} ${row.category}`.toLowerCase().includes(search.toLowerCase()) && (!recorded || (recorded === "yes" ? saved.has(row.review_key) : !saved.has(row.review_key)))) ?? [];
  const pages = Math.max(1, Math.ceil(visible.length / PAGE_SIZE));
  const currentPage = Math.min(page, pages);
  function choose(row: Candidate) { if (dirty && !window.confirm("Discard this unsaved observation?")) return; setSelected(row); setQuantity(""); setRequestKey(null); setDirty(false); setError(""); setMessage(""); }
  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault(); if (!selected || !catalogue || !countId) return;
    const data = new FormData(e.currentTarget);
    const key = requestKey ?? crypto.randomUUID(); setRequestKey(key); setBusy(true); setError(""); setMessage("");
    const area = String(data.get("area") ?? "").trim();
    const note = String(data.get("note") ?? "").trim();
    try {
      await api(`/counts/${countId}/exceptions`, { method: "POST", body: JSON.stringify({
        request_key: key, item_name: data.get("name"), category: selected.category,
        brand_pack: String(data.get("brand_pack") ?? "").trim() || "Label not verified",
        observed_unit: String(data.get("unit") ?? "").trim() || "Unit not identified",
        count_note: `Shelf/area: ${area}. ${note}`.trim(),
        physical_observation: { review_key: selected.review_key, catalogue_sha256: catalogue.sha256,
          quantity: quantity === "" ? null : quantity, stock_form: data.get("stock_form"),
          batch_label: data.get("batch_label") || null, lot_number: data.get("lot_number") || null, expiry_date: data.get("expiry_date") || null },
      }) });
      const name = selected.name;
      setDirty(false); setSelected(null); setQuantity(""); setRequestKey(null);
      await onSaved?.(); requestAnimationFrame(() => { if (entryRef.current) return; searchRef.current?.scrollIntoView({ behavior: "instant", block: "center" }); searchRef.current?.focus({ preventScroll: true }); }); setMessage(`${name}: observation saved. You can leave and resume this count.`);
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  return <section className="card section-gap ingredient-count-checklist" aria-label="Ingredient counting checklist">
    <h2>Ingredient and prepared-stock checklist</h2>
    <p>Find the product on your shelf, then record its actual quantity and unit. These supplied names help identify stock; packs, units and product matches still need supervisor verification. Current batches and kitchen trials must be separate entries.</p>
    {error ? <p role="alert" className="field-error">{error}</p> : null}
    {message ? <p role="status">{message}</p> : null}
    {!catalogue ? <p>{error ? "The checklist could not be loaded. Reload this page to retry." : "Loading ingredient names…"}</p> : <>
      <p><strong>{catalogue.total} names available</strong>: {catalogue.counts.RAW_PURCHASED} purchased ingredients · {catalogue.counts.STOCKED_SEMI} prepared stock · {catalogue.counts.PACKAGING} packaging.{countId ? ` ${saved.size} names have saved observations in this count.` : " Start a count above or choose a saved count below to enter quantities."}</p>
      <div className="count-observation-form">
        <label>Search ingredients and preparations<input ref={searchRef} value={search} onChange={e => { setSearch(e.target.value); setPage(1); }} /></label>
        <label>Stock type<select value={kind} onChange={e => { setKind(e.target.value); setPage(1); }}><option value="">All stock types</option>{Object.entries(types).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
        {countId ? <label>Recorded in this count<select value={recorded} onChange={e => { setRecorded(e.target.value); setPage(1); }}><option value="">All names</option><option value="no">Not yet recorded</option><option value="yes">Recorded</option></select></label> : null}
      </div>
      <p>{visible.length} matching names · page {currentPage} of {pages}. Only enter zero after physically checking; leave unknown quantities blank.</p>
      {selected && open ? <form ref={entryRef} key={selected.review_key} onSubmit={e => void save(e)} onChange={() => setDirty(true)} className="count-observation-form ingredient-observation-form">
        <h3>Record: {selected.name}</h3>
        <label>Physical product or preparation name<input name="name" defaultValue={selected.name} required maxLength={180} /></label>
        <label>Observed quantity (blank if unknown)<input name="quantity" type="number" min="0" step="0.0001" inputMode="decimal" value={quantity} onChange={e => setQuantity(e.target.value)} /></label>
        <label>Actual count unit<input name="unit" required={quantity !== "" && Number(quantity) > 0} maxLength={80} placeholder="g, kg, L, pieces, or packs with their label" /></label>
        <label>Actual shelf or area<input name="area" required maxLength={120} /></label>
        <label>Brand and pack label, if known<input name="brand_pack" maxLength={180} placeholder="Copy the actual label; leave blank if unknown" /></label>
        <label>Physical stock form<select name="stock_form" defaultValue={selected.kind === "RAW_PURCHASED" ? "Purchased / raw" : selected.kind === "PACKAGING" ? "Packaging / supplies" : "Prepared: form to verify"}><option>Purchased / raw</option><option>Prepared: form to verify</option><option>Prepared: raw or marinated</option><option>Prepared: cooked</option><option>Prepared: sauce or mixture</option><option>Prepared: dough or baked</option><option>Packaging / supplies</option></select></label>
        <label>Actual batch label / current or trial<input name="batch_label" maxLength={100} placeholder="Copy the label; do not guess" /></label>
        <label>Lot number, if printed<input name="lot_number" maxLength={100} /></label>
        <label>Expiry date, if printed<input name="expiry_date" type="date" /></label>
        <label>Note or uncertainty<textarea name="note" maxLength={350} placeholder="Unidentified label, packs plus loose remainder, or what needs checking" /></label>
        <p>Use another observation for a different batch, brand or unit. If this product was already counted under the verified worksheet, do not repeat it here.</p>
        <div className="count-actions"><button className="primary" disabled={busy || unsaved}>{busy ? "Saving observation…" : "Save ingredient observation"}</button><button type="button" className="secondary" disabled={busy} onClick={() => { if (!dirty || window.confirm("Discard this unsaved observation?")) { setSelected(null); setDirty(false); } }}>Close entry</button></div>
        {unsaved ? <p>Save the verified worksheet entries before adding this observation.</p> : null}
      </form> : null}
      {countId && open ? <ul className="ingredient-cards" aria-label="Ingredient names">{visible.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE).map(row => <li key={row.review_key}><Can permission="counts.create"><button type="button" disabled={busy || unsaved} onClick={() => choose(row)} aria-label={"Record " + row.name}><strong>{row.name}</strong><span>{row.category} · {types[row.kind]}</span><small className={saved.has(row.review_key) ? "recorded-flag" : ""}>{saved.has(row.review_key) ? saved.get(row.review_key)!.length + " saved · add another batch or unit" : "Record quantity and actual unit"}</small></button></Can></li>)}</ul> : <>      <div className="table-wrap count-table-wrap"><table><thead><tr><th>Name</th><th>Stock type</th><th>Recorded</th>{countId && open ? <th>Next step</th> : null}</tr></thead><tbody>{visible.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE).map(row => <tr key={row.review_key}>
        <td data-label="Name">{row.name}<small className="count-base-unit">{row.category}</small></td><td data-label="Stock type">{types[row.kind]}</td>
        <td data-label="Recorded">{saved.has(row.review_key) ? `${saved.get(row.review_key)!.length} saved` : "Not recorded"}</td>
        {countId && open ? <td data-label="Next step"><Can permission="counts.create"><button className="secondary" disabled={busy || unsaved} onClick={() => choose(row)} aria-label={`Record ${row.name}`}>{saved.has(row.review_key) ? "Add another batch or unit" : "Record count"}</button></Can></td> : null}
      </tr>)}</tbody></table></div></>}

      {!visible.length ? <p>No matching names. Use “Report a missing item or unclear count” for anything else you find.</p> : null}
      <div className="count-actions"><button className="secondary" disabled={currentPage <= 1} onClick={() => setPage(currentPage - 1)}>Previous ingredient names</button><button className="secondary" disabled={currentPage >= pages} onClick={() => setPage(currentPage + 1)}>Next ingredient names</button></div>
    </>}
  </section>;
}
