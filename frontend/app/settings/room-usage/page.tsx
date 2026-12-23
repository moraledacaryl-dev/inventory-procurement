"use client";
import {useEffect,useState,FormEvent} from "react";
import {AppShell} from "../../../components/AppShell";
import {useSession} from "../../../components/SessionContext";
import {api} from "../../../lib/api";
import "./room-usage.css";
type Option={id:string;name:string;unit?:string;location_id?:string};
type Config={revision:number;enabled:boolean;location_id:string;item_ids:string[];locations:Option[];eligible_items:Option[]};

function OwnerSettings(){
 const {user,loading:sessionLoading}=useSession();
 const [data,setData]=useState<Config|null>(null),[location,setLocation]=useState(""),[items,setItems]=useState<string[]>([]),[enabled,setEnabled]=useState(false),[confirmed,setConfirmed]=useState(false),[busy,setBusy]=useState(false),[feedback,setFeedback]=useState("");
 async function load(){const config=await api<Config>("/room-usage-configuration");setData(config);setLocation(config.location_id);setItems(config.item_ids);setEnabled(config.enabled);setConfirmed(false);}
 useEffect(()=>{if(user?.role==="owner")void load().catch(e=>setFeedback(e.message));},[user?.role]);
 async function save(e:FormEvent){e.preventDefault();if(!data)return;setBusy(true);setFeedback("");try{await api("/room-usage-configuration",{method:"PUT",body:JSON.stringify({expected_revision:data.revision,enabled,location_id:location,item_ids:items,physical_location_and_consumables_verified:confirmed})});await load();setFeedback("Saved. Changes take effect for new room supply drafts; stock quantities are unchanged.");}catch(e){setFeedback((e as Error).message);}finally{setBusy(false);}}
 if(sessionLoading)return <p>Checking access…</p>;
 if(user?.role!=="owner")return <p>Only the owner can calibrate room supplies.</p>;
 if(!data)return <p role="status">{feedback||"Loading room supplies…"}</p>;
 const options=data.eligible_items.filter(i=>i.location_id===location).sort((a,b)=>a.name.localeCompare(b.name));
 return <section className="card section-gap room-usage-settings">
 <h2>Actual room consumables</h2><p>Choose the real Housekeeping store and supplies staff may record against a room. Reusable linen, towels, equipment and kitchen ingredients are excluded by classification.</p>
 {feedback&&<p role="status">{feedback}</p>}
 <form onSubmit={save}>
 <label className="room-usage-field">Housekeeping stock location<select required value={location} onChange={e=>{setLocation(e.target.value);setItems([]);setConfirmed(false);}}><option value="">Choose actual store</option>{data.locations.map(l=><option key={l.id} value={l.id}>{l.name}</option>)}</select></label>
 <fieldset><legend>Allowed consumables</legend>
 {options.length===0&&<p>No active Housekeeping-classified consumables have this default location. Check item classification first.</p>}
 {options.map(i=><label className="room-usage-check" key={i.id}><input style={{width:24,height:24,minWidth:24,flex:"0 0 24px"}} type="checkbox" checked={items.includes(i.id)} onChange={e=>{setConfirmed(false);setItems(v=>e.target.checked?[...v,i.id]:v.filter(id=>id!==i.id));}}/><span>{i.name} · {i.unit}</span></label>)}
 </fieldset>
 <label className="room-usage-check"><input style={{width:24,height:24,minWidth:24,flex:"0 0 24px"}} type="checkbox" checked={enabled} onChange={e=>{setEnabled(e.target.checked);setConfirmed(false);}}/><span>Enable recording in Operations</span></label>
 <label className="room-usage-check"><input style={{width:24,height:24,minWidth:24,flex:"0 0 24px"}} type="checkbox" required checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/><span>I verified the physical stock location, actual consumables and their stock units. No reusable items are included.</span></label>
 <button className="primary" type="submit" disabled={busy||!confirmed||!location||(enabled&&!items.length)}>Save room supplies settings</button>
 <small>Revision {data.revision} · No stock is deducted by saving these settings.</small>
 </form></section>;
}
export default function Page(){return <AppShell title="Room supplies" description="Owner settings"><OwnerSettings/></AppShell>;}
