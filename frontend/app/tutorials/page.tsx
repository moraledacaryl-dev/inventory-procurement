"use client";
import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { AppShell } from "../../components/AppShell";
import { useSession } from "../../components/SessionContext";
import { api } from "../../lib/api";
import styles from "./tutorials.module.css";

type Progress = { watched_seconds:number; percent:number; resume:number; completed_at:string|null; last_seen:string|null };
type Tutorial = { id:string;title:string;youtube_id:string;duration:number;active:boolean };
type Assigned = Tutorial & Progress;
type Overview = Tutorial & {staff:(Progress & {id:string;name:string})[]};
type Staff = {id:string;name:string;role:string};
type Player = {getCurrentTime:()=>number;getDuration:()=>number;getPlayerState:()=>number;getPlaybackRate:()=>number;seekTo:(n:number,allow:boolean)=>void;destroy:()=>void};
type YT = {Player:new(el:HTMLElement,options:unknown)=>Player};
const youtubeWindow = () => window as Window & {YT?:YT};
const clock = (seconds:number) => `${Math.floor(seconds/60)}:${String(seconds%60).padStart(2,"0")}`;
const stamp = (date:string|null) => date ? new Date(date).toLocaleString("en-PH",{timeZone:"Asia/Manila"}) : "—";
function Video({lesson,actor,onProgress,onClose}:{lesson:Assigned;actor:string;onProgress:(p:Progress)=>void;onClose:()=>void}){
  const host=useRef<HTMLDivElement>(null);
  const callback=useRef(onProgress);
  useEffect(()=>{callback.current=onProgress},[onProgress]);
  const [error,setError]=useState("");
  useEffect(()=>{
    const container=host.current;
    let player:Player|undefined, stopped=false, failed=false, inFlight=false, previous:number|null=null,lastTime=0,clockTimer:number|undefined,loadTimer:number|undefined,tries=0;
    const scriptId="youtube-iframe-api";
    function start(){
      if(stopped||!container)return;
      const yt=youtubeWindow().YT;
      if(!yt?.Player){if(++tries>60){setError("Video player could not load. Check the connection or browser blocking settings.");return;}loadTimer=window.setTimeout(start,250);return;}
      const iframe=document.createElement("iframe");
      iframe.src=`https://www.youtube-nocookie.com/embed/${lesson.youtube_id}?enablejsapi=1&playsinline=1&rel=0&origin=${encodeURIComponent(window.location.origin)}`;
      iframe.title=lesson.title;
      iframe.allow="accelerometer; autoplay; encrypted-media; gyroscope; picture-in-picture; fullscreen";
      iframe.allowFullscreen=true;
      container.appendChild(iframe);
      player=new yt.Player(iframe,{events:{
        onReady:()=>{if(lesson.resume>0&&!lesson.completed_at)player?.seekTo(lesson.resume,true);},
        onError:()=>{failed=true;previous=null;setError("This video cannot be played inside Inventory. Ask the owner to choose an embeddable video.");},
        onStateChange:(e:{data:number})=>{if(e.data===1){previous=null;void sample(false);}else if(e.data===0){void sample(true);}else previous=null;}
      }});
      clockTimer=window.setInterval(()=>void sample(false),2000);
    }
    async function sample(ended:boolean){
        if(stopped||failed||!player||inFlight||document.visibilityState!=="visible"||(!ended&&player.getPlayerState()!==1)){previous=null;return;}
        const duration=Math.round(player.getDuration()), position=Math.min(lesson.duration,Math.floor(player.getCurrentTime())),now=performance.now();
        if(!duration||!Number.isFinite(position))return;
        const delta=position-(previous??position),elapsed=(now-lastTime)/1000;
        // Observe contiguous playing intervals only. A seek/new tab establishes a fresh anchor.
        const contiguous=previous!==null&&elapsed<7&&delta>=0&&delta<=Math.max(1,elapsed*Math.min(2,player.getPlaybackRate())+0.4);
        const from=contiguous ? previous! : position;
        previous=position;lastTime=now;inFlight=true;
        try{const response=await api<Progress>(`/tutorials/${lesson.id}/progress`,{method:"POST",body:JSON.stringify({start:from,end:position,duration,actor_id:actor})});if(!stopped){setError("");callback.current(response);}}
        catch(e){if(!stopped){setError((e as Error).message+" Playback progress may not have saved.");previous=null;}}
        finally{inFlight=false;}
    }
    if(!document.getElementById(scriptId)&&!youtubeWindow().YT?.Player){
      const script=document.createElement("script");script.id=scriptId;script.src="https://www.youtube.com/iframe_api";script.async=true;document.head.appendChild(script);
    }
    start();
    return()=>{stopped=true;window.clearInterval(clockTimer);window.clearTimeout(loadTimer);player?.destroy();container?.replaceChildren();};
    // Restart only when opening a different video; progress refresh must not reload the player.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  },[lesson.id,actor]);
  return <section className={styles.player}><div className={styles.row}><h2>{lesson.title}</h2><button className="secondary" onClick={onClose}>Close video</button></div>
      <div className={styles.embed} ref={host}/>{error&&<p role="alert">{error}</p>}
      <p>Progress is recorded while this video plays here with the tab visible. Watching 95% marks this lesson complete. Skipping ahead does not count. Playback alone does not verify understanding.</p>
    </section>;
}
function TutorialCard({lesson,open}:{lesson:Assigned;open:()=>void}){
  return <article className={styles.card}>
    <span className={styles.eyebrow}>{lesson.completed_at?"✓ Complete":lesson.percent?"In progress":"New lesson"} · {clock(lesson.duration)}</span>
    <h2>{lesson.title}</h2><progress max={100} value={lesson.percent} aria-label="Watched percentage"/><small>{lesson.percent}% watched {lesson.completed_at?" · "+stamp(lesson.completed_at):""}</small>
    <button className="primary" onClick={open}>{lesson.completed_at?"Watch again":lesson.percent?"Resume":"Watch video"}</button>
  </article>;
}
function Workspace(){
  const {user,loading}=useSession();
  const owner=user?.role==="owner";
  const [lessons,setLessons]=useState<Assigned[]>([]),[overview,setOverview]=useState<Overview[]>([]),[staff,setStaff]=useState<Staff[]>([]),[selected,setSelected]=useState<string|null>(null),[add,setAdd]=useState(false),[message,setMessage]=useState(""),[busy,setBusy]=useState(false),[ready,setReady]=useState(false);
  const load=useCallback(async()=>{
    if(!user)return;
    try{setLessons(await api<Assigned[]>("/tutorials"));if(owner){const [o,s]=await Promise.all([api<Overview[]>("/tutorials/overview"),api<Staff[]>("/tutorials/staff")]);setOverview(o);setStaff(s)}setReady(true)}
    catch(e){setMessage((e as Error).message)}
  },[user,owner]);
  useEffect(()=>{void load()},[load]);
  async function publish(e:FormEvent<HTMLFormElement>){
    e.preventDefault();const form=e.currentTarget,d=new FormData(form);
    setBusy(true);setMessage("");
    try{await api("/tutorials",{method:"POST",body:JSON.stringify({title:d.get("title"),url:d.get("url"),duration:Number(d.get("minutes"))*60+Number(d.get("seconds")),user_ids:d.getAll("staff")})});setAdd(false);setMessage("Tutorial published to selected staff.");await load()}
    catch(e){setMessage((e as Error).message)}finally{setBusy(false)}
  }
  async function archive(id:string){
    setBusy(true);try{await api(`/tutorials/${id}/archive`,{method:"POST"});setMessage("Tutorial archived; previous progress retained.");await load()}catch(e){setMessage((e as Error).message)}finally{setBusy(false)}
  }
  const current=lessons.find(l=>l.id===selected);
  if(loading||!ready&&!message)return <p role="status">Loading tutorials…</p>;
  return <div className={styles.root}>
    {message&&<p role="status">{message}</p>}
    {owner&&<div className={styles.row}><div><span className={styles.eyebrow}>OWNER WORKSPACE</span><h2>Kitchen learning</h2></div><button className="primary" onClick={()=>setAdd(!add)}>{add?"Cancel":"+ Add tutorial"}</button></div>}
    {add&&owner&&<form className={styles.card} onSubmit={e=>void publish(e)}><h2>Publish a tutorial</h2>
      <label>Lesson title<input name="title" required maxLength={160}/></label>
      <label>YouTube video link<input name="url" required type="url" placeholder="https://www.youtube.com/watch?v=…"/></label>
      <fieldset><legend>Video length (shown on YouTube)</legend><div className={styles.row}><label>Minutes<input name="minutes" type="number" min={0} max={240} defaultValue={0} required/></label><label>Seconds<input name="seconds" type="number" min={0} max={59} defaultValue={0} required/></label></div></fieldset>
      <fieldset><legend>Assign to staff</legend><div className={styles.staff}>{staff.map(s=><label key={s.id}><input type="checkbox" name="staff" value={s.id}/>{s.name} <small>{s.role.replaceAll("_"," ")}</small></label>)}</div></fieldset>
      <button className="primary" disabled={busy}>{busy?"Publishing…":"Publish to selected staff"}</button>
    </form>}
    {(!owner||lessons.length>0)&&<div className={styles.row}><h2>My lessons</h2><span>{lessons.filter(l=>l.completed_at).length}/{lessons.length} complete</span></div>}
    {current&&<Video key={current.id} lesson={current} actor={user!.id} onProgress={p=>setLessons(list=>list.map(l=>l.id===current.id?{...l,...p}:l))} onClose={()=>{setSelected(null);void load()}}/>}
    <div className={styles.grid}>{lessons.map(l=><TutorialCard key={l.id} lesson={l} open={()=>setSelected(l.id)}/>)}</div>
    {!lessons.length&&!owner&&<p>No tutorials assigned to you yet.</p>}
    {owner&&<section className={styles.report}><div className={styles.row}><h2>Staff progress</h2><button className="secondary" onClick={()=>void load()}>Refresh</button></div>
      <p>Observed video playback, not proof of attention or skill. Shared logins cannot distinguish staff members.</p>
      {overview.map(t=><details className={styles.card} key={t.id}><summary>{t.title} · {t.staff.filter(s=>s.completed_at).length}/{t.staff.length} complete {t.active?"":"· Archived"}</summary>
        <table><thead><tr><th>Staff</th><th>Watched</th><th>Last seen</th><th>Completed</th></tr></thead><tbody>{t.staff.map(s=><tr key={s.id}><td>{s.name}</td><td>{s.percent}%</td><td>{stamp(s.last_seen)}</td><td>{stamp(s.completed_at)}</td></tr>)}</tbody></table>
        {t.active&&<button className="secondary" disabled={busy} onClick={()=>void archive(t.id)}>Archive tutorial</button>}
      </details>)}
      {!overview.length&&<p>Publish your first tutorial to see staff progress.</p>}
    </section>}
  </div>;
}
export default function Page(){return <AppShell title="Kitchen tutorials" description="Watch assigned YouTube lessons and track your progress."><Workspace/></AppShell>}
