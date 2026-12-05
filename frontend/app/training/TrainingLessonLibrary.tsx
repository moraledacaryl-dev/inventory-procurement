"use client";
import Link from "next/link";
import { useState } from "react";
import { mastery } from "../../lib/inventory-training";
import type { TrainingLesson, TrainingProfile } from "../../lib/inventory-training";

const GROUP_NAMES = {'A': 'Stock fundamentals', 'B': 'Find your work', 'C': 'Items and units', 'D': 'Balances and history', 'E': 'Issue supplies', 'F': 'Transfers and reservations', 'G': 'Stock counts', 'H': 'Corrections and waste', 'I': 'Suppliers', 'J': 'Purchase requests', 'K': 'Quotations and approval', 'L': 'Purchase orders', 'M': 'Receive deliveries', 'N': 'Supplier returns', 'O': 'Lots and expiry', 'P': 'Recipes and cost', 'Q': 'Production', 'R': 'Menu and selling', 'S': 'POS connections', 'T': 'Staff meals', 'U': 'Housekeeping and linen', 'V': 'Assets and maintenance', 'W': 'Accounting handover', 'X': 'Connected work', 'Y': 'Management reports', 'Z': 'Administration'};

export default function TrainingLessonLibrary({ assigned, lessons, profile, onSelect, reference, modules = GROUP_NAMES }: { assigned: TrainingLesson[]; lessons: TrainingLesson[]; profile: TrainingProfile; onSelect: (lesson: TrainingLesson) => void; reference: boolean; modules?: Record<string,string> }) {
  const [group, setGroup] = useState("all");
  const [filter, setFilter] = useState("all");
  const groups = Array.from(new Set(assigned.map(lesson => lesson.module)));
  const validGroup = groups.includes(group) ? group : "all";
  const passed = (lesson: TrainingLesson) => mastery(profile.history, lesson, profile.learner.role).independent;
  const started = (lesson: TrainingLesson) => profile.history.some(row => row.lesson_id === lesson.id && row.role === profile.learner.role && row.curriculum_version === lesson.curriculum_version);
  const visible = lessons.filter(lesson => (validGroup === "all" || lesson.module === validGroup) &&
    (filter === "all" || (filter === "passed" ? passed(lesson) : filter === "progress" ? started(lesson) && !passed(lesson) : !passed(lesson))));
  return <div className="training-library-layout">
    <nav className="training-group-nav" aria-label="Lesson groups">
      <button aria-current={validGroup === "all" ? "page" : undefined} onClick={() => setGroup("all")}>All lessons <small>{assigned.filter(passed).length} / {assigned.length} passed</small></button>
      {groups.map(id => { const rows = assigned.filter(lesson => lesson.module === id); return <button key={id} aria-current={validGroup === id ? "page" : undefined} onClick={() => setGroup(id)}><span>{modules[id] || `Module ${id}`}</span><small>{rows.filter(passed).length} / {rows.length} passed</small></button>; })}
    </nav>
    <section className="training-library-results" aria-label="Course lessons">
      <div className="training-library-toolbar"><h2>{validGroup === "all" ? "Your lessons" : modules[validGroup] || `Module ${validGroup}`}</h2><label>Show lessons<select aria-label="Show lessons" value={filter} onChange={event => setFilter(event.target.value)}><option value="all">All statuses</option><option value="remaining">Still to finish</option><option value="progress">In progress</option><option value="passed">Passed independently</option></select></label></div>
      <p className="training-library-count" role="status">{visible.length} matching {visible.length === 1 ? "lesson" : "lessons"}</p>
      <div className="training-lessons">{visible.map(lesson => {
        const status = mastery(profile.history, lesson, profile.learner.role);
        const active = profile.attempt?.status === "active" && profile.attempt.lesson_id === lesson.id;
        return <article key={lesson.id}><span className="training-module" aria-hidden="true">{status.independent ? "✓" : lesson.module}</span><div><button className="training-lesson-title" onClick={() => onSelect(lesson)}>{lesson.title}</button><p>{reference ? lesson.rule : lesson.concept}</p><span className="training-skill-status">{status.independent ? "Independent task passed" : active ? "In progress · Saved practice" : status.assisted ? "Ready for independent assessment" : status.guided ? "Guided practice passed" : started(lesson) ? "In progress" : "Ready to learn"}</span></div>{active ? <Link className="training-resume" href={profile.lesson?.route || lesson.route}>Resume</Link> : <button className="training-open" onClick={() => onSelect(lesson)} aria-label={`Open ${lesson.title}`}>Open</button>}</article>;
      })}</div>
      {!visible.length && <div className="training-library-empty"><p>No lessons match these filters. Try a shorter search or another group.</p><button onClick={() => { setGroup("all"); setFilter("all"); }}>Show all groups and statuses</button></div>}
    </section>
  </div>;
}
