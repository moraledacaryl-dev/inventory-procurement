"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "../lib/api";

type Tree={recipe_id:string;code:string;version:number;formulation_role:string;yield_quantity:string;cost_per_output_unit:string;missing_cost_lines:number;release_blockers:string[];
  allergens:{contains:string[];may_contain:string[];unverified_item_ids:string[];verified_complete:boolean};
  inputs:{item_id:string;name:string;quantity:string;material_kind:string;track_stock:boolean;cost_source:string;upstream:Tree|null}[];
  where_used:{recipe_id:string;code:string;version:number;status:string}[]};

function Inputs({tree}:{tree:Tree}){
  return <ul>{tree.inputs.map(line=><li key={line.item_id}><Link href={`/items/${line.item_id}`}>{line.name}</Link> — {line.quantity} in item base units · {line.material_kind} · {line.track_stock?"consume prepared stock directly":"expand selected on-demand recipe"} · cost: {line.cost_source}
    {line.upstream?<details><summary>{line.upstream.code} v{line.upstream.version} — {line.upstream.formulation_role}</summary><Inputs tree={line.upstream}/></details>:null}</li>)}</ul>;
}

export function RecipeDependencyPanel({recipeId,locationId}:{recipeId:string;locationId:string}){
  const [tree,setTree]=useState<Tree|null>(null),[error,setError]=useState(""),[target,setTarget]=useState(""),[plan,setPlan]=useState<{existing_stock_used:{item_id:string;quantity:string}[];net_requirements:{item_id:string;quantity:string}[];unresolved:{item_id:string;reason:string;quantity:string}[]}|null>(null);
  useEffect(()=>{let current=true;setTree(null);setError("");api<Tree>(`/recipes/${recipeId}/dependencies?location_id=${encodeURIComponent(locationId)}`).then(value=>{if(current)setTree(value)}).catch(e=>{if(current)setError((e as Error).message)});return()=>{current=false}},[recipeId,locationId]);
  async function calculate(){setError("");try{setPlan(await api(`/recipes/${recipeId}/material-plan`,{method:"POST",body:JSON.stringify({location_id:locationId,target_output_quantity:target})}))}catch(e){setPlan(null);setError((e as Error).message)}}
  return <section className="card section-gap"><h2>Components, where used and production demand</h2>{error?<p role="alert">{error}</p>:null}{tree?<><p>{tree.code} v{tree.version} · {tree.formulation_role} · measured recipe yield {tree.yield_quantity}</p>{tree.release_blockers.length?<p>Release holds: {tree.release_blockers.join(" · ")}</p>:null}<Inputs tree={tree}/><h3>Used by</h3>{tree.where_used.length?tree.where_used.map(row=><p key={row.recipe_id}><Link href={`/production/recipes/${row.recipe_id}`}>{row.code} v{row.version}</Link> — {row.status}</p>):<p>No downstream recipe currently references this output.</p>}<h3>Allergen review</h3><p>Contains: {tree.allergens.contains.join(", ")||"not established"}. May contain: {tree.allergens.may_contain.join(", ")||"not established"}.</p><p>{tree.allergens.verified_complete?"Declarations have supporting supplier or batch evidence.":`${tree.allergens.unverified_item_ids.length} items need supplier or actual batch verification. Do not treat this recipe as allergen-free.`}</p></>:<p>Loading component relationships…</p>}<label>Target output in this recipe’s output base unit<input type="number" min="0.0001" step="0.0001" value={target} onChange={e=>setTarget(e.target.value)}/></label><button className="secondary" disabled={!target} onClick={()=>void calculate()}>Calculate production requirements</button><p>Uses the selected approved versions, existing component stock and active reservations. This does not reserve stock or place purchase orders.</p>{plan?<><h3>Existing stock used in the plan</h3>{plan.existing_stock_used.map(row=><p key={row.item_id}><Link href={`/items/${row.item_id}`}>Item</Link>: {row.quantity} base units</p>)}<h3>Remaining requirements</h3>{plan.net_requirements.length?plan.net_requirements.map(row=><p key={row.item_id}><Link href={`/items/${row.item_id}`}>Item</Link>: {row.quantity} base units</p>):<p>No additional leaf materials required for this target.</p>}{plan.unresolved.map((row,index)=><p key={index}>{row.quantity}: {row.reason}</p>)}</>:null}</section>;
}
