import { exactIngredient } from "../../lib/prepPlanning";
import { PrepPlanner } from "./prep-planner";
import { useEffect, useId, useRef, useState } from "react";
import type { RecipePack, CookView } from "../../lib/offlineRecipes";
import { flourBatchBasis, scaleIngredient } from "../../lib/portionScale";
import styles from "./reader.module.css";
import { statusTone } from "./reader-presentation";

const illustrations = {
  proof: { title: "Read the proof, not just the clock", labels: ["Shape", "In progress", "Puffy and ready"], description: "Compare the height and shape. Use the proof cues and size in this card before baking." },
  waterbath: { title: "Water bath cross-section", labels: ["Baking pan", "Hot water", "Protected springform"], description: "Use the card’s water-bath and doneness instructions. Keep water out of the springform." },
  lava: { title: "Ganache placement", labels: ["Batter below", "Frozen center", "Batter covers insert"], description: "Keep the insert fully enclosed. The flow comes from ganache, not raw cake batter." },
  split: { title: "Banana split layout", labels: ["Chocolate", "Vanilla", "Strawberry"], description: "Banana halves flank the scoops. Match each scoop with the topping on the card." },
};

function Diagram({ visual }: { visual: NonNullable<CookView["visual"]> }) {
  const info = illustrations[visual];
  return <figure id="cook-visual" className={styles.diagram} data-visual={visual} tabIndex={-1}>
    <figcaption><span className={styles.eyebrow}>{visual === "proof" ? "Field note · Proofing" : "Field note · Visual guide"}</span><strong>{info.title}</strong><p>{info.description}</p></figcaption>
    {visual === "proof" ? <ol className={styles.proofStages}>{info.labels.map((label, i) => <li key={label}>
      <svg viewBox="0 0 106 56" aria-hidden="true">
        <path d={["M31 44C34 24 72 24 75 44Z", "M23 44c3-28 57-28 60 0Z", "M15 44c2-41 74-41 76 0Z"][i]} fill={["#eee0bc", "#e4ca92", "#d6b372"][i]} stroke="#66512e" strokeWidth="1.5" strokeLinejoin="round"/>
        <path d="M7 44.5h92" fill="none" stroke="#847454" strokeWidth="1"/>
      </svg><span><b aria-hidden="true">{String(i + 1).padStart(2,"0")}</b>{label}</span>
    </li>)}</ol> : <><svg viewBox="0 0 330 112" aria-hidden="true">
      {visual === "waterbath" ? <><path d="M58 37v45h214V37" fill="none" stroke="#315f5b" strokeWidth="4"/><path d="M62 56h206v22H62z" fill="#a0d3dd"/><path d="M110 21v51h110V21" fill="#e7c289" stroke="#315f5b" strokeWidth="4"/><path d="M115 36h100" stroke="#fff0bb" strokeWidth="4"/></> : null}
      {visual === "lava" ? <><path d="M76 81V57c0-53 178-53 178 0v24z" fill="#9a634a" stroke="#43372f" strokeWidth="3"/><rect x="132" y="52" width="66" height="19" rx="5" fill="#f3b05f"/><path d="M197 60H272M192 76l21 21M124 37l-26-17" stroke="#557776" strokeDasharray="4 4" strokeWidth="2"/></> : null}
      {visual === "split" ? <><ellipse cx="165" cy="51" rx="144" ry="46" fill="white" stroke="#315f5b" strokeWidth="2"/><path d="M60 37q104-39 211 0M60 65q104 39 211 0" stroke="#e7bd59" strokeWidth="9" strokeLinecap="round" fill="none"/><circle cx="101" cy="50" r="19" fill="#815b4f"/><circle cx="165" cy="50" r="19" fill="#ead9ac"/><circle cx="229" cy="50" r="19" fill="#e7a5b8"/></> : null}
      {visual === "lava" ? <g fontSize="10" fontWeight="700" textAnchor="middle" fill="#102d2c"><text x="105" y="14">Batter cover</text><text x="289" y="63">Insert</text><text x="231" y="104">Batter base</text></g> : null}
    </svg><div className={styles.diagramLegend}>{info.labels.map(label => <span key={label}>{label}</span>)}</div></>}
  </figure>;
}

function Highlight({ text }: { text: string }) {
  return <>{text.split(/((?:−|-)?\d+(?:[.,]\d+)?(?:\s*[–-]\s*\d+(?:[.,]\d+)?)?\s*°C|\b\d+(?:\s*[–-]\s*\d+)?\s*(?:min(?:ute)?s?|sec(?:ond)?s?|hours?)\b)/gi).map((part, i) => i % 2 ? <strong key={i}>{part}</strong> : part)}</>;
}

const stages = [
  { key: "prep", title: "Prep", note: "Before orders or as part of the batch." },
  { key: "mixed", title: "Combined steps", note: "This source section covers more than one stage. Read the entire instruction." },
  { key: "storage", title: "Storage & holding", note: "Between prep and service. Follow the card’s limits." },
  { key: "service", title: "Service", note: "Cook, finish or plate when needed for an order." },
  { key: "review", title: "Checks & source guidance", note: "Verify before proceeding. These are not new prep or service instructions." },
] as const;
type Stage = (typeof stages)[number]["key"];

// Use known source headings, not keywords in instruction text. New or unclear
// headings remain visible under source guidance until their stage is reviewed.
const sourceHeadings: Record<Stage, string[]> = {
  prep: ["batch prep", "chicken batch prep", "prep", "prep dressing", "mise en place", "set up",
    "compare the two routes", "chicken comparison", "bake", "bake & verify", "mix and proof"],
  mixed: ["batch and cold storage", "batch and service", "prep and store", "prep and hold",
    "service & storage", "chill & service", "storage & service", "bake & hold"],
  storage: ["storage", "storage / staging", "storage trial only"],
  service: ["cook to order", "service", "service trial", "service and release", "sauce & service",
    "cook the protein", "toss & send", "sear & stir-fry", "sauce & send", "plate to order", "send immediately"],
  review: ["coating", "check", "confirm before scaling", "do not switch recipes"],
};

function methodStage(label: string): Stage {
  const normalized = label.trim().toLowerCase();
  return stages.find(stage => sourceHeadings[stage.key].includes(normalized))?.key ?? "review";
}

function IngredientScale({ cook }: { cook: CookView }) {
  const [value, setValue] = useState("");
  const id = useId();
  const flour = !cook.portion_bases?.some(base => base !== null) ? flourBatchBasis(cook.intro, cook.ingredients) : null;
  const [min, max] = flour ? [50, 10000] : [1, 120];
  const target = /^\d{1,5}$/.test(value) && Number(value) >= min && Number(value) <= max ? Number(value) : null;
  const bases = flour?.groups ?? cook.portion_bases ?? [];
  const scalable = flour || (bases.some(base => base !== null) &&
    cook.ingredients.some(([, lines]) => lines.some(([name, qty]) => !exactIngredient(name, qty))));
  const quantity = (n: number) => flour ? `${n.toLocaleString("en-PH")} g total flour` : `${n} ${n === 1 ? "portion" : "portions"}`;
  if (!cook.ingredients.length) return null;
  return <>
    {scalable ? <div className={styles.portionScale}>
      <strong>Reference only · enter actual amounts by hand</strong><label htmlFor={id}>{flour ? "Target total flour (g)" : "Target portions"}</label>
      <div><input id={id} type="number" inputMode="numeric" min={min} max={max} step={1} value={value} placeholder={flour ? String(flour.grams) : "Original"} onChange={e => setValue(e.target.value)} aria-describedby={id + "-help"} aria-invalid={value !== "" && target === null} />
        <button type="button" onClick={() => setValue("")} disabled={!value}>Reset</button></div>
      <p id={id + "-help"}>{value !== "" && target === null ? `Enter a whole number from ${min.toLocaleString("en-PH")} to ${max.toLocaleString("en-PH")}.` : flour ? "Include flour in both tangzhong and main dough. Egg wash stays as written; mix more as needed. Timings and temperatures stay the same." : "Ingredient totals only. Cook in normal batches; timings and temperatures stay the same."}</p>
      <p role="status" className="sr-only">{target ? `Quantities calculated for ${quantity(target)} for marked sections.` : "Showing original quantities."}</p>
    </div> : <p className={styles.scaleHint}>Original recipe</p>}
    {cook.ingredients.map(([group, rows], n) => {
      const base = bases[n];
      return <div key={n}><h4>{group}</h4>
        {scalable ? <p className={styles.scaleHint}>{base ? (target ? `For ${quantity(target)} · source: ${base}` : `Source: ${quantity(base)}`) : "Original batch · not scaled"}</p> : null}
        <dl className={styles.measurements}>{rows.map(([name, amount], i) => {
          const needsScale = target !== null && !!base && target !== base;
          const scaled = needsScale ? scaleIngredient(amount, target / base) : null;
          return <div key={i}><dt>{name}</dt><dd>{scaled ?? amount}{needsScale && scaled === null ? <small>Original · check</small> : null}</dd></div>;
        })}</dl>
      </div>;
    })}
  </>;
}

export function CookCard({ pack, choose }: { pack: RecipePack; choose: (key: string) => void }) {
  const cook = pack.recipe.cook_view!;
  const [checked, setChecked] = useState<Set<number>>(new Set());
  useEffect(() => { setChecked(new Set()); }, [pack.recipe.key, pack.sha256]);
  function toggle(n: number) { setChecked(prev => { const next = new Set(prev); if (next.has(n)) next.delete(n); else next.add(n); return next; }); }
  const nav = useRef<HTMLElement>(null);
  const groups = stages.map(stage => ({
    ...stage, sections: cook.method.map(([label, lines], n) => ({ label, lines, n }))
      .filter(section => methodStage(section.label) === stage.key),
  })).filter(stage => stage.sections.length);
  const stepIds = groups.flatMap(stage => stage.sections.flatMap(({ lines, n }) =>
    lines.map((_, i) => ({ key: n * 100 + i, stage: stage.key }))));
  const done = stepIds.filter(({ key }) => checked.has(key)).length;
  const next = stepIds.find(({ key }) => !checked.has(key));
  const held = /\b(hold|held|archived?|unverified|not verified|do not use|withdrawn|obsolete|superseded)\b/i.test(pack.recipe.source_status ?? "");
  const blocked = held || !cook.ingredients.some(([, lines]) => lines.length);
  const hasPrep = groups.some(stage => stage.key === "prep");
  const proofInPrep = cook.visual === "proof" && hasPrep;
  const jumps = groups.filter(stage => stage.key === "prep" || stage.key === "service" || (!hasPrep && stage.key === "mixed"))
    .map(stage => [stage.key, stage.key === "mixed" ? "Combined" : stage.title]);
  function jump(id: string, step?: number) {
    const section = document.getElementById("cook-" + id);
    if (!section) return;
    const target = step === undefined ? section : document.getElementById("cook-step-" + step) ?? section;
    if (target instanceof HTMLDetailsElement) target.open = true;
    const inset = (nav.current?.offsetHeight ?? 0) + 14;
    window.scrollTo({ top: target.getBoundingClientRect().top + window.scrollY - inset, behavior: "instant" });
    (target.querySelector<HTMLElement>("h3, h4, input") ?? target)?.focus({ preventScroll: true });
  }
  return <article className={styles.cook}>
    <nav ref={nav} className={styles.cookJump} aria-label="Jump within recipe">
      <button className={styles.allRecipes} onClick={() => choose("")}>← All recipes</button>
      {[[ "ingredients", "Ingredients" ], ...(jumps.length ? jumps : [["method", "Method"]]), ...(blocked ? [] : [["prep-planning", "Batch Prep"]]), ["checks", "Checks"],
        ].map(([id,label]) =>
        <button key={id} onClick={() => jump(id)}>{label}</button>)}
    </nav>
    <header className={styles.cookHero}>
      <p className={styles.kicker}>{pack.recipe.station} <span aria-hidden="true">/</span> {pack.recipe.code}</p>
      <h2 tabIndex={-1}>{pack.recipe.name}</h2>
      <p className={styles.cardIntro}>{cook.intro}</p>
      <div className={styles.recipeMeta}>
        <span className={styles.statusBadge} data-tone={statusTone(pack.recipe.source_status)}>{pack.recipe.source_status}</span>
        {cook.visual || pack.recipe.source_evidence.length ? <div className={styles.referenceActions} aria-label="Recipe references">
          {cook.visual ? <button onClick={() => jump("visual")}>Diagram</button> : null}
          {pack.recipe.source_evidence.length ? <button onClick={() => jump("reference")}>Batch source</button> : null}
        </div> : null}
      </div>
    </header>
    <div className={styles.recipeNotice}><strong>Cooking reference, not an inventory approval.</strong> Follow holds and confirm the current release with the kitchen lead before service.</div>
    {cook.flow.length ? <ol className={styles.flow} aria-label="Cooking sequence">{cook.flow.map((step,index) => <li key={index}><b>{String(index+1).padStart(2,"0")}</b>{step}</li>)}</ol> : null}
    <div className={styles.cookGrid}>
      <section id="cook-ingredients" className={styles.cookPanel}><h3 tabIndex={-1}>Ingredients &amp; portions</h3>
        {blocked ? <div className={styles.recipeNotice}>
          <strong>{held ? "On hold or unverified" : "No ingredient list on this card"}</strong>
          <p>Do not use this as a current recipe. Ask the kitchen lead for the approved recipe.</p>
          {pack.recipe.source_evidence.length > 0 && <button type="button" onClick={() => {
            const page = document.querySelector<HTMLDetailsElement>("#cook-reference details");
            if (page) page.open = true;
            jump("reference");
          }}>See batch reference · {pack.recipe.source_evidence.map(page => page.label).join(" · ")}</button>}
        </div> : <PrepPlanner key={pack.actor.id + pack.recipe.key + pack.sha256} pack={pack} />}
        <IngredientScale key={pack.recipe.key + pack.sha256} cook={cook} />
        {cook.setup.map(([label, rows], n) => <div key={n}><h4>{label}</h4><ul>{rows.map((line,i) => <li key={i}><Highlight text={line}/></li>)}</ul></div>)}
        {cook.related ? <button onClick={() => choose("playbook:" + cook.related)}>Open shared prep · {cook.related}</button> : null}
      </section>
      <section id="cook-method" className={styles.cookPanel}><div className={styles.methodHead}><h3 tabIndex={-1}>Method</h3>{done ? <button onClick={() => setChecked(new Set())}>Reset steps</button> : null}</div>
        {stepIds.length ? <div className={styles.stepProgress}>
          <div><p aria-live="polite"><strong>{done} of {stepIds.length}</strong> steps checked</p>
            {next ? <button onClick={() => jump(next.stage, next.key)}>{done ? "Next unchecked step" : "Jump to first step"}</button> : <span>Checklist complete</span>}</div>
          <progress aria-label="Recipe checklist progress" value={done} max={stepIds.length}/>
        </div> : null}
        <div className={styles.stageIndex} aria-label="Method stages">
          {groups.map(stage => <button key={stage.key} onClick={() => jump(stage.key)}>{stage.title}</button>)}
        </div>
        {groups.map(stage => {
          let order = 0;
          return <section key={stage.key} id={"cook-" + stage.key} className={styles.stage} data-stage={stage.key} aria-labelledby={"label-" + stage.key}>
            <header><h4 id={"label-" + stage.key} tabIndex={-1}>{stage.title}</h4><p>{stage.note}</p></header>
            {stage.sections.map(({ label, lines, n }) => <div key={n}><h5>{label}</h5>
              <ol className={styles.steps}>{lines.map((line, i) => { const step = ++order; const key = n * 100 + i; return <li key={key} id={"cook-step-" + key}><label><input type="checkbox" checked={checked.has(key)} onChange={() => toggle(key)} /><span><b className={styles.stepNumber}>{step}.</b> <Highlight text={line}/></span></label></li>; })}</ol>
            </div>)}
            {proofInPrep && stage.key === "prep" ? <Diagram visual="proof"/> : null}
          </section>;
        })}
      </section>
    </div>
    {cook.visual && !proofInPrep ? <Diagram visual={cook.visual}/> : null}
    <section id="cook-checks" className={styles.boundary}><h3 tabIndex={-1}>Checks before service</h3><p>{cook.note}</p><p>{pack.recipe.allergen_note}</p></section>
    {pack.recipe.source_evidence.length ? <section id="cook-reference"><h3 tabIndex={-1}>Batch source &amp; version history</h3><p>Older pages may contain trials or neighboring recipes. The cook view and current status take precedence.</p>
      {pack.recipe.source_evidence.map((page,i) => <details key={i} className={styles.source}><summary>{page.label}</summary>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img className={styles.batchPage} src={page.image} alt={page.label} loading="lazy"/></details>)}</section> : null}
    <p className={styles.versionLine}>Kitchen playbook · {pack.recipe.version}</p>
  </article>;
}
