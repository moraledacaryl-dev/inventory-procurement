"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useEffect, useState } from "react";
import type { PrepCorrection } from "../../../lib/prepCorrection";
import { AppShell } from "../../../components/AppShell";
import { Can } from "../../../components/SessionContext";
import { api } from "../../../lib/api";
import { formatDateTime } from "../../../lib/formatters";
import styles from "./review.module.css";

type Receipt = { reviewer: string; reviewed_at: string; note: string };
type Observation = {
  id: string; code: string; edition: string; name: string; batch_label: string; location_name: string;
  prepared_at: string; recorded_at: string; recorded_by: string; actual_servings: number; expected_servings: number | null;
  ingredients: { name: string; quantity: number; unit: string }[]; lot_evidence?: string; notes?: string;
  posting_blockers: string[]; review: Receipt | null; correction?: PrepCorrection | null; production_draft_id?: string | null;
};
type Queue = { actor_id: string; rows: Observation[]; has_next: boolean };
type Filter = "waiting" | "needs_correction" | "reviewed";

function PrepBatch({ row, actor, onChanged }: { row: Observation; actor: string; onChanged: (message: string) => void }) {
  const router = useRouter();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [receipt, setReceipt] = useState(row.review);
  const [reason, setReason] = useState("");
  const [asking, setAsking] = useState(false);
  const correction = row.correction;
  const revised = correction?.revision;
  const actual = revised?.actuals ?? row;

  async function acknowledge(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || receipt) return;
    setBusy(true);
    setError("");
    try {
      const reviewed = await api<Receipt>("/prep-planning/review/" + row.id + "/receipt", {
        method: "PUT", headers: { "X-Prep-Actor": actor }, body: JSON.stringify({ note }),
      });
      setReceipt(reviewed);
      onChanged("Review saved. Open Reviewed to find it again. Stock unchanged.");
    } catch (error) { setError(error instanceof Error ? error.message : "The review could not be saved."); }
    finally { setBusy(false); }
  }

  async function requestCorrection(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !reason.trim()) return;
    setBusy(true); setError("");
    try {
      await api<PrepCorrection>("/prep-planning/review/" + row.id + "/correction-request", {
        method: "PUT", headers: { "X-Prep-Actor": actor }, body: JSON.stringify({ reason }),
      });
      onChanged("Correction requested. Find this batch under Needs correction. Stock unchanged.");
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Could not request a correction."); }
    finally { setBusy(false); }
  }

  async function openProductionDraft() {
    if (busy || !receipt) return;
    setBusy(true); setError("");
    try {
      const result = await api<{ id: string }>("/prep-planning/review/" + encodeURIComponent(row.id) + "/production-draft", {
        method: "PUT", headers: { "X-Prep-Actor": actor },
      });
      if (result.id !== row.id) throw Error("The draft did not match this prep batch. Refresh and try again.");
      router.push("/production/prep-review/draft/" + encodeURIComponent(result.id));
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Could not open Production draft."); }
    finally { setBusy(false); }
  }

  return <details className={styles.batch}>
    <summary>
      <span><strong>{row.name}</strong><small>{row.batch_label} · {row.location_name}</small></span>
      <span className={styles.portions}>{String(actual.actual_servings)} portions</span>
    </summary>
    <div className={styles.detail}>
      <div className={styles.stats}><div><span>Actual yield</span><strong>{String(actual.actual_servings)} portions</strong></div>
        {row.expected_servings != null ? <div><span>Expected yield</span><strong>{String(row.expected_servings)} portions</strong></div> : null}
        <div><span>Inventory impact</span><strong>No stock changes</strong></div></div>
      <p>{row.code} · Playbook {row.edition}<br/>Prepared {formatDateTime(row.prepared_at)} · Saved {formatDateTime(row.recorded_at)} by {row.recorded_by}</p>
      <h3>Actual ingredients</h3>
      <ul className={styles.ingredients}>{actual.ingredients.map((line, index) =>
        <li key={index}><span>{line.name}</span><strong>{String(line.quantity)} {line.unit}</strong></li>)}</ul>
      <p><b>Pack batch label:</b> {row.batch_label}<br/><b>Ingredient lot notes:</b> {actual.lot_evidence || "Not recorded"}</p>
      {actual.notes ? <p><b>Kitchen notes:</b> {actual.notes}</p> : null}
      {correction ? <div className={styles.notice}><b>{revised ? "Corrected actuals submitted" : "Needs correction"}</b><p>{correction.reason} · {correction.requested_by}</p>
        {revised ? <><p>Resubmitted by {revised.submitted_by} · {formatDateTime(revised.submitted_at)}</p>
          <details><summary>See the original log</summary><p>{row.actual_servings} portions · {row.ingredients.map(line => line.name + " " + line.quantity + " " + line.unit).join(" · ")}</p>
          <p>Lot notes: {row.lot_evidence || "None"} · Prep notes: {row.notes || "None"}</p></details></> : null}</div> : null}
      <div className={styles.blocked}><h3>Stock posting unavailable</h3><ul>
        {row.posting_blockers.map(blocker => <li key={blocker}>{blocker}</li>)}
      </ul></div>
      {receipt ? <><p><b>Reviewed by {receipt.reviewer}</b> · {formatDateTime(receipt.reviewed_at)}<br/>Stock unchanged.{receipt.note ? " " + receipt.note : ""}</p>
          {row.production_draft_id === row.id ? <Link className="primary" href={"/production/prep-review/draft/" + encodeURIComponent(row.id)}>Open Production draft</Link>
            : <button className="primary" type="button" disabled={busy} onClick={() => void openProductionDraft()}>{busy ? "Opening draft…" : "Create Production draft"}</button>}
          <p>Brings over the reviewed actuals. It won’t post stock.</p></>
        : correction && !revised ? <p>Waiting for the original cook to resubmit corrected actuals.</p>
        : asking ? <form className={styles.form} onSubmit={requestCorrection}>
          <label>What should the cook correct?<input value={reason} maxLength={500} required onChange={event => setReason(event.target.value)}/></label>
          <button className="primary" disabled={busy || !reason.trim()}>{busy ? "Saving…" : "Send back to cook"}</button>
          <button type="button" className="secondary" disabled={busy} onClick={() => setAsking(false)}>Cancel</button>
        </form> : <form className={styles.form} onSubmit={acknowledge}>
          <label>Review note (optional)<input value={note} maxLength={500} onChange={event => setNote(event.target.value)}/></label>
          <button className="primary" disabled={busy}>{busy ? "Saving…" : "Mark reviewed"}</button>
          {!correction ? <button type="button" className="secondary" disabled={busy} onClick={() => setAsking(true)}>Request correction</button> : null}
        </form>}
      {error ? <p role="alert">{error}</p> : null}
    </div>
  </details>;
}

function PrepQueue() {
  const [filter, setFilter] = useState<Filter>("waiting");
  const [page, setPage] = useState(1);
  const [refresh, setRefresh] = useState(0);
  const [result, setResult] = useState<{ id: string; value: Queue | null; error: string } | null>(null);
  const [notice, setNotice] = useState("");
  const requestKey = filter + ":" + page + ":" + refresh;
  useEffect(() => {
    const controller = new AbortController();
    api<Queue>("/prep-planning/review/queue?status=" + filter + "&page=" + page, { signal: controller.signal })
      .then(value => { if (!controller.signal.aborted) setResult({ id: requestKey, value, error: "" }); })
      .catch(error => { if (!controller.signal.aborted) setResult({ id: requestKey, value: null, error: error.message || "Could not load reviews." }); });
    return () => controller.abort();
  }, [filter, page, requestKey]);
  const current = result?.id === requestKey ? result : null;

  return <section className={styles.queue} aria-label="Kitchen prep review">
    <div className={styles.top}>
      <div className={styles.filters} aria-label="Review status">{(["waiting", "needs_correction", "reviewed"] as const).map(value =>
        <button type="button" key={value} aria-pressed={filter === value} onClick={() => { setPage(1); setFilter(value); setNotice(""); }}>{value === "waiting" ? "Awaiting review" : value === "needs_correction" ? "Needs correction" : "Reviewed"}</button>)}</div>
      <Link href="/production#production-batches">Open Production</Link>
    </div>
    <div className={styles.notice}><b>Stock is unchanged.</b> These are the batches kitchen staff logged. Reviewing one doesn’t post it or approve a recipe.</div>
    {notice ? <p role="status">{notice}</p> : null}
    {current?.error ? <p role="alert">{current.error} <button className="secondary" onClick={() => setRefresh(value => value + 1)}>Retry</button></p> : null}
    {!current ? <p role="status">Loading prep records…</p> : null}
    {current?.value && !current.value.rows.length ? <p>{filter === "waiting" ? "No prep records awaiting review on this page." : filter === "needs_correction" ? "No prep records need correction on this page." : "No reviewed prep records on this page."}</p> : null}
    {current?.value?.rows.map(row => <PrepBatch row={row} actor={current.value!.actor_id} key={row.id} onChanged={message => { setNotice(message); setRefresh(value => value + 1); }} />)}
    {page > 1 || current?.value?.has_next ? <div className={styles.top}><button className="secondary" disabled={page === 1} onClick={() => setPage(value => value - 1)}>Previous</button><span>Page {page}</span><button className="secondary" disabled={!current?.value?.has_next} onClick={() => setPage(value => value + 1)}>Next</button></div> : null}
  </section>;
}

export default function Page() {
  return <AppShell title="Kitchen prep review" description="See actual yield, ingredients, and lot notes from the original kitchen log.">
    <Can permission="inventory.*" fallback={<p>Prep review is available to inventory managers.</p>}><PrepQueue /></Can>
  </AppShell>;
}
