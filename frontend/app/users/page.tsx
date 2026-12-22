"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { AppShell } from "../../components/AppShell";
import { Can } from "../../components/SessionContext";
import { api } from "../../lib/api";

type CountUser={id:string;email:string;full_name:string;role:string;is_active:boolean;password_change_required?:boolean;location_ids:string[]};
type Location={id:string;name:string;code:string;is_active:boolean};

export default function CountUsersPage(){
  const [users,setUsers]=useState<CountUser[]>([]),[locations,setLocations]=useState<Location[]>([]);
  const [message,setMessage]=useState(""),[busy,setBusy]=useState(false);
  const [resetUser,setResetUser]=useState<CountUser|null>(null);
  const load=useCallback(async()=>{try{const [u,l]=await Promise.all([api<CountUser[]>("/users"),api<Location[]>("/locations")]);setUsers(u);setLocations(l.filter(row=>row.is_active))}catch(error){setMessage((error as Error).message)}},[]);
  useEffect(()=>{void load()},[load]);
  async function create(event:FormEvent<HTMLFormElement>){
    event.preventDefault();const form=event.currentTarget;const data=new FormData(form);setBusy(true);setMessage("");
    try{await api("/users",{method:"POST",body:JSON.stringify({email:data.get("email"),full_name:data.get("full_name"),password:data.get("password"),role:data.get("role"),location_ids:data.getAll("location_ids")})});form.reset();setMessage("Account created with access to the selected locations. Give the temporary password privately; they must choose their own at sign-in.");await load()}
    catch(error){setMessage((error as Error).message)}finally{setBusy(false)}
  }
  async function toggle(user:CountUser){setBusy(true);try{await api(`/users/${user.id}/access`,{method:"PATCH",body:JSON.stringify({is_active:!user.is_active})});await load()}catch(error){setMessage((error as Error).message)}finally{setBusy(false)}}
  async function reset(event:FormEvent<HTMLFormElement>){
    event.preventDefault();if(!resetUser)return;
    const data=new FormData(event.currentTarget);setBusy(true);setMessage("");
    try{await api(`/users/${resetUser.id}/temporary-password`,{method:"POST",body:JSON.stringify({password:data.get("password")})});setResetUser(null);setMessage("Temporary password issued. Existing sessions were revoked; give it privately to the staff member.");await load()}
    catch(error){setMessage((error as Error).message)}finally{setBusy(false)}
  }
  return <AppShell title="Count staff" description="Give each counter a personal account and choose an independent reviewer."><Can permission="users.*" fallback={<p>Only the owner can manage count accounts.</p>}>
    <p><Link href="/counts">Open inventory counts</Link> · <Link href="/settings/access-scopes">Review existing access scopes</Link></p>
    {message?<p role="status">{message}</p>:null}
    <section className="card"><h2>Add a staff account</h2><p>Use the person’s actual name and email. Counter accounts cannot see book quantities or costs. The owner can independently review their counts. Inventory manager access also permits stock and catalogue operations.</p>
      <form className="count-observation-form" onSubmit={event=>void create(event)}>
        <label>Staff name<input name="full_name" autoComplete="name" required maxLength={200}/></label>
        <label>Staff email<input name="email" type="email" autoComplete="email" required/></label>
        <label>Temporary password<input name="password" type="password" autoComplete="new-password" required minLength={12} maxLength={128}/></label>
        <label>Role<select name="role" defaultValue="counter"><option value="counter">Counter — blind counts only</option><option value="inventory_manager">Inventory manager — stock operations and independent review</option></select></label>
        <fieldset><legend>Actual locations this person may access</legend>{locations.map(location=><label key={location.id}><input type="checkbox" name="location_ids" value={location.id}/>{location.code} — {location.name}</label>)}{!locations.length?<p><Link href="/locations">Create an actual location first</Link>.</p>:null}</fieldset>
        <button className="primary" disabled={busy||!locations.length}>Create personal account</button>
      </form>
    </section>
    <section className="card section-gap"><h2>Existing accounts</h2><div className="table-wrap"><table><thead><tr><th>Staff member</th><th>Role</th><th>Access</th><th>Status</th><th>Action</th></tr></thead><tbody>{users.map(user=><tr key={user.id}><td>{user.full_name}<br/>{user.email}</td><td>{user.role}</td><td>{user.role==="owner"?"All locations":user.location_ids.map(id=>locations.find(row=>row.id===id)?.name??id).join(", ")||"Review access scopes"}</td><td>{user.is_active?"Active":"Disabled"}{user.password_change_required&&<><br/>Password change required</>}</td><td>{user.role!=="owner"?<><button className="secondary" disabled={busy} onClick={()=>void toggle(user)}>{user.is_active?"Disable access":"Enable access"}</button> <button className="secondary" disabled={busy} onClick={()=>setResetUser(user)}>Issue temporary password</button></>:"Owner"}</td></tr>)}</tbody></table></div></section>
    {resetUser&&<section className="card section-gap"><h2>Issue temporary password to {resetUser.full_name}</h2><p>This revokes existing sessions. At next sign-in they must choose a personal password.</p><form className="count-observation-form" onSubmit={event=>void reset(event)}><label>Temporary password<input name="password" type="password" autoComplete="new-password" required minLength={12} maxLength={128}/></label><button className="primary" disabled={busy}>Issue password</button><button type="button" className="secondary" onClick={()=>setResetUser(null)} disabled={busy}>Cancel</button></form></section>}
  </Can></AppShell>;
}
