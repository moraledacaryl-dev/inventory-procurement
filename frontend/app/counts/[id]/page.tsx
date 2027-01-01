"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams } from "next/navigation";
import { CountLiquidLabels, CountWeighing, countUnit, type WeighedCount } from "../../../components/CountWeighing";
import { CountQuantityHelper, CountUnit } from "../../../components/CountQuantityHelper";
import { CountExceptionsPanel, CountObservation } from "../../../components/CountExceptionsPanel";
import { IngredientCountChecklist } from "../../../components/IngredientCountChecklist";
import { AppShell } from "../../../components/AppShell";
import { Can } from "../../../components/SessionContext";
import { ConfirmDialog } from "../../../components/ConfirmDialog";
import { ErrorState, LoadingState } from "../../../components/AsyncState";
import { FeedbackBanner } from "../../../components/FeedbackBanner";
import { StatusBadge } from "../../../components/StatusBadge";
import { api, SESSION_REDIRECT_EVENT } from "../../../lib/api";
import { formatDateTime, formatMoney, formatQuantity } from "../../../lib/formatters";

type CountLine={id:string;item_id:string;sku:string;item_name:string;base_unit_code?:string;unit_choices?:CountUnit[];barcodes?:string[];lots?:{lot_number:string;expiry_date:string|null;status:string}[];system_quantity:string|null;snapshot_quantity:string|null;live_quantity:string|null;counted_quantity:string|null;checked_at?:string|null;variance_quantity:string|null;live_drift_quantity:string|null;note:string|null};
type CountDetail={id:string;rendered_actor_id:string;count_number:string;location_id:string;location_code:string;location_name:string;status:string;notes:string|null;blind_count:boolean;approval_threshold:string;created_by_user_id:string;approved_by_user_id:string|null;approved_at:string|null;created_at:string;posted_document_id:string|null;progress:{total_lines:number;counted_lines:number;remaining_lines:number;completion_percent:number;variance_lines:number|null;absolute_variance:string|null;estimated_value_variance:string|null;live_drift_lines:number|null};lines:CountLine[];exceptions?:CountObservation[]};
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
  const[checklistDirty,setChecklistDirty]=useState(false);
  const[exceptionDirty,setExceptionDirty]=useState(false);
  const[nextCountId,setNextCountId]=useState<string|null>(null);
  const confirmedSignOut=useRef(false), forcedSessionRedirect=useRef(false);

  const hydrate=(detail:CountDetail)=>{setData(detail);setDraft(Object.fromEntries(detail.lines.map(line=>[line.item_id,{item_id:line.item_id,counted_quantity:line.counted_quantity??"",note:line.note??""}])))};
  const load=useCallback(async()=>{setLoading(true);setError("");try{hydrate(await api<CountDetail>(`/counts/${id}/detail`))}catch(exception){setError((exception as Error).message)}finally{setLoading(false)}},[id]);
  useEffect(()=>{void load()},[load]);

  const refreshInPlace=useCallback(async()=>{hydrate(await api<CountDetail>(`/counts/${id}/detail`))},[id]);
  const changed=useMemo(()=>data?data.lines.some(line=>{const row=draft[line.item_id];return row&&(row.weighing||row.counted_quantity!==(line.counted_quantity??"")||row.note!==(line.note??""))}):false,[data,draft]);
  const allCounted=useMemo(()=>data&&data.lines.length>0?data.lines.every(line=>draft[line.item_id]?.counted_quantity!=="" && draft[line.item_id]?.counted_quantity!==undefined):false,[data,draft]);
  const validDraft=useMemo(()=>data?data.lines.every(line=>{const value=draft[line.item_id]?.counted_quantity??"";return value===""||(Number.isFinite(Number(value))&&Number(value)>=0)}):false,[data,draft]);
  const enteredCount=useMemo(()=>data?data.lines.filter(line=>(draft[line.item_id]?.counted_quantity??"")!=="").length:0,[data,draft]);
  const firstUncounted=data?.status==="open"&&!allCounted
    ? data.lines.find(line=>(draft[line.item_id]?.counted_quantity??"")==="")
    : undefined;
  const pendingObservations=data?.exceptions?.some(row=>row.status==="pending")??false;
  const entryBusy=saving||checklistDirty||exceptionDirty;
  const hasUnsaved=changed||checklistDirty||exceptionDirty||saving;
  const canSubmit=allCounted&&validDraft&&!changed&&!pendingObservations&&!checklistDirty&&!exceptionDirty;
  // Next links do not trigger beforeunload; guard in-app departures as well as reloads.
  const confirmLeave=useCallback(()=>!hasUnsaved||window.confirm("Leave this count and discard unsaved entries?"),[hasUnsaved]);
  const confirmSignOut=()=>{
    if(!hasUnsaved)return true;
    if(!window.confirm(saving?"A count action is in progress. Completed server changes may still be saved. Sign out now? Cancel to remain and check progress.":"Sign out and discard unsaved count entries? Cancel to save or continue counting."))return false;
    confirmedSignOut.current=true;
    return true;
  };
  const resetSignOut=()=>{confirmedSignOut.current=false};
  useEffect(()=>{
    if(!hasUnsaved)return;
    const forcedRedirect=()=>{forcedSessionRedirect.current=true};
    const warn=(event:BeforeUnloadEvent)=>{if(confirmedSignOut.current||forcedSessionRedirect.current)return;event.preventDefault();event.returnValue=""};
    const guard=(event:MouseEvent)=>{
      if(event.defaultPrevented||event.button!==0||event.altKey||event.ctrlKey||event.metaKey||event.shiftKey||!(event.target instanceof Element))return;
      const anchor=event.target.closest<HTMLAnchorElement>("a[href]");
      if(!anchor||anchor.target==="_blank"||anchor.hasAttribute("download"))return;
      const target=new URL(anchor.href,window.location.href);
      if(target.origin!==window.location.origin||target.pathname===window.location.pathname&&target.search===window.location.search||target.pathname==="/counts/offline")return;
      if(!confirmLeave()){event.preventDefault();event.stopImmediatePropagation()}
    };
    window.addEventListener("beforeunload",warn);window.addEventListener(SESSION_REDIRECT_EVENT,forcedRedirect);document.addEventListener("click",guard,true);
    return()=>{window.removeEventListener("beforeunload",warn);window.removeEventListener(SESSION_REDIRECT_EVENT,forcedRedirect);document.removeEventListener("click",guard,true)};
  },[hasUnsaved,confirmLeave]);
  useEffect(()=>{
    if(!nextCountId)return;
    const field=document.getElementById(`count-entry-${nextCountId}`);
    if(field instanceof HTMLInputElement&&!field.disabled){field.focus({preventScroll:true});field.scrollIntoView({block:"center"});setNextCountId(null)}
  },[nextCountId,search,saving]);

  function countActorHeaders(){if(!data?.rendered_actor_id)throw new Error("Reopen this count before saving.");return {"X-Inventory-Count-Actor":data.rendered_actor_id}}
  async function save(){if(!data||entryBusy)return;if(!validDraft){setFeedback({tone:"error",title:"Check your counts",message:"Enter 0 or a positive number for each counted item. Do not use negative quantities."});return}const lines=data.lines.filter(line=>{const row=draft[line.item_id];return row&&(row.weighing||row.counted_quantity!==(line.counted_quantity??"")||row.note!==(line.note??""))}).map(line=>({item_id:line.item_id,...(draft[line.item_id].weighing??{counted_quantity:draft[line.item_id].counted_quantity||null}),note:draft[line.item_id].note||null,previous_quantity:line.counted_quantity,previous_note:line.note}));if(!lines.length)return;setSaving(true);setFeedback(null);try{const saved=await api<CountDetail>(`/counts/${id}/entries`,{headers:countActorHeaders(),method:"PUT",body:JSON.stringify({lines})});hydrate(saved);const next=saved.lines.find(line=>line.counted_quantity===null);if(next){setSearch("");setNextCountId(next.item_id)}setFeedback({tone:"success",title:"Count progress saved",message:`${lines.length} line(s) are stored. You can leave and continue later.`})}catch(exception){setFeedback({tone:"error",title:"Count progress could not be saved",message:(exception as Error).message})}finally{setSaving(false)}}

  async function runAction(action:PendingAction){if(!action)return;setSaving(true);setFeedback(null);try{let result:CountDetail;if(action==="handoff")result=await api(`/counts/${id}/handoff-observations`,{headers:countActorHeaders(),method:"POST"});else if(action==="submit")result=await api(`/counts/${id}/submit`,{headers:countActorHeaders(),method:"POST"});else if(action==="approve")result=await api(`/counts/${id}/approve-guided`,{headers:countActorHeaders(),method:"POST"});else result=await api(`/counts/${id}/cancel-guided`,{headers:countActorHeaders(),method:"POST"});hydrate(result);setFeedback({tone:"success",title:action==="handoff"?"Survey sent for supervisor review":action==="submit"?(result.status==="pending_approval"?"Count submitted for approval":"Count posted"):action==="approve"?"Count approved and posted":"Count cancelled",message:result.posted_document_id?"An immutable count-adjustment document was created.":undefined});setPending(null)}catch(exception){setFeedback({tone:"error",title:"Action could not be completed",message:(exception as Error).message});setPending(null)}finally{setSaving(false)}}

  async function returnSurvey(){const reason=window.prompt("What must staff verify or recount?");if(!reason?.trim())return;setSaving(true);try{hydrate(await api<CountDetail>(`/counts/${id}/return-survey`,{headers:countActorHeaders(),method:"POST",body:JSON.stringify({reason})}));setFeedback({tone:"success",title:"Survey returned to staff",message:reason})}catch(e){setFeedback({tone:"error",title:"Survey could not be returned",message:(e as Error).message})}finally{setSaving(false)}}

  async function requestRecount(){if(!recountIds.length||!recountReason.trim()){setFeedback({tone:"error",title:"Select variance lines and enter a recount reason"});return}setSaving(true);try{hydrate(await api<CountDetail>(`/counts/${id}/recount`,{headers:countActorHeaders(),method:"POST",body:JSON.stringify({item_ids:recountIds,reason:recountReason.trim()})}));setRecountIds([]);setRecountReason("");setFeedback({tone:"success",title:"Recount requested",message:"Selected lines were cleared and the session returned to open status."})}catch(exception){setFeedback({tone:"error",title:"Recount could not be requested",message:(exception as Error).message})}finally{setSaving(false)}}

  if(error)return <AppShell title="Count session"><ErrorState title="Count session unavailable" message={error} onRetry={()=>void load()}/></AppShell>;
  if(loading||!data)return <AppShell title="Count session"><LoadingState title="Loading count session" rows={6}/></AppShell>;

  // A masked blind-count field is unknown to this viewer, not zero.
  const canSeeVariance=data.progress.variance_lines!==null;
  const showQuantity=(value:string|null)=>value===null?"—":formatQuantity(value);

  return <AppShell title={data.count_number} beforeWorkspaceChange={confirmLeave} beforeSignOut={confirmSignOut} onSignOutFailure={resetSignOut}>
    <section className="count-session-strip" aria-label="Count status">
      <div className="count-session-strip__identity">
        <div><Link href="/counts" className="back-link">← Count sessions</Link><h2>{data.location_name}</h2>
          <p>{data.count_number} · {data.blind_count?"Blind count":canSeeVariance?"Visible count":"Count quantities only"} · Created {formatDateTime(data.created_at)}</p>
        </div>
        <StatusBadge status={data.status}/>
      </div>
      {data.lines.length>0?<div className="count-session-progress" data-testid="count-progress">
        <div><label htmlFor="current-count-progress"><strong>{data.status==="open"?enteredCount:data.progress.counted_lines} of {data.lines.length} {data.status==="open"?"items entered":"saved items"}</strong></label><span role="status">{data.status==="open"&&changed?"Unsaved entries":`${data.progress.counted_lines} saved`}</span></div>
        <progress id="current-count-progress" value={data.status==="open"?enteredCount:data.progress.counted_lines} max={Math.max(1,data.lines.length)}/>
      </div>:<p><strong>{(data.exceptions??[]).length}</strong> physical observations saved</p>}
      <div className="count-session-strip__links">
        {data.status==="open"?<Can permission="counts.create"><a href={`/counts/offline?count=${data.id}`}>Prepare this count for offline use</a></Can>:null}
        {data.posted_document_id?<Link href={`/stock/documents/${data.posted_document_id}`}>Open stock document</Link>:null}
        {data.notes?<details><summary>Count notes</summary><p style={{whiteSpace:"pre-line"}}>{data.notes}</p></details>:null}
      </div>
    </section>
    {canSeeVariance?<details className="card count-review-overview" open={data.status!=="open"}><summary>Review metrics</summary>
      <section className="count-metrics"><div><span>Items with differences</span><strong>{data.progress.variance_lines}</strong><small>{formatQuantity(data.progress.absolute_variance)} total difference</small></div>
        <div><span>Estimated difference value</span><strong>{data.progress.estimated_value_variance===null?"—":formatMoney(data.progress.estimated_value_variance)}</strong><small>Based on item cost</small></div>
        <div><span>Stock changes during count</span><strong>{data.progress.live_drift_lines}</strong><small>Ask your manager if stock moved while counting.</small></div>
        <div><span>Review limit</span><strong>{formatQuantity(data.approval_threshold)}</strong><small>Largest item difference</small></div>
      </section>
    </details>:null}

    {feedback?<FeedbackBanner tone={feedback.tone} title={feedback.title} message={feedback.message}/>:null}
    {!data.lines.length?<FeedbackBanner tone="info" title="Count from the ingredient checklist below" message="Search the supplied ingredient and prepared-stock names, choose Record count, and save the actual product, quantity, unit and shelf. Your supervisor will verify item matches and units before any stock is posted."/>:null}
    {(data.progress.live_drift_lines??0)>0&&canSeeVariance&&data.status!=="posted"&&!(data.status==="open"&&data.blind_count)?<FeedbackBanner tone="warning" title="Stock changed after this count started" message="Posting is blocked if stock moved after this count started. Ask your supervisor to start a fresh count."/>:null}

    {data.status==="survey_review"?<FeedbackBanner tone="info" title="Survey is with the supervisor" message="Your saved observations are locked for review. No stock was posted. A supervisor can verify item matches and return it for a recount."/>:null}
    {data.lines.length>0?<section className="card section-gap"><div className="topline"><div><h2>{data.status==="open"?"Step 1: Count the items":"Step 2: Review the count"}</h2><p>{data.status==="open"?"Count the items in this location. Enter 0 if none are there. Save what you have counted before submitting.":"Check differences and request another count if needed."}</p></div></div>
      {!validDraft&&data.status==="open"?<p className="field-error" role="alert">A count must be 0 or higher.</p>:null}
      <label className="count-item-search">Find an item, SKU or barcode<input aria-label="Find an item, SKU or barcode" value={search} onChange={event=>setSearch(event.target.value)}/></label>
      {firstUncounted?<Can permission="counts.create">
        <button type="button" className="secondary" disabled={entryBusy} onClick={()=>{
          setSearch("");
          setNextCountId(firstUncounted.item_id);
        }}>Go to first uncounted item</button>
      </Can>:null}
      {data.status==="open"?<details className="count-entry-help"><summary>Count instructions</summary><p>Enter quantities in the displayed base unit. Leave blank until counted. Use 0 only after physically checking. Pause receipts, issues, transfers and sales in this location until review is complete.</p></details>:null}
      <div className="table-wrap count-table-wrap"><table><thead><tr>{data.status==="pending_approval"?<Can permission="counts.approve"><th scope="col">Recount</th></Can>:null}<th scope="col">Item</th>{canSeeVariance?<th scope="col">Snapshot</th>:null}{canSeeVariance?<th scope="col">Live</th>:null}<th scope="col">Counted</th>{data.status!=="open"&&canSeeVariance?<th scope="col">Variance</th>:null}{canSeeVariance?<th scope="col">Changed during count</th>:null}<th scope="col">Note</th></tr></thead><tbody>{data.lines.filter(line=>`${line.sku} ${line.item_name} ${(line.barcodes??[]).join(" ")}`.toLowerCase().includes(search.toLowerCase())).map(line=>{const editable=data.status==="open";const row=draft[line.item_id];return <tr key={line.item_id} className={line.variance_quantity&&Number(line.variance_quantity)!==0?"variance-row":""}>{data.status==="pending_approval"?<Can permission="counts.approve"><td data-label="Recount"><input type="checkbox" aria-label={`Request recount of ${line.item_name}`} checked={recountIds.includes(line.item_id)} onChange={event=>setRecountIds(current=>event.target.checked?[...current,line.item_id]:current.filter(id=>id!==line.item_id))}/></td></Can>:null}<td data-label="Item"><div className="count-item-identity"><Can permission="items.read" fallback={<span>{line.sku} — {line.item_name}</span>}><Link href={`/items/${line.item_id}`}>{line.sku} — {line.item_name}</Link></Can><small className="count-base-unit">Count in {countUnit(line.base_unit_code)[0].toLowerCase()}</small>{line.counted_quantity!==null?<small className="count-base-unit">{line.checked_at?<>Count saved: <time dateTime={line.checked_at}>{formatDateTime(line.checked_at)} PHT</time></>:"Count time not recorded"}</small>:null}{line.lots?.length?<p className="warning-text">Lot tracked: record each observed lot and expiry in the note. A variance requires supervisor lot reconciliation.</p>:null}{line.lots?.map(lot=><small className="count-base-unit" key={lot.lot_number}>{lot.lot_number} · {lot.expiry_date??"Expiry not recorded"} · {lot.status}</small>)}</div></td>{canSeeVariance?<td data-label="Starting stock">{showQuantity(line.snapshot_quantity)}</td>:null}{canSeeVariance?<td data-label="Current stock">{showQuantity(line.live_quantity)}</td>:null}<td data-label="Your count"><div className="count-entry-value">{editable?<><div className="count-direct-input"><input id={`count-entry-${line.item_id}`} disabled={entryBusy} className="count-input" type="number" min="0" step="0.0001" inputMode="decimal" aria-label={`Counted quantity for ${line.item_name}`} aria-invalid={row?.counted_quantity!==""&&row?.counted_quantity!==undefined&&(!Number.isFinite(Number(row.counted_quantity))||Number(row.counted_quantity)<0)} placeholder={countUnit(line.base_unit_code)[1] || "Enter 0 if none"} value={row?.counted_quantity??""} onChange={event=>setDraft(current=>({...current,[line.item_id]:{...current[line.item_id],item_id:line.item_id,counted_quantity:event.target.value,weighing:undefined}}))}/><span aria-label={countUnit(line.base_unit_code)[0]}>{countUnit(line.base_unit_code)[1]}</span></div>{row?.weighing?<small className="count-calculated-label">Calculated from weighed stock</small>:null}<Can permission="counts.create"><CountLiquidLabels base={line.base_unit_code} disabled={entryBusy} onApply={(quantity,note)=>setDraft(current=>({...current,[line.item_id]:{item_id:line.item_id,counted_quantity:quantity,note:[current[line.item_id]?.note,note].filter(Boolean).join("; ").slice(0,240)}}))}/><CountWeighing countId={data.id} itemId={line.item_id} name={line.item_name} base={line.base_unit_code} disabled={entryBusy} onApply={(quantity,weighing)=>setDraft(current=>({...current,[line.item_id]:{item_id:line.item_id,note:current[line.item_id]?.note??"",counted_quantity:quantity,weighing}}))}/></Can><CountQuantityHelper name={line.item_name} base={line.base_unit_code??"base units"} choices={line.unit_choices??[]} disabled={entryBusy} onApply={(quantity,note)=>setDraft(current=>({...current,[line.item_id]:{item_id:line.item_id,counted_quantity:quantity,note:[current[line.item_id]?.note,note].filter(Boolean).join("; ").slice(0,240)}}))}/></>:line.counted_quantity===null?"Uncounted":`${formatQuantity(line.counted_quantity)} ${line.base_unit_code??""}`}</div></td>{data.status!=="open"&&canSeeVariance?<td data-label="Difference" className={Number(line.variance_quantity)<0?"negative":Number(line.variance_quantity)>0?"positive":""}>{line.variance_quantity===null?"—":`${Number(line.variance_quantity)>0?"+":""}${formatQuantity(line.variance_quantity)}`}</td>:null}{canSeeVariance?<td data-label="Stock change" className={Number(line.live_drift_quantity)!==0?"warning-text":""}>{Number(line.live_drift_quantity)>0?"+":""}{showQuantity(line.live_drift_quantity)}</td>:null}<td data-label="Note">{editable?<input disabled={entryBusy} maxLength={240} className="count-note" aria-label={`Note for ${line.item_name}`} placeholder="Optional note" value={row?.note??""} onChange={event=>setDraft(current=>({...current,[line.item_id]:{...current[line.item_id],item_id:line.item_id,note:event.target.value}}))}/>:line.note||"—"}</td></tr>})}</tbody></table></div>
      {data.status==="open"?<Can permission="counts.create"><div className="count-actions count-save-bar">
        <button className="secondary" disabled={!changed||!validDraft||entryBusy} onClick={()=>void save()}>{saving?"Saving…":"Save & next"}</button>
        <Can permission="counts.submit"><button className="primary" disabled={!canSubmit||saving} onClick={()=>setPending("submit")}>Submit saved count</button></Can>
      </div>{checklistDirty||exceptionDirty?<p className="workflow-hint" role="status">Finish or close your open observation before counting another item.</p>:changed?<p className="workflow-hint" role="status">Save your entered numbers first. Submitting only uses numbers already saved.</p>:!allCounted?<p className="workflow-hint" role="status">Finish counting all {data.lines.length} items before you can submit.</p>:null}</Can>:null}
      {data.status==="pending_approval"?<Can permission="counts.approve"><div className="recount-panel"><label><span>Recount reason</span><input value={recountReason} onChange={event=>setRecountReason(event.target.value)} placeholder="Explain why selected lines must be counted again"/></label><div className="count-actions"><button className="secondary" disabled={!recountIds.length||!recountReason.trim()||entryBusy} onClick={()=>void requestRecount()}>Request selected recount</button><button className="primary" disabled={entryBusy} onClick={()=>setPending("approve")}>Approve and post</button></div></div></Can>:null}
    </section>:null}

    <IngredientCountChecklist countId={data.id} observations={data.exceptions??[]} open={data.status==="open"} unsaved={changed||exceptionDirty||saving} onSaved={refreshInPlace} onDirtyChange={setChecklistDirty}/>
    <CountExceptionsPanel countId={data.id} rows={data.exceptions??[]} open={data.status==="open"} unsaved={changed||checklistDirty||saving} onRefresh={load} onDirtyChange={setExceptionDirty} reviewable={data.status==="survey_review"}/>
    {data.status==="open"&&(data.exceptions??[]).length>0?<Can permission="counts.submit"><section className="card section-gap"><h2>Finished your assigned area?</h2><p>Send the saved observations for product and unit review. This locks the survey and posts no stock. Unknown quantities remain unknown.</p><button className="primary" disabled={saving||changed||checklistDirty||exceptionDirty} onClick={()=>setPending("handoff")}>Send observations for review</button></section></Can>:null}
    {data.status==="survey_review"?<Can permission="counts.approve"><button className="secondary" disabled={entryBusy} onClick={()=>void returnSurvey()}>Return survey for counting</button></Can>:null}
    {pendingObservations&&data.status==="open"?<FeedbackBanner tone="warning" title="Supervisor review needed" message="Keep saving observations for your assigned area. When finished, use Send observations for review. The supervisor will verify products and units before any stock posting."/>:null}

    {data.status==="open"||data.status==="pending_approval"||data.status==="survey_review"?<Can permission="counts.approve"><div className="danger-zone section-gap"><div><strong>Cancel count session</strong><span>Cancellation preserves the audit record and does not post any stock movement.</span></div><button className="secondary danger-text" disabled={hasUnsaved} onClick={()=>setPending("cancel")}>Cancel count</button></div></Can>:null}

    <ConfirmDialog open={Boolean(pending)} title={pending==="handoff"?"Send these observations for review?":pending==="submit"?"Submit this count?":pending==="approve"?"Approve and post this count?":"Cancel this count session?"} description={pending==="handoff"?"The saved survey will be locked for supervisor product and unit verification. No stock adjustment, ingredient import or recipe activation is performed.":pending==="submit"?"All saved quantities will be evaluated against the snapshot. Variance adjustments require independent approval when your role or the configured threshold requires review.":pending==="approve"?"The count will reconcile against live stock and create an immutable adjustment document.":"No stock movement will be posted. The session will remain available for audit."} confirmLabel={pending==="handoff"?"Send observations":pending==="submit"?"Submit count":pending==="approve"?"Approve and post":"Cancel count"} tone={pending==="cancel"?"danger":"default"} busy={saving} onConfirm={()=>void runAction(pending)} onCancel={()=>setPending(null)}/>
  </AppShell>;
}
