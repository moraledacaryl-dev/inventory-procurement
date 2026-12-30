import { flourBatchBasis } from "../../lib/portionScale";
import type { PrepCorrection } from "../../lib/prepCorrection";
import { FormEvent, useEffect, useId, useState } from "react";
import Link from "next/link";
import { ApiError } from "../../lib/api";
import { offlineApi } from "../../lib/offlineCounts";
import type { RecipePack } from "../../lib/offlineRecipes";
import { anchorUnits, carbonaraControl, exactIngredient, planFactor, planPrep } from "../../lib/prepPlanning";
import type { PrepBaseline, PrepIngredient } from "../../lib/prepPlanning";
import styles from "./reader.module.css";

type Entry = { id: string; name: string; actual_servings: number; expected_servings: number | null; recorded_at: string; prepared_at: string; batch_label: string; recorded_by: string; location_id: string; ingredients: PrepIngredient[]; edition: string; notes: string; lot_evidence?: string; correction?: PrepCorrection | null; can_correct?: boolean };
type Workspace = { actor_id: string; edition: string; can_edit: boolean; can_log: boolean; baseline: PrepBaseline | null; locations: { id: string; name: string }[]; entries: Entry[] };
type Row = { name: string; quantity: string; unit: string };
const empty = { name: "", quantity: "", unit: "" };
const rounded = (n: number) => String(Number(n.toFixed(6)));
const toRows = (rows: PrepIngredient[]): Row[] => rows.map(row => ({ ...row, quantity: rounded(row.quantity) }));
function fromRows(rows: Row[]): PrepIngredient[] {
  if (!rows.every(row => row.name.trim() && row.quantity.trim() && row.unit.trim() && Number.isFinite(Number(row.quantity)) && +row.quantity >= 0))
    throw new Error("Enter a name, amount, and unit for every row. Remove any unused rows.");
  return rows.map(row => ({ name: row.name.trim(), unit: row.unit.trim(), quantity: Number(row.quantity) }));
}
const manilaNow = () => new Date(Date.now() + 8 * 60 * 60 * 1000).toISOString().slice(0, 16);
const manilaTime = (value: string) => new Date(value).toLocaleString("en-PH", { timeZone: "Asia/Manila" }) + " PHT";
const display = (n: number) => new Intl.NumberFormat("en-PH", { maximumFractionDigits: 6 }).format(n);

function IngredientRows({ rows, change }: { rows: Row[]; change: (rows: Row[]) => void }) {
  const update = (i: number, field: keyof Row, value: string) =>
    change(rows.map((row, index) => index === i ? { ...row, [field]: value } : row));
  return <div className={styles.prepRows}>
    {rows.map((row, i) => <div key={i} className={styles.prepRow}>
      <label>Ingredient<input aria-label={`Ingredient ${i + 1}`} value={row.name} maxLength={150} onChange={e => update(i, "name", e.target.value)} required /></label>
      <label>Amount<input aria-label={`Amount ${i + 1}`} value={row.quantity} type="number" inputMode="decimal" min="0" max="1000000" step="any" onChange={e => update(i, "quantity", e.target.value)} required /></label>
      <label>Unit<input aria-label={`Unit ${i + 1}`} value={row.unit} maxLength={24} onChange={e => update(i, "unit", e.target.value)} required /></label>
      <button type="button" aria-label={`Remove ingredient ${i + 1}`} disabled={rows.length < 2} onClick={() => change(rows.filter((_, index) => index !== i))}>Remove</button>
    </div>)}
    <button type="button" onClick={() => change([...rows, empty])} disabled={rows.length >= 40}>＋ Add ingredient</button>
  </div>;
}

function CorrectPrepActuals({ entry, actor, onSaved }: { entry: Entry; actor: string; onSaved: (value: PrepCorrection) => void }) {
  const [rows, setRows] = useState(() => entry.ingredients.map(row => ({ ...row, quantity: String(row.quantity) })));
  const [servings, setServings] = useState(String(entry.actual_servings));
  const [lot, setLot] = useState(entry.lot_evidence || "");
  const [notes, setNotes] = useState(entry.notes || "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setBusy(true); setError("");
    try {
      const correction = await offlineApi<PrepCorrection>(
        "/prep-planning/review/" + entry.id + "/corrected-actuals",
        { method: "PUT", headers: { "X-Prep-Actor": actor }, body: JSON.stringify({
          actual_servings: Number(servings), ingredients: rows.map(row => ({ ...row, quantity: Number(row.quantity) })),
          lot_evidence: lot, notes,
        }) },
      );
      onSaved(correction);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Could not submit corrected actuals."); }
    finally { setBusy(false); }
  }

  return <form onSubmit={submit} className={styles.prepScale}>
    <label>Corrected usable portions<input value={servings} type="number" min="0" max="1000000" step="any" required onChange={event => setServings(event.target.value)} /></label>
    {rows.map((row, index) => <fieldset key={index}><legend>Ingredient {index + 1}</legend>
      <label>Ingredient<input value={row.name} maxLength={150} required onChange={event => { const value = event.target.value; setRows(current => current.map((line, i) => i === index ? { ...line, name: value } : line)); }} /></label>
      <label>Amount<input value={row.quantity} type="number" min="0" max="1000000" step="any" required onChange={event => { const value = event.target.value; setRows(current => current.map((line, i) => i === index ? { ...line, quantity: value } : line)); }} /></label>
      <label>Unit<input value={row.unit} maxLength={24} required onChange={event => { const value = event.target.value; setRows(current => current.map((line, i) => i === index ? { ...line, unit: value } : line)); }} /></label>
      {rows.length > 1 ? <button type="button" onClick={() => setRows(current => current.filter((_, i) => i !== index))}>Remove ingredient</button> : null}
    </fieldset>)}
    {rows.length < 40 ? <button type="button" onClick={() => setRows(current => [...current, { name: "", quantity: "", unit: "" }])}>Add ingredient</button> : null}
    <label>Ingredient lot notes<input value={lot} maxLength={300} onChange={event => setLot(event.target.value)} /></label>
    <label>Prep notes<input value={notes} maxLength={500} onChange={event => setNotes(event.target.value)} /></label>
    <button disabled={busy}>{busy ? "Submitting…" : "Resubmit corrected actuals"}</button>
    {error ? <p role="alert">{error}</p> : null}
  </form>;
}

export function PrepPlanner({ pack }: { pack: RecipePack }) {
  const id = useId(), path = "/prep-planning/" + encodeURIComponent(pack.recipe.code);
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [groups, setGroups] = useState(0), [anchor, setAnchor] = useState(0), [amount, setAmount] = useState(""), [unit, setUnit] = useState("");
  const [editing, setEditing] = useState(false), [recording, setRecording] = useState(false);
  const [rows, setRows] = useState<Row[]>([empty]), [name, setName] = useState(""), [servings, setServings] = useState("");
  const [actual, setActual] = useState(""), [location, setLocation] = useState(""), [notes, setNotes] = useState(""), [lotEvidence, setLotEvidence] = useState("");
  const [batchLabel, setBatchLabel] = useState(""), [preparedAt, setPreparedAt] = useState("");
  const [pending, setPending] = useState<object | null>(null);
  const [mode, setMode] = useState("Multiplier");
  const [size, setSize] = useState("1");
  const [linked, setLinked] = useState(true);
  const [invalid, setInvalid] = useState(false);
  const [extras, setExtras] = useState<Row[]>([]);
  function resetScale() {
    setMode("Multiplier"); setSize("1"); setAnchor(0); setUnit(""); setAmount("");
  }
  const [batchEstimate, setBatchEstimate] = useState<number | null>(null);
  const source = pack.recipe.cook_view;
  const isCarbonara = pack.recipe.code === "A39";
  const flour = source && !source.portion_bases?.some(n => n != null) && flourBatchBasis(source.intro, source.ingredients);
  const starters = flour ? [] : isCarbonara ? [carbonaraControl] : (source?.ingredients ?? []).flatMap(([label, lines], index) => {
    const mapped = lines.map(([ingredient, qty]) => exactIngredient(ingredient, qty));
    // Never quietly omit a source row or combine separate test batches. Any
    // ambiguous group can still be entered manually by the owner.
    return !mapped.length || mapped.length > 40 || mapped.some(row => row === null) ? [] :
      [{ name: label, ingredients: mapped as PrepIngredient[], servings: source?.portion_bases?.[index] ?? null }];
  });
  const activeVersion = workspace?.edition === pack.recipe.version;
  const savedBase = activeVersion ? workspace?.baseline : null;
  const options = savedBase ? [savedBase, ...starters.filter(item => item.name !== savedBase.name)] : starters;
  const manual = groups === -1;
  const baseline = options[groups] ?? null;
  const selected = baseline?.ingredients[anchor];
  const availableUnits = selected ? anchorUnits(selected.unit) : [];
  const anchorUnit = unit || availableUnits[0] || "";
  const plan = !baseline ? null : mode === "Ingredient" ? planPrep(baseline, anchor, Number(amount), anchorUnit)
    : planFactor(baseline, mode === "Servings" ? Number(size) / (baseline.servings || 0) : Number(size));

  function editAmount(index: number, value: string) {
    if (!baseline) return;
    const next = linked ? planPrep(baseline, index, +value, baseline.ingredients[index].unit) : null;
    setInvalid(linked && !next);
    if (linked && next) setBatchEstimate(next.servings);
    setRows((next ? toRows(next.ingredients) : rows).map((row, i) => i === index ? { ...row, quantity: value } : row));
  }
  useEffect(() => {
    let ignore = false;
    offlineApi<Workspace>(path).then(result => {
      if (ignore) return;
      if (result.actor_id !== pack.actor.id) throw new Error("Your account changed. Reopen the recipe.");
      setWorkspace(result);
      // A cook can already be scaling the card while the workspace loads.
      // Only a current saved baseline changes the recipe part or anchor order.
      if (result.edition === pack.recipe.version && result.baseline) {
        resetScale(); setGroups(0);
      }
    }).catch((error: Error) => { if (!ignore) setFeedback(error.message); });
    return () => { ignore = true; };
  }, [path, pack.actor.id, pack.recipe.version]);

  function begin(edit: boolean, usePlan = false) {
    if (usePlan && !plan) return;
    setInvalid(false); setExtras([]); setLinked(usePlan);
    setFeedback(""); setPending(null); setEditing(edit); setRecording(!edit);
    const ingredients = usePlan ? plan?.ingredients : edit ? baseline?.ingredients : null;
    setRows(ingredients?.length ? toRows(ingredients) : [empty]);
    setName(baseline?.name ?? String(pack.recipe.name).slice(0, 100));
    setServings(edit && baseline?.servings != null ? String(baseline.servings) : "");
    setActual(""); setNotes(""); setLotEvidence(""); setBatchLabel(""); setPreparedAt(manilaNow()); setBatchEstimate(!edit && usePlan ? (plan?.servings ?? null) : null);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!workspace || !activeVersion || busy || invalid) return;
    setBusy(true); setFeedback("");
    const edition = "?edition=" + encodeURIComponent(workspace.edition);
    const headers = { "X-Prep-Actor": workspace.actor_id };
    try {
      if (editing) {
        const payload = { name: name.trim(), ingredients: fromRows(rows), servings: servings === "" ? null : +servings };
        const saved = await offlineApi<PrepBaseline>(path + "/baseline" + edition, { method: "PUT", headers, body: JSON.stringify(payload) });
        setWorkspace({ ...workspace, baseline: saved }); resetScale(); setGroups(0);
        setEditing(false); setFeedback("Baseline saved for the current playbook.");
      } else {
        const payload = pending ?? { id: crypto.randomUUID(), location_id: location || (workspace.locations.length === 1 ? workspace.locations[0].id : ""),
          name: name.trim(), batch_label: batchLabel.trim(), prepared_at: preparedAt + ":00+08:00", ingredients: fromRows([...rows, ...extras]), expected_servings: batchEstimate == null ? null : Number(rounded(batchEstimate)), actual_servings: +actual, notes: notes.trim(), lot_evidence: lotEvidence.trim() };
        setPending(payload);
        const saved = await offlineApi<Entry>(path + "/observations" + edition, { method: "POST", headers, body: JSON.stringify(payload) });
        setWorkspace({ ...workspace, entries: [saved, ...workspace.entries.filter(row => row.id !== saved.id)].slice(0, 50) });
        setPending(null); setRecording(false); setFeedback("Prep saved for manager review. Stock unchanged.");
      }
    } catch (error) {
      if (error instanceof ApiError && [400, 401, 403, 404, 409, 422].includes(error.status)) setPending(null);
      setFeedback((error as Error).message);
    } finally { setBusy(false); }
  }

  return <section id="cook-prep-planning" className={styles.prepPlanner}>
    <h3>Batch Prep</h3>
    <p>{pack.recipe.version} · Preview only. Stock stays the same.</p>
    {!activeVersion && <p>Open the current recipe online to save a batch.</p>}
    {!editing && !recording && <>
      {options.length > 0 && <label>Recipe part
        <select value={groups} onChange={e => { setGroups(+e.target.value); resetScale(); }}>
          {options.map((item, i) => <option key={i} value={i}>{item.name}{item === savedBase ? " · saved" : ""}</option>)}
          <option value={-1}>Other part · enter by hand</option>
        </select>
      </label>}
      {baseline ? <div className={styles.prepScale}>
        <div className={styles.prepActions}>{["Multiplier", ...(baseline.servings ? ["Servings"] : []), "Ingredient"].map(label =>
          <button type="button" key={label} aria-pressed={mode === label} onClick={() => {
            if (label === "Ingredient") setAnchor(baseline.ingredients.findIndex(row => row.quantity > 0));
            setMode(label); setSize(label === "Servings" ? String(baseline.servings) : "1"); setAmount(""); setUnit("");
          }}>{label}</button>)}</div>
        {mode === "Ingredient" ? <>
          <label>Scale by ingredient<select value={anchor} onChange={e => { setAnchor(+e.target.value); setUnit(""); setAmount(""); }}>
            {baseline.ingredients.map((row, i) => row.quantity > 0 && <option key={i} value={i}>{row.name}</option>)}
          </select></label>
          <div className={styles.batchGrid}>
            <label>Amount on hand<input type="number" inputMode="decimal" step="any" value={amount} onChange={e => setAmount(e.target.value)} /></label>
            <label>Unit<select value={anchorUnit} onChange={e => setUnit(e.target.value)}>{availableUnits.map(u => <option key={u}>{u}</option>)}</select></label>
          </div>
        </> : <>
          {mode === "Multiplier" && <div className={styles.prepActions}>{[0.5,1,2,3].map(n =>
            <button key={n} type="button" aria-pressed={+size === n} onClick={() => setSize(String(n))}>{n}×</button>)}</div>}
          <label>{mode === "Multiplier" ? "Batch size (×)" : "How many servings?"}
            <input type="number" step="any" inputMode="decimal" value={size} onChange={e => setSize(e.target.value)} /></label>
        </>}
        <p role="status">{!plan ? "Enter a valid amount above zero." : display(plan.factor) + "×" +
          (plan.servings != null ? " · Estimated servings: " + display(plan.servings) : " · No serving count on file")}</p>
        <dl className={styles.measurements}>{baseline.ingredients.map((row, i) =>
          <div key={i}><dt>{row.name} <small>· 1× {display(row.quantity)} {row.unit}</small></dt>
          <dd>{plan ? display(plan.ingredients[i].quantity) + " " + row.unit : "—"}</dd></div>)}</dl>
        {isCarbonara && !savedBase && <p>Check the yolk recipe. It lists Parmesan. Confirm any changes.</p>}
        <small>Keep cooking times the same. Check whole items before saving.</small>
      </div> : <p>{manual ? "Enter one part only." : "Check the original recipe below. Enter actual amounts by hand."}</p>}
      {activeVersion && <div className={styles.prepActions}>
        {workspace?.can_log && <button type="button" disabled={!!baseline && !plan} onClick={() => begin(false, !!baseline)}>Record Batch Prep</button>}
        {workspace?.can_edit && <button type="button" onClick={() => begin(true)}>{savedBase ? "Replace shared amounts" : "Set shared amounts"}</button>}
      </div>}
    </>}
      {activeVersion && (editing || recording) ? <form onSubmit={submit} className={styles.prepForm}>
        <fieldset disabled={busy || !!pending}>
          <legend>{editing ? "Shared baseline" : "2. Record actual prep"}</legend>
          <label>Recipe part<input readOnly={recording && !!baseline} value={name} maxLength={100} required onChange={e => setName(e.target.value)} /></label>
          {recording ? <>
            <div className={styles.prepBatchIdentity}>
              <label>Batch label on the packs<input value={batchLabel} onChange={e => setBatchLabel(e.target.value)}
                className={styles.prepBatchLabel} minLength={3} maxLength={60} pattern={"[A-Za-z0-9][A-Za-z0-9._\\x2D]+"} placeholder="CARB-20261221-01" required /></label>
              <label>Prepared at (Manila time)<input type="datetime-local" value={preparedAt} onChange={e => setPreparedAt(e.target.value)} required /></label>
            </div>
            <p>Use one label for a physical batch. Don’t create a new label if the batch was already saved.</p>
          </> : null}
          {recording && baseline ? <>
            <label className={styles.linkScale}><input type="checkbox" checked={linked} disabled={extras.length > 0}
              onChange={e => { setLinked(e.target.checked); setInvalid(false); if (e.target.checked && plan) {
                setRows(toRows(plan.ingredients)); setBatchEstimate(plan.servings);
              } }} />Keep proportions</label>
            <small>{linked ? "Change one amount to update all. Turn off to change just one." : "Edit each amount. Turn on to restore the plan."}</small>
            <div className={styles.batchGrid}>{rows.map((row, i) =>
              <label key={i}>{row.name} ({row.unit})<input type="number" readOnly={linked && baseline.ingredients[i].quantity === 0} min={linked && baseline.ingredients[i].quantity > 0 ? "0.000001" : "0"} step="any" required
                max="1000000" inputMode="decimal" value={row.quantity} onChange={e => editAmount(i, e.target.value)} /></label>)}</div>
            {invalid && <p role="alert">Check the amount before saving.</p>}
            {!linked && (extras.length ? <>
              <IngredientRows rows={extras} change={setExtras} />
              <button type="button" onClick={() => setExtras([])}>Remove extras</button>
            </> : rows.length < 40 && <button type="button" onClick={() => setExtras([empty])}>Add an extra ingredient</button>)}
          </> : <IngredientRows rows={rows} change={setRows} />}
          {editing ? <label>Approximate servings from these base amounts (optional)
            <input type="number" step="any" inputMode="decimal" min="0.000001" max="1000000" value={servings} onChange={e => setServings(e.target.value)} /></label> : <>
            <label>Where did you prep?<select value={location || (workspace?.locations.length === 1 ? workspace.locations[0].id : "")} required onChange={e => setLocation(e.target.value)}>
              <option value="">Choose location</option>{workspace?.locations.map(l => <option key={l.id} value={l.id}>{l.name}</option>)}</select></label>
            {batchEstimate != null ? <p>Estimated: {display(batchEstimate)} portions</p> : null}
            <label>Usable portions actually packed<input type="number" min="0" max="1000000" step="any" inputMode="decimal" required value={actual} onChange={e => setActual(e.target.value)} /></label>
            <label>Ingredient lot codes, if known (optional)<input maxLength={300} value={lotEvidence} onChange={e => setLotEvidence(e.target.value)} placeholder="Example: Cream LOT123" /></label>
            <label>Notes (optional)<input maxLength={500} value={notes} onChange={e => setNotes(e.target.value)} /></label>
          </>}
        </fieldset>
        <div className={styles.prepActions}>
          <button type="submit" disabled={busy || invalid || rows.length + extras.length > 40}>{busy ? "Saving…" : pending ? "Retry same record" : editing ? "Save baseline" : "Save actual prep"}</button>
          {!pending ? <button type="button" onClick={() => {setEditing(false); setRecording(false);}} disabled={busy}>Cancel</button> : null}
        </div>
      </form> : null}
      {feedback ? <p className={styles.prepFeedback} role="status">{feedback}</p> : null}
      {activeVersion && workspace?.can_edit ? <p className={styles.scaleHint}>
        <Link href="/production">Open Production</Link> to review approved recipes and stock batches. This prep record does not create a Production batch. Do not enter this prep as a grocery receipt.
      </p> : null}
      {activeVersion && workspace?.entries.length ? <div className={styles.prepLog}><h4>Recent prep records</h4>{workspace.entries.map(entry => <details key={entry.id}>
        <summary>{entry.batch_label} · {display(entry.correction?.revision?.actuals.actual_servings ?? entry.actual_servings)} usable portions · {manilaTime(entry.prepared_at)}{entry.correction ? entry.correction.revision ? " · Correction submitted" : " · Needs correction" : ""}</summary>
        <p><strong>{entry.name}</strong></p>
        <p>Saved by {entry.recorded_by} at {manilaTime(entry.recorded_at)} · {workspace.locations.find(l => l.id === entry.location_id)?.name ?? "Archived location"} · {entry.edition}{entry.expected_servings != null ? ` · Estimated ${display(entry.expected_servings)}` : ""}</p>
        {entry.correction?.revision ? <p><b>Corrected ingredients</b></p> : null}
        <ul>{(entry.correction?.revision?.actuals.ingredients ?? entry.ingredients).map((row, index) => <li key={index}>{row.name}: {display(row.quantity)} {row.unit}</li>)}</ul>
        {(entry.correction?.revision ? entry.correction.revision.actuals.lot_evidence : entry.lot_evidence) ? <p>Lot evidence: {entry.correction?.revision ? entry.correction.revision.actuals.lot_evidence : entry.lot_evidence}</p> : null}
        {(entry.correction?.revision ? entry.correction.revision.actuals.notes : entry.notes) ? <p>{entry.correction?.revision ? entry.correction.revision.actuals.notes : entry.notes}</p> : null}
        {entry.correction ? <div>
          <p><b>{entry.correction.revision ? "Correction submitted" : "Needs correction"}:</b> {entry.correction.reason}</p>
          {entry.correction.revision ? <p>Corrected yield: {display(entry.correction.revision.actuals.actual_servings)} portions. Stock unchanged.</p> : entry.can_correct ? <CorrectPrepActuals entry={entry} actor={workspace.actor_id}
            onSaved={(correction) => {
              setWorkspace(current => current ? { ...current, entries: current.entries.map(row => row.id === entry.id ? { ...row, correction } : row) } : current);
              setFeedback("Corrected actuals resubmitted on the same batch. Stock unchanged.");
            }} /> : null}
        </div> : null}
      </details>)}</div> : null}
  </section>;
}
