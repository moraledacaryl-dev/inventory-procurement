"use client";

import Link from "next/link";
import { ScrollableRegionA11y } from "./ScrollableRegionA11y";
import { usePathname } from "next/navigation";
import { MouseEvent, ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AuthenticatedUserMenu } from "./AuthenticatedUserMenu";
import { GlobalSearch } from "./GlobalSearch";
import { HelpPanel } from "./HelpPanel";
import { NotificationCenter } from "./NotificationCenter";
import { SessionProvider, useSession } from "./SessionContext";
import { SystemHealth } from "./SystemHealth";
import { cachedWorkspaceBehavior, readWorkspaceBehavior, WorkspaceSwitcher } from "./WorkspaceSwitcher";

type IconName="home"|"box"|"map"|"layers"|"factory"|"cart"|"truck"|"clipboard"|"chart"|"plug"|"shield"|"rocket"|"users"|"settings"|"hotel"|"linen";
type NavItem={href:string;label:string;icon:IconName;module:string;scopes?:string[]};
type NavGroup={label:string;items:NavItem[]};

const groups:NavGroup[]=[
 {label:"Workspace",items:[
  {href:"/dashboard",label:"Home",icon:"home",module:"dashboard",scopes:["all","shared"]},
  {href:"/items",label:"Inventory",icon:"box",module:"items"},
  {href:"/stock-requests",label:"Request stock",icon:"cart",module:"stock-requests"},
  {href:"/purchasing",label:"Purchasing",icon:"cart",module:"purchasing"},
  {href:"/fnb",label:"F&B",icon:"factory",module:"dashboard",scopes:["fnb","all"]},
  {href:"/hotel",label:"Property",icon:"hotel",module:"dashboard",scopes:["hotel","all"]},
  {href:"/reports",label:"Reports",icon:"chart",module:"reports"}
 ]},
 {label:"Stock tools",items:[
  {href:"/stock",label:"Stock",icon:"layers",module:"stock",scopes:["all","shared","fnb","hotel"]},
  {href:"/counts",label:"Counts",icon:"clipboard",module:"counts",scopes:["all","shared","fnb","hotel"]},
  {href:"/inventory-operations",label:"Adjustments & Waste",icon:"clipboard",module:"inventory-operations",scopes:["all","shared","fnb","hotel"]},
  {href:"/locations",label:"Locations",icon:"map",module:"locations"}
 ]},
 {label:"Supplier tools",items:[
  {href:"/receiving",label:"Receiving",icon:"truck",module:"receiving"},
  {href:"/suppliers",label:"Suppliers",icon:"users",module:"suppliers"}
 ]},
 {label:"Kitchen reference",items:[
  {href:"/recipes",label:"Recipe library",icon:"factory",module:"recipe-library"},
  {href:"/tutorials",label:"Kitchen tutorials",icon:"clipboard",module:"recipe-library"}
 ]},
 {label:"Menu & production",items:[
  {href:"/production/materials",label:"Materials & BOM review",icon:"factory",module:"reports",scopes:["fnb","all"]},
  {href:"/fnb/menu",label:"Menu & Products",icon:"box",module:"items",scopes:["fnb","all"]},
  {href:"/fnb/selling-rules",label:"Selling Rules",icon:"settings",module:"items",scopes:["fnb","all"]},
  {href:"/production",label:"Recipes & Production",icon:"factory",module:"production",scopes:["fnb","all"]},
  {href:"/fnb/staff-meals",label:"Staff Meals",icon:"clipboard",module:"production",scopes:["fnb","all"]}
 ]},
 {label:"Facilities",items:[
  {href:"/hotel/property",label:"Property & Linen",icon:"linen",module:"inventory-operations",scopes:["hotel","all"]},
  {href:"/assets",label:"Assets",icon:"box",module:"items",scopes:["assets","all"]},
  {href:"/assets/maintenance",label:"Maintenance",icon:"settings",module:"items",scopes:["assets","all"]}
 ]},
 {label:"Admin",items:[
  {href:"/users",label:"Count staff",icon:"users",module:"users"},
  {href:"/settings/classification",label:"Settings",icon:"settings",module:"items",scopes:["all","shared","assets"]},
  {href:"/settings/operations-stock-requests",label:"Staff stock requests",icon:"cart",module:"users",scopes:["all","shared","assets"]},
  {href:"/settings/access-scopes",label:"Access",icon:"users",module:"users",scopes:["all","shared","assets"]},
  {href:"/integrations",label:"Integrations",icon:"plug",module:"integrations",scopes:["all","shared","assets"]},
  {href:"/readiness",label:"System health",icon:"shield",module:"readiness",scopes:["all","shared","assets"]}
 ]}
];

function Icon({name}:{name:IconName}){
 const common={width:18,height:18,viewBox:"0 0 24 24",fill:"none",stroke:"currentColor",strokeWidth:1.8,strokeLinecap:"round" as const,strokeLinejoin:"round" as const,"aria-hidden":true};
 const paths:Record<IconName,ReactNode>={
  home:<><path d="m3 11 9-8 9 8"/><path d="M5 10v10h14V10"/><path d="M9 20v-6h6v6"/></>,box:<><path d="m21 8-9 5-9-5"/><path d="m3 8 9-5 9 5v8l-9 5-9-5Z"/><path d="M12 13v8"/></>,map:<><path d="m3 6 6-3 6 3 6-3v15l-6 3-6-3-6 3Z"/><path d="M9 3v15M15 6v15"/></>,layers:<><path d="m12 2 9 5-9 5-9-5 9-5Z"/><path d="m3 12 9 5 9-5"/><path d="m3 17 9 5 9-5"/></>,factory:<><path d="M3 21V9l6 3V9l6 3V5h6v16Z"/><path d="M7 21v-4h3v4M14 17h3"/></>,hotel:<><path d="M4 21V4h16v17"/><path d="M8 8h2M14 8h2M8 12h2M14 12h2M8 16h8M2 21h20"/></>,linen:<><path d="M5 5h14v14H5z"/><path d="M8 8h8v8H8z"/><path d="M5 11h3M16 11h3"/></>,cart:<><circle cx="9" cy="20" r="1"/><circle cx="19" cy="20" r="1"/><path d="M3 4h2l2.5 11h11l2-7H7"/></>,truck:<><path d="M3 6h11v11H3Z"/><path d="M14 10h4l3 3v4h-7Z"/><circle cx="7" cy="18" r="2"/><circle cx="18" cy="18" r="2"/></>,clipboard:<><rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V2h6v2M9 10h6M9 14h6"/></>,chart:<><path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/></>,plug:<><path d="m8 12 8-8M14 4l6 6M4 14l6 6M10 14l-6 6"/><path d="m12 10 2 2-4 4-2-2Z"/></>,shield:<><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/><path d="m9 12 2 2 4-4"/></>,rocket:<><path d="M14 4c3-3 6-2 6-2s1 3-2 6l-6 6-4-4Z"/><path d="m9 15-4 1 3-3M13 19l1-4-3 3M5 19l-1 2 2-1"/></>,users:<><circle cx="9" cy="8" r="4"/><path d="M2 21c0-4 3-7 7-7s7 3 7 7"/><path d="M16 4c3 0 5 2 5 5M17 14c3 1 5 3 5 7"/></>,settings:<><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1-2.8 2.8-.1-.1a1.7 1.7 0 0 0-1.9-.3 1.7 1.7 0 0 0-1 1.6V21h-4v-.1a1.7 1.7 0 0 0-1-1.6 1.7 1.7 0 0 0-1.9.3l-.1.1L4.2 17l.1-.1a1.7 1.7 0 0 0 .3-1.9A1.7 1.7 0 0 0 3 14H3v-4h.1a1.7 1.7 0 0 0 1.6-1 1.7 1.7 0 0 0-.3-1.9L4.2 7 7 4.2l.1.1a1.7 1.7 0 0 0 1.9.3 1.7 1.7 0 0 0 1-1.6V3h4v.1a1.7 1.7 0 0 0 1 1.6 1.7 1.7 0 0 0 1.9-.3l.1-.1L19.8 7l-.1.1a1.7 1.7 0 0 0-.3 1.9 1.7 1.7 0 0 0 1.6 1h.1v4H21a1.7 1.7 0 0 0-1.6 1Z"/></>,
 };
 return <svg {...common}>{paths[name]}</svg>;
}

const SIDEBAR_PREFERENCE = "hidden-oasis:sidebar-collapsed";
let rememberedSidebarCollapsed = false;
let sidebarStorageAvailable = true;

function readSidebarPreference() {
 if(!sidebarStorageAvailable)return rememberedSidebarCollapsed;
 try { return window.localStorage.getItem(SIDEBAR_PREFERENCE) === "true"; }
 catch { sidebarStorageAvailable=false;return rememberedSidebarCollapsed; }
}

type AppShellProps={title:string;children:ReactNode;description?:string;beforeWorkspaceChange?:()=>boolean;beforeSignOut?:()=>boolean;onSignOutFailure?:()=>void};
function AppShellContent({title,children,description,beforeWorkspaceChange,beforeSignOut,onSignOutFailure}:AppShellProps){
 const pathname=usePathname();const[open,setOpen]=useState(false);const[collapsed,setCollapsed]=useState(()=>rememberedSidebarCollapsed);const[scope,setScope]=useState(cachedWorkspaceBehavior);const[navigating,setNavigating]=useState(false);const{user,loading,canAccessModule}=useSession();
 const mobileMenuRef=useRef<HTMLButtonElement>(null);
 const closeMobile=useCallback(()=>{setOpen(false);mobileMenuRef.current?.focus()},[]);
 function toggleDesktop(){const next=!collapsed;rememberedSidebarCollapsed=next;setCollapsed(next);try{window.localStorage.setItem(SIDEBAR_PREFERENCE,String(next))}catch{sidebarStorageAvailable=false}}
 useEffect(()=>{
  const sync=()=>{const value=readSidebarPreference();rememberedSidebarCollapsed=value;setCollapsed(value)};
  sync();
  const onStorage=(event:StorageEvent)=>{if(event.key===SIDEBAR_PREFERENCE||event.key===null)sync()};
  window.addEventListener("storage",onStorage);
  return()=>window.removeEventListener("storage",onStorage);
 },[]);
 useEffect(()=>{
  if(!open)return;
  const before=document.body.style.overflow;document.body.style.overflow="hidden";
  const onEscape=(event:KeyboardEvent)=>{if(event.key==="Escape"){event.preventDefault();closeMobile()}};
  const desktop=window.matchMedia("(min-width: 901px)");
  const onDesktop=()=>{if(desktop.matches)setOpen(false)};
  desktop.addEventListener("change",onDesktop);
  window.addEventListener("keydown",onEscape);
  return()=>{document.body.style.overflow=before;window.removeEventListener("keydown",onEscape);desktop.removeEventListener("change",onDesktop)};
 },[open,closeMobile]);
 useEffect(()=>{setScope(readWorkspaceBehavior())},[]);
 useEffect(()=>{setScope(cachedWorkspaceBehavior());setNavigating(false);setOpen(false)},[pathname]);
 useEffect(()=>{const listener=(event:Event)=>{const detail=(event as CustomEvent<{behavior:string;pending?:boolean}>).detail;if(detail?.pending){setNavigating(true);return}setScope(detail?.behavior||"all");setNavigating(false)};window.addEventListener("hidden-oasis:workspace-change",listener);return()=>window.removeEventListener("hidden-oasis:workspace-change",listener)},[]);
 const visibleGroups=useMemo(()=>{const seen=new Set<string>();return groups.map(group=>({...group,items:group.items.filter(item=>{const visible=(!item.scopes||item.scopes.includes(scope))&&(loading||canAccessModule(item.module));if(!visible||seen.has(item.href))return false;seen.add(item.href);return true})})).filter(group=>group.items.length)},[scope,loading,canAccessModule]);
 const allItems=groups.flatMap(group=>group.items),matchingItems=allItems.filter(item=>pathname===item.href||pathname.startsWith(`${item.href}/`)).sort((a,b)=>b.href.length-a.href.length),currentItem=matchingItems[0],activeHref=currentItem?.href,routeDenied=!loading&&currentItem&&!canAccessModule(currentItem.module),scopeLabel=scope==="fnb"?"F&B workspace":scope==="hotel"?"Hotel workspace":scope==="assets"?"Assets & Property":"All Operations";

 // A count-only worker has no inventory.read dashboard. Never send the denied page back to itself.
 const returnItem=canAccessModule("dashboard")?allItems.find(item=>item.href==="/dashboard")
    : user?.role==="counter"&&canAccessModule("counts")?allItems.find(item=>item.href==="/counts")
    : visibleGroups.flatMap(group=>group.items)[0]??allItems.find(item=>canAccessModule(item.module));
 function navigate(event:MouseEvent<HTMLAnchorElement>,href:string){setOpen(false);if(pathname===href){event.preventDefault();return}setNavigating(true)}
 return <div className={`app-shell ${collapsed?"sidebar-collapsed":""} ${navigating?"is-navigating":""}`}><a className="skip-link" href="#main-content">Skip to main content</a><div className={`mobile-scrim ${open?"is-open":""}`} onClick={closeMobile} aria-hidden="true"/><aside id="app-navigation" className={`sidebar ${open?"is-open":""}`} aria-label="Primary navigation"><div className="brand-block"><div className="brand-mark" aria-hidden="true">HO</div><div className="brand-copy"><div className="brand-name">Hidden Oasis</div><div className="brand-subtitle">{scopeLabel}</div></div><button className="sidebar-close-button" type="button" onClick={closeMobile} aria-label="Close navigation" title="Close navigation"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button></div><nav className="nav" aria-label="Application modules">{visibleGroups.map((group,index)=>{
 const links=group.items.map(item=>{const active=activeHref===item.href;return <Link className={`nav-link ${active?"active":""}`} aria-current={active?"page":undefined} aria-label={item.label} title={collapsed?item.label:undefined} key={item.href} href={item.href} onClick={event=>navigate(event,item.href)}><Icon name={item.icon}/><span>{item.label}</span></Link>});
 return index===0?<div className="nav-group" key={group.label}><div className="nav-label">Workspace</div>{links}</div>:<details className="nav-section" key={group.label} open={collapsed||group.items.some(item=>item.href===activeHref)}><summary className="nav-section-label">{group.label}<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><path d="m9 5 7 7-7 7"/></svg></summary><div className="nav-group">{links}</div></details>;
})}</nav><div className="sidebar-footer"><SystemHealth/></div></aside><main data-page={pathname} className="main-area" id="main-content" tabIndex={-1} aria-busy={navigating}><header className="app-header"><div className="header-left"><button ref={mobileMenuRef} className="menu-button" type="button" onClick={()=>open?closeMobile():setOpen(true)} aria-label="Open navigation" aria-controls="app-navigation" aria-expanded={open}><span/><span/><span/></button><button className="desktop-menu-button" type="button" onClick={toggleDesktop} aria-label={collapsed?"Expand navigation":"Collapse navigation"} title={collapsed?"Expand navigation":"Collapse navigation"} aria-controls="app-navigation" aria-expanded={!collapsed}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="2"/><path d="M9 3v18"/><path d={collapsed?"m13 8 4 4-4 4":"m16 8-4 4 4 4"}/></svg></button><GlobalSearch/></div><div className="header-actions"><WorkspaceSwitcher beforeNavigate={beforeWorkspaceChange}/><NotificationCenter/><HelpPanel/><AuthenticatedUserMenu beforeSignOut={beforeSignOut} onSignOutFailure={onSignOutFailure}/></div></header><div className="page-heading-bar"><div className="page-heading"><div className="page-title-icon"><Icon name={currentItem?.icon||"box"}/></div><div><div className="page-kicker">{scopeLabel}</div><h1>{title}</h1>{description?<p>{description}</p>:null}</div></div></div><div className="page-content">{routeDenied?<section className="card access-denied" role="alert"><div className="access-denied__icon" aria-hidden="true">!</div><h2>Access restricted</h2><p>Your current role does not include access to this module.</p>{returnItem?<Link className="primary compact" href={returnItem.href}>{returnItem.href==="/dashboard"?"Return to dashboard":`Return to ${returnItem.label.toLowerCase()}`}</Link>:null}</section>:children}</div></main><ScrollableRegionA11y/></div>;
}

export function AppShell(props:AppShellProps){return <SessionProvider><AppShellContent {...props}/></SessionProvider>}
