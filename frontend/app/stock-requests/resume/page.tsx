'use client';
import {useCallback,useEffect,useRef,useState} from 'react';
import {AppShell} from '../../../components/AppShell';
import {api,ApiError} from '../../../lib/api';

type Receipt={id:string;reference:string;status:string;location_name:string;note:string|null;lines:{item_id:string;item_name:string;quantity:string;unit:string}[]};
const statuses:Record<string,string>={submitted:'Waiting for owner',approved:'Approved',rejected:'Not approved',converted:'Purchase order created',cancelled:'Cancelled'};
const validReference=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default function ResumeStockRequest(){
 const originalActor=useRef<string|null>(null),sequence=useRef(0),blocked=useRef(false);
 const [receipt,setReceipt]=useState<Receipt|null>(null),[busy,setBusy]=useState(true),[message,setMessage]=useState(''),[isBlocked,setIsBlocked]=useState(false);
 const check=useCallback(async()=>{
  if(blocked.current)return;
  const version=++sequence.current;
  setBusy(true);setMessage('');setReceipt(null);
  const current=()=>version===sequence.current;
  const deny=()=>{blocked.current=true;setIsBlocked(true);setReceipt(null);setMessage('Your signed-in account changed. Return to Operations and reopen the original request.');};
  try{
   const ref=new URLSearchParams(window.location.search).get('ref');
   if(!ref||!validReference.test(ref)){setMessage('Open the original request link from Operations.');return;}
   const actor=await api<{id:string}>('/auth/me');
   if(!current())return;
   if(!actor.id)throw Error('Your signed-in account could not be verified.');
   if(originalActor.current&&originalActor.current!==actor.id){deny();return;}
   originalActor.current=actor.id;
   const result=await api<Receipt>('/staff-stock-requests/resume-operations',{method:'POST',headers:{'X-Inventory-Request-Actor':actor.id},body:JSON.stringify({client_reference:ref})});
   if(!current())return;
   const verified=await api<{id:string}>('/auth/me');
   if(!current())return;
   if(verified.id!==actor.id){deny();return;}
   if(!result?.reference||!result.id||!Array.isArray(result.lines))throw Error('The request could not be confirmed.');
   setReceipt(result);
  }catch(e){
   if(!current())return;
   if(e instanceof ApiError&&e.status===409){deny();return;}
   setMessage(e instanceof Error?e.message:'The original request could not be checked.');
  }finally{if(current())setBusy(false);}
 },[]);
 useEffect(()=>{
  void check();
  const onFocus=()=>{if(document.visibilityState==='visible')void check();};
  const onVisibility=()=>{if(document.visibilityState==='hidden'){sequence.current++;setReceipt(null);}else onFocus();};
  window.addEventListener('focus',onFocus);document.addEventListener('visibilitychange',onVisibility);
  return()=>{sequence.current++;window.removeEventListener('focus',onFocus);document.removeEventListener('visibilitychange',onVisibility);};
 },[check]);
 return <AppShell title="Check original stock request" description="Check the request you already sent from Operations. This page never sends a new request.">
  <section className="card" style={{maxWidth:650,padding:20}} aria-label="Original request">
   {busy?<p role="status">Checking the original request…</p>:message?<div role="alert"><p>{message}</p><p>Do not enter another request for the same submission. Return to Operations to retry the original reference.</p></div>:receipt?<div>
    <h2>{statuses[receipt.status]??'Request status unavailable'}</h2><p>Reference: <strong>{receipt.reference}</strong></p>
    <p>{receipt.location_name}</p>
    {receipt.lines.map(line=><p key={line.item_id}>{line.item_name} × {line.quantity} {line.unit}</p>)}
    {receipt.note&&<p>{receipt.note}</p>}<p>This is the original Inventory request. No new request or stock movement was created.</p>
   </div>:null}
   <div style={{display:'flex',gap:12,flexWrap:'wrap',marginTop:16}}>
    {!busy&&!isBlocked&&<button className="secondary" onClick={()=>void check()}>Check again</button>}
    <a href="https://operations.hiddenoasis.app/stock-requests" className="secondary">Return to Operations</a>
   </div>
  </section>
 </AppShell>
}
