'use client';
import {FormEvent,useCallback,useEffect,useRef,useState} from 'react';
import {AppShell} from '../../components/AppShell';
import {api,ApiError} from '../../lib/api';

type Catalogue={locations:{id:string,name:string}[],location_id:string|null,items:{id:string,name:string,unit:string,precision:number}[]};
type Request={id:string,reference:string,status:string,location_id:string,location_name?:string,note:string,lines:{item_id:string,item_name?:string,quantity:string}[]};
type Attempt={key:string,body:string};
const statusLabels:Record<string,string>={submitted:'Waiting for manager',approved:'Approved — check with manager for delivery',rejected:'Not approved',converted:'Purchase order created',cancelled:'Cancelled'};
const changed=(e:unknown)=>e instanceof ApiError&&e.status===409&&e.message.includes('signed-in account changed');
const actorHeaders=(actor:string)=>({'X-Inventory-Request-Actor':actor});

export default function Page(){
 const [actor,setActor]=useState(''),[identityLoading,setIdentityLoading]=useState(true),[identityError,setIdentityError]=useState(''),[catalog,setCatalog]=useState<Catalogue|null>(null),[location,setLocation]=useState(''),[item,setItem]=useState(''),[qty,setQty]=useState(''),[note,setNote]=useState(''),[rows,setRows]=useState<Request[]|null>(null),[message,setMessage]=useState(''),[catalogError,setCatalogError]=useState(''),[historyError,setHistoryError]=useState(''),[loadingCatalog,setLoadingCatalog]=useState(false),[loadingHistory,setLoadingHistory]=useState(false),[sending,setSending]=useState(false),[attempt,setAttempt]=useState<Attempt|null>(null),[catalogVersion,reloadCatalog]=useState(0),[blocked,setBlocked]=useState(false);
 const sendLock=useRef(false),historyVersion=useRef(0);
 const [resumeEnabled,setResumeEnabled]=useState(false),[openingRequest,setOpeningRequest]=useState('');
 const storageKey=actor?'ho-stock-request:'+actor:'';
 const invalidate=useCallback(()=>{historyVersion.current++;setBlocked(true);setResumeEnabled(false);setRows(null);setCatalog(null);setMessage('Your signed-in account changed. Reopen Request stock before continuing.');},[]);
 useEffect(()=>{let live=true;void api<{id:string}>('/auth/me').then(user=>{
  if(!live)return;
  if(!user.id)throw Error('Unable to identify the signed-in account.');
  const key='ho-stock-request:'+user.id;
  try{const previous=JSON.parse(sessionStorage.getItem(key)??'null');if(previous?.key&&previous?.body){const value=JSON.parse(previous.body);setAttempt(previous);setLocation(value.location_id);setItem(value.item_id);setQty(value.quantity);setNote(value.note);setMessage('Check the previous request. Retry to confirm it using the same request reference.')}}catch{setIdentityError('Previous request storage could not be read. Reopen this page before sending.');return;}
  setActor(user.id);
 }).catch(e=>{if(live)setIdentityError((e as Error).message)}).finally(()=>{if(live)setIdentityLoading(false)});return()=>{live=false}},[]);
 useEffect(()=>{if(!actor||blocked)return;let active=true;setLoadingCatalog(true);setCatalog(null);setCatalogError('');api<Catalogue>('/staff-stock-requests/catalog'+(location?'?location_id='+encodeURIComponent(location):''),{headers:actorHeaders(actor)}).then(data=>{
  if(active){setCatalog(data);if(!location&&data.location_id)setLocation(data.location_id);}
 }).catch(e=>{if(active){if(changed(e))invalidate();else setCatalogError((e as Error).message)}}).finally(()=>{if(active)setLoadingCatalog(false)});return()=>{active=false}},[actor,location,catalogVersion,blocked,invalidate]);
 const refresh=useCallback(async()=>{if(!actor||blocked)return;const version=++historyVersion.current;setLoadingHistory(true);setHistoryError('');try{const data=await api<Request[]>('/staff-stock-requests',{headers:actorHeaders(actor)});if(version===historyVersion.current)setRows(data)}catch(e){if(version===historyVersion.current){setRows(null);if(changed(e))invalidate();else setHistoryError((e as Error).message)}}finally{if(version===historyVersion.current)setLoadingHistory(false)}},[actor,blocked,invalidate]);
 useEffect(()=>{void refresh();return()=>{historyVersion.current++}},[refresh]);
 useEffect(()=>{if(!actor||blocked)return;let live=true;const check=()=>{if(document.visibilityState!=='visible')return;void api<{id:string}>('/auth/me').then(u=>{if(live&&u.id!==actor)invalidate()}).catch(()=>{if(live)invalidate()})};window.addEventListener('focus',check);document.addEventListener('visibilitychange',check);return()=>{live=false;window.removeEventListener('focus',check);document.removeEventListener('visibilitychange',check)}},[actor,blocked,invalidate]);
 useEffect(()=>{if(!actor||blocked)return;let live=true;void api<{enabled:boolean}>('/staff-stock-requests/native-resume-access',{headers:actorHeaders(actor)}).then(r=>{if(live)setResumeEnabled(r.enabled===true)}).catch(e=>{if(live&&changed(e))invalidate()});return()=>{live=false}},[actor,blocked,invalidate]);
 async function openOriginal(reference:{request_id:string}|{client_reference:string}){
  if(!actor||blocked||openingRequest)return;
  setOpeningRequest('checking');setMessage('');
  try{
   const payload=await api<{url:string}>('/staff-stock-requests/native-resume-link',{method:'POST',headers:actorHeaders(actor),body:JSON.stringify(reference)});
   const current=await api<{id:string}>('/auth/me');
   if(current.id!==actor){invalidate();return;}
   const url=new URL(payload.url);const ref=url.searchParams.get('ref');
   if(url.origin!=='https://operations.hiddenoasis.app'||url.pathname!=='/stock-requests/resume'||!ref||
      !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(ref)||
      ('request_id' in reference&&ref!==reference.request_id))throw Error('The original request link could not be verified.');
   window.location.assign(url.href);
  }catch(e){if(changed(e))invalidate();else setMessage((e as Error).message)}finally{setOpeningRequest('')}
 }
 const selected=catalog?.items.find(x=>x.id===item);
 async function send(e:FormEvent){
  e.preventDefault();if(sendLock.current||blocked||identityError||!actor||(!attempt&&(!selected||loadingCatalog||catalog?.location_id!==location)))return;
  const body=JSON.stringify({location_id:location,item_id:item,quantity:qty,note:note.trim()});
  if(attempt&&attempt.body!==body){setMessage('Retry the same request. Do not send it twice.');return}
  sendLock.current=true;setSending(true);setMessage('');
  try{
   const current=attempt??{key:crypto.randomUUID(),body};
   try{sessionStorage.setItem(storageKey,JSON.stringify(current));}catch{setMessage('Request not sent. Browser storage is unavailable. Reopen the page and try again.');return}
   setAttempt(current);
   try{
    await api('/staff-stock-requests',{method:'POST',headers:actorHeaders(actor),body:JSON.stringify({...JSON.parse(body),client_reference:current.key})});
    try{sessionStorage.removeItem(storageKey)}catch{setMessage('Request confirmed, but browser storage could not be cleared. Reopen and retry the same reference if necessary.');return}
    setAttempt(null);setItem('');setQty('');setNote('');setMessage('Request sent. Your manager will check it. Stock has not changed.');await refresh()
   }catch(e){
    if(changed(e)){invalidate();return}
    if(e instanceof ApiError&&[400,403,422].includes(e.status)){try{sessionStorage.removeItem(storageKey);setAttempt(null)}catch{/* safer to retain the same reference */}}
    setMessage((e as Error).message)
   }
  }finally{sendLock.current=false;setSending(false)}
 }
 const formDisabled=blocked||identityLoading||!!identityError||loadingCatalog||sending||!!attempt||!!catalogError;
 const canSend=!!actor&&!blocked&&!identityError&&!sending&&!!location&&!!item&&!!qty&&(!!attempt||(!loadingCatalog&&!catalogError&&!!selected&&catalog?.location_id===location));
 return <AppShell title="Request stock" description="Tell your manager what supplies you need.">
  <section className="card" style={{maxWidth:620,padding:18}} aria-label="New stock request">
   {identityLoading?<p role="status">Checking your account…</p>:identityError?<p role="alert">{identityError}</p>:blocked?<button className="secondary" onClick={()=>window.location.reload()}>Reopen Request stock</button>:<>
    {loadingCatalog&&<p role="status">Loading available items…</p>}
    {catalogError&&<div role="alert"><p>{catalogError}</p><button className="secondary" onClick={()=>reloadCatalog(v=>v+1)}>Reload available items</button></div>}
    {catalog&&!catalog.locations.length&&!attempt?<p>Ask your manager to assign your team and store.</p>:<form onSubmit={send} style={{display:'grid',gap:14}}>
     <label>Store<select aria-label="Store" required value={location} disabled={formDisabled} onChange={e=>{setLocation(e.target.value);setItem('');setQty('')}}><option value="">Choose store</option>{location&&!catalog?.locations.some(x=>x.id===location)&&<option value={location}>Previously selected store</option>}{catalog?.locations.map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
     <label>Item<select aria-label="Item" required value={item} disabled={formDisabled} onChange={e=>{setItem(e.target.value);setQty('')}}><option value="">Choose item</option>{item&&!selected&&<option value={item}>Previously selected item</option>}{catalog?.items.map(x=><option key={x.id} value={x.id}>{x.name} · {x.unit}</option>)}</select></label>
     {catalog&&catalog.locations.length>0&&!catalog.items.length&&!attempt&&<p>No available items in this store. Ask your manager.</p>}
     <label>Quantity {selected?'('+selected.unit+')':''}<input type="number" required min={selected?10**-selected.precision:undefined} step={selected?10**-selected.precision:'any'} value={qty} disabled={formDisabled} onChange={e=>setQty(e.target.value)}/></label>
     <label>Note (optional)<textarea maxLength={300} value={note} disabled={formDisabled} onChange={e=>setNote(e.target.value)}/></label>
     <button className="primary" disabled={!canSend}>{sending?'Sending…':attempt?'Retry request':'Send request'}</button>
    </form>}
   </>}
   {message&&<p role="status">{message}</p>}
   {resumeEnabled&&attempt&&!blocked&&<button className="secondary" type="button" disabled={!!openingRequest||sending} onClick={()=>void openOriginal({client_reference:attempt.key})}>Check this same request in Operations</button>}
  </section>
  {!blocked&&!identityError&&!identityLoading&&<section className="card" style={{marginTop:14,padding:16}} aria-label="My requests">
   <div style={{display:'flex',flexWrap:'wrap',justifyContent:'space-between',alignItems:'center',gap:10}}><h2>My requests</h2><button className="secondary" disabled={loadingHistory} onClick={()=>void refresh()}>{loadingHistory?'Checking…':'Refresh requests'}</button></div>
   {historyError?<p role="alert">Request history unavailable. {historyError}</p>:loadingHistory?<p role="status">Checking your requests…</p>:rows?.length===0?<p>No requests yet.</p>:rows?.map(row=><article key={row.id} style={{borderTop:'1px solid #dce3eb',padding:'12px 0',overflowWrap:'anywhere'}}>
    <strong>{row.lines.map(l=>l.item_name??'Requested item').join(', ')}</strong>
    <p>{row.lines.map(l=>String(l.quantity)).join(', ')} · {row.location_name??catalog?.locations.find(x=>x.id===row.location_id)?.name??'Store unavailable'}</p>
    <p>{statusLabels[row.status]??row.status}</p>{row.note&&<p>{row.note}</p>}<small>Reference: {row.reference}</small>{resumeEnabled&&<p><button className="secondary" type="button" disabled={!!openingRequest} onClick={()=>void openOriginal({request_id:row.id})}>See the same request in Operations</button></p>}
   </article>)}
  </section>}
 </AppShell>
}
