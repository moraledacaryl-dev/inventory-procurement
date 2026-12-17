"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams } from "next/navigation";
import { CountWeighing, countUnit, type WeighedCount } from "../../../components/CountWeighing";
import { CountQuantityHelper, CountUnit } from "../../../components/CountQuantityHelper";
import { CountExceptionsPanel, CountObservation } from "../../../components/CountExceptionsPanel";
import { IngredientCountChecklist } from "../../../components/IngredientCountChecklist";
import { AppShell } from "../../../components/AppShell";
import { Can } from "../../../components/SessionContext";
import { ConfirmDialog } from "../../../components/ConfirmDialog";
import { ErrorState, LoadingState } from "../../../components/AsyncState";
import { FeedbackBanner } from "../../../components/FeedbackBanner";
import { StatusBadge } from "../../../components/StatusBadge";
import { api } from "../../../lib/api";
import { formatDateTime, formatMoney, formatQuantity } from "../../../lib/formatters";
import styles from "./worksheet.module.css";

type CountLine={id:string;item_id:string;sku:string;item_name:string;base_unit_code?:string;unit_choices?:CountUnit[];barcodes?:string[];lots?:{lot_number:string;expiry_date:string|null;status:string}[];system_quantity:string|null;snapshot_quantity:string|null;live_quantity:string|null;counted_quantity:string|null;variance_quantity:string|null;live_drift_quantity:string|null;note:string|null};
type CountDetail={id:string;count_number:string;location_id:string;location_code:string;location_name:string;status:string;notes:string|null;blind_count:boolean;approval_threshold:string;created_by_user_id:string;approved_by_user_id:string|null;approved_at:string|null;created_at:string;posted_document_id:string|null;progress:{total_lines:number;counted_lines:number;remaining_lines:number;completion_percent:number;variance_lines:number|null;absolute_variance:string|null;estimated_value_variance:string|null;live_drift_lines:number|null};lines:CountLine[];exceptions?:CountObservation[]};
type DraftLine={item_id:string;counted_quantity:string;note:string;weighing?:WeighedCount};

type PendingAction="submit"|"approve"|"cancel"|"handoff"|null;

export default function CountDetailPage(){
  const{id}=useParams<{id:string}>();
  const[data,setData]=useState<CountDetail|null>(null);
  const[draft,setDraft]=useState<Record<string,DraftLine>>({});
  const[loading,setLoading]=useState(true);
  const[saving,setSaving]=useState(false);
  const[error,setError]=useState("");
  const[feedback,setFeedback]=useState<{tone:"success"|"error"|"info"|"warning";title:string;message?:string}|null>(null);
  const[pending,setPending]=useState<PendingAction>(null);
  const[recountIds,setRecountIds]=useState<string[]>([]);
  const[recountReason,setRecountReason]=useState("");
  const[search,setSearch]=useState("");
  const[noteShown,setNoteShown]=useState<Record<string,boolean>>({});
  const quantityRefs=useRef(new Map<string,HTMLInputElement>());
  const[checklistDirty,setChecklistDirty]=useState(false);

  const hydrate=(detail:CountDetail)=>{setData(detail);setDraft(Object.fromEntries(detail.lines.map(line=>[line.item_id,{item_id:line.item_id,counted_quantity:line.counted_quantity??"",note:line.note??""}])))};
  const load=useCallback(async()=>{setLoading(true);setError("");try{hydrate(await api<CountDetail>(`/counts/${id}/detail`))}catch(exception){setError((exception as Error).message)}finally{setLoading(false)}},[id]);
  useEffect(()=>{void load()},[load]);

  const refreshInPlace=useCallback(async()=>{hydrate(await api<CountDetail>(`/counts/${id}/detail`))},[id]);
  const changed=useMemo(()=>data?data.lines.some(line=>{const row=draft[line.item_id];return row&&(row.weighing||row.counted_quantity!==(line.counted_quantity??"")||row.note!==(line.note??""))}):false,[data,draft]);
  const allCounted=useMemo(()=>data&&data.lines.length>0?data.lines.every(line=>draft[line.item_id]?.counted_quantity!=="" && draft[line.item_id]?.counted_quantity!==undefined):false,[data,draft]);
  const validDraft=useMemo(()=>data?data.lines.every(line=>{const value=draft[line.item_id]?.counted_quantity??"";return value===""||(Number.isFinite(Number(value))&&Number(value)>=0)}):false,[data,draft]);
  const enteredCount=useMemo(()=>data?data.lines.filter(line=>(draft[line.item_id]?.counted_quantity??"")!=="").length:0,[data,draft]);
  const pendingObservations=data?.exceptions?.some(row=>row.status==="pending")??false;
  const canSubmit=allCounted&&validDraft&&!changed&&!pendingObservations&&!checklistDirty;
  useEffect(()=>{if(!changed)return;const warn=(event:BeforeUnloadEvent)=>{event.preventDefault()};window.addEventListener("beforeunload",warn);return()=>window.removeEventListener("beforeunload",warn)},[changed]);

  async function save(){if(!data)return;if(!validDraft){setFeedback({tone:"error",title:"Check your counts",message:"Enter 0 or a positive number for each counted item. Do not use negative quantities."});return}const lines=data.lines.filter(line=>{const row=draft[line.item_id];return row&&(row.weighing||row.counted_quantity!==(line.counted_quantity??"")||row.note!==(line.note??""))}).map(line=>({item_id:line.item_id,...(draft[line.item_id].weighing??{counted_quantity:draft[line.item_id].counted_quantity||null}),note:draft[line.item_id].note||null,previous_quantity:line.counted_quantity,previous_note:line.note}));if(!lines.length)return;setSaving(true);setFeedback(null);try{hydrate(await api<CountDetail>(`/counts/${id}/entries`,{method:"PUT",body:JSON.stringify({lines})}));setFeedback({tone:"success",title:"Count progress saved",message:`${lines.length} line(s) are stored. You can leave and continue later.`})}catch(exception){setFeedback({tone:"error",title:"Count progress could not be saved",message:(exception as Error).message})}finally{setSaving(false)}}

  async function runAction(action:PendingAction){if(!action)return;setSaving(true);setFeedback(null);try{let result:CountDetail;if(action==="handoff")result=await api(`/counts/${id}/handoff-observations`,{method:"POST"});else if(action==="submit")result=await api(`/counts/${id}/submit`,{method:"POST"});else if(action==="approve")result=await api(`/counts/${id}/approve-guided`,{method:"POST"});else result=await api(`/counts/${id}/cancel-guided`,{method:"POST"});hydrate(result);setFeedback({tone:"success",title:action==="handoff"?"Survey sent for supervisor review":action==="submit"?(result.status==="pending_approval"?"Count submitted for approval":"Count posted"):action==="approve"?"Count approved and posted":"Count cancelled",message:result.posted_document_id?"An immutable count-adjustment document was created.":undefined});setPending(null)}catch(exception){setFeedback({tone:"error",title:"Action could not be completed",message:(exception as Error).message});setPending(null)}finally{setSaving(false)}}

  async function returnSurvey(){const reason=window.prompt("What must staff verify or recount?");if(!reason?.trim())return;setSaving(true);try{hydrate(await api<CountDetail>(`/counts/${id}/return-survey`,{method:"POST",body:JSON.stringify({reason})}));setFeedback({tone:"success",title:"Survey returned to staff",message:reason})}catch(e){setFeedback({tone:"error",title:"Survey could not be returned",message:(e as Error).message})}finally{setSaving(false)}}

  async function requestRecount(){if(!recountIds.length||!recountReason.trim()){setFeedback({tone:"error",title:"Select variance lines and enter a recount reason"});return}setSaving(true);try{hydrate(await api<CountDetail>(`/counts/${id}/recount`,{method:"POST",body:JSON.stringify({item_ids:recountIds,reason:recountReason.trim()})}));setRecountIds([]);setRecountReason("");setFeedback({tone:"success",title:"Recount requested",message:"Selected lines were cleared and the session returned to open status."})}catch(exception){setFeedback({tone:"error",title:"Recount could not be requested",message:(exception as Error).message})}finally{setSaving(false)}}

  if(error)return <AppShell title="Count session"><ErrorState title="Count session unavailable" message={error} onRetry={()=>void load()}/></AppShell>;
  if(loading||!data)return <AppShell title="Count session"><LoadingState title="Loading count session" rows={6}/></AppShell>;

  // A masked blind-count field is unknown to this viewer, not zero.
  const canSeeVariance=data.progress.variance_lines!==null;
  const showQuantity=(value:string|null)=>value===null?"—":formatQuantity(value);

  const openWorksheet = data.status === "open" && data.lines.length > 0;
  const hasCalculatedCount = data.lines.some(line => Boolean(draft[line.item_id]?.weighing));
  const matchingLines = data.lines.filter(line => `${line.sku} ${line.item_name} ${(line.barcodes ?? []).join(" ")}`.toLowerCase().includes(search.trim().toLowerCase()));
  const saveStatus = saving ? "Saving your entries…" : !validDraft ? "Use 0 or a positive number." : checklistDirty ? "Save or close the observation below first." : hasCalculatedCount ? "Calculated quantity is not saved yet." : changed ? "Unsaved changes" : feedback?.tone === "success" && feedback.title === "Count progress saved" ? "Changes saved" : "No unsaved changes";
  const saveError = feedback?.tone === "error" && feedback.title === "Count progress could not be saved";

  return <AppShell title={data.count_number}>
    <div className={styles.detail}>
    <header className={styles.header}>
      <div><Link href="/counts" className={styles.back}>← Count sessions</Link><div className={styles.title}><h1>{data.count_number}</h1><StatusBadge status={data.status}/></div>
        <p>{data.location_name} <span className={styles.meta}>· {data.location_code} · {data.blind_count?"Blind count":"Visible count"}</span></p>
        {!openWorksheet ? <p className={styles.meta}>Created {formatDateTime(data.created_at)}</p> : null}</div>
      <div className={styles.headerActions}>
        {data.status === "open" ? <Can permission="counts.create"><a href={`/counts/offline?count=${data.id}`}>Prepare this count for offline use</a></Can> : null}
        {data.posted_document_id?<Link className="secondary" href={`/stock/documents/${data.posted_document_id}`}>Open stock document</Link>:null}
      </div>
    </header>

    {data.notes?<p style={{whiteSpace:"pre-line"}}>{data.notes}</p>:null}
    {!openWorksheet ? <section className="count-metrics"><div><span>{data.lines.length?"Verified worksheet completion":"Physical observations saved"}</span><strong>{data.lines.length?`${data.progress.completion_percent}%`:(data.exceptions??[]).length}</strong><small>{data.lines.length?`${data.progress.counted_lines}/${data.progress.total_lines} saved items`:"Ingredient names are available in the checklist below"}</small></div>
      {!canSeeVariance?<div><span>Count mode</span><strong>Blind count</strong><small>{data.status==="pending_approval"?"Submitted for approval. Only authorized approvers can see expected quantities and differences.":"Expected stock and costs stay hidden from count-only staff."}</small></div>:<>
        <div><span>Items with differences</span><strong>{data.progress.variance_lines}</strong><small>{formatQuantity(data.progress.absolute_variance)} total difference</small></div>
        <div><span>Estimated difference value</span><strong>{formatMoney(data.progress.estimated_value_variance)}</strong><small>Based on item cost</small></div>
        <div><span>Stock changes during count</span><strong>{data.progress.live_drift_lines}</strong><small>Ask your manager if stock moved while counting.</small></div>
        <div><span>Review limit</span><strong>{formatQuantity(data.approval_threshold)}</strong><small>Largest item difference</small></div>
      </>}
    </section> : null}

    {feedback && !(openWorksheet && (saveError || (changed && feedback.title === "Count progress saved")))?<FeedbackBanner tone={feedback.tone} title={feedback.title} message={feedback.message}/>:null}
    {!data.lines.length?<FeedbackBanner tone="info" title="Count from the ingredient checklist below" message="Search the supplied ingredient and prepared-stock names, choose Record count, and save the actual product, quantity, unit and shelf. Your supervisor will verify item matches and units before any stock is posted."/>:null}
    {(data.progress.live_drift_lines??0)>0&&canSeeVariance&&data.status!=="posted"&&!(data.status==="open"&&data.blind_count)?<FeedbackBanner tone="warning" title="Stock changed after this count started" message="Posting is blocked if stock moved after this count started. Ask your supervisor to start a fresh count."/>:null}

    {data.status==="survey_review"?<FeedbackBanner tone="info" title="Survey is with the supervisor" message="Your saved observations are locked for review. No stock was posted. A supervisor can verify item matches and return it for a recount."/>:null}
    {data.lines.length>0?<section className={`card section-gap ${styles.worksheet}`} data-compact={openWorksheet&&!canSeeVariance}>
      <div className={styles.worksheetHead}><h2>{openWorksheet?"Step 1: Count the items":"Step 2: Review the count"}</h2>
        {openWorksheet?<div className={styles.progress} data-testid="count-progress"><label htmlFor="current-count-progress"><strong>{enteredCount} of {data.lines.length} items entered</strong><span>{data.progress.counted_lines} saved</span></label><progress id="current-count-progress" value={enteredCount} max={data.lines.length}/></div>:null}
      </div>
      <label className={`count-item-search ${styles.search}`}>Find an item, SKU or barcode<input type="search" autoComplete="off" aria-label="Find an item, SKU or barcode" value={search} onChange={event=>setSearch(event.target.value)}/></label>
      {openWorksheet?<p className={styles.hint}>Leave blank until checked. Enter 0 only if none are there. <a href="#counting-guidance">Counting guidance</a></p>:<p className={styles.hint}>{canSeeVariance?"Check differences and request another count if needed.":"You can view the counted quantities. An authorized reviewer checks differences."}</p>}
      {!validDraft?<p className="field-error" role="alert">A count must be 0 or higher.</p>:null}
      {!matchingLines.length?<p className={styles.empty} role="status">No items match your search.</p>:null}
      <div className="table-wrap count-table-wrap"><table><thead><tr>{data.status==="pending_approval"?<Can permission="counts.approve"><th scope="col">Recount</th></Can>:null}<th scope="col">Item</th>{canSeeVariance?<th scope="col">Snapshot</th>:null}{canSeeVariance?<th scope="col">Live</th>:null}<th scope="col">Counted</th>{data.status!=="open"&&canSeeVariance?<th scope="col">Variance</th>:null}{canSeeVariance?<th scope="col">Changed during count</th>:null}<th scope="col">Note</th></tr></thead><tbody>{matchingLines.map((line,index)=>{const editable=data.status==="open";const row=draft[line.item_id];const nextLine=matchingLines[index+1];const noteIsOpen=noteShown[line.item_id]??Boolean(row?.note||line.lots?.length);const noteId=`count-note-${line.item_id}`;const focusNext=()=>{if(nextLine)quantityRefs.current.get(nextLine.item_id)?.focus()};return <tr key={line.item_id} className={line.variance_quantity&&Number(line.variance_quantity)!==0?"variance-row":""}>{data.status==="pending_approval"?<Can permission="counts.approve"><td data-label="Recount"><input type="checkbox" aria-label={`Request recount of ${line.item_name}`} checked={recountIds.includes(line.item_id)} onChange={event=>setRecountIds(current=>event.target.checked?[...current,line.item_id]:current.filter(id=>id!==line.item_id))}/></td></Can>:null}<td data-label="Item"><div className="count-item-identity"><Can permission="items.read" fallback={<span>{line.sku} — {line.item_name}</span>}><Link href={`/items/${line.item_id}`}>{line.sku} — {line.item_name}</Link></Can><small className="count-base-unit">Count in {countUnit(line.base_unit_code)[0].toLowerCase()}</small>{line.lots?.length?<p className="warning-text">Lot tracked: record each observed lot and expiry in the note. A variance requires supervisor lot reconciliation.</p>:null}{line.lots?.map(lot=><small className="count-base-unit" key={lot.lot_number}>{lot.lot_number} · {lot.expiry_date??"Expiry not recorded"} · {lot.status}</small>)}</div></td>{canSeeVariance?<td data-label="Starting stock">{showQuantity(line.snapshot_quantity)}</td>:null}{canSeeVariance?<td data-label="Current stock">{showQuantity(line.live_quantity)}</td>:null}<td data-label="Your count"><div className="count-entry-value">{editable?<><div className={styles.entryNav}><div className="count-direct-input"><input ref={input=>{if(input)quantityRefs.current.set(line.item_id,input);else quantityRefs.current.delete(line.item_id)}} disabled={saving} className="count-input" type="number" min="0" step="0.0001" inputMode="decimal" enterKeyHint={nextLine?"next":"done"} onKeyDown={event=>{if(event.key==="Enter"&&!event.nativeEvent.isComposing){event.preventDefault();focusNext()}}} aria-label={`Counted quantity for ${line.item_name}`} aria-invalid={row?.counted_quantity!==""&&row?.counted_quantity!==undefined&&(!Number.isFinite(Number(row.counted_quantity))||Number(row.counted_quantity)<0)} value={row?.counted_quantity??""} onChange={event=>setDraft(current=>({...current,[line.item_id]:{...current[line.item_id],item_id:line.item_id,counted_quantity:event.target.value,weighing:undefined}}))}/><span aria-label={countUnit(line.base_unit_code)[0]}>{countUnit(line.base_unit_code)[1]}</span></div>{nextLine?<button type="button" className={styles.nextItem} disabled={saving} aria-label="Next item" title="Next item" onMouseDown={event=>event.preventDefault()} onClick={focusNext}><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 5v14m-6-6 6 6 6-6"/></svg></button>:null}</div>{row?.weighing?<small className="count-calculated-label">Calculated from weighed stock · save to keep it</small>:null}<Can permission="counts.create"><CountWeighing countId={data.id} itemId={line.item_id} name={line.item_name} base={line.base_unit_code} disabled={saving} onApply={(quantity,weighing)=>setDraft(current=>({...current,[line.item_id]:{item_id:line.item_id,note:current[line.item_id]?.note??"",counted_quantity:quantity,weighing}}))}/></Can><CountQuantityHelper name={line.item_name} base={line.base_unit_code??"base units"} choices={line.unit_choices??[]} disabled={saving} onApply={(quantity,note)=>setDraft(current=>({...current,[line.item_id]:{item_id:line.item_id,counted_quantity:quantity,note:[current[line.item_id]?.note,note].filter(Boolean).join("; ").slice(0,240)}}))}/></>:line.counted_quantity===null?"Uncounted":`${formatQuantity(line.counted_quantity)} ${line.base_unit_code??""}`}</div></td>{data.status!=="open"&&canSeeVariance?<td data-label="Difference" className={Number(line.variance_quantity)<0?"negative":Number(line.variance_quantity)>0?"positive":""}>{line.variance_quantity===null?"—":`${Number(line.variance_quantity)>0?"+":""}${formatQuantity(line.variance_quantity)}`}</td>:null}{canSeeVariance?<td data-label="Stock change" className={Number(line.live_drift_quantity)!==0?"warning-text":""}>{Number(line.live_drift_quantity)>0?"+":""}{showQuantity(line.live_drift_quantity)}</td>:null}<td data-label="Note">{editable?<div className={styles.noteArea}><button type="button" className={styles.noteToggle} aria-expanded={noteIsOpen} aria-controls={noteId} onClick={()=>setNoteShown(current=>({...current,[line.item_id]:!noteIsOpen}))}>{noteIsOpen?"Hide note":row?.note?"Show note":"Add note"}</button><div id={noteId} hidden={!noteIsOpen}><input disabled={saving} maxLength={240} className="count-note" aria-label={`Note for ${line.item_name}`} placeholder="Optional note" value={row?.note??""} onChange={event=>setDraft(current=>({...current,[line.item_id]:{...current[line.item_id],item_id:line.item_id,note:event.target.value}}))}/></div></div>:line.note||"—"}</td></tr>})}</tbody></table></div>
      {openWorksheet?<Can permission="counts.create">
        <div className={styles.saveBar} data-dirty={Boolean(changed)}>
          <div className={styles.saveCopy}><strong role="status">{saveStatus}</strong>{saveError?<span role="alert">{feedback.message ?? feedback.title}</span>:null}</div>
          <button type="button" className="primary" disabled={!changed||!validDraft||saving||checklistDirty} onClick={()=>void save()}>{saving?"Saving…":"Save my counts"}</button>
        </div>
        <Can permission="counts.submit"><div className={styles.submit}><div><h3>Send for review</h3>
          <p>{changed?"Save your entries before submitting.":checklistDirty?"Save or close your observation before submitting.":pendingObservations?"Send observations for review before submitting this count.":!allCounted?`Finish counting all ${data.lines.length} items before you can submit.`:"All counts are saved. Submit when your area is finished."}</p>
          </div><button type="button" className="secondary" disabled={!canSubmit||saving} onClick={()=>setPending("submit")}>Submit saved count</button></div></Can>
      </Can>:null}
      {data.status==="pending_approval"?<Can permission="counts.approve"><div className="recount-panel"><label><span>Recount reason</span><input value={recountReason} onChange={event=>setRecountReason(event.target.value)} placeholder="Explain why selected lines must be counted again"/></label><div className="count-actions"><button className="secondary" disabled={!recountIds.length||!recountReason.trim()||saving} onClick={()=>void requestRecount()}>Request selected recount</button><button className="primary" disabled={saving} onClick={()=>setPending("approve")}>Approve and post</button></div></div></Can>:null}
    </section>:null}

    {openWorksheet?<section id="counting-guidance" className={`card section-gap ${styles.guidance}`}>
      <h2>Counting guidance</h2><p>Use the unit next to each field. Weigh opened packages only if needed. Pause receipts, issues, transfers and sales in this location until review is complete.</p>
      {!canSeeVariance?<p>Expected stock and costs stay hidden from count-only staff.</p>:<p>{data.progress.variance_lines} items with differences · {formatQuantity(data.progress.absolute_variance)} total difference · {formatMoney(data.progress.estimated_value_variance)} estimated difference value · {data.progress.live_drift_lines} stock changes · {formatQuantity(data.approval_threshold)} review limit</p>}
    </section>:null}
    <IngredientCountChecklist countId={data.id} observations={data.exceptions??[]} open={data.status==="open"} unsaved={changed} onSaved={refreshInPlace} onDirtyChange={setChecklistDirty}/>
    <CountExceptionsPanel countId={data.id} rows={data.exceptions??[]} open={data.status==="open"} unsaved={changed||checklistDirty} onRefresh={load} reviewable={data.status==="survey_review"}/>
    {data.status==="open"&&(data.exceptions??[]).length>0?<Can permission="counts.submit"><section className="card section-gap"><h2>Finished your assigned area?</h2><p>Send the saved observations for product and unit review. This locks the survey and posts no stock. Unknown quantities remain unknown.</p><button className="primary" disabled={saving||changed||checklistDirty} onClick={()=>setPending("handoff")}>Send observations for review</button></section></Can>:null}
    {data.status==="survey_review"?<Can permission="counts.approve"><button className="secondary" disabled={saving} onClick={()=>void returnSurvey()}>Return survey for counting</button></Can>:null}
    {pendingObservations&&data.status==="open"?<FeedbackBanner tone="warning" title="Supervisor review needed" message="Keep saving observations for your assigned area. When finished, use Send observations for review. The supervisor will verify products and units before any stock posting."/>:null}

    {data.status==="open"||data.status==="pending_approval"||data.status==="survey_review"?<Can permission="counts.approve"><div className="danger-zone section-gap"><div><strong>Cancel count session</strong><span>Cancellation preserves the audit record and does not post any stock movement.</span></div><button className="secondary danger-text" onClick={()=>setPending("cancel")}>Cancel count</button></div></Can>:null}

    <ConfirmDialog open={Boolean(pending)} title={pending==="handoff"?"Send these observations for review?":pending==="submit"?"Submit this count?":pending==="approve"?"Approve and post this count?":"Cancel this count session?"} description={pending==="handoff"?"The saved survey will be locked for supervisor product and unit verification. No stock adjustment, ingredient import or recipe activation is performed.":pending==="submit"?"All saved quantities will be evaluated against the snapshot. Variance adjustments require independent approval when your role or the configured threshold requires review.":pending==="approve"?"The count will reconcile against live stock and create an immutable adjustment document.":"No stock movement will be posted. The session will remain available for audit."} confirmLabel={pending==="handoff"?"Send observations":pending==="submit"?"Submit count":pending==="approve"?"Approve and post":"Cancel count"} tone={pending==="cancel"?"danger":"default"} busy={saving} onConfirm={()=>void runAction(pending)} onCancel={()=>setPending(null)}/>
    </div>
  </AppShell>;
}
