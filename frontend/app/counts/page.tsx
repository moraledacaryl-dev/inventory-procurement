"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { IngredientCountChecklist } from "../../components/IngredientCountChecklist";
import { AppShell } from "../../components/AppShell";
import { Can, useSession } from "../../components/SessionContext";
import { DataTable } from "../../components/DataTable";
import { ServerPager } from "../../components/ServerPager";
import { FeedbackBanner } from "../../components/FeedbackBanner";
import { FormField, FormSection } from "../../components/FormField";
import { StatusBadge } from "../../components/StatusBadge";
import { useWorkflowDisclosure } from "../../lib/useWorkflowDisclosure";
import { api } from "../../lib/api";
import styles from "./workspace.module.css";

type Location={id:string;code:string;name:string;is_active:boolean};
type CountView = "active" | "history";
type Count = {
  id:string; count_number:string; location_code:string; location_name:string; status:string;
  created_at?:string;
  progress:{total_lines:number; counted_lines:number; variance_lines:number|null; observations_saved?:number};
};
const nextAction = (status:string) => status==="open"?"Continue counting":status==="pending_approval"?"Review count":status==="survey_review"?"View observations":"View count";
const countDate = (iso:string) => new Intl.DateTimeFormat("en-PH",{dateStyle:"medium",timeZone:"Asia/Manila"}).format(new Date(iso));
function CountProgress({count}:{count:Count}){
  const {total_lines:total,counted_lines:counted,observations_saved:observations,variance_lines:variance}=count.progress;
  return <div className={styles.progress}>
    {total ? <><p><strong>{counted} of {total}</strong> stock items counted</p><progress aria-label={count.count_number+" stock item count progress"} max={total} value={counted}/></> : null}
    {observations ? <p><strong>{observations}</strong> {observations===1?"observation":"observations"} saved{total ? " separately" : ""}</p> :
      !total ? <p>{count.status==="open"?"No observations saved yet":"No observations recorded"}</p> : null}
    {variance !== null && variance > 0 ? <p>{variance} {variance===1?"difference":"differences"} for review</p> : null}
  </div>;
}

export default function CountsPage(){return <AppShell title="Counts" description="Record what’s physically on the shelf. Review and stock posting stay separate."><CountsContent/></AppShell>}

function CountsContent(){
  const router=useRouter();
  const {can,user}=useSession();
  const newCount=useWorkflowDisclosure("new-count");
  const[locations,setLocations]=useState<Location[]>([]);
  const[counts,setCounts]=useState<Count[]>([]);
  const[page,setPage]=useState(1);
  const[view,setView]=useState<CountView>("active");
  const[referenceOpened,setReferenceOpened]=useState(false);
  // Native details can open before this route hydrates. Read that DOM state
  // when React attaches so the shortcut never opens to an empty panel.
  const attachReference=useCallback((node:HTMLDetailsElement|null)=>{if(node?.open)setReferenceOpened(true)},[]);
  const[searchDraft,setSearchDraft]=useState("");
  const[search,setSearch]=useState("");
  const[pagination,setPagination]=useState<{page:number;page_size:number;total:number;has_previous:boolean;has_next:boolean}|null>(null);
  const latestRequest=useRef(0);
  const[loading,setLoading]=useState(true);
  const[saving,setSaving]=useState(false);
  const[error,setError]=useState("");
  const[feedback,setFeedback]=useState<{tone:"success"|"error"|"info";title:string;message?:string}|null>(null);

  const load=useCallback(async()=>{
    const request=++latestRequest.current;
    setLoading(true);setError("");
    try{
      const params=new URLSearchParams({page:String(page),page_size:"25",view});
      if(search)params.set("q",search);
      const[l,result]=await Promise.all([
        api<Location[]>("/counts/locations"),
        api<{rows:Count[];pagination:{page:number;page_size:number;total:number;has_previous:boolean;has_next:boolean}}>(`/counts/workspace?${params}`),
      ]);
      if(request===latestRequest.current){
        setLocations(l.filter(row=>row.is_active));setCounts(result.rows);setPagination(result.pagination);
      }
    }catch(exception){if(request===latestRequest.current)setError((exception as Error).message)}
    finally{if(request===latestRequest.current)setLoading(false)}
  },[page,search,view]);
  useEffect(()=>{void load()},[load]);

  async function create(event:FormEvent<HTMLFormElement>){event.preventDefault();const form=event.currentTarget;const data=new FormData(form);setSaving(true);setFeedback(null);try{if(!user?.id)throw new Error("Sign in and reopen Counts before starting.");const count=await api<Count>("/counts",{method:"POST",headers:{"X-Inventory-Count-Actor":user.id},body:JSON.stringify({location_id:data.get("location_id"),notes:data.get("notes")||null,blind_count:!can("inventory.read") || data.get("blind_count")==="on",approval_threshold:can("counts.approve") ? Number(data.get("approval_threshold")||0) : 0})});form.reset();router.push(`/counts/${count.id}`)}catch(exception){setFeedback({tone:"error",title:"Count could not be created",message:(exception as Error).message})}finally{setSaving(false)}}


  function changeView(next:CountView){
    if(next===view)return;
    latestRequest.current++;setLoading(true);setCounts([]);setPagination(null);setPage(1);setView(next);setError("");
  }
  const active=view==="active";
  return <div className={styles.workspace}>
    {!loading&&locations.length===0?<FeedbackBanner tone="warning" title="A storage location is needed first" message="Ask the owner to add the actual storage area in Locations and assign your count access. Do not use a guessed location. Recipe approval is not needed to start."/>:null}



    <section className={styles.board} aria-labelledby="count-board-title">
      <div className={styles.boardHead}>
        <div><p className={styles.kicker}>Hidden Oasis · Inventory</p><h2 id="count-board-title">Stocktake desk</h2></div>
        <div className={styles.boardLinks}><Can permission="prep.record"><Link className={styles.offlineLink} href="/recipes">Recipe playbook</Link></Can><Can permission="recipes.read"><Link className={styles.offlineLink} href="/tutorials">Kitchen tutorials</Link></Can><Link className={styles.offlineLink} href="/counts/offline">Prepare offline counting</Link></div>
      </div>
    <Can permission="counts.create"><details id="new-count" ref={newCount} className={styles.start}><summary><h2>Start a new count</h2><span aria-hidden="true">+</span></summary><div className={styles.startForm}><form onSubmit={create}><FormSection title="Where will you count?"><FormField label="Location" name="count-location" required><select name="location_id" required defaultValue=""><option value="">Select location</option>{locations.map(row=><option key={row.id} value={row.id}>{row.code} — {row.name}</option>)}</select></FormField><FormField label="Notes" name="count-notes" optional><textarea name="notes"/></FormField>{can("counts.approve")?<details className={styles.advanced}><summary>Supervisor count settings</summary><FormField label="Review limit (for managers)" name="count-threshold" required hint="Set how much difference an authorized approver may accept automatically. Leave 0 unless your supervisor tells you otherwise. Staff counts with differences can still require approval."><input name="approval_threshold" type="number" min="0" step="0.0001" defaultValue="0"/></FormField><label className="check-control"><input type="checkbox" name="blind_count" defaultChecked/><span><strong>Count without seeing expected stock</strong><small>Recommended: the number already saved in the system stays hidden until review.</small></span></label></details>:<p className={styles.help}>Count what is actually there. Expected stock stays hidden; differences go to your supervisor for review.</p>}</FormSection><div className="form-actions"><button className="primary" disabled={saving||!user?.id}>{saving?"Starting…":"Start counting items"}</button></div></form>{feedback?<FeedbackBanner tone={feedback.tone} title={feedback.title} message={feedback.message}/>:null}</div></details></Can>
      <div className={styles.views} role="group" aria-label="Count views">
        <button type="button" aria-pressed={active} onClick={()=>changeView("active")}>Active counts</button>
        <button type="button" aria-pressed={!active} onClick={()=>changeView("history")}>History</button>
      </div>
      <div className={styles.tools}>
        <form className={styles.search} role="search" onSubmit={event=>{event.preventDefault();setPage(1);setSearch(searchDraft.trim())}}>
          <label><span className="sr-only">Find a count or storage area</span><input aria-label="Search counts or locations" value={searchDraft} onChange={event=>setSearchDraft(event.target.value)} placeholder="Count number or storage area" maxLength={100}/></label>
          <button type="submit" className="secondary">Search</button>
          {search?<button type="button" className="text-button" onClick={()=>{setSearchDraft("");setSearch("");setPage(1)}}>Clear search</button>:null}
        </form>
        {pagination&&!loading?<p className={styles.tally} aria-live="polite">{pagination.total} {active?"active":"historical"} {pagination.total===1?"count":"counts"}</p>:null}
      </div>
      <p className={styles.help}>{active?"Resume a count or open one awaiting review.":"Posted and cancelled counts remain available for audit."}</p>
      {loading?<p role="status" className={styles.help}>Loading count sessions…</p>:null}
      {error?<div role="alert"><p>{error}</p><button className="secondary" onClick={()=>void load()}>Retry loading counts</button></div>:null}
      {!loading&&!error&&!counts.length?<div className={styles.empty}>
        <h3>{search?"No matching counts":active?"No active counts":"No count history yet"}</h3>
        <p>{search?"Check the storage area or count number, or switch views.":active?"Use Start a new count above to choose the storage area. Finished and cancelled counts are in History.":"Posted and cancelled sessions will appear here. Nothing is deleted when you switch views."}</p>
      </div>:null}
      {!error&&counts.length>0?<ul className={styles.sessions} aria-label={active?"Active count sessions":"Count history"}>{counts.map(count=><li key={count.id} className={styles.session}>
        <div className={styles.sessionTop}><p>{count.location_code}{count.created_at?<> · <time dateTime={count.created_at}>{countDate(count.created_at)}</time></>:null}</p><StatusBadge status={count.status} tone={count.status==="open"?"info":count.status==="pending_approval"?"warning":undefined} label={count.status==="pending_approval"?"Awaiting approval":count.status==="survey_review"?"Observations for review":undefined}/></div>
        <h3>{count.location_name}</h3>
        <Link className={styles.countNumber} href={"/counts/"+count.id}>{count.count_number}</Link>
        <CountProgress count={count}/>
        <Link className={(count.status==="open"?"primary":"secondary")+" "+styles.next} href={"/counts/"+count.id} aria-label={nextAction(count.status)+" · "+count.count_number}>{nextAction(count.status)}</Link>
      </li>)}</ul>:null}
      <ServerPager pagination={pagination} name="count" previousLabel="Previous counts" nextLabel="Next counts" busy={loading} onPrevious={()=>setPage(p=>Math.max(1,p-1))} onNext={()=>setPage(p=>p+1)}/>
      {!error&&counts.length>0?<details className={styles.advanced}><summary>Table and export options</summary>
        <DataTable columns={["Count","Storage area","Status","Items counted","Observations saved","Differences","Next step"]} rows={counts.map(count=>[<Link className="catalogue-link" href={`/counts/${count.id}`} key={count.id}>{count.count_number}</Link>,`${count.location_code} — ${count.location_name}`,<StatusBadge key={`${count.id}-status`} status={count.status}/>,`${count.progress.counted_lines} / ${count.progress.total_lines}`,count.progress.observations_saved??0,count.progress.variance_lines===null?"Hidden until review":count.progress.variance_lines,<Link className="catalogue-link" href={`/counts/${count.id}`} key={`${count.id}-action`}>{nextAction(count.status)}</Link>])} rowIds={counts.map(row=>row.id)} loading={loading} error={error} onRetry={()=>void load()} searchable={false} paginated={false} exportFileName={"hidden-oasis-count-"+view} emptyTitle="No count sessions" emptyMessage="Start a count for your storage area."/>
      </details>:null}
    </section>
    <div className={styles.reference}>
      <details className="count-reference" ref={attachReference} onToggle={event=>{if(event.currentTarget.open)setReferenceOpened(true)}}><summary>Browse ingredient and prepared-stock names</summary>{referenceOpened?<IngredientCountChecklist/>:null}</details>
      <Can permission="locations.*"><details className={styles.advanced}><summary>Count setup</summary><p><Link href="/locations">Set up actual storage locations</Link> · <Link href="/users">Set up count staff</Link></p></details></Can>
    </div>
    </div>;
}
