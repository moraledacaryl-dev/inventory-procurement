"use client";

import { useEffect, useState } from "react";
import { api } from "../../lib/api";

const captions = [
  "In Items, open Import approved ingredients. Choose the approved JSON file.",
  "Select Preview identities. Check each name, code, category, unit and source. Skip items already created.",
  "Not verified means the cost is unknown. Never enter zero as a guess.",
  "Confirm only the names and units. Count stock and check costs separately. No team, recipe or deduction changes."
];
type Row = {name:string; sku:string; category:string; unit:string; source_reference:string; cost:string; action:string};
type Preview = {preview:string; rows:Row[]};

export default function IdentityDraft() {
  const [frame,setFrame] = useState(-1);
  const [passed,setPassed] = useState(false);
  const [session,setSession] = useState("");
  const [plan,setPlan] = useState<Preview>();
  const [checked,setChecked] = useState(false);
  const [busy,setBusy] = useState(false);
  const [message,setMessage] = useState("");
  useEffect(()=>{
    if(frame<0 || frame>=captions.length) return;
    const timer = setTimeout(()=>setFrame(frame+1),6000);
    return ()=>clearTimeout(timer);
  },[frame]);

  async function run(action:"open"|"preview"|"apply", key="") {
    setBusy(true);
    setMessage("");
    try {
      const result = await api<Preview & {session:string; created:number; existing:number}>(
        "/training/owner-ingredient-identities", {
          method:"POST", headers:key ? {"X-Training-Manager-Key":key} : {},
          body:JSON.stringify({action, session, preview:plan?.preview, confirmed:checked})
        });
      if(action==="open") setSession(result.session);
      setPlan(action==="preview" ? result : undefined);
      setChecked(false);
      if(action==="apply") setMessage(`Created ${result.created} item identities. ${result.existing} already existed. Costs remain Not verified. No stock was posted.`);
    } catch(error) {
      setMessage((error as Error).message);
    } finally {setBusy(false)}
  }

  return <details className="card" style={{marginBlock:16,overflowWrap:"anywhere"}}>
    <summary style={{cursor:"pointer",fontWeight:700}}>Owner draft · Set up ingredient names and units</summary>
    {!passed && <>
      <p>Before practice · Items → Import approved ingredients. Video pending review. Watch the captioned demo.</p>
      {frame<0 ? <button className="training-primary" onClick={()=>setFrame(0)}>Watch demo</button>
      : frame<captions.length ? <p aria-live="polite">{frame+1} / 4 · {captions[frame]}</p>
      : <>
        <p>What does Not verified mean?</p>
        <button onClick={()=>setMessage("Zero means free. Check the cost separately.")}>The item is free</button>{" "}
        <button onClick={()=>{setMessage("");setPassed(true)}}>The cost is unknown</button>{" "}
        <button onClick={()=>{setMessage("");setFrame(0)}}>Replay</button>
      </>}
    </>}
    {passed && !session && <form autoComplete="off" onSubmit={event=>{
      event.preventDefault();
      const form=event.currentTarget;
      const key=String(new FormData(form).get("key"));
      form.reset();
      void run("open",key);
    }}>
      <p>Correct. Ask your supervisor to open a 15-minute practice.</p>
      <label>Trainer key <input type="password" name="key" required autoComplete="off"/></label>{" "}
      <button disabled={busy} className="training-primary">Open practice</button>
    </form>}
    {session && <>
      <h2>Import approved ingredients</h2>
      <p>Approved ingredient JSON file · Practice only · 2 sample rows loaded</p>
      <button disabled={busy} onClick={()=>void run("preview")}>Preview identities</button>
      {plan && <>
        <p>{plan.rows.filter(r=>r.action==="Create").length} new · {plan.rows.filter(r=>r.action==="Already created").length} already created</p>
        <div style={{overflowX:"auto"}}><table><thead><tr>{["Item","SKU","Category","Unit","Source","Cost","Action"].map(h=><th key={h}>{h}</th>)}</tr></thead>
        <tbody>{plan.rows.map(r=><tr key={r.sku}><td>{r.name}</td><td>{r.sku}</td><td>{r.category}</td><td>{r.unit}</td><td>{r.source_reference}</td><td>{r.cost}</td><td>{r.action}</td></tr>)}</tbody></table></div>
        <label className="check-control"><input type="checkbox" checked={checked} onChange={e=>setChecked(e.target.checked)}/>I checked these exact identities. Costs are not verified. No stock, team assignments, or recipe mappings will be created.</label>
        <button className="training-primary" disabled={!checked||busy} onClick={()=>void run("apply")}>Create approved identities</button>
      </>}
    </>}
    <p role="status">{message}</p>
  </details>;
}
