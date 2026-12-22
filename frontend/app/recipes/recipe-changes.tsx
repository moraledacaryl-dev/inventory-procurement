"use client";

import { useEffect, useState } from "react";
import { offlineApi } from "../../lib/offlineCounts";
import styles from "./recipe-changes.module.css";

type Group = [string, [string, string][]];
type Section = [string, string[]];
type Content = { ingredients: Group[]; setup: Section[]; method: Section[]; portion_bases: (number | null)[] | null };
type Baseline = Content & { digest: string; code: string };
type Proposal = { id: string; code: string; creator_label: string; created_at: string; status: string; before: Content; after: Content; reason: string; reviewer_label?: string; reviewed_at?: string; review_reason?: string };
const endpoint = "/recipe-library/changes";

export function SuggestRecipeChange({ code }: { code: string }) {
  const [draft, setDraft] = useState<Baseline | null>(null);
  const [reason, setReason] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  async function open() {
    setBusy(true); setMessage("");
    try { const base = await offlineApi<Baseline>(endpoint + "/baseline/" + encodeURIComponent(code)); setDraft({ ...base, portion_bases: base.portion_bases ?? base.ingredients.map(() => null) }); }
    catch (e) { setMessage((e as Error).message); } finally { setBusy(false); }
  }
  async function submit() {
    if (!draft) return;
    setBusy(true); setMessage("");
    try { const { digest, ...content } = draft; await offlineApi(endpoint, { method: "POST", body: JSON.stringify({ ...content, base_digest: digest, reason }) }); setDraft(null); setReason(""); setMessage("Sent to the owner. Keep using the current recipe until approved."); }
    catch (e) { setMessage((e as Error).message); } finally { setBusy(false); }
  }
  return <section className={styles.panel} aria-label="Suggest a recipe change">
    <div className={styles.heading}><div><h3>Recipe improvement</h3><p>Changes take effect only after the owner approves.</p></div>
      {!draft && <button type="button" disabled={busy} onClick={() => void open()}>Suggest a change</button>}</div>
    {draft && <form onSubmit={e => { e.preventDefault(); void submit(); }}>
      <h4>Ingredients &amp; portions</h4>
      {draft.ingredients.map(([name, rows], group) => <details key={group} open={group === 0}><summary>{name}</summary>
        <label>Servings in this group (leave blank if unknown)<input type="number" min={1} max={120} value={draft.portion_bases?.[group] ?? ""} onChange={e => { const bases = [...draft.portion_bases!]; bases[group] = e.target.value === "" ? null : Number(e.target.value); setDraft({ ...draft, portion_bases: bases }); }}/></label>
        {rows.map(([ingredient, quantity], index) => <div className={styles.ingredient} key={index}>
          <label>Ingredient<input required value={ingredient} onChange={e => {const ingredients = structuredClone(draft.ingredients); ingredients[group][1][index][0] = e.target.value; setDraft({...draft, ingredients});}} /></label>
          <label>Quantity &amp; unit<input required value={quantity} onChange={e => {const ingredients = structuredClone(draft.ingredients); ingredients[group][1][index][1] = e.target.value; setDraft({...draft, ingredients});}} /></label>
          <button type="button" aria-label={"Remove ingredient " + (index + 1)} disabled={rows.length === 1} onClick={() => {const ingredients = structuredClone(draft.ingredients); ingredients[group][1].splice(index,1); setDraft({...draft, ingredients});}}>Remove</button>
        </div>)}
        <button type="button" disabled={rows.length >= 45} onClick={() => {const ingredients = structuredClone(draft.ingredients); ingredients[group][1].push(["",""]); setDraft({...draft, ingredients});}}>+ Ingredient</button>
      </details>)}
      {(["setup","method"] as const).map(key => <div key={key}><h4>{key === "setup" ? "Preparation" : "Cooking & service steps"}</h4>
        {draft[key].map(([title, steps], index) => <label key={index}>{title}<textarea required rows={Math.min(7,Math.max(3,steps.length+1))} value={steps.join("\n")} onChange={e => {const next = structuredClone(draft[key]);next[index][1] = e.target.value.split("\n");setDraft({...draft,[key]:next});}} /></label>)}</div>)}
      <label>Why should we change this?<textarea required maxLength={1800} value={reason} onChange={e => setReason(e.target.value)} placeholder="What changed in the kitchen?"/></label>
      <div className={styles.actions}><button type="button" disabled={busy} onClick={() => setDraft(null)}>Cancel</button><button disabled={busy || !reason.trim()} type="submit">Send for approval</button></div>
    </form>}
    {message && <p role="status">{message}</p>}
  </section>;
}
function ContentView({ content }: { content: Content }) {
  return <>{content.ingredients.map(([title, rows], i) => <div key={i}><strong>{title} · {content.portion_bases?.[i] ?? "Unknown"} servings</strong><ul>{rows.map(([name, qty], j) => <li key={j}>{name}: {qty}</li>)}</ul></div>)}{([...content.setup,...content.method]).map(([title, steps], i) => <div key={i}><strong>{title}</strong><ol>{steps.map((step,j) => <li key={j}>{step}</li>)}</ol></div>)}</>;
}
export function RecipeChangeInbox({ owner, onApproved }: { owner: boolean; onApproved: () => void }) {
  const [rows, setRows] = useState<Proposal[]>([]);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [notes,setNotes] = useState<Record<string,string>>({});
  async function load() {setBusy(true);try {setRows(await offlineApi<Proposal[]>(endpoint));setMessage("");}catch(e){setMessage((e as Error).message);}finally{setBusy(false);}}
  useEffect(() => {if(open) void load();},[open]);
  async function review(row: Proposal, decision: "approve"|"reject") {
    setBusy(true);setMessage("");
    try {await offlineApi(endpoint + "/" + encodeURIComponent(row.id) + "/review",{method:"POST",body:JSON.stringify({decision,reason:notes[row.id] ?? ""})});await load();if(decision==="approve") onApproved();}
    catch(e){setMessage((e as Error).message);}finally{setBusy(false);}
  }
  return <section className={styles.panel} aria-label="Recipe change requests">
    <div className={styles.heading}><div><h3>{owner ? "Recipe approvals" : "My recipe suggestions"}</h3><p>{owner ? "Review proposed kitchen instructions." : "Check the owner’s decision."}</p></div><button onClick={() => setOpen(!open)}>{open ? "Close" : "View requests"}</button></div>
    {open && <div><button onClick={() => void load()} disabled={busy}>Refresh</button>{!busy && !rows.length && <p>No suggestions yet.</p>}{rows.map(row => <details key={row.id}>
      <summary>{row.code} · {row.status === "pending" ? "Awaiting approval" : row.status === "approved" ? "Approved" : "Declined"} · {row.creator_label}</summary>
      <p>{new Date(row.created_at).toLocaleString()} · {row.reason}</p><div className={styles.compare}><section><h4>Current at submission</h4><ContentView content={row.before}/></section><section><h4>Proposed</h4><ContentView content={row.after}/></section></div>
      {row.status !== "pending" && <p>{row.reviewer_label} · {row.reviewed_at ? new Date(row.reviewed_at).toLocaleString() : ""} · {row.review_reason}</p>}
      {owner && row.status === "pending" && <><label>Review note<textarea value={notes[row.id] ?? ""} onChange={e => setNotes({...notes,[row.id]:e.target.value})} required maxLength={1800}/></label><div className={styles.actions}><button disabled={busy || !notes[row.id]?.trim()} onClick={() => void review(row,"reject")}>Decline</button><button disabled={busy || !notes[row.id]?.trim()} onClick={() => void review(row,"approve")}>Approve &amp; publish</button></div></>}
    </details>)}</div>}
    {message && <p role="status">{message}</p>}
  </section>;
}
