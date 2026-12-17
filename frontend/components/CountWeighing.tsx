"use client";

import { useEffect, useId, useState } from "react";
import { api } from "../lib/api";
import styles from "./CountWeighing.module.css";

type Profile = {
  id: string; package_label: string; full_gross_g: string | null;
  label_net_quantity: string | null; label_net_unit: "g" | "ml" | null;
  label_net_weight_g?: string | null; empty_tare_g: string | null;
};
export type WeighedCount = {
  package_measurements: { profile_id: string; gross_g: string }[];
  sealed_packages: { profile_id: string; quantity: number }[];
  direct_quantity?: string;
};
type Preview = { counted_quantity: string; base_unit_code: string };
const unitNames: Record<string, [string, string]> = {
  g: ["Grams", "g"], kg: ["Kilograms", "kg"], ml: ["Milliliters", "mL"], l: ["Liters", "L"],
  pc: ["Pieces", "pc"], pcs: ["Pieces", "pc"], piece: ["Pieces", "pc"], ea: ["Pieces", "pc"], each: ["Pieces", "pc"],
};
export const countUnit = (code?: string) => unitNames[code?.toLowerCase() ?? ""] ?? [code ?? "Ask supervisor", code ?? ""];
const displayUnit = (code: string) => countUnit(code)[1];
const validNumber = (s: string, decimals = 4) => new RegExp(`^\\d{1,10}(\\.\\d{1,${decimals}})?$`).test(s);
const positive = (s: string) => validNumber(s) && Number(s) > 0;
const newInput = { label: "", net: "", unit: "ml" as "g"|"ml", full: "", tare: "", netG: "", density: "" };

export function CountWeighing({ countId, itemId, name, base, disabled, onApply }: {
  countId: string; itemId: string; name: string; base?: string; disabled: boolean;
  onApply: (quantity: string, evidence: WeighedCount) => void;
}) {
  const heading = useId();
  const [shown, show] = useState(false);
  const [profiles, setProfiles] = useState<Profile[] | null>(null);
  const [profileId, select] = useState("");
  const [setup, setSetup] = useState<"pack" | "tub" | "">("");
  const [fields, setFields] = useState(newInput);
  const [sealed, setSealed] = useState("");
  const [gross, setGross] = useState([""]);
  const [other, setOther] = useState("");
  const [useOther, setUseOther] = useState(false);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [announcement, setAnnouncement] = useState("");
  const path = `/counts/${countId}/items/${itemId}`;
  const profile = profiles?.find(p => p.id === profileId);
  const packaged = Boolean(profile?.label_net_unit);
  const canonical = (base ?? "").toLowerCase();
  const needsNetWeight = fields.unit === "ml" && (!["ml", "l"].includes(canonical) || Boolean(fields.full));
  const labelOK = fields.label.trim().length >= 2;
  const maySave = labelOK && (setup === "tub" ? positive(fields.tare) : positive(fields.net) && positive(fields.full) &&
    (!needsNetWeight || (positive(fields.netG) || (validNumber(fields.density, 6) && Number(fields.density) > 0))) && (fields.unit !== "g" || !["ml","l"].includes(canonical) || (validNumber(fields.density,6) && Number(fields.density)>0)));
  const needsFullWeight = packaged && !profile?.full_gross_g;
  const activeGross = gross.filter(Boolean);
  const inputsOK = (packaged || activeGross.length > 0) && (!sealed || (/^\d{1,7}$/.test(sealed) && Number(sealed)<=1000000)) &&
    activeGross.every(x => validNumber(x)) && (!needsFullWeight || !activeGross.length) &&
    (!useOther || !other || validNumber(other)) && (!!sealed || !!activeGross.length);
  const evidence: WeighedCount = {
    package_measurements: activeGross.map(g => ({profile_id: profileId, gross_g: g})),
    sealed_packages: packaged && Number(sealed) ? [{profile_id: profileId, quantity: Number(sealed)}] : [],
    ...(useOther && other !== "" ? {direct_quantity: other} : {}),
  };
  const body = JSON.stringify(evidence);

  useEffect(() => {
    if (!shown || profiles !== null) return;
    let active = true;
    api<Profile[]>(`${path}/package-profiles`).then(rows => {
      if (active) setProfiles(rows);
    }).catch(e => {if (active) setError((e as Error).message);});
    return () => { active = false; };
  }, [shown, path, profiles]);

  useEffect(() => {
    if (!shown || !profileId || !inputsOK) return;
    let active = true;
    const timer = setTimeout(() => {
      api<Preview>(`${path}/package-preview`, {method:"POST",body}).then(result => {if (active) {setPreview(result);setError("");}}).catch(e => {if (active) setError((e as Error).message);});
    }, 280);
    return () => {active = false;clearTimeout(timer);};
  }, [shown,path,profileId,inputsOK,body]);

  if (!["g","kg","ml","l"].includes(canonical)) return null;
  function changeInput() {setPreview(null);setError("");}
  function choose(id: string) {setAnnouncement("");select(id);setSetup("");setSealed("");setGross([""]);setOther("");setUseOther(false);changeInput();}
  function start(kind:"pack"|"tub") {choose("");setFields({...newInput,unit: ["g","kg"].includes(canonical) ? "g" : "ml"});setSetup(kind);}
  function field<K extends keyof typeof newInput>(k: K, v: (typeof newInput)[K]) {setFields(old => ({...old,[k]:v}));setError("");}
  async function saveSetup() {
    if (!maySave || busy || disabled) return;
    setBusy(true);setError("");
    try {
      const saved = await api<Profile>(`${path}/package-profiles`, {method:"POST",body:JSON.stringify({
        package_label: fields.label.trim(),
        ...(setup === "tub" ? {empty_tare_g:fields.tare} : {
          label_net_quantity:fields.net,label_net_unit:fields.unit,
          ...(fields.full ? {full_gross_g: fields.full} : {}),
          ...(fields.unit === "ml" && fields.netG ? {label_net_weight_g:fields.netG} : {}),
          ...(!fields.netG && fields.density ? {density_g_per_ml:fields.density} : {}),
        }),
      })});
      setProfiles(old => [...(old ?? []).filter(p => p.id !== saved.id), saved]);
      choose(saved.id);setAnnouncement("Setup saved. Use it again for this item at this location.");
    } catch(e) {setError((e as Error).message);} finally {setBusy(false);}
  }
  function num(label: string, value: string, onChange: (v:string)=>void, suffix: string, whole = false) {
    return <label className={styles.field}>{label}<span className={styles.input}><input type="number" min="0" step={whole?"1":"any"} inputMode={whole?"numeric":"decimal"} aria-label={label} value={value} onChange={e=>onChange(e.target.value)}/><span aria-hidden="true">{suffix}</span></span></label>;
  }
  return <div className={styles.feature}>
    <button type="button" className={styles.toggle} disabled={disabled||busy} aria-expanded={shown} aria-controls={shown ? heading : undefined} onClick={()=>{show(!shown);setError("");}}>
      <span aria-hidden="true">≋</span> Weigh opened packs or containers
    </button>
    {shown ? <section className={styles.panel} id={heading} aria-label={`Count packs or containers for ${name}`}>
      <header><span className={styles.eyebrow}>COUNT CALCULATOR</span><h3>{name}</h3><p>Enter what’s on the shelf. The app works out the total in {displayUnit(base ?? "")}.</p></header>
      {announcement ? <div role="status" className={styles.saved}>✓ {announcement}</div> : null}
      {error ? <p role="alert" className={styles.error}>{error}</p> : null}
      {profiles === null ? error ? <p>Close and reopen to retry, or enter a direct count above.</p> : <p role="status">Loading saved setups…</p> : <fieldset className={styles.group} disabled={busy||disabled}>
        {profiles.length ? <label className={styles.field}>Choose a matching setup<select aria-label="Choose a matching setup" value={profileId} onChange={e=>choose(e.target.value)}><option value="">Select the same label or container</option>{profiles.map(p=><option value={p.id} key={p.id}>{p.package_label}{p.label_net_quantity && p.label_net_unit ? ` · ${Number(p.label_net_quantity)} ${displayUnit(p.label_net_unit)}` : ""}</option>)}</select></label> : <p>No saved setup yet. Add one here only if you need it. Or keep counting in the main field above.</p>}
        {!profile&&!setup ? <div className={styles.actions}><button type="button" className="secondary" onClick={()=>start("pack")}>Set up a package</button>{["g","kg"].includes(canonical) ? <button type="button" className="secondary" onClick={()=>start("tub")}>Set up an empty container</button> : null}</div> : null}
        {setup ? <div className={styles.steps}>
          <span className={styles.eyebrow}>ONE-TIME SETUP</span>
          <h4>{setup==="pack" ? "Copy the label, then weigh one full pack" : "Weigh one matching empty container"}</h4>
          {setup==="pack" ? <p>Use a full, unopened pack of the same brand and size. Do not pour it out. Do this once for a new pack. If everything is sealed, use a known pack conversion or enter the total above.</p> : <p>Use an empty container that matches the one holding the stock. Include the same lid if you’ll weigh the filled container with the lid on.</p>}
          <label className={styles.field}>{setup==="pack"?"Package name":"Container name"}<input maxLength={80} placeholder={setup==="pack"?"Brand and size, e.g. Brand A 200 mL":"e.g. Blue 2 L tub with lid"} value={fields.label} onChange={e=>field("label",e.target.value)}/></label>
          {setup==="pack" ? <>
            <div className={styles.pair}>{num("Net amount on label",fields.net,v=>field("net",v),displayUnit(fields.unit))}<label className={styles.field}>Unit on label<select aria-label="Unit on label" value={fields.unit} onChange={e=>field("unit",e.target.value as "g"|"ml")}><option value="ml">Milliliters (mL)</option><option value="g">Grams (g)</option></select></label></div>
            {num("Full unopened weight (g)",fields.full,v=>field("full",v),"g")}
            {needsNetWeight ? <><p>Use the net grams if they’re printed too. Otherwise enter the product’s known or estimated density. Don’t assume 1 mL weighs 1 g.</p>{num("Net weight on label (g)",fields.netG,v=>field("netG",v),"g")}{!fields.netG ? num("Estimated density (g/mL)",fields.density,v=>field("density",v),"g/mL") : null}</> : null}
            {fields.unit==="g"&&["ml","l"].includes(canonical) ? <>{num("Estimated density (g/mL)",fields.density,v=>field("density",v),"g/mL")}</> : null}
          </> : num("Empty container weight (g)",fields.tare,v=>field("tare",v),"g")}
          <div className={styles.actions}><button type="button" className="primary" disabled={!maySave||busy} onClick={()=>void saveSetup()}>{busy?"Saving…":"Save setup"}</button><button type="button" className="secondary" onClick={()=>{setSetup("");setError("");}}>Back to counting</button></div>
        </div> : null}
        {profile&&!setup ? <>
          <p className={styles.direction}>{packaged ? "Count the sealed packs. If any are open, put each one on the scale as-is." : "Weigh the matching container with its contents. The empty weight is subtracted automatically."}</p>
          {packaged ? num("Sealed packs",sealed,v=>{changeInput();setSealed(v);},"packs",true) : null}
          {!needsFullWeight ? gross.map((value,index)=><div className={styles.weight} key={index}>{num(packaged ? `Opened pack ${index+1} weight (g)` : index ? `Container ${index+1} with contents (g)` : "Container with contents (g)",value,v=>{changeInput();setGross(old=>old.map((g,i)=>i===index?v:g));},"g")}{index>0?<button type="button" className={styles.remove} aria-label={`Remove weight ${index+1}`} onClick={()=>{changeInput();setGross(old=>old.filter((_,i)=>i!==index));}}>×</button>:null}</div>) : <p>This setup is for sealed packs only. For opened packs, use the direct field or add a separate setup with a full weight.</p>}
          {!needsFullWeight&&gross.length<20 ? <button type="button" className={styles.toggle} onClick={()=>{changeInput();setGross(old=>[...old,""]);}}>＋ Add another {packaged?"opened pack":"container"}</button> : null}
          <label className={styles.check}><input type="checkbox" checked={useOther} onChange={e=>{changeInput();setUseOther(e.target.checked);}}/> Add separately measured loose stock</label>
          {useOther ? num(`Loose stock only (${displayUnit(base ?? "")})`,other,v=>{changeInput();setOther(v);},displayUnit(base ?? "")) : null}
          <div className={styles.result}><div><span>COUNT TOTAL</span><output aria-live="polite">{preview ? `${packaged && activeGross.length ? "≈ " : ""}${Number(preview.counted_quantity).toLocaleString("en-PH",{maximumFractionDigits:4})} ${displayUnit(preview.base_unit_code)}` : "—"}</output></div><button type="button" className="primary" disabled={!preview} onClick={()=>{if(preview){onApply(preview.counted_quantity,evidence);show(false);}}}>Use this total</button></div>
          <p>Using this total replaces the number in the main field. Then select Save my counts.</p>
          <button type="button" className={styles.toggle} onClick={()=>choose("")}>Choose or add a different setup</button>
        </> : null}
      </fieldset>}
    </section> : null}
  </div>;
}
