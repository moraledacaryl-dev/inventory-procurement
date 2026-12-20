"use client";

import Link from "next/link";
import { type PointerEvent, useEffect, useRef, useState } from "react";
import { useSession } from "./SessionContext";
import styles from "./InventoryWorkbench.module.css";

const shortcuts = [
  { id: "count", module: "counts", permission: "counts.create", href: "/counts", title: "Stock count", description: "Continue an active count or start by storage area.", action: "Open counts", icon: "M5 5h14v14H5zM8 9h8M8 13h4M8 16h7" },
  { id: "prep", module: "recipe-library", permission: "prep.record", href: "/recipes", title: "Kitchen prep", description: "Open a recipe, scale it and log the actual yield. Does not post stock.", action: "Open recipe playbook", icon: "M8 4h8v4H8zM5 6h3m8 0h3v14H5V6m3 6h8m-8 4h8" },
  { id: "po", module: "receiving", permission: "receiving.*", href: "/receiving", title: "Receive against a PO", description: "Use this if the delivery has a purchase order. Don’t also record it without a PO.", action: "Open receiving", icon: "M3 7h11v10H3zM14 11h4l3 3v3h-7M6 17v2m12-2v2" },
  { id: "no-po", module: "stock", permission: "inventory.*", href: "/stock#no-po-receipt", title: "Receive without a PO", description: "Record a purchase or delivery that has no purchase order.", action: "Open no-PO receipt", icon: "M6 3h12v18l-3-2-3 2-3-2-3 2V3m3 5h6m-6 4h6" },
  { id: "waste", module: "inventory-operations", permission: "inventory.*", href: "/inventory-operations#waste-and-spoilage", title: "Waste & spoilage", description: "For damaged, expired or discarded stock. Check recent write-offs before re-entering.", action: "Open waste form", icon: "M4 7h16M9 7V4h6v3m3 0-1 13H7L6 7m4 4v5m4-5v5" },
  { id: "production", module: "production", permission: "inventory.*", href: "/production", title: "Production", description: "Use approved recipes for batches that should change stock.", action: "Open production", icon: "M3 20V9l6 4V9l6 4V5h5v15H3m4-3h2m3 0h2" },
  { id: "purchase", module: "purchasing", permission: "procurement.*", href: "/purchasing", title: "Purchasing", description: "Plan orders and follow up with suppliers.", action: "Open purchasing", icon: "m3 4 2 0 3 11h11l2-7H7m2 11h1m7 0h1" },
] as const;

type Shortcut = (typeof shortcuts)[number];
type Id = Shortcut["id"];
const defaultOrder = shortcuts.map(({id}) => id);
const firstByRole: Record<string, Id> = { owner: "count", inventory_manager: "count", receiver: "po", procurement_officer: "purchase" };
const reorder = (items: Id[], from: Id, to: Id) => {
  const a = items.indexOf(from), b = items.indexOf(to);
  if (a < 0 || b < 0 || a === b) return items;
  const result = items.slice();
  result.splice(a, 1);
  result.splice(b, 0, from);
  return result;
};

function Mark({shortcut}: {shortcut: Shortcut}) {
  return <span className={styles.mark}>
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={shortcut.icon}/></svg>
  </span>;
}

export function InventoryWorkbench() {
  const {user, can, canAccessModule} = useSession();
  if (!user) return null;
  const available = shortcuts.filter(item => can(item.permission) && canAccessModule(item.module));
  if (!available.length) return null;
  return <Workstation key={user.id} userId={user.id} role={user.role} available={available}/>;
}

function Workstation({available, role, userId}: {available: Shortcut[]; role: string; userId: string}) {
  const storageKey = "hidden-oasis:workbench-order:" + userId;
  const [order, setOrder] = useState<Id[]>(defaultOrder);
  const [editing, setEditing] = useState(false);
  const [activeTarget, setActiveTarget] = useState<Id | null>(null);
  const [notice, setNotice] = useState("");
  const container = useRef<HTMLUListElement>(null);
  const drag = useRef<{id: Id; pointerId: number} | null>(null);
  useEffect(() => {
    try {
      const stored: unknown = JSON.parse(localStorage.getItem(storageKey) || "null");
      if (Array.isArray(stored)) {
        const known = stored.filter((id): id is Id => defaultOrder.includes(id as Id));
        setOrder(Array.from(new Set([...known, ...defaultOrder])));
      }
    } catch { /* App remains usable when local storage is unavailable. */ }
  }, [storageKey]);
  const primary = available.find(({id}) => id === firstByRole[role]) || available[0];
  const remaining = order.flatMap(id => available.filter(item => item.id === id && id !== primary.id));

  function move(from: Id, to?: Id) {
    if (!to || to === from) return;
    const next = reorder(order, from, to);
    setOrder(next);
    const item = remaining.find(row => row.id === from);
    const position = next.filter(key => remaining.some(row => row.id === key)).indexOf(from) + 1;
    try {
      localStorage.setItem(storageKey, JSON.stringify(next));
      setNotice(item ? item.title + " moved to position " + position + "." : "Shortcut order updated.");
    } catch { setNotice("Order updated for this visit. This device couldn’t save it."); }
  }
  function target(event: PointerEvent<HTMLButtonElement>) {
    const node = document.elementFromPoint(event.clientX, event.clientY)?.closest<HTMLElement>("[data-shortcut-id]");
    return node && container.current?.contains(node) ? node.dataset.shortcutId as Id : undefined;
  }
  function begin(event: PointerEvent<HTMLButtonElement>, id: Id) {
    if (!event.isPrimary || event.button !== 0) return;
    drag.current = {id, pointerId: event.pointerId};
    event.currentTarget.setPointerCapture(event.pointerId);
  }
  function end(event: PointerEvent<HTMLButtonElement>) {
    const source = drag.current;
    if (source?.pointerId === event.pointerId) move(source.id, target(event));
    cancel();
  }
  function cancel() { drag.current = null; setActiveTarget(null); }

  return <section className={styles.bench} aria-labelledby="workbench-title">
    <div className={styles.hero}>
      <div className={styles.heroText}>
        <p className={styles.kicker}>HIDDEN OASIS <span> / </span> INVENTORY</p>
        <h2 id="workbench-title">Operations desk</h2>
        <p>Open the right workflow once. Each form keeps its own location and permissions.</p>
      </div>
      <Link className={styles.primary} href={primary.href}><Mark shortcut={primary}/><span><small>QUICK START</small>{primary.action}</span><b aria-hidden="true">→</b></Link>
    </div>
    {remaining.length > 0 && <div className={styles.body}>
      <div className={styles.top}>
        <h3>Shortcuts</h3>
        {remaining.length > 1 && <button type="button" className={styles.edit} aria-pressed={editing} onClick={() => { cancel(); setEditing(!editing); }}>{editing ? "Done" : "Customize shortcuts"}</button>}
      </div>
      {editing && <p className={styles.helper}>Drag a handle, or tap Earlier or Later. This only changes the order on this device.</p>}
      <p className="sr-only" role="status">{notice}</p>
      <ul ref={container} className={styles.tiles}>
        {remaining.map((item, index) => <li key={item.id} data-shortcut-id={item.id} data-drop={activeTarget === item.id || undefined}>
          {editing ? <>
            <div className={styles.tile}><Mark shortcut={item}/><span><strong>{item.title}</strong><small>{item.description}</small></span></div>
            <div className={styles.controls}>
              <button type="button" className={styles.handle} aria-label={"Drag " + item.title} tabIndex={-1} onPointerDown={e => begin(e,item.id)} onPointerMove={e => { if (drag.current?.pointerId === e.pointerId) setActiveTarget(target(e) ?? null); }} onPointerUp={end} onPointerCancel={cancel} onLostPointerCapture={cancel}>⠿</button>
              <button type="button" aria-label={"Move " + item.title + " earlier"} disabled={index === 0} onClick={() => move(item.id, remaining[index - 1]?.id)}>↑ Earlier</button>
              <button type="button" aria-label={"Move " + item.title + " later"} disabled={index === remaining.length - 1} onClick={() => move(item.id, remaining[index + 1]?.id)}>↓ Later</button>
            </div>
          </> : <Link className={styles.tile} href={item.href}><Mark shortcut={item}/><span><strong>{item.title}</strong><small>{item.description}</small></span><b aria-hidden="true">↗</b></Link>}
        </li>)}
      </ul>
    </div>}
  </section>;
}
