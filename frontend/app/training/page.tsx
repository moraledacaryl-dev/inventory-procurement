"use client";

import Link from "next/link";
import IdentityDraft from "./IdentityDraft";
import RestartTraining from "./RestartTraining";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, logout } from "../../lib/api";
import {rememberTrainingAttempt, forgetTrainingAttempt} from "../../lib/training-session";
import { mastery, trainingEnabled, type TrainingCatalogue, type TrainingLesson, type TrainingProfile } from "../../lib/inventory-training";
import {trainingQuestions,trainingTerms} from "../../lib/training-reference";
import TrainingLessonLibrary from "./TrainingLessonLibrary";
import "./training.css";

export default function TrainingPage() {
  const [catalogue, setCatalogue] = useState<TrainingCatalogue | null>(null);
  const [profile, setProfile] = useState<TrainingProfile | null>(null);
  const [selected, setSelected] = useState<TrainingLesson | null>(null);
  const [pathId, setPathId] = useState("stockroom");
  const [name, setName] = useState("");
  const [search, setSearch] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [tab, setTab] = useState<"course" | "reference" | "simulations">("course");
  const lessonDialog = useRef<HTMLDialogElement>(null);
  useEffect(()=>{if(selected&&!lessonDialog.current?.open)lessonDialog.current?.showModal()},[selected]);
  const load = useCallback(async () => {
    if (!trainingEnabled) return;
    try {
      const result = await api<TrainingCatalogue>("/training/catalogue");
      if (result.environment !== "isolated-training") throw new Error("This server is not the training environment.");
      setCatalogue(result);
      const me = await api<TrainingProfile>("/training/me").catch(() => null);
      setProfile(me);
      if (me) { setName(me.learner.name); setPathId(me.learner.path_id||"role-"+me.learner.role); if (me.attempt) rememberTrainingAttempt(me.attempt.id); }
    } catch (exception) { setError((exception as Error).message); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  const activePath=catalogue?.paths.find(path=>path.id===(profile?.learner.path_id||pathId));
  const chosenPath=catalogue?.paths.find(path=>path.id===pathId);
  const role=profile?.learner.role||chosenPath?.role||"inventory_manager";
  const lessons = useMemo(() => catalogue?.lessons.filter(lesson => lesson.roles.includes(role) && (!activePath||activePath.lessons.includes(lesson.id)) && `${lesson.title} ${lesson.concept} ${lesson.rule}`.toLowerCase().includes(search.toLowerCase())) || [], [catalogue, activePath, role, search]);
  const assigned = catalogue?.lessons.filter(lesson => lesson.roles.includes(role)&&(!activePath||activePath.lessons.includes(lesson.id))) || [];
  const references=trainingQuestions.filter(row=>row.lessons.some(id=>assigned.some(lesson=>lesson.id===id))&&`${row.question} ${row.answer} ${row.checklist.join(" ")}`.toLowerCase().includes(search.trim().toLowerCase()));
  const terms=trainingTerms.filter(row=>`${row.term} ${row.meaning}`.toLowerCase().includes(search.trim().toLowerCase()));
  const completed = assigned.filter(lesson => mastery(profile?.history || [], lesson, profile?.learner.role || role).independent).length;
  const next = assigned.find(lesson => !mastery(profile?.history || [], lesson, profile?.learner.role || role).independent);

  async function enrol(targetPath=pathId) {
    setBusy(true); setError("");
    try { const path=catalogue?.paths.find(row=>row.id===targetPath);if(!path)throw new Error("Choose your assigned duty course.");await api("/training/enrol", {method:"POST", body:JSON.stringify({name, role:path.role,path_id:path.id})}); setSelected(null); await load(); }
    catch (exception) { setError((exception as Error).message); }
    finally { setBusy(false); }
  }
  async function start(lesson: TrainingLesson, mode: string) {
    setBusy(true); setError("");
    try {
      const result = await api<{attempt_id:string;lesson:TrainingLesson}>("/training/start", {method:"POST", body:JSON.stringify({lesson_id:lesson.id, mode})});
      rememberTrainingAttempt(result.attempt_id);
      window.location.assign(result.lesson.route);
    } catch (exception) { setError((exception as Error).message); setBusy(false); }
  }
  if (!trainingEnabled) return <main className="inventory-training"><h1>Open Inventory Training</h1><p>Use your resort&apos;s Inventory Training link.</p><Link href="/">Return home</Link></main>;
  return <main className="inventory-training">
    <header className="training-masthead"><Link href="/training" className="training-brand">Hidden Oasis <span>Inventory training</span></Link><span className="training-environment">TRAINING ONLY</span></header>
    {error && <div className="training-error" role="alert"><p>{error}</p><button onClick={()=>void load()}>Try again</button></div>}
    {!catalogue && !error && <p role="status">Preparing your training…</p>}
    {catalogue && !profile && <section className="training-welcome">
      <h1>Inventory training</h1>
      <p>Practise your assigned tasks. Practice records do not change live stock.</p>
      <form onSubmit={event=>{event.preventDefault();void enrol()}} className="training-enrol">
        <label>Your name<input autoComplete="given-name" required maxLength={80} value={name} onChange={event=>setName(event.target.value)}/></label>
        <label>Your training responsibilities<select value={pathId} onChange={event=>setPathId(event.target.value)}>{catalogue.paths.map(path=><option key={path.id} value={path.id}>{path.title}</option>)}</select></label><p>{chosenPath?.description}</p>
        <p>Choose the work assigned by your supervisor.</p>
        <button className="training-primary" disabled={busy}>{busy?"Preparing…":"Start training"}</button>
      </form>
    </section>}
    {catalogue && profile && <>
      <section className="training-overview"><div><p className="training-eyebrow">{activePath?.title||catalogue.roles[profile.learner.role]}</p><h1>Welcome back, {profile.learner.name}.</h1><p>Continue your next task below.</p></div><div className="training-progress"><strong>{completed} / {assigned.length}</strong><span>skills demonstrated independently</span><progress aria-label="Training progress" value={completed} max={Math.max(1,assigned.length)}/></div></section>
      {process.env.NEXT_PUBLIC_INVENTORY_IDENTITY_DRAFT==="1" && (
        role==="owner" ? <IdentityDraft role={role} key={profile.learner.id}/> :
        <aside>{[
          ["request-purchase","Check stock and incoming orders. Request only what is missing."],
          ["quantity-discrepancy","Count what arrived. Record damaged items separately as rejected."],
          ["issue-kitchen","Record the amount actually taken for use. Check the unit and location."]
        ].map(([id,tip])=>{
          const task=assigned.find(row=>row.id===id);
          return task && <p key={id}>{tip} <button className="training-lesson-title" onClick={()=>setSelected(task)}>{task.title}</button></p>;
        })}</aside>
      )}
      <section className="training-next"><div><span>Your next step</span><h2>{profile.attempt?.status==="active"?profile.lesson?.title:next?.title||"Review your training"}</h2><p>{profile.attempt?.status==="active"?"Your saved practice is ready to continue.":"Read the task, then start practising."}</p></div>{profile.attempt?.status==="active"&&profile.lesson?<Link className="training-primary" href={profile.lesson.route}>Continue practice →</Link>:next?<button className="training-primary" onClick={()=>setSelected(next)}>Continue training →</button>:<Link className="training-primary" href="/training/assessments">Open final checks →</Link>}</section>
      <p className="training-final-link"><Link href="/training/assessments">Module and duty-course final checks →</Link></p>
      <nav className="training-tabs" aria-label="Training library"><button aria-current={tab==="course"?"page":undefined} onClick={()=>setTab("course")}>Your course</button><button aria-current={tab==="reference"?"page":undefined} onClick={()=>setTab("reference")}>Quick reference</button><button aria-current={tab==="simulations"?"page":undefined} onClick={()=>setTab("simulations")}>Resort simulations</button></nav>
      {tab!=="simulations"&&<label className="training-search">Find a lesson or situation<input type="search" placeholder="Try partial delivery, count, waste…" value={search} onChange={event=>setSearch(event.target.value)}/></label>}
      {tab==="reference"&&<section className="training-reference" aria-label="Practical reference">
        {references.length>0&&<><h2>Common questions and checks</h2><p>Find a quick answer or repeat a lesson.</p>{references.map(row=><details key={row.question}><summary>{row.question}</summary><p>{row.answer}</p><ol>{row.checklist.map(line=><li key={line}>{line}</li>)}</ol><div className="training-course-choices">{assigned.filter(lesson=>row.lessons.includes(lesson.id)).map(lesson=><button key={lesson.id} onClick={()=>setSelected(lesson)}>Review {lesson.title}</button>)}</div></details>)}</>}
        {terms.length>0&&<details><summary>Words used in Inventory</summary><dl>{terms.map(row=><div key={row.term}><dt>{row.term}</dt><dd>{row.meaning}</dd></div>)}</dl></details>}
      </section>}
      {tab==="simulations"?<div className="training-simulations">{catalogue.capstones.map(capstone=><section key={capstone.id}><h2>{capstone.title}</h2><p>{capstone.linked?"Complete a workday scenario. Some colleague actions are provided for the exercise.":"Practise each task in this workday scenario."}</p><ol>{capstone.lessons.map(id=>{const lesson=catalogue.lessons.find(row=>row.id===id)!;const allowed=lesson.roles.includes(profile.learner.role);return <li key={id}>{allowed?<button onClick={()=>setSelected(lesson)}>{lesson.title}</button>:<span>{lesson.title} · another role</span>}</li>})}</ol></section>)}</div>:<TrainingLessonLibrary assigned={assigned} lessons={lessons} profile={profile} onSelect={setSelected} reference={tab === "reference"}/>}
      <details className="training-change"><summary>Practise another training path</summary><p>Your previous attempts stay in your history. The current practice closes when you change paths.</p><label>Responsibilities<select value={pathId} onChange={event=>setPathId(event.target.value)}>{catalogue.paths.map(path=><option key={path.id} value={path.id}>{path.title}</option>)}</select></label><p>{chosenPath?.description}</p><button disabled={busy} onClick={()=>void enrol()}>Use this training path</button></details>
      {profile.assignments.length>1&&<section className="training-change"><h2>Your duty courses</h2><p>Your shared skills and earlier course results stay in your history.</p><div className="training-course-choices">{profile.assignments.map(assignment=>{const path=catalogue.paths.find(row=>row.id===assignment.path_id);if(!path)return null;const completed=catalogue.lessons.filter(lesson=>path.lessons.includes(lesson.id)&&mastery(profile.history,lesson,path.role).independent).length;return <button key={path.id} disabled={busy||path.id===profile.learner.path_id} onClick={()=>void enrol(path.id)}>{path.title} · {completed}/{path.lessons.length}</button>})}</div></section>}
      <footer className="training-footer"><RestartTraining name={profile.learner.name} onRestart={async () => { await api("/training/restart", {method:"POST", body:JSON.stringify({confirmation:"RESTART"})}); forgetTrainingAttempt(); try { localStorage.removeItem("inventory-training-attempt"); } catch {} }}/><button disabled={busy} onClick={()=>{setBusy(true);void logout().catch(exception=>{setError((exception as Error).message);setBusy(false)})}}>Sign out for another employee</button></footer>
    </>}
    {selected&&profile&&<dialog ref={lessonDialog} onCancel={()=>setSelected(null)} className="training-lesson" aria-label="Lesson overview"><button className="training-back" onClick={()=>setSelected(null)}>← Back to your course</button><p className="training-eyebrow">Module {selected.module}</p><h2>{selected.title}</h2><h3>Your task</h3><p>{selected.situation}</p><p className="training-rule">{selected.rule}</p><details className="training-example"><summary>Example and tips</summary><p>{selected.concept}</p><p>{selected.example}</p></details>
      <div className="training-levels">{(["guided","assisted","independent"] as const).map((mode,index)=>{const status=mastery(profile.history,selected,profile.learner.role);const disabled=busy||(mode==="assisted"&&!status.guided)||(mode==="independent"&&(!status.guided||!status.assisted));return <div key={mode}><strong>{index+1}. {mode==="guided"?"Guided practice":mode==="assisted"?"Try with help available":"Independent assessment"}</strong><p>{mode==="guided"?"Follow one highlighted action at a time.":mode==="assisted"?"Use the situation; request a hint if needed.":"A different task, without step-by-step guidance."}</p><button className={mode==="guided"?"training-primary":""} disabled={disabled} onClick={()=>void start(selected,mode)}>{status[mode]?"Repeat":"Start"} {mode} practice</button></div>})}</div>
      <details><summary>Workflow reference</summary><p>{selected.rule}</p><ul>{selected.steps.map((step,index)=><li key={index}>{step.instruction}</li>)}</ul></details>
    </dialog>}
  </main>;
}
