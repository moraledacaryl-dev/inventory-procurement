"use client";

import { useState } from "react";
import { useSession } from "./SessionContext";
import { api } from "../lib/api";

type Identity = { sku:string; name:string; category:string; unit:string; source_reference:string };
type Preview = { new_items:number; existing_items:number; new_categories:string[]; rows:(Identity & {action:string;cost_status:string;item_id:string|null;category_id:string|null})[]; preview_token:string };

export function IngredientIdentityImport({onSaved}:{onSaved:()=>void}) {
  const {user}=useSession();
  const [open,setOpen]=useState(false),[rows,setRows]=useState<Identity[]>([]),[filename,setFilename]=useState("");
  const [preview,setPreview]=useState<Preview|null>(null),[confirmed,setConfirmed]=useState(false),[busy,setBusy]=useState(false);
  const [feedback,setFeedback]=useState("");
  if(user?.role!=="owner")return null;
  async function readFile(file:File|null) {
    setPreview(null);setConfirmed(false);setRows([]);setFilename("");setFeedback("");
    if(!file)return;
    try {
      if(file.size>256000)throw Error("Choose an approved JSON file under 256 KB.");
      const parsed=JSON.parse(await file.text());
      if(!Array.isArray(parsed)||!parsed.length||parsed.length>100)throw Error("Use the approved ingredient JSON file, with 1–100 rows.");
      setRows(parsed);setFilename(file.name);
    }catch(error){setFeedback((error as Error).message)}
  }
  async function inspect(){
    setBusy(true);setConfirmed(false);setPreview(null);setFeedback("");
    try {setPreview(await api<Preview>("/items/identity-import/preview",{method:"POST",body:JSON.stringify({rows})}));}
    catch(error){setFeedback((error as Error).message)}finally{setBusy(false)}
  }
  async function apply(){
    if(!preview||!confirmed||busy)return;
    setBusy(true);setFeedback("");
    try {
      const result=await api<Preview>("/items/identity-import/apply",{method:"POST",body:JSON.stringify({rows,preview_token:preview.preview_token,confirm_identity_only:true})});
      setFeedback(`Created ${result.new_items} item identities. ${result.existing_items} already existed. No stock or cost was posted.`);
      setPreview(null);setConfirmed(false);setRows([]);setFilename("");onSaved();
    }catch(error){setFeedback((error as Error).message)}finally{setBusy(false)}
  }
  return <section className="card section-gap">
    <div className="topline"><div><h2>Import approved ingredients</h2><p>Owner only. Create item names and base units first; verify costs and count stock later.</p></div><button type="button" className="secondary" onClick={()=>setOpen(v=>!v)}>{open?"Close":"Open import"}</button></div>
    {open&&<div>
      <label>Approved ingredient JSON file<input type="file" accept=".json,application/json" disabled={busy} onChange={event=>void readFile(event.target.files?.[0]||null)} /></label>
      {filename&&<p>{filename} · {rows.length} rows</p>}
      <button type="button" className="secondary" disabled={!rows.length||busy} onClick={()=>void inspect()}>{busy?"Working…":"Preview identities"}</button>
      {feedback&&<p role="status" aria-live="polite">{feedback}</p>}
      {preview&&<div className="section-gap">
        <p><strong>{preview.new_items} new · {preview.existing_items} already created</strong></p>
        <p>New categories: {preview.new_categories.join(", ")||"None"}</p>
        <div className="table-wrap"><table><thead><tr><th>Item</th><th>SKU</th><th>Category</th><th>Unit</th><th>Source</th><th>Cost</th><th>Action</th></tr></thead><tbody>{preview.rows.map(row=><tr key={row.sku}><td>{row.name}</td><td>{row.sku}</td><td>{row.category}</td><td>{row.unit}</td><td>{row.source_reference}</td><td>{row.cost_status==="existing_cost_preserved"?"Existing cost preserved":"Not verified"}</td><td>{row.action==="create"?"Create":"Already created"}</td></tr>)}</tbody></table></div>
        <label className="check-control"><input type="checkbox" checked={confirmed} disabled={busy} onChange={event=>setConfirmed(event.target.checked)} /><span>I checked these exact identities. Costs are not verified. No stock, team assignments, or recipe mappings will be created.</span></label>
        <button type="button" className="primary" disabled={!confirmed||busy} onClick={()=>void apply()}>{busy?"Saving…":"Create approved identities"}</button>
      </div>}
    </div>}
  </section>
}
