"use client";
import { FormEvent,useEffect,useState } from "react";
import { api, logout } from "../../lib/api";
import { rememberOfflineActor } from "../../lib/offlineCounts";

type User={id:string;full_name:string;role:string;password_change_required:boolean;offline_valid_until:number};
function safeNext(){const dest=new URLSearchParams(window.location.search).get("next");if(!dest||!dest.startsWith("/")||dest.startsWith("//")||/[\\\s]/.test(dest))return null;try{const parsed=new URL(dest,location.origin);return parsed.origin===location.origin&&!/^\/(login|change-password|api)(\/|$)/.test(parsed.pathname)?parsed.pathname+parsed.search:null}catch{return null}}

export default function ChangePassword(){
 const [user,setUser]=useState<User|null>(null),[error,setError]=useState(""),[busy,setBusy]=useState(false);
 useEffect(()=>{void (async()=>{try{const current=await api<User>("/auth/me");if(current.password_change_required)await rememberOfflineActor(null).catch(()=>undefined);setUser(current)}catch(e){setError((e as Error).message)}})()},[]);
 async function save(e:FormEvent<HTMLFormElement>){
  e.preventDefault();const data=new FormData(e.currentTarget);
  if(data.get("new_password")!==data.get("confirmation")){setError("The new passwords do not match.");return}
  setBusy(true);setError("");
  try{const response=await api<{user:User}>("/auth/change-password",{method:"POST",body:JSON.stringify({current_password:data.get("current_password"),new_password:data.get("new_password")})});
  const verified=await api<User>("/auth/me");if(verified.id!==response.user.id||verified.password_change_required)throw new Error("Password saved, but sign-in could not be verified. Sign in again with the new password.");
  await rememberOfflineActor({id:verified.id,label:verified.full_name,validUntil:verified.offline_valid_until}).catch(()=>undefined);
  const requested=safeNext();
  window.location.replace(verified.role==="counter"&&(!requested||requested==="/dashboard")?"/counts":requested||"/dashboard");
  }catch(e){setError((e as Error).message)}finally{setBusy(false)}
 }
 return <main className="login"><section className="login-visual"><div className="login-brand"><div className="brand-mark">HO</div><div><div className="brand-name">Hidden Oasis</div><div className="brand-subtitle">Inventory</div></div></div><div className="login-copy"><h1>Make this account yours.</h1><p>Your new password belongs only to you.</p></div></section>
 <section className="login-panel"><div className="login-card"><div className="eyebrow">SECURE ACCESS</div><h2>Choose your password</h2><p>{user?.password_change_required?"Your work account has a temporary password. Set a personal password to continue.":"Change your account password."}</p>
 {user&&<form onSubmit={save}><label className="field">{user.password_change_required?"Temporary password":"Current password"}<input name="current_password" type="password" autoComplete="current-password" required maxLength={128}/></label><label className="field">New password<input name="new_password" type="password" autoComplete="new-password" required minLength={12} maxLength={128}/></label><label className="field">Confirm new password<input name="confirmation" type="password" autoComplete="new-password" required minLength={12} maxLength={128}/></label><p>Use at least 12 characters. Do not reuse your temporary password.</p><button className="primary" disabled={busy}>{busy?"Saving…":"Save password & continue"}</button></form>}
 {!user&&!error&&<p role="status">Checking your account…</p>}{error&&<div role="alert" className="notice">{error}</div>}<button className="secondary" disabled={busy} onClick={()=>void logout().catch(e=>setError((e as Error).message))}>Sign out</button></div></section></main>
}
