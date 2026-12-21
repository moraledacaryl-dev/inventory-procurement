"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { AppShell } from "../../../../../components/AppShell";
import { Can } from "../../../../../components/SessionContext";
import { api } from "../../../../../lib/api";
import { formatDateTime } from "../../../../../lib/formatters";
import type { PrepActuals, PrepCorrection } from "../../../../../lib/prepCorrection";
import styles from "../../review.module.css";

type Draft = {
  id: string; name: string; source_code: string; source_edition: string; batch_label: string;
  location_name: string; prepared_at: string; logged_by: string; actuals: PrepActuals;
  original: PrepActuals; correction: PrepCorrection | null; expected_servings: number | null;
  draft_created_by: string; draft_created_at: string; review: { reviewer: string; reviewed_at: string };
};

function DraftContent({ id }: { id: string }) {
  const [data, setData] = useState<Draft | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    api<Draft>("/prep-planning/review/" + encodeURIComponent(id) + "/production-draft", { signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) setData(result); })
      .catch(cause => { if (!controller.signal.aborted) setError(cause.message || "Could not load the draft."); });
    return () => controller.abort();
  }, [id]);
  return <section className={styles.queue} aria-label="Non-posting Production draft">
    <div className={styles.top}><Link href="/production/prep-review">← Kitchen prep review</Link></div>
    <div className={styles.notice}><b>Draft saved · Stock unchanged</b></div>
    {error ? <p role="alert">{error}</p> : null}
    {!data && !error ? <p role="status">Loading draft…</p> : null}
    {data ? <div className={styles.batch}>
      <div className={styles.detail}>
        <h2>{data.name}</h2>
        <p><b>{data.batch_label}</b> · {data.location_name}</p>
        <div className={styles.stats}>
          <div><span>Reviewed yield</span><strong>{String(data.actuals.actual_servings)} portions</strong></div>
          {data.expected_servings != null ? <div><span>Expected</span><strong>{String(data.expected_servings)} portions</strong></div> : null}
          <div><span>Source</span><strong>{data.correction?.revision ? "Corrected actuals" : "Original actuals"}</strong></div>
        </div>
        <section className={styles.setup} aria-labelledby="draft-setup">
          <div className={styles.setupHeading}>
            <div><span className={styles.setupKicker}>PRODUCTION SETUP</span><h3 id="draft-setup">Verify before posting</h3></div>
            <span className={styles.setupBadge}>Stock unchanged</span>
          </div>
          <ol className={styles.setupSteps}>
            <li><div><strong>Confirm the recipe version</strong><p>Check the output, yield and approval status.</p></div>
              <Link href="/production#recipe-catalogue">Review recipes <span aria-hidden="true">→</span></Link></li>
            <li><div><strong>Match actual ingredients to stock</strong><p>Verify each stock item and its unit. Nothing is matched automatically.</p></div>
              <Link href={"/production/materials?prepDraft="+encodeURIComponent(id)+"#material-review"}>Review materials <span aria-hidden="true">→</span></Link></li>
            <li><div><strong>Verify lots where required</strong><p>{data.actuals.lot_evidence ? "Lot notes are below for review." : "No lot notes were recorded for this batch."}</p></div></li>
          </ol>
          <p className={styles.setupNote}>This draft records reviewed prep only. It cannot post stock.</p>
        </section>
        <h3>Actual ingredients</h3>
        <ul className={styles.ingredients}>{data.actuals.ingredients.map((line, index) =>
          <li key={index}><span>{line.name}</span><strong>{String(line.quantity)} {line.unit}</strong></li>)}</ul>
        <p><b>Ingredient lot notes:</b> {data.actuals.lot_evidence || "Not recorded"}</p>
        {data.actuals.notes ? <p><b>Prep notes:</b> {data.actuals.notes}</p> : null}
        <details><summary>Source and correction history</summary>
          <p>{data.source_code} · Playbook {data.source_edition}<br/>
            Prepared {formatDateTime(data.prepared_at)} by {data.logged_by} · Reviewed by {data.review.reviewer}</p>
          {data.correction?.revision ? <><p><b>Original actuals:</b> {String(data.original.actual_servings)} portions · {data.original.ingredients.map(line => line.name + " " + String(line.quantity) + " " + line.unit).join(" · ")}</p>
            <p>Original lot notes: {data.original.lot_evidence || "None"} · Original prep notes: {data.original.notes || "None"}</p>
            <p>Correction: {data.correction.reason}<br/>Resubmitted by {data.correction.revision.submitted_by} · {formatDateTime(data.correction.revision.submitted_at)}</p></> : null}
        </details>
        <p>Draft opened by {data.draft_created_by} · {formatDateTime(data.draft_created_at)}</p>
      </div>
    </div> : null}
  </section>;
}

export default function Page() {
  const { id } = useParams<{ id: string }>();
  return <AppShell title="Production draft" description="Reviewed prep actuals, linked to the original kitchen batch.">
    <Can permission="inventory.*" fallback={<p>Production drafts are available to inventory managers.</p>}>
      <DraftContent key={id} id={id}/>
    </Can>
  </AppShell>;
}
