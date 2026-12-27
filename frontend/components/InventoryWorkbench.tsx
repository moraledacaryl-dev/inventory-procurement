"use client";

import Link from "next/link";
import { type PointerEvent, useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { useSession } from "./SessionContext";
import styles from "./InventoryWorkbench.module.css";

const tasks = [
  {id:"count", label:"Count stock", icon:"M5 5h14v14H5zM8 9h8M8 13h4M8 16h7"},
  {id:"receive", label:"Receive a delivery", icon:"M3 7h11v10H3zM14 11h4l3 3v4h-7M6 18v2m12-2v2"},
  {id:"prep", label:"Batch Prep", icon:"M8 4h8v4H8zM5 6h3m8 0h3v14H5V6m3 6h8m-8 4h8"},
  {id:"waste", label:"Record waste", icon:"M4 7h16M9 7V4h6v3m3 0-1 13H7L6 7m4 4v5m4-5v5"},
  {id:"purchase", label:"Plan a purchase", icon:"m3 4 2 0 3 11h11l2-7H7m2 11h1m7 0h1"},
] as const;
type Task = (typeof tasks)[number];
type Id = Task["id"];
type DeliveryAccess = { po:boolean; direct:boolean };
type PrepAccess = { log:boolean; post:boolean };
const defaultOrder=tasks.map(item=>item.id);
const firstByRole:Record<string,Id>={owner:"count",inventory_manager:"count",receiver:"receive",procurement_officer:"purchase"};
const nextActions={
  waste:{ title:"Write off waste", status:"Changes stock after posting", steps:["Choose item and location","Select the lot","Record the write-off"],href:"/inventory-operations#waste-and-spoilage",label:"Open waste form" },
  purchase:{ title:"Plan your next purchase", status:"Does not receive stock", steps:["Plan items","Create purchase order","Receive on delivery"],href:"/purchasing?view=plan",label:"Open reorder planning" },
} as const;

function Glyph({task}:{task:Task}){
  return <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d={task.icon}/></svg>;
}
function Action({href,children}: {href:string;children:React.ReactNode}) {
  return <Link className={styles.primary} href={href}>{children}<span aria-hidden="true">→</span></Link>;
}

type CountRow={id:string;status:string;count_number:string;location_name:string;progress:{counted_lines:number;total_lines:number;observations_saved?:number}};
function CountAction(){
  const [result,setResult]=useState<{rows:CountRow[];pagination:{has_next:boolean}}|null>(null);
  const [failed,setFailed]=useState(false);
  useEffect(()=>{
    const controller=new AbortController();
    void api<{rows:CountRow[];pagination:{has_next:boolean}}>("/counts/workspace?page=1&page_size=25&view=active",{signal:controller.signal})
      .then(data=>{if(!controller.signal.aborted)setResult(data)})
      .catch(()=>{if(!controller.signal.aborted)setFailed(true)});
    return()=>controller.abort();
  },[]);
  const open=result?.rows.filter(row=>row.status==="open")??[];
  const reviewing=result?.rows.some(row=>row.status==="pending_approval"||row.status==="survey_review");
  return <>
    <div className={styles.panelHead}><h3>{open.length ? "Resume a count" : "Count stock"}</h3></div>
    {!result && !failed ? <p role="status" className={styles.note}>Checking for open counts…</p> : null}
    {failed ? <div className={styles.panelFoot}><Action href="/counts">Open counts</Action><span className={styles.note}>Active counts could not be loaded here.</span></div> : null}
    {open.length ? <>
      <ul className={styles.countList} aria-label="Open counts">{open.slice(0,2).map(row=>{
        const {counted_lines,total_lines,observations_saved=0}=row.progress;
        return <li key={row.id}><Link href={`/counts/${row.id}`} className={styles.countRow}>
          <span><strong>{row.location_name}</strong><small>{row.count_number} · {total_lines>0 ? `${counted_lines}/${total_lines} counted` : `${observations_saved} saved`}</small></span><span className={styles.continue}>Continue <span aria-hidden="true">→</span></span>
        </Link></li>;
      })}</ul>
      <Link className={styles.textLink} href="/counts">All active counts</Link>
    </> : null}
    {result && !open.length && (result.pagination.has_next||reviewing) ? <div className={styles.panelFoot}><Action href="/counts">View active counts</Action></div> : null}
    {result && !open.length && !result.pagination.has_next && !reviewing ? <>
      <p className={styles.note}>No counts in progress.</p>
      <div className={styles.panelFoot}><Action href="/counts#new-count">Start a new count</Action><Link className={styles.textLink} href="/counts">View counts</Link></div>
    </> : null}
  </>;
}

function ReceiveAction({access}:{access:DeliveryAccess}){
  return <>
    <div className={styles.panelHead}><h3>Does it have a purchase order?</h3></div>
    <div className={styles.choices}>
      {access.po ? <Link className={styles.choice} href="/receiving"><span><b>Yes, match the PO</b><small>Pick the order and record what arrived.</small></span><strong aria-hidden="true">→</strong></Link> : null}
      {access.po ? <a className={styles.choice} href="https://operations.hiddenoasis.app/expected-deliveries"><span><b>Owner-arranged parcel</b><small>Open assigned deliveries in Operations. Named Reception access required.</small></span><strong aria-hidden="true">↗</strong></a> : null}
      {access.direct ? <Link className={styles.choice} href="/stock#no-po-receipt"><span><b>No, record a direct receipt</b><small>Enter the delivery without an order.</small></span><strong aria-hidden="true">→</strong></Link> : null}
    </div>
    {!access.po||!access.direct ? <p className={styles.note}>{access.po?"No purchase order? Ask your manager to record the receipt.":"Have a purchase order? Ask a receiver to match the delivery."}</p> : null}
  </>;
}

function PrepAction({access}:{access:PrepAccess}){
  return <>
    <div className={styles.panelHead}><h3>Batch Prep</h3></div>
    <div className={styles.choices}>
      {access.log ? <Link className={styles.choice} href="/recipes?batch=1"><span><b>Choose a recipe</b><small>Scale first. Save what you made. Stock stays the same.</small></span><strong aria-hidden="true">→</strong></Link> : null}
      {access.post ? <Link className={styles.choice} href="/production/prep-review"><span><b>Review logged prep</b><small>See the exact amounts and yield. Review does not change stock.</small></span><strong aria-hidden="true">→</strong></Link> : null}
    </div>
  </>;
}

export function InventoryWorkbench(){
  const {user,can,canAccessModule}=useSession();
  if(!user)return null;
  const access={po:can("receiving.*")&&canAccessModule("receiving"),direct:can("inventory.*")&&canAccessModule("stock")};
  const prep={log:can("prep.record")&&canAccessModule("recipe-library"),post:can("inventory.*")&&canAccessModule("production")};
  const allowed:Record<Id,boolean>={
    count:can("counts.create")&&canAccessModule("counts"),
    receive:access.po||access.direct,
    prep:prep.log||prep.post,
    waste:can("inventory.*")&&canAccessModule("inventory-operations"),
    purchase:can("procurement.*")&&canAccessModule("purchasing"),
  };
  const available=tasks.filter(item=>allowed[item.id]);
  if(!available.length)return null;
  return <Workstation key={user.id} userId={user.id} role={user.role} available={available} access={access} prep={prep}/>;
}

function Workstation({available,role,userId,access,prep}:{available:Task[];role:string;userId:string;access:DeliveryAccess;prep:PrepAccess}){
  const key="hidden-oasis:workbench-order:"+userId;
  const [order,setOrder]=useState<Id[]>(defaultOrder);
  const [selected,setSelected]=useState<Id|null>(null);
  const [editing,setEditing]=useState(false);
  const [activeTarget,setActiveTarget]=useState<Id|null>(null);
  const [notice,setNotice]=useState("");
  const container=useRef<HTMLUListElement>(null);
  const heading=useRef<HTMLDivElement>(null);
  const drag=useRef<{id:Id;pointerId:number}|null>(null);
  useEffect(()=>{
    try{
      const stored:unknown=JSON.parse(localStorage.getItem(key)||"null");
      if(Array.isArray(stored)){
        const normalized=stored.map(id=>id==="po"||id==="no-po"?"receive":id==="production"?"prep":id);
        const known=normalized.filter((id):id is Id=>defaultOrder.includes(id as Id));
        setOrder(Array.from(new Set([...known,...defaultOrder])));
      }
    }catch{/* Optional device preference. */}
  },[key]);
  const shown=order.flatMap(id=>available.filter(item=>item.id===id));
  const current=available.find(item=>item.id===selected)||available.find(item=>item.id===firstByRole[role])||shown[0];
  const next=current.id==="count"||current.id==="receive"||current.id==="prep"?null:nextActions[current.id];

  function choose(id:Id){
    setSelected(id);
    if(window.matchMedia("(max-width: 700px)").matches){
      requestAnimationFrame(()=>{
        heading.current?.focus({preventScroll:true});
        heading.current?.scrollIntoView({block:"nearest",behavior:"instant"});
      });
    }
  }
  function move(from:Id,to?:Id){
    if(!to||to===from)return;
    const a=order.indexOf(from),b=order.indexOf(to);
    if(a<0||b<0)return;
    const next=order.slice();next.splice(a,1);next.splice(b,0,from);setOrder(next);
    try{localStorage.setItem(key,JSON.stringify(next));setNotice(available.find(item=>item.id===from)?.label+" moved.");}
    catch{setNotice("Order updated for this visit only.");}
  }
  function target(event:PointerEvent<HTMLButtonElement>){
    const node=document.elementFromPoint(event.clientX,event.clientY)?.closest<HTMLElement>("[data-shortcut-id]");
    return node&&container.current?.contains(node)?node.dataset.shortcutId as Id:undefined;
  }
  function begin(event:PointerEvent<HTMLButtonElement>,id:Id){
    if(!event.isPrimary||event.button!==0)return;
    drag.current={id,pointerId:event.pointerId};event.currentTarget.setPointerCapture(event.pointerId);
  }
  function cancel(){drag.current=null;setActiveTarget(null);}
  function end(event:PointerEvent<HTMLButtonElement>){
    if(drag.current?.pointerId===event.pointerId)move(drag.current.id,target(event));
    cancel();
  }

  return <section className={styles.bench} aria-labelledby="workbench-title">
    <div className={styles.top}><h2 id="workbench-title">Choose a task</h2>
    {shown.length>1?<button type="button" className={styles.edit} aria-pressed={editing} onClick={()=>{cancel();setEditing(!editing);}}>{editing?"Done":"Reorder tasks"}</button>:null}</div>
    {editing?<p className={styles.reorderHint}>Drag or use Earlier and Later. Only this device’s layout changes.</p>:null}
    <span className="sr-only" role="status">{notice}</span>
    <div className={styles.workspace}>
      <ul ref={container} className={styles.taskList} aria-label="Inventory tasks">
        {shown.map((item,index)=><li key={item.id} data-shortcut-id={item.id} data-drop={activeTarget===item.id||undefined}>
          {editing?<><div className={styles.taskPlain}><Glyph task={item}/>{item.label}</div><div className={styles.controls}>
            <button type="button" className={styles.handle} tabIndex={-1} aria-label={"Drag "+item.label} onPointerDown={e=>begin(e,item.id)} onPointerMove={e=>{if(drag.current?.pointerId===e.pointerId)setActiveTarget(target(e)??null)}} onPointerUp={end} onPointerCancel={cancel} onLostPointerCapture={cancel}>⠿</button>
            <button type="button" aria-label={"Move "+item.label+" earlier"} disabled={index===0} onClick={()=>move(item.id,shown[index-1]?.id)}>↑ Earlier</button>
            <button type="button" aria-label={"Move "+item.label+" later"} disabled={index===shown.length-1} onClick={()=>move(item.id,shown[index+1]?.id)}>↓ Later</button>
          </div></>:<button type="button" className={styles.taskButton} aria-pressed={current.id===item.id} aria-controls="inventory-current-task" onClick={()=>choose(item.id)}><Glyph task={item}/><span>{item.label}</span><i aria-hidden="true">›</i></button>}
        </li>)}
      </ul>
      {!editing?<div id="inventory-current-task" ref={heading} tabIndex={-1} className={styles.panel} role="region" aria-label={current.label+" next step"}>
        {current.id==="count"?<CountAction/>:current.id==="receive"?<ReceiveAction access={access}/>:current.id==="prep"?<PrepAction access={prep}/>:next?<><div className={styles.panelHead}><h3>{next.title}</h3><span className={styles.pill}>{next.status}</span></div><ol className={styles.steps}>{next.steps.map((step,index)=><li key={step}><i aria-hidden="true">{index+1}</i>{step}</li>)}</ol><div className={styles.panelFoot}><Action href={next.href}>{next.label}</Action>{current.id==="purchase"?<Link className={styles.textLink} href="/purchasing?view=source">Open pending purchase orders</Link>:null}</div></>:null}
      </div>:null}
    </div>
  </section>;
}
