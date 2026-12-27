"use client";

import { FormEvent, useEffect, useState } from "react";
import { Can } from "./SessionContext";
import { api } from "../lib/api";
import { formatDateTime } from "../lib/formatters";

// Existing observations may contain Decimal's exponent notation (e.g. 5E+2).
// Expand it as text so review stays readable without rounding stored quantities.
function displayObservedQuantity(value: string | null | undefined) {
  if (value == null) return "quantity unknown";
  const match=/^(\d+)(?:\.(\d+))?[eE]([+-]?\d{1,2})$/.exec(value);
  if(!match) return value;
  const whole=match[1], fractional=match[2]??"", digits=whole+fractional;
  const point=whole.length+Number(match[3]);
  if(point<=0) return "0."+"0".repeat(-point)+digits;
  if(point>=digits.length) return digits.padEnd(point,"0");
  return digits.slice(0,point)+"."+digits.slice(point);
}

export type CountObservation={id:string;item_name:string;category:string;brand_pack:string;observed_unit:string;count_note:string;saved_at?:string|null;status:string;resolution_note:string|null;physical_observation?:{captured_at?:string;review_key?:string;catalogue_sha256?:string;quantity:string|null;stock_form:string;batch_label:string|null;lot_number:string|null;expiry_date:string|null}|null};

export function CountExceptionsPanel({countId,rows,open,unsaved,onRefresh,onDirtyChange,reviewable=false}:{countId:string;rows:CountObservation[];open:boolean;unsaved:boolean;onRefresh:()=>Promise<void>;onDirtyChange?:(dirty:boolean)=>void;reviewable?:boolean}) {
  const [busy,setBusy]=useState(false),[error,setError]=useState("");
  const [requestKey,setRequestKey]=useState<string|null>(null);
  const [editedForm,setEditedForm]=useState<string|null>(null);
  useEffect(()=>{onDirtyChange?.(editedForm!==null)},[editedForm,onDirtyChange]);
  const locked=(form:string)=>busy||unsaved||(editedForm!==null&&editedForm!==form);
  function discard(form:HTMLFormElement|null){if(!form||!window.confirm("Discard this unsaved observation?"))return;form.reset();setEditedForm(null);onDirtyChange?.(false);setError("")}
  async function report(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();const form=event.currentTarget;const fields=Object.fromEntries(new FormData(form));
    const key=requestKey??crypto.randomUUID();setRequestKey(key);setBusy(true);setError("");
    const {stock_form,formulation,quantity,lot_number,expiry_date,...observation}=fields;
    const countNote=`${stock_form}; label/version: ${formulation||"not identified"}. ${fields.count_note}`;
    try {await api(`/counts/${countId}/exceptions`,{method:"POST",body:JSON.stringify({...observation,count_note:countNote,physical_observation:{quantity:quantity||null,stock_form,batch_label:formulation||null,lot_number:lot_number||null,expiry_date:expiry_date||null},request_key:key})});form.reset();setRequestKey(null);setEditedForm(null);onDirtyChange?.(false);await onRefresh();}
    catch(exception){setError((exception as Error).message)}finally{setBusy(false)}
  }
  async function resolve(event:FormEvent<HTMLFormElement>,id:string) {
    event.preventDefault();const fields=Object.fromEntries(new FormData(event.currentTarget));setBusy(true);setError("");
    try {await api(`/counts/${countId}/exceptions/${id}/resolve`,{method:"POST",body:JSON.stringify({item_id:fields.item_id||null,reason:fields.reason})});setEditedForm(null);onDirtyChange?.(false);await onRefresh();}
    catch(exception){setError((exception as Error).message)}finally{setBusy(false)}
  }
  return <section className="card section-gap"><h2>Missing items and count observations</h2>
    <p>{rows.length} physical observations saved · {rows.filter(row=>row.status==='pending').length} awaiting supervisor mapping</p>
    <p>Record an unknown item, unexpected lot, damaged pack or unclear unit here. Count raw materials and prepared stock separately; identify raw, marinated, cooked or baked form and current kitchen versus trial labels. Pending observations need supervisor review. No stock is posted from this form.</p>
    {error?<p role="alert" className="field-error">{error}</p>:null}
    {rows.map(row=><article className="count-observation" key={row.id}><h3>{row.item_name} — {row.status}</h3><p>{row.category} · {row.brand_pack} · {row.observed_unit}</p>{row.physical_observation?<p>Observed: {displayObservedQuantity(row.physical_observation.quantity)} {row.observed_unit} · {row.physical_observation.stock_form} · batch {row.physical_observation.batch_label??"unidentified"} · lot {row.physical_observation.lot_number??"unidentified"} · expiry {row.physical_observation.expiry_date??"not printed / unverified"}</p>:null}<p>{row.count_note}</p>{row.physical_observation?.captured_at?<p>Checked offline: <time dateTime={row.physical_observation.captured_at}>{formatDateTime(row.physical_observation.captured_at)} PHT</time> (device clock)</p>:null}{row.saved_at?<p>{row.physical_observation?.captured_at?"Synced":"Count saved"}: <time dateTime={row.saved_at}>{formatDateTime(row.saved_at)} PHT</time></p>:null}{row.resolution_note?<p>Resolution: {row.resolution_note}</p>:null}
      {(open||reviewable)&&row.status==="pending"?<Can permission="counts.approve"><form onSubmit={event=>void resolve(event,row.id)} onChange={()=>setEditedForm(row.id)}><fieldset className="count-observation-fields" disabled={locked(row.id)}><label>Existing item ID after duplicate review<input name="item_id" placeholder="Leave blank only to exclude with a reason"/></label><label>Resolution reason<input name="reason" required maxLength={500}/></label><button className="secondary" disabled={busy||unsaved}>Resolve observation</button>{editedForm===row.id&&!error?<button type="button" className="text-button" onClick={event=>discard(event.currentTarget.form)}>Discard entry</button>:null}<p>Find the stable item ID in Items. Mapping clears that item’s count for a physical recount. Create any verified missing SKU through the existing item catalogue first.</p></fieldset></form></Can>:null}</article>)}
    {open?<Can permission="counts.create"><details id="report-count-observation" style={{scrollMarginTop:"5rem"}}><summary>Report a missing item or unclear count</summary><form onSubmit={event=>void report(event)} className="count-observation-form" onChange={()=>setEditedForm("new")}><fieldset className="count-observation-fields" disabled={locked("new")}>
      <label>Item name<input name="item_name" required maxLength={180}/></label>
      <label>Category<input name="category" required maxLength={120}/></label>
      <label>Brand and pack label<input name="brand_pack" required maxLength={180}/></label>
      <label>Observed unit<input name="observed_unit" required maxLength={80}/></label>
      <label>Observed quantity (blank if unknown)<input name="quantity" type="number" min="0" step="0.0001"/></label>
      <label>Physical stock form<select aria-label="Physical stock form" name="stock_form" defaultValue="Unclear — supervisor check"><option>Purchased / raw</option><option>Prepared: raw or marinated</option><option>Prepared: cooked</option><option>Prepared: dough or baked</option><option>Packaging / supplies</option><option>Unclear — supervisor check</option></select></label>
      <label>Batch label or current / trial version<input name="formulation" maxLength={60} placeholder="Copy the actual label; do not guess"/></label>
      <label>Lot number, if printed<input name="lot_number" maxLength={100}/></label>
      <label>Expiry date, if printed<input name="expiry_date" type="date"/></label>
      <label>Count note<textarea name="count_note" required maxLength={350} placeholder="Actual quantity seen, physical shelf, lot/expiry if printed, and what needs checking"/></label>
      <button className="secondary" disabled={busy||unsaved}>Save observation</button>{editedForm==="new"&&!requestKey?<button type="button" className="text-button" onClick={event=>discard(event.currentTarget.form)}>Discard entry</button>:null}
    </fieldset>{unsaved?<p>Finish the open count entry before adding an observation.</p>:null}</form></details></Can>:null}
  </section>;
}
