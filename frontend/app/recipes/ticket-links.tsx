"use client";

import { useState } from "react";
import { offlineApi } from "../../lib/offlineCounts";

type Binding = {
  variant_id: string; sku: string; service_code: string; service_ingredient_groups: number[];
  service_method_sections: number[]; prep_code: string | null; prep_yield: string | null;
};
type Feed = {
  revision: string;
  variants: {id: string; sku: string; name: string; size: string}[];
  cards: {code: string; name: string; label: string; groups: string[]; bases: (number | null)[] | null; methods: string[]}[];
  links: Binding[];
};

const path = "/recipe-library/ticket-links";

export default function TicketLinks() {
  const [data, setData] = useState<Feed>();
  const [variant, setVariant] = useState("");
  const [service, setService] = useState("");
  const [prep, setPrep] = useState("");
  const [batchYield, setBatchYield] = useState("");
  const [groups, setGroups] = useState<number[]>([]);
  const [methods, setMethods] = useState<number[]>([]);
  const [verified, setVerified] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const card = data?.cards.find(row => row.code === service);
  const selected = data?.variants.find(row => row.id === variant);
  const toggle = (list: number[], i: number) => list.includes(i) ? list.filter(v => v !== i) : [...list, i].sort((a, b) => a - b);

  function choose(id: string, feed = data) {
    const existing = feed?.links.find(row => row.variant_id === id);
    setVariant(id); setService(existing?.service_code ?? ""); setPrep(existing?.prep_code ?? "");
    setBatchYield(existing?.prep_yield ?? ""); setGroups(existing?.service_ingredient_groups ?? []);
    setMethods(existing?.service_method_sections ?? []); setVerified(false); setStatus("");
  }
  async function load() {
    setBusy(true); setStatus("");
    try { const feed = await offlineApi<Feed>(path); setData(feed); choose(variant, feed); }
    catch (error) { setStatus((error as Error).message); }
    finally { setBusy(false); }
  }
  async function save() {
    if (!data || !selected || !card || !groups.length || !methods.length || !verified || busy) return;
    const link: Binding = {variant_id: selected.id, sku: selected.sku, service_code: service,
      service_ingredient_groups: groups, service_method_sections: methods, prep_code: prep || null, prep_yield: prep && batchYield.trim() ? batchYield.trim() : null};
    setBusy(true);
    try {
      const result = await offlineApi<{revision: string}>(path + "/" + encodeURIComponent(selected.id),
        {method: "PUT", headers: {"If-Match": data.revision}, body: JSON.stringify(link)});
      setData({...data, revision: result.revision, links: [...data.links.filter(row => row.variant_id !== variant), link]});
      setVerified(false); setStatus("Recipe linked to " + selected.name + " (" + selected.size + "). No stock changed.");
    } catch (error) { setStatus((error as Error).message); }
    finally { setBusy(false); }
  }
  async function unlink() {
    if (!data || !selected || busy || !window.confirm("Remove the kitchen ticket recipe link for this size?")) return;
    setBusy(true);
    try {
      const result = await offlineApi<{revision: string}>(path + "/" + encodeURIComponent(selected.id),
        {method: "DELETE", headers: {"If-Match": data.revision}});
      const next = {...data, revision: result.revision, links: data.links.filter(row => row.variant_id !== variant)};
      setData(next); choose(variant, next); setStatus("Ticket recipe link removed. The recipe and stock are unchanged.");
    } catch (error) { setStatus((error as Error).message); }
    finally { setBusy(false); }
  }
  return <details>
    <summary>Link recipes to kitchen tickets</summary>
    <p>Select the exact sellable size. The ticket reads the published card; nothing is copied into POS stock.</p>
    <button type="button" disabled={busy} onClick={() => void load()}>{data ? "Reload links" : "Load sellable items"}</button>
    {data && <fieldset disabled={busy}>
      <label>Sellable item and size<select value={variant} onChange={e => choose(e.target.value)}>
        <option value="">Select item</option>
        {data.variants.map(row => <option key={row.id} value={row.id}>{row.name} · {row.size} · {row.sku}{data.links.some(link => link.variant_id === row.id) ? " · Linked" : ""}</option>)}
      </select></label>
      {selected && <label>Service card<select value={service} onChange={e => {setService(e.target.value); setGroups([]); setMethods([]); setPrep(""); setBatchYield(""); setVerified(false);}}>
        <option value="">Select service recipe</option>
        {data.cards.map(row => <option key={row.code} value={row.code}>{row.name} · {row.code} · {row.label}</option>)}
      </select></label>}
      {data.links.some(link => link.variant_id === variant) && <button type="button" onClick={() => void unlink()}>Remove ticket recipe link</button>}
      {card && <>
        <fieldset><legend>Ingredients per order</legend>
          {card.groups.map((group, i) => card.bases?.[i] === 1 && <label key={i}><input type="checkbox" checked={groups.includes(i)} onChange={() => { setGroups(toggle(groups, i)); setVerified(false); }}/>{group}</label>)}
          {!card.bases?.includes(1) && <p>This card has no confirmed per-order ingredient group.</p>}
        </fieldset>
        <fieldset><legend>Service steps</legend>
          {card.methods.map((method, i) => <label key={i}><input type="checkbox" checked={methods.includes(i)} onChange={() => { setMethods(toggle(methods, i)); setVerified(false); }}/>{method}</label>)}
        </fieldset>
        <label>Preparation card (optional)<select value={prep} onChange={e => { setPrep(e.target.value); setBatchYield(""); setVerified(false); }}>
          <option value="">No prep card</option>
          {data.cards.filter(row => row.code !== service).map(row => <option key={row.code} value={row.code}>{row.name} · {row.code} · {row.label}</option>)}
        </select></label>
        {prep && <label>Batch yield, as recorded<input maxLength={100} value={batchYield} onChange={e => { setBatchYield(e.target.value); setVerified(false); }} placeholder="e.g. 8 portions" /></label>}
        <label><input type="checkbox" checked={verified} onChange={e => setVerified(e.target.checked)}/>I verified the recipe and serving size for this item.</label>
        <button type="button" disabled={!verified || !groups.length || !methods.length || busy} onClick={() => void save()}>Save ticket recipe link</button>
      </>}
    </fieldset>}
    <p role="status">{status}</p>
  </details>;
}
