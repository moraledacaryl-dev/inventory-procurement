"use client";

import { useEffect, useState } from "react";
import { api } from "../../lib/api";

import { PracticeRole } from "./identity/components/SessionContext";
import { IngredientIdentityImport } from "./identity/components/IngredientIdentityImport";

const captions = [
  "In Items, open Import approved ingredients. Choose the approved JSON file.",
  "Select Preview identities. Check each name, code, category, unit and source. Skip items already created.",
  "Not verified means the cost is unknown. Never enter zero as a guess.",
  "Confirm only the names and units. Count stock and check costs separately. No team, recipe or deduction changes."
];
export default function IdentityDraft({role}:{role:string}) {
  const [frame,setFrame] = useState(-1);
  const [passed,setPassed] = useState(false);
  const [session,setSession] = useState("");
  const [busy,setBusy] = useState(false);
  const [message,setMessage] = useState("");
  useEffect(()=>{
    if(frame<0 || frame>=captions.length) return;
    const timer = setTimeout(()=>setFrame(frame+1),6000);
    return ()=>clearTimeout(timer);
  },[frame]);

  async function openPractice(key:string) {
    setBusy(true);
    setMessage("");
    try {
      const result = await api<{rows:unknown[]}>("/training/owner-ingredient-identities", {
        method:"POST", headers:{"X-Training-Manager-Key":key}
      });
      setSession("data:application/json;charset=utf-8,"+encodeURIComponent(JSON.stringify(result.rows,null,2)));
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
        <button onClick={()=>setMessage("Not verified means the cost is unknown, not free. Choose the other answer.")}>The item is free</button>{" "}
        <button onClick={()=>{setMessage("");setPassed(true)}}>The cost is unknown</button>{" "}
        <button onClick={()=>{setMessage("");setFrame(0)}}>Replay</button>
      </>}
    </>}
    {passed && !session && <form autoComplete="off" onSubmit={event=>{
      event.preventDefault();
      const form=event.currentTarget;
      const key=String(new FormData(form).get("key"));
      form.reset();
      void openPractice(key);
    }}>
      <p>Correct. Ask your supervisor to open a 15-minute practice.</p>
      <label>Trainer key <input type="password" name="key" required autoComplete="off"/></label>{" "}
      <button disabled={busy} className="training-primary">Open practice</button>
    </form>}
    {session && <PracticeRole.Provider value={role}>
      <p><a download="practice-ingredients.json" href={session}>Download sample JSON</a>. Open the import and choose this file only. Use no real records.</p>
      <IngredientIdentityImport onSaved={()=>setMessage("Practice only. Preview the same file again to check for duplicates.")}/>
    </PracticeRole.Provider>}
    <p role="status">{message}</p>
  </details>;
}
