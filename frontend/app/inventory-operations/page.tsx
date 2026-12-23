"use client";

import { LotTransferForm } from "../../components/LotTransferForm";
import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { AppShell } from "../../components/AppShell";
import { Can, useSession } from "../../components/SessionContext";
import { DataTable } from "../../components/DataTable";
import { ErrorState, LoadingState } from "../../components/AsyncState";
import { FeedbackBanner } from "../../components/FeedbackBanner";
import { FormField, FormSection } from "../../components/FormField";
import { InventoryControlPanel } from "../../components/InventoryControlPanel";
import { StatusBadge } from "../../components/StatusBadge";
import { api, ApiError } from "../../lib/api";
import { formatDate, formatMoney, formatQuantity } from "../../lib/formatters";

type Item={id:string;sku:string;name:string};
type Location={id:string;code:string;name:string;is_active:boolean};
type Supplier={id:string;code:string;name:string};
type Lot={id:string;item_id:string;lot_number:string;expiry_date:string|null;status:string};
type Availability={item_id:string;location_id:string;physical_quantity:string;reserved_quantity:string;available_quantity:string};
type Expiry={lot_id:string;item_id:string;lot_number:string;location_id:string;quantity:string;expiry_date:string;days_to_expiry:number;status:string};
type Valuation={item_id:string;location_id:string;quantity:string;average_cost:string;inventory_value:string};
type Feedback={tone:"success"|"error"|"warning"|"info";title:string;message?:string}|null;

type PendingLot={fingerprint:string;key:string};
const readPending=(key:string):PendingLot|null=>{
  const raw=window.localStorage.getItem(key);if(!raw)return null;
  const parsed=JSON.parse(raw);
  if(typeof parsed?.fingerprint!=="string"||! /^[a-f0-9]{64}$/.test(parsed.fingerprint)||typeof parsed?.key!=="string"||! /^[a-f0-9-]{36}$/.test(parsed.key))throw new Error("Saved recovery reference cannot be read. Ask the owner to reconcile it before sending another movement.");
  return parsed;
};

export default function Page(){
  return <AppShell title="Inventory Operations" description="Transfers, adjustments, waste, and expiry."><InventoryOperationsContent/></AppShell>;
}

function InventoryOperationsContent(){
  const {can,user,loading:sessionLoading}=useSession();
  const[items,setItems]=useState<Item[]>([]);
  const[locations,setLocations]=useState<Location[]>([]);
  const[suppliers,setSuppliers]=useState<Supplier[]>([]);
  const[lots,setLots]=useState<Lot[]>([]);
  const[availability,setAvailability]=useState<Availability[]>([]);
  const[expiry,setExpiry]=useState<Expiry[]>([]);
  const[valuation,setValuation]=useState<Valuation[]>([]);
  const[loading,setLoading]=useState(true);
  const[error,setError]=useState("");
  const[busy,setBusy]=useState(false);
  const inFlight=useRef(false);
  const lotSubmitting=useRef(false);
  const [preparingLot,setPreparingLot]=useState(false);
  const [pendingReference,setPendingReference]=useState(false);
  const [recoveryStorageUnavailable,setRecoveryStorageUnavailable]=useState(false);
  const [feedbackTarget,setFeedbackTarget]=useState<"lot"|"movement"|"reserve"|null>(null);
  const storageKey=can("inventory.*")&&user?.id ? `hidden-oasis:inventory:pending-lot:v1:${user.id}` : null;
  useEffect(()=>{
    if(!storageKey)return;
    const sync=()=>{try{setPendingReference(Boolean(readPending(storageKey)));setRecoveryStorageUnavailable(false)}catch{setRecoveryStorageUnavailable(true)}};
    sync();window.addEventListener("storage",sync);return()=>window.removeEventListener("storage",sync);
  },[storageKey]);
  const[feedback,setFeedback]=useState<Feedback>(null);
  const[optionalFailures,setOptionalFailures]=useState<string[]>([]);
  const[expiryAvailable,setExpiryAvailable]=useState(false);
  const[valuationAvailable,setValuationAvailable]=useState(false);

  const load=useCallback(async()=>{
    if(sessionLoading)return;
    setLoading(true);setError("");setOptionalFailures([]);
    try{
      // Core stock data must load; role-restricted supplements are independent.
      const[i,l,lot,a]=await Promise.all([
        api<Item[]>("/items"),api<Location[]>("/locations"),
        api<Lot[]>("/lots"),api<Availability[]>("/availability"),
      ]);
      setItems(i);setLocations(l.filter(row=>row.is_active));setLots(lot);setAvailability(a);
      const[s,e,v]=await Promise.allSettled([
        can("suppliers.read")?api<Supplier[]>("/suppliers"):Promise.resolve([] as Supplier[]),
        can("reports.read")?api<Expiry[]>("/reports/expiry?days=60"):Promise.resolve([] as Expiry[]),
        can("reports.read")?api<Valuation[]>("/reports/valuation"):Promise.resolve([] as Valuation[]),
      ]);
      setSuppliers(s.status==="fulfilled"?s.value:[]);
      setExpiry(e.status==="fulfilled"?e.value:[]);
      setValuation(v.status==="fulfilled"?v.value:[]);
      setExpiryAvailable(can("reports.read")&&e.status==="fulfilled");
      setValuationAvailable(can("reports.read")&&v.status==="fulfilled");
      setOptionalFailures([
        ...(s.status==="rejected"?["Suppliers"]:[]),
        ...(e.status==="rejected"?["Expiry report"]:[]),
        ...(v.status==="rejected"?["Valuation report"]:[]),
      ]);
    }catch(exception){setError((exception as Error).message)}
    finally{setLoading(false)}
  },[can,sessionLoading]);
  useEffect(()=>{void load()},[load]);

  const itemName=(id:string)=>items.find(row=>row.id===id)?.sku||id;
  const locationName=(id:string)=>locations.find(row=>row.id===id)?.code||id;

  async function run(action:()=>Promise<unknown>,title:string,message?:string,onFailure?:(error:unknown)=>string){
    if(inFlight.current)return false;
    inFlight.current=true;setBusy(true);setFeedback(null);
    try{await action();setFeedback({tone:"success",title,message});await load();return true}
    catch(exception){const error=(exception as Error).message;setFeedback({tone:"error",title:"Action could not be confirmed",message:onFailure?onFailure(exception):error});return false}
    finally{inFlight.current=false;setBusy(false)}
  }
  function formFailure(exception:unknown){
    const message=(exception as Error).message;
    return exception instanceof ApiError && exception.status>=400 && exception.status<500
      ? message+" Your entries are still here. Correct the issue and retry."
      : message+" The result may be unconfirmed. Your entries are still here; check existing records before retrying.";
  }
  async function createLot(event:FormEvent<HTMLFormElement>){event.preventDefault();if(inFlight.current||lotSubmitting.current)return;setFeedbackTarget("lot");const form=event.currentTarget,data=new FormData(form);if(await run(()=>api("/lots",{method:"POST",body:JSON.stringify({item_id:data.get("item"),lot_number:data.get("lot_number"),manufactured_date:data.get("manufactured_date")||null,expiry_date:data.get("expiry_date")||null,supplier_id:data.get("supplier")||null})}),"Lot created","The lot is available for traceable stock transactions.",formFailure))form.reset()}
  async function recoverPosted(key:string,pending:PendingLot){
    const result=await api<{status:"posted"|"unconfirmed";document_number?:string}>(`/lot-transactions/${encodeURIComponent(pending.key)}/recovery`);
    if(result.status!=="posted")return false;
    if(readPending(key)?.key!==pending.key)throw new Error("Recovery reference changed; check the stock ledger.");
    window.localStorage.removeItem(key);setPendingReference(false);
    setFeedback({tone:"success",title:"Previous transaction confirmed",message:`Stock document ${result.document_number||"confirmed"}. No additional movement was sent.`});
    await load();return true;
  }
  async function verifyPrevious(){
    if(!storageKey||inFlight.current||lotSubmitting.current)return;
    lotSubmitting.current=true;setPreparingLot(true);setFeedbackTarget("movement");setFeedback(null);
    try{
      if(!navigator.locks)throw new Error("Open Inventory in an updated browser to safely recover the transaction.");
      await navigator.locks.request(storageKey,async()=>{
        const pending=readPending(storageKey);
        if(!pending){setPendingReference(false);setFeedback({tone:"info",title:"No unresolved transaction on this account"});return;}
        if(!await recoverPosted(storageKey,pending))setFeedback({tone:"warning",title:"Previous transaction is not confirmed yet",message:"No matching posted lot document was verified. Re-enter the original details and retry the same reference or ask the owner to reconcile the ledger. Do not start another movement in its place."});
      });
    }catch(exception){setFeedback({tone:"error",title:"Previous transaction could not be verified",message:(exception as Error).message+" The original reference is retained."});}
    finally{lotSubmitting.current=false;setPreparingLot(false)}
  }
  async function postLotTransaction(event:FormEvent<HTMLFormElement>){
    event.preventDefault();if(inFlight.current||lotSubmitting.current||!storageKey)return;
    lotSubmitting.current=true;setPreparingLot(true);setFeedbackTarget("movement");setFeedback(null);
    const form=event.currentTarget,data=new FormData(form),payload=JSON.stringify({lot_id:data.get("lot"),location_id:data.get("location"),quantity:Number(data.get("quantity")),unit_cost:Number(data.get("unit_cost")||0),transaction_type:data.get("type"),reason:data.get("reason")||null});
    try{
      const digest=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(payload));
      const fingerprint=Array.from(new Uint8Array(digest),value=>value.toString(16).padStart(2,"0")).join("");
      const submit=async()=>{
        const existing=readPending(storageKey);
        if(existing && await recoverPosted(storageKey,existing)){if(existing.fingerprint===fingerprint)form.reset();return;}
        if(existing && existing.fingerprint!==fingerprint){setPendingReference(true);setFeedback({tone:"warning",title:"Confirm the previous transaction first",message:"An earlier receipt or issue may have posted. Re-enter the original details and retry to confirm it, or ask the owner to reconcile the ledger."});return;}
        const pending=existing||{fingerprint,key:crypto.randomUUID()};
        // Only a hash and request UUID are persisted, scoped to the signed-in actor.
        // No quantity, cost, notes, credentials or raw form values are written.
        window.localStorage.setItem(storageKey,JSON.stringify(pending));
        if(readPending(storageKey)?.key!==pending.key)throw new Error("Another tab changed this recovery reference. Retry after checking the ledger.");
        setPendingReference(true);
        const clearPending=()=>{if(readPending(storageKey)?.key!==pending.key)throw new Error("Recovery reference changed; check the stock ledger.");window.localStorage.removeItem(storageKey);setPendingReference(false)};
        if(await run(()=>api("/lot-transactions",{method:"POST",body:JSON.stringify({...JSON.parse(payload),idempotency_key:pending.key})}),"Lot transaction posted","The lot balance and stock ledger were updated together.",exception=>{
          // Endpoint 422 validations occur before posting; only a brand new
          // reference can be safely cleared on 422. A previous uncertain write
          // could already have posted, even if today's replay returns 422/409/401.
          if(!existing&&exception instanceof ApiError&&exception.status===422){try{clearPending();return formFailure(exception)}catch{/* Keep unresolved. */}}
          return (exception as Error).message+" The result is unconfirmed. Keep or re-enter the original details and retry; the saved transaction reference prevents duplicate posting even after reopening this page. For a conflict, ask the owner to reconcile the stock ledger.";
        })){clearPending();form.reset()}
      };
      // Web Locks serialize preparation and posting across same-actor tabs when
      // supported. The durable reference remains through navigation/reloads.
      if(!navigator.locks)throw new Error("This browser cannot safely coordinate transaction recovery. Open Inventory in an updated browser before posting a lot movement.");
      await navigator.locks.request(storageKey,submit);
    }catch(exception){setFeedback({tone:"error",title:"Transaction recovery needs attention",message:(exception as Error).message+" Keep the original details and check the stock ledger before trying again."});}
    finally{lotSubmitting.current=false;setPreparingLot(false)}
  }

  async function reserve(event:FormEvent<HTMLFormElement>){event.preventDefault();if(inFlight.current||lotSubmitting.current)return;setFeedbackTarget("reserve");const form=event.currentTarget,data=new FormData(form);if(await run(()=>api("/reservations",{method:"POST",body:JSON.stringify({item_id:data.get("item"),location_id:data.get("location"),quantity:Number(data.get("quantity")),reference_type:data.get("reference_type"),reference_id:data.get("reference_id")})}),"Stock reserved","Available quantity now excludes the reservation.",formFailure))form.reset()}


  if(error)return <ErrorState title="Inventory operations unavailable" message={error} onRetry={()=>void load()}/>;
  if((loading||sessionLoading)&&!items.length)return <LoadingState title="Loading inventory controls" rows={6}/>;

  const availableTotal=availability.reduce((sum,row)=>sum+Number(row.available_quantity),0);
  const reservedTotal=availability.reduce((sum,row)=>sum+Number(row.reserved_quantity),0);
  const inventoryValue=valuation.reduce((sum,row)=>sum+Number(row.inventory_value),0);

  return <>
    <section className="operations-metrics"><div><span>Available stock</span><strong>{formatQuantity(availableTotal)}</strong><small>Physical less active reservations</small></div><div><span>Reserved stock</span><strong>{formatQuantity(reservedTotal)}</strong><small>Committed to active references</small></div><div><span>Near expiry</span><strong>{expiryAvailable?expiry.length:"—"}</strong><small>{expiryAvailable?"Lots expiring within 60 days":"Reporting unavailable"}</small></div><div><span>Inventory value</span><strong>{valuationAvailable?formatMoney(inventoryValue):"—"}</strong><small>{valuationAvailable?"Weighted-average valuation":"Reporting unavailable"}</small></div></section>

    {optionalFailures.length?<FeedbackBanner tone="warning" title="Supplementary information unavailable" message={optionalFailures.join(", ")}/>:null}

    <Can permission="inventory.*"><LotTransferForm lots={lots} locations={locations} onSaved={load}/></Can>
    <InventoryControlPanel items={items} locations={locations} lots={lots} onChanged={load}/>

    <section className="traceability-grid section-gap">
      <Can permission="inventory.*"><details className="card workflow-disclosure"><summary><div><h2>Create traceable lot</h2><p className="section-copy">Track an item by batch and expiry date.</p></div><span className="disclosure-mark" aria-hidden="true">+</span></summary><div className="workflow-disclosure-body"><form onSubmit={createLot}><FormSection title="Lot identity"><FormField label="Item" name="lot-item" required><select name="item" required defaultValue=""><option value="">Select item</option>{items.map(row=><option key={row.id} value={row.id}>{row.sku} — {row.name}</option>)}</select></FormField><FormField label="Lot number" name="lot-number" required><input name="lot_number" required/></FormField><FormField label="Manufactured date" name="lot-manufactured" optional><input name="manufactured_date" type="date"/></FormField><FormField label="Expiry date" name="lot-expiry" optional><input name="expiry_date" type="date"/></FormField><FormField label="Supplier" name="lot-supplier" optional><select name="supplier" defaultValue=""><option value="">No supplier</option>{suppliers.map(row=><option key={row.id} value={row.id}>{row.code} — {row.name}</option>)}</select></FormField></FormSection><div className="form-actions"><button className="primary" disabled={busy||preparingLot}>Create lot</button></div>{feedbackTarget==="lot"&&feedback?<FeedbackBanner tone={feedback.tone} title={feedback.title} message={feedback.message}/>:null}</form></div></details></Can>

      <Can permission="inventory.*"><details className="card workflow-disclosure"><summary><div><h2>Post lot receipt or issue</h2><p className="section-copy">Receive or issue a tracked lot. Use Waste and spoilage for write-offs.</p></div><span className="disclosure-mark" aria-hidden="true">+</span></summary><div className="workflow-disclosure-body"><form onSubmit={postLotTransaction}><FormSection title="Lot transaction"><FormField label="Lot" name="lot-transaction-lot" required><select name="lot" required defaultValue=""><option value="">Select lot</option>{lots.filter(row=>["active","quarantine"].includes(row.status)).map(row=><option key={row.id} value={row.id}>{itemName(row.item_id)} — {row.lot_number}</option>)}</select></FormField><FormField label="Location" name="lot-transaction-location" required><select name="location" required defaultValue=""><option value="">Select location</option>{locations.map(row=><option key={row.id} value={row.id}>{row.code} — {row.name}</option>)}</select></FormField><FormField label="Type" name="lot-transaction-type" required><select name="type" defaultValue="receipt"><option value="receipt">Receipt</option><option value="issue">Issue</option></select></FormField><FormField label="Quantity" name="lot-transaction-quantity" required><input name="quantity" type="number" min="0.0001" step="0.0001" required/></FormField><FormField label="Unit cost" name="lot-transaction-cost" optional><input name="unit_cost" type="number" min="0" step="0.0001"/></FormField><FormField label="Reason" name="lot-transaction-reason" optional><input name="reason"/></FormField></FormSection><div className="form-actions"><button className="primary" disabled={busy||preparingLot||recoveryStorageUnavailable}>Post lot transaction</button></div>{pendingReference && <div>{!feedback && <FeedbackBanner tone="warning" title="Previous transaction needs confirmation" message="Check whether it posted, or re-enter the original details to retry the same reference."/>}<button type="button" className="secondary" disabled={busy||preparingLot||recoveryStorageUnavailable} onClick={()=>void verifyPrevious()}>Check previous transaction</button></div>}{recoveryStorageUnavailable && <FeedbackBanner tone="error" title="Transaction recovery unavailable" message="Ask the owner to review browser storage and reconcile the stock ledger before posting."/>}{feedbackTarget==="movement"&&feedback?<FeedbackBanner tone={feedback.tone} title={feedback.title} message={feedback.message}/>:null}</form></div></details></Can>

      <Can permission="inventory.*"><details className="card workflow-disclosure"><summary><div><h2>Reserve stock</h2><p className="section-copy">Set stock aside for a production batch, event, or request.</p></div><span className="disclosure-mark" aria-hidden="true">+</span></summary><div className="workflow-disclosure-body"><form onSubmit={reserve}><FormSection title="Reservation details"><FormField label="Item" name="reservation-item" required><select name="item" required defaultValue=""><option value="">Select item</option>{items.map(row=><option key={row.id} value={row.id}>{row.sku} — {row.name}</option>)}</select></FormField><FormField label="Location" name="reservation-location" required><select name="location" required defaultValue=""><option value="">Select location</option>{locations.map(row=><option key={row.id} value={row.id}>{row.code} — {row.name}</option>)}</select></FormField><FormField label="Quantity" name="reservation-quantity" required><input name="quantity" type="number" min="0.0001" step="0.0001" required/></FormField><FormField label="Reference type" name="reservation-reference-type" required><input name="reference_type" placeholder="Production batch, event, request" required/></FormField><FormField label="Reference ID" name="reservation-reference-id" required><input name="reference_id" required/></FormField></FormSection><div className="form-actions"><button className="primary" disabled={busy||preparingLot}>Reserve stock</button></div>{feedbackTarget==="reserve"&&feedback?<FeedbackBanner tone={feedback.tone} title={feedback.title} message={feedback.message}/>:null}</form></div></details></Can>
    </section>

    <section className="card section-gap"><div className="topline"><div><h2>Availability</h2><p>Physical quantity less active reservations by item and location.</p></div></div><DataTable columns={["Item","Location","Physical","Reserved","Available"]} rows={availability.map(row=>[itemName(row.item_id),locationName(row.location_id),formatQuantity(row.physical_quantity),formatQuantity(row.reserved_quantity),<span className={Number(row.available_quantity)<0?"negative":""} key={`${row.item_id}:${row.location_id}`}>{formatQuantity(row.available_quantity)}</span>])} rowIds={availability.map(row=>`${row.item_id}:${row.location_id}`)} searchPlaceholder="Search availability" exportFileName="hidden-oasis-availability" emptyTitle="No availability records" emptyMessage="Stock balances will appear after the first posted transaction."/></section>

    {can("reports.read")?<section className="card section-gap"><div className="topline"><div><h2>Expiry queue</h2><p>Positive lot balances expiring within 60 days.</p></div></div><DataTable columns={["Lot","Item","Location","Quantity","Expiry","Days","Status"]} rows={expiry.map(row=>[row.lot_number,itemName(row.item_id),locationName(row.location_id),formatQuantity(row.quantity),formatDate(row.expiry_date),row.days_to_expiry,<StatusBadge key={`${row.lot_id}-status`} status={row.status}/>])} rowIds={expiry.map(row=>`${row.lot_id}:${row.location_id}`)} searchPlaceholder="Search expiry queue" exportFileName="hidden-oasis-expiry-queue" emptyTitle="No near-expiry stock" emptyMessage="No positive lot balances expire within the next 60 days."/></section>:null}
  </>;
}
