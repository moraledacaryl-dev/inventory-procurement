"use client";
import {useEffect,useRef,useState,FormEvent} from "react";
import {AppShell} from "../../../components/AppShell";
import {FeedbackBanner} from "../../../components/FeedbackBanner";
import {useSession} from "../../../components/SessionContext";
import {api,ApiError} from "../../../lib/api";
import "./room-usage.css";
type Option={id:string;name:string;unit?:string;location_id?:string};
type Config={revision:number;enabled:boolean;location_id:string;item_ids:string[];locations:Option[];eligible_items:Option[]};
type SavedConfig=Pick<Config,"revision"|"enabled"|"location_id"|"item_ids">;

function OwnerSettings(){
 const [data,setData]=useState<Config|null>(null),[location,setLocation]=useState(""),[items,setItems]=useState<string[]>([]),[enabled,setEnabled]=useState(false),[confirmed,setConfirmed]=useState(false),[busy,setBusy]=useState(true),[mustReload,setMustReload]=useState(false),[feedback,setFeedback]=useState<{tone:"success"|"error"|"warning";title:string;message?:string}|null>(null);
 const requestActive=useRef(false);
 function applyConfig(config:Config){setData(config);setLocation(config.location_id);setItems(config.item_ids);setEnabled(config.enabled);setConfirmed(false);setMustReload(false);}
 useEffect(()=>{
  const controller=new AbortController();
  void api<Config>("/room-usage-configuration",{signal:controller.signal}).then(config=>{if(!controller.signal.aborted)applyConfig(config);}).catch(e=>{if(!controller.signal.aborted)setFeedback({tone:"error",title:"Room supplies unavailable",message:(e as Error).message});}).finally(()=>{if(!controller.signal.aborted)setBusy(false);});
  return()=>controller.abort();
 },[]);
 async function reload(){
  if(busy||requestActive.current)return;
  requestActive.current=true;setBusy(true);setFeedback(null);
  try{applyConfig(await api<Config>("/room-usage-configuration"));}
  catch(e){setMustReload(true);setFeedback({tone:"error",title:"Could not reload room supplies",message:(e as Error).message});}
  finally{requestActive.current=false;setBusy(false);}
 }
 const validLocation=Boolean(data?.locations.some(l=>l.id===location));
 const options=(data?.eligible_items??[]).filter(i=>i.location_id===location).sort((a,b)=>a.name.localeCompare(b.name));
 const unavailableItems=items.filter(id=>!options.some(option=>option.id===id));
 const blocked=busy||mustReload;
 async function save(e:FormEvent){
  e.preventDefault();if(!data||blocked||requestActive.current||!confirmed||!validLocation||unavailableItems.length||(enabled&&!items.length))return;
  requestActive.current=true;setBusy(true);setFeedback(null);setConfirmed(false);
  try{
   const saved=await api<SavedConfig>("/room-usage-configuration",{method:"PUT",body:JSON.stringify({expected_revision:data.revision,enabled,location_id:location,item_ids:items,physical_location_and_consumables_verified:confirmed})});
   setData({...data,...saved});
   // The save has an acknowledged revision. Never describe a failed readback as a failed write.
   try{applyConfig(await api<Config>("/room-usage-configuration"));setFeedback({tone:"success",title:"Room supplies saved",message:"New reports will use the saved list. Stock has not changed."});}
   catch{setMustReload(true);setFeedback({tone:"warning",title:"Save accepted; reload required",message:`List ${saved.revision} was saved. Reload the current settings before making further changes.`});}
  }catch(e){
   setMustReload(true);
   const conflict=e instanceof ApiError&&e.status===409;
   setFeedback({tone:"error",title:conflict?"Settings changed elsewhere":"Save could not be verified",message:`${(e as Error).message} Reload the saved settings before trying again.`});
  }finally{requestActive.current=false;setBusy(false);}
 }
 if(!data)return <section className="card section-gap room-usage-settings">{feedback?<FeedbackBanner {...feedback}/>:<p role="status">Loading room supplies…</p>}<button className="secondary" type="button" disabled={busy} onClick={()=>void reload()}>Reload saved settings</button></section>;
 return <section className="card section-gap room-usage-settings">
 <h2>What can Housekeeping use?</h2><p>Choose the store and items staff can use. Leave out sheets, towels, tools and kitchen items. Staff enter what they use. You do not set amounts here.</p>
 {feedback&&<FeedbackBanner {...feedback}/>}
 <button className="secondary" type="button" disabled={busy} onClick={()=>void reload()}>Reload saved settings</button>
 <small>Reloading discards unsaved choices and shows the current saved list.</small>
 <form onSubmit={save}>
 <label className="room-usage-field">Housekeeping stock location<select required disabled={blocked} value={location} onChange={e=>{setLocation(e.target.value);setItems([]);setConfirmed(false);}}><option value="">Choose a store</option>{location&&!validLocation&&<option value={location} disabled>Saved location no longer available</option>}{data.locations.map(l=><option key={l.id} value={l.id}>{l.name}</option>)}</select></label>
 {location&&!validLocation&&<FeedbackBanner tone="warning" title="Saved location no longer available" message="Choose the actual active Housekeeping store before saving."/>}
 <fieldset disabled={blocked}><legend>Items staff can report</legend>
 {unavailableItems.length>0&&<FeedbackBanner tone="warning" title={`${unavailableItems.length} saved item${unavailableItems.length===1?" is":"s are"} no longer eligible`} message="Review the item classification and store in Items, or remove unavailable selections from this list. No stock will be changed." action={<button className="secondary" type="button" onClick={()=>{setItems(v=>v.filter(id=>!unavailableItems.includes(id)));setConfirmed(false);}}>Remove unavailable selections</button>}/>}
 {options.length===0&&<p>No items found. Check the item type and store in Items.</p>}
 {options.map(i=><label className="room-usage-check" key={i.id}><input style={{width:24,height:24,minWidth:24,flex:"0 0 24px"}} type="checkbox" checked={items.includes(i.id)} onChange={e=>{setConfirmed(false);setItems(v=>e.target.checked?[...v,i.id]:v.filter(id=>id!==i.id));}}/><span>{i.name} · {i.unit}</span></label>)}
 </fieldset>
 <label className="room-usage-check"><input style={{width:24,height:24,minWidth:24,flex:"0 0 24px"}} type="checkbox" disabled={blocked} checked={enabled} onChange={e=>{setEnabled(e.target.checked);setConfirmed(false);}}/><span>Let staff report use in Operations</span></label>
 <label className="room-usage-check"><input style={{width:24,height:24,minWidth:24,flex:"0 0 24px"}} type="checkbox" disabled={blocked||!validLocation||unavailableItems.length>0} required checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/><span>I checked the store, items and units. I left out items we use again.</span></label>
 <button className="primary" type="submit" disabled={blocked||!confirmed||!validLocation||unavailableItems.length>0||(enabled&&!items.length)}>Save room supplies settings</button>
 <small>List {data.revision} · Saving this list does not change stock.</small>
 </form></section>;
}
function OwnerGate(){
 const {user,loading}=useSession();
 if(loading)return <p>Checking access…</p>;
 if(user?.role!=="owner")return <p>Only the owner can set up room supplies.</p>;
 return <OwnerSettings key={user.id}/>;
}
export default function Page(){return <AppShell title="Room supplies" description="Owner settings"><OwnerGate/></AppShell>;}
