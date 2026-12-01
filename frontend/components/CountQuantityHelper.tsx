"use client";

import { useState } from "react";

export type CountUnit = {unit_id:string;code:string;multiplier:string;evidence:string};

// Integer decimal arithmetic keeps the preview and saved base value exact.
function decimalParts(value:string):[bigint,number] {
  if(!/^\d+(\.\d{0,6})?$/.test(value)) throw new Error("Use up to six decimal places.");
  const [whole,fraction=""]=value.split(".");
  return [BigInt(whole+fraction),fraction.length];
}
export function combineCount(pack:string,multiplier:string,loose:string):string {
  const [p,ps]=decimalParts(pack),[m,ms]=decimalParts(multiplier),[l,ls]=decimalParts(loose||"0");
  const scale=Math.max(ps+ms,ls);
  const power=(exponent:number)=>BigInt("1"+"0".repeat(exponent));
  const total=p*m*power(scale-ps-ms)+l*power(scale-ls);
  const digits=total.toString().padStart(scale+1,"0");
  return scale?`${digits.slice(0,-scale)}.${digits.slice(-scale)}`.replace(/\.?0+$/,""):digits;
}

export function CountQuantityHelper({name,base,choices,disabled,onApply}:{name:string;base:string;choices:CountUnit[];disabled:boolean;onApply:(quantity:string,note:string)=>void}) {
  const [unitId,setUnitId]=useState(choices[0]?.unit_id??"");
  const [packs,setPacks]=useState("");
  const [loose,setLoose]=useState("");
  const selected=choices.find(unit=>unit.unit_id===unitId);
  let preview="";
  try { if(packs&&selected) preview=combineCount(packs,selected.multiplier,loose); } catch { /* Show guidance below. */ }
  if(choices.length<2)return null;
  return <details className="count-pack-helper"><summary>Count packs or another unit</summary>
    <label>Count unit for {name}<select aria-label={`Count unit for ${name}`} value={unitId} disabled={disabled} onChange={event=>setUnitId(event.target.value)}>{choices.map(unit=><option key={unit.unit_id} value={unit.unit_id}>{unit.code}</option>)}</select></label>
    <label>Quantity in {selected?.code}<input type="number" min="0" step="any" inputMode="decimal" aria-label={`Pack quantity for ${name}`} value={packs} disabled={disabled} onChange={event=>setPacks(event.target.value)}/></label>
    <label>Loose remainder ({base})<input type="number" min="0" step="any" inputMode="decimal" aria-label={`Loose remainder for ${name}`} value={loose} disabled={disabled} onChange={event=>setLoose(event.target.value)}/></label>
    <p>{selected?.evidence}. Verify the actual pack label before using a configured conversion.</p>
    <output aria-live="polite">{preview?`Total: ${preview} ${base}`:"Enter a quantity to preview the base-unit total."}</output>
    <button type="button" className="secondary" disabled={disabled||!preview} onClick={()=>onApply(preview,`${packs} ${selected?.code} + ${loose||"0"} ${base} loose`)}>Use total</button>
  </details>;
}
