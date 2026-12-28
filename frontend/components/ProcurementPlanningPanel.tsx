"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../lib/api";
import { formatMoney, formatQuantity } from "../lib/formatters";
import { Can, useSession } from "./SessionContext";
import { ConfirmDialog } from "./ConfirmDialog";
import { FeedbackBanner } from "./FeedbackBanner";
import { StatusBadge } from "./StatusBadge";

type Location={id:string;code:string;name:string};
type Row={item_id:string;sku:string;item_name:string;location_id:string;location_code:string;location_name:string;physical_quantity:string;reserved_quantity:string;available_quantity:string;minimum_stock:string;maximum_stock:string|null;reorder_quantity:string;on_order_quantity:string;pending_requisition_quantity:string;projected_quantity:string;suggested_quantity:string;estimated_unit_cost:string;estimated_value:string;preferred_supplier_id:string|null;preferred_supplier_name:string|null;lead_time_days:number|null;minimum_order_quantity:string|null;needed_by:string;priority:"critical"|"warning"};
type Planning={summary:{suggestion_count:number;critical_count:number;estimated_value:string;supplier_assigned_count:number};rows:Row[]};
type Requisition={id:string;requisition_number:string;department:string;location_id:string|null;needed_by:string|null;justification:string|null;status:string;requested_by_user_id:string|null;operations_requester_id:number|null;operations_requester_name:string|null;approved_by_user_id:string|null;approved_at:string|null;created_at:string;estimated_value:string;lines:{id:string;item_id:string;sku:string;item_name:string;quantity:string;estimated_unit_cost:string;notes:string|null}[]};

export function ProcurementPlanningPanel({locations,onChanged,view="planning",exactRequest=""}:{locations:Location[];onChanged:()=>Promise<void>|void;view?:"planning"|"requisitions";exactRequest?:string}){
 const {user}=useSession();
 const[selectedLocation,setSelectedLocation]=useState("");
 const[planning,setPlanning]=useState<Planning|null>(null);
 const[requisitions,setRequisitions]=useState<Requisition[]>([]);
 const[selected,setSelected]=useState<string[]>([]);
 const[department,setDepartment]=useState("Operations");
 const[neededBy,setNeededBy]=useState("");
 const[justification,setJustification]=useState("Replenishment based on current stock, reservations, incoming orders, and configured location policies.");
 const[loading,setLoading]=useState(true);
 const[busy,setBusy]=useState(false);
 const[feedback,setFeedback]=useState<{tone:"success"|"error"|"info"|"warning";title:string;message?:string}|null>(null);
 const[confirm,setConfirm]=useState(false);
 const[requestQuery,setRequestQuery]=useState("");
 const[requestStatus,setRequestStatus]=useState("all");
 const[requestError,setRequestError]=useState("");
 const latestLoad=useRef(0),actionLock=useRef(false);

 const load=useCallback(async()=>{
  const version=++latestLoad.current;setLoading(true);
  if(view==="requisitions")setRequestError("");
  try{
   if(view==="requisitions"){
    // The canonical approval queue does not depend on unrelated stock-planning data.
    const result=await api<Requisition[]>("/procurement/requisitions/workspace");
    if(version===latestLoad.current)setRequisitions(result);
   }else{
    const location=selectedLocation||locations[0]?.id||"";
    if(!selectedLocation&&location)setSelectedLocation(location);
    const result=location?await api<Planning>(`/procurement/planning?location_id=${encodeURIComponent(location)}`):{summary:{suggestion_count:0,critical_count:0,estimated_value:"0",supplier_assigned_count:0},rows:[]};
    if(version===latestLoad.current){setPlanning(result);setSelected(current=>current.filter(id=>result.rows.some(row=>row.item_id===id)))}
   }
  }catch(error){
   if(version===latestLoad.current){
    if(view==="requisitions"){setRequisitions([]);setRequestError((error as Error).message)}
    else setFeedback({tone:"error",title:"Procurement planning unavailable",message:(error as Error).message})
   }
  }finally{if(version===latestLoad.current)setLoading(false)}
 },[locations,selectedLocation,view]);
 useEffect(()=>{void load();return()=>{latestLoad.current++}},[load]);
 useEffect(()=>{setRequestQuery("");setRequestStatus("all")},[exactRequest]);
 const visibleRequests=useMemo(()=>{
  const query=requestQuery.trim().toLowerCase();
  return requisitions.filter(row=>(!exactRequest||row.id===exactRequest||row.requisition_number===exactRequest)&&
   (requestStatus==="all"||row.status===requestStatus)&&
   (!query||[row.requisition_number,row.department,row.operations_requester_name??"",locations.find(l=>l.id===row.location_id)?.name??"",...row.lines.flatMap(line=>[line.sku,line.item_name])].some(value=>value.toLowerCase().includes(query))));
 },[requisitions,exactRequest,requestQuery,requestStatus,locations]);
 const statusOptions=useMemo(()=>Array.from(new Set(requisitions.map(row=>row.status))).sort(),[requisitions]);
 const selectedRows=useMemo(()=>planning?.rows.filter(row=>selected.includes(row.item_id))||[],[planning,selected]);
 const selectedValue=selectedRows.reduce((sum,row)=>sum+Number(row.estimated_value),0);

 async function createRequisition(){if(!selectedLocation||!selectedRows.length){setFeedback({tone:"error",title:"Select at least one replenishment line"});return}setBusy(true);try{const result=await api<{requisition_number:string}>("/procurement/planning/requisitions",{method:"POST",body:JSON.stringify({department,location_id:selectedLocation,needed_by:neededBy||null,justification,lines:selectedRows.map(row=>({item_id:row.item_id,quantity:Number(row.suggested_quantity),estimated_unit_cost:Number(row.estimated_unit_cost),notes:`Projected ${row.projected_quantity}; minimum ${row.minimum_stock}; supplier ${row.preferred_supplier_name||"unassigned"}`}))})});setFeedback({tone:"success",title:"Requisition submitted",message:`${result.requisition_number} was created from ${selectedRows.length} replenishment line(s).`});setSelected([]);setConfirm(false);await Promise.all([load(),Promise.resolve(onChanged())])}catch(error){setFeedback({tone:"error",title:"Requisition could not be created",message:(error as Error).message});setConfirm(false)}finally{setBusy(false)}}
 async function action(id:string,kind:"approve"|"reject"){if(actionLock.current||loading||requestError)return;actionLock.current=true;setBusy(true);try{await api(`/requisitions/${id}/${kind}`,{method:"POST"});setFeedback({tone:"success",title:kind==="approve"?"Requisition approved":"Requisition rejected"});await Promise.all([load(),Promise.resolve(onChanged())])}catch(error){setFeedback({tone:"error",title:"Action could not be completed",message:(error as Error).message})}finally{actionLock.current=false;setBusy(false)}}

 return <div className="procurement-planning-workspace">
  {feedback?<FeedbackBanner tone={feedback.tone} title={feedback.title} message={feedback.message}/>:null}
  {view==="planning"?<><section className="planning-metrics"><div><span>Suggested lines</span><strong>{planning?.summary.suggestion_count||0}</strong></div><div><span>Critical shortages</span><strong>{planning?.summary.critical_count||0}</strong></div><div><span>Estimated value</span><strong>{formatMoney(planning?.summary.estimated_value||0)}</strong></div><div><span>Supplier assigned</span><strong>{planning?.summary.supplier_assigned_count||0}</strong></div></section>
  <section className="card"><div className="topline"><div><h2>Reorder planning</h2><p>Suggested orders based on availability and stock targets.</p></div><select aria-label="Reorder planning location" value={selectedLocation} onChange={event=>setSelectedLocation(event.target.value)}><option value="">Select location</option>{locations.map(row=><option key={row.id} value={row.id}>{row.code} — {row.name}</option>)}</select></div>
   <div className="table-wrap"><table><thead><tr><th>Select</th><th>Priority</th><th>Item</th><th>Physical</th><th>Reserved</th><th>Available</th><th>On order</th><th>Pending PR</th><th>Projected</th><th>Suggested</th><th>Supplier</th><th>Lead time</th><th>Estimated value</th></tr></thead><tbody>{planning?.rows.length?planning.rows.map(row=><tr key={row.item_id}><td><input aria-label={`Select ${row.sku} for replenishment`} type="checkbox" checked={selected.includes(row.item_id)} onChange={event=>setSelected(current=>event.target.checked?[...current,row.item_id]:current.filter(id=>id!==row.item_id))}/></td><td><StatusBadge status={row.priority}/></td><td>{row.sku} — {row.item_name}</td><td>{formatQuantity(row.physical_quantity)}</td><td>{formatQuantity(row.reserved_quantity)}</td><td>{formatQuantity(row.available_quantity)}</td><td>{formatQuantity(row.on_order_quantity)}</td><td>{formatQuantity(row.pending_requisition_quantity)}</td><td>{formatQuantity(row.projected_quantity)}</td><td>{formatQuantity(row.suggested_quantity)}</td><td>{row.preferred_supplier_name||"Unassigned"}</td><td>{row.lead_time_days===null?"—":`${row.lead_time_days} days`}</td><td>{formatMoney(row.estimated_value)}</td></tr>):<tr><td colSpan={13}>{loading?"Loading planning data…":"No reorder action is currently required."}</td></tr>}</tbody></table></div>
   <Can permission="procurement.*"><div className="planning-request-form"><label><span>Department</span><input value={department} onChange={event=>setDepartment(event.target.value)}/></label><label><span>Needed by</span><input type="date" value={neededBy} onChange={event=>setNeededBy(event.target.value)}/></label><label className="planning-justification"><span>Justification</span><textarea value={justification} onChange={event=>setJustification(event.target.value)}/></label><button className="primary" disabled={!selectedRows.length||busy} onClick={()=>setConfirm(true)}>Create requisition for {selectedRows.length} line(s)</button></div></Can>
  </section></>:null}
  {view==="requisitions"?<section className="card">
   <div className="topline"><div><h2>Requisition approval queue</h2><p>Submitted requests require independent approval before quotation and purchase-order preparation.</p></div><button type="button" className="secondary" disabled={loading||busy} onClick={()=>void load()}>{loading?"Refreshing…":"Refresh requests"}</button></div>
   {exactRequest?<div className="workflow-hint"><strong>Linked request</strong> — Showing the exact request in your authorized queue. <Link href="/purchasing?view=requisitions">Show all requests</Link></div>:null}
   <div className="count-search-form" role="search">
    <label><span>Find a request</span><input value={requestQuery} onChange={event=>setRequestQuery(event.target.value)} placeholder="Reference, department, store or item" maxLength={150}/></label>
    <label><span>Request status</span><select value={requestStatus} onChange={event=>setRequestStatus(event.target.value)}><option value="all">All statuses</option>{statusOptions.map(status=><option key={status} value={status}>{status.replaceAll("_"," ")}</option>)}</select></label>
    {(requestQuery||requestStatus!=="all")?<button type="button" className="text-button" onClick={()=>{setRequestQuery("");setRequestStatus("all")}}>Clear filters</button>:null}
   </div>
   {requestError?<p role="alert">Request queue unavailable. {requestError}</p>:loading?<p role="status">Checking requests…</p>:<p role="status">{visibleRequests.length} of {requisitions.length} authorized request(s).</p>}
   {!requestError&&!loading?<div className="table-wrap"><table><thead><tr><th>Requisition</th><th>Department</th><th>Status</th><th>Needed by</th><th>Lines</th><th>Estimated value</th><th>Justification</th><th>Action</th></tr></thead><tbody>{visibleRequests.length?visibleRequests.map(row=><tr key={row.id}><td><Link href={`/purchasing?view=requisitions&request=${encodeURIComponent(row.id)}`}>{row.requisition_number}</Link></td><td>{row.department}{row.operations_requester_name?<><br/><small>{row.operations_requester_name} · Operations</small></>:null}{row.location_id?<><br/><small>{locations.find(l=>l.id===row.location_id)?.name||"Assigned store"}</small></>:null}</td><td><StatusBadge status={row.status}/></td><td>{row.needed_by||"—"}</td><td><details><summary>{row.lines.map(line=>`${line.sku} × ${formatQuantity(line.quantity)}`).join(", ")}</summary><ul>{row.lines.map(line=><li key={line.id}>{line.item_name} · {formatQuantity(line.quantity)}</li>)}</ul></details></td><td>{formatMoney(row.estimated_value)}</td><td>{row.justification||"—"}</td><td>{row.status==="submitted"&&row.operations_requester_id&&user?.role!=="owner"?"Owner review":row.status==="submitted"?<Can permission="procurement.*"><div className="row-actions">{row.requested_by_user_id===user?.id?<small>Independent approver required</small>:<button className="secondary compact" disabled={busy} onClick={()=>void action(row.id,"approve")}>Approve</button>}<button className="text-button danger-text" disabled={busy} onClick={()=>void action(row.id,"reject")}>Reject</button></div></Can>:row.status==="approved"?"Ready for sourcing":"—"}</td></tr>):<tr><td colSpan={8}>{exactRequest?"Linked request is unavailable in your authorized queue or does not match the filters.":requisitions.length?"No requests match these filters.":"No requisitions recorded."}</td></tr>}</tbody></table></div>:null}
  </section>:null}
  <ConfirmDialog open={confirm} title="Create this purchase requisition?" description={`${selectedRows.length} selected line(s) with an estimated value of ${formatMoney(selectedValue)} will be submitted for approval.`} confirmLabel="Submit requisition" busy={busy} onConfirm={()=>void createRequisition()} onCancel={()=>setConfirm(false)}/>
 </div>;
}