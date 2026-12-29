"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { Can } from "../../../components/SessionContext";
import styles from "./mappings.module.css";
import { AppShell } from "../../../components/AppShell";
import { FeedbackBanner } from "../../../components/FeedbackBanner";
import { StatusBadge } from "../../../components/StatusBadge";
import { api } from "../../../lib/api";
import { formatDateTime } from "../../../lib/formatters";

type Review = {reason:"missing_cost";recipe_id:string;item_id:string;sku:string}
 | {reason:"recipe";recipe_id:string} | {reason:"inactive_location"};
type Mapping={review?:Review|null;location_code?:string;id:string;pos_system:string;external_product_id:string;recipe_id:string;location_id:string;is_active:boolean;recipe_status:string;healthy:boolean};
type EventRow={id:string;external_event_id:string;external_sale_id:string;pos_system:string;event_type:string;status:string;stock_document_id:string|null;reversal_of_event_id:string|null;error:string|null;processed_at:string};
type Workspace={unmapped_skus?:string[];summary:{mapping_count:number;active_mapping_count:number;inactive_mapping_count:number;stale_mapping_count:number;processed_event_count:number;failed_event_count:number};mappings:Mapping[];events:EventRow[]};

function ReviewLinks({row}:{row:Mapping}){
 const issue = row.review;
 if (issue?.reason === "inactive_location") return <Link href={`/locations/${encodeURIComponent(row.location_id)}`}>Review inactive location</Link>;
 const recipe = issue?.recipe_id ?? row.recipe_id;
 return <div className={styles.links}>
   {issue?.reason === "missing_cost" && <>
     <strong>Missing stock cost · {issue.sku}</strong>
     <Link href={`/items/${encodeURIComponent(issue.item_id)}`}>Ingredient</Link>
     <Link href="/receiving">PO receipt</Link>
     <Link href="/stock#no-po-receipt">No PO</Link>
   </>}
   <Link href={`/production/recipes/${encodeURIComponent(recipe)}?location_id=${encodeURIComponent(row.location_id)}`}>
     {issue?.reason === "recipe" ? "Check recipe approval and components" : "Recipe costs"}
   </Link>
 </div>;
}

export default function Page(){
 const request = useRef(0);
 const[data,setData]=useState<Workspace|null>(null);const[busy,setBusy]=useState(false);const[feedback,setFeedback]=useState<{tone:"success"|"error"|"info";title:string;message?:string}|null>(null);
 const load=useCallback(async()=>{
   const current=++request.current;
   setData(null);
   try {
     const result=await api<Workspace>("/integrations/pos/workspace");
     if(current===request.current) setData(result);
   } catch(error){
     if(current===request.current) setFeedback({tone:"error",title:"POS workspace unavailable",message:(error as Error).message});
   }
 },[]);
 useEffect(()=>{
   void load();
   const refresh=()=>{if(document.hidden){++request.current;setData(null)}else void load()};
   document.addEventListener("visibilitychange", refresh);
   return ()=>document.removeEventListener("visibilitychange",refresh);
 },[load]);
 async function toggle(row:Mapping){setBusy(true);try{await api(`/pos-mappings/${row.id}/${row.is_active?"deactivate":"activate"}`,{method:"POST"});setFeedback({tone:"success",title:`Mapping ${row.is_active?"deactivated":"activated"}`});await load()}catch(error){setFeedback({tone:"error",title:"Mapping update failed",message:(error as Error).message})}finally{setBusy(false)}}
 return <AppShell title="POS Synchronization" description="Product mappings, sales consumption, and reversals.">
  {feedback?<FeedbackBanner tone={feedback.tone} title={feedback.title} message={feedback.message}/>:null}
  <div className="topline"><Link href="/integrations">← Back to integrations</Link></div>
  <section className="grid section-gap"><div className="card"><h2>Active mappings</h2><strong>{data?.summary.active_mapping_count??"—"}</strong></div><div className="card"><h2>Active mappings to check</h2><strong>{data?.summary.stale_mapping_count??"—"}</strong></div><div className="card"><h2>Processed events</h2><strong>{data?.summary.processed_event_count??"—"}</strong></div><div className="card"><h2>Failed events</h2><strong>{data?.summary.failed_event_count??"—"}</strong></div></section>
  <section className="card section-gap" aria-label="Product mappings">
    <div className="topline"><h2>Product mappings</h2>
      <button className="secondary compact" disabled={busy} onClick={()=>{setFeedback(null);void load()}}>Refresh mappings</button>
    </div>
    <Can permission="integrations.*">{data?.unmapped_skus?.length ? <details className={styles.missing}>
      <summary>{data.unmapped_skus.length} published SKUs without a mapping</summary>
      <p>{data.unmapped_skus.join(" · ")}</p>
      <Link href="/production#pos-product-mapping">Open product mapping</Link>
    </details> : null}</Can>
    {data?.mappings.map(row=><div className={styles.mapping} key={row.id}>
      <div><strong>{row.external_product_id}</strong><small>{row.pos_system}</small></div>
      <div>{row.location_code||row.location_id}<small>Recipe {row.recipe_id}</small></div>
      <div><StatusBadge status={row.recipe_status}/><small>{!row.is_active?"Inactive":row.healthy?"Active":"Check mapping"}</small></div>
      <Can permission="integrations.*"><ReviewLinks row={row}/></Can>
      <Can permission="integrations.*"><button className="secondary compact" disabled={busy} onClick={()=>toggle(row)}>{row.is_active?"Deactivate":"Activate"}</button></Can>
    </div>)}
    {data && !data.mappings.length && <p>No product mappings.</p>}
  </section>
  <section className="card section-gap"><h2>Recent POS events</h2><div className="table-wrap"><table><thead><tr><th>Processed</th><th>Event</th><th>Sale</th><th>Type</th><th>Status</th><th>Stock document</th><th>Error</th></tr></thead><tbody>{(data?.events||[]).map(row=><tr key={row.id}><td>{formatDateTime(row.processed_at)}</td><td>{row.external_event_id}</td><td>{row.external_sale_id}</td><td>{row.event_type}</td><td><StatusBadge status={row.status}/></td><td>{row.stock_document_id?<Link href={`/stock/documents/${row.stock_document_id}`}>Open</Link>:"—"}</td><td>{row.error||"—"}</td></tr>)}</tbody></table></div></section>
 </AppShell>;
}
