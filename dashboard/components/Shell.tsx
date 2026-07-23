"use client";
import Link from "next/link";
import {usePathname,useRouter} from "next/navigation";
import {useEffect,useState} from "react";
import {pages} from "@/lib/pages";
import {GlobalSearch} from "./GlobalSearch";
const groups=[{name:"Monitor",items:["overview","portfolio-performance","positions-exposure","risk-stress"]},{name:"Research",items:["strategies-attribution","factors","market-regimes","correlations-pca"]},{name:"Operations",items:["paper-execution","model-drift","data-quality","alerts","audit-logs"]},{name:"System",items:["research-runs","export-centre","settings"]}];
const labels=Object.fromEntries(pages);
export function Shell({children}:{children:React.ReactNode}){
 const pathname=usePathname(),router=useRouter(),[collapsed,setCollapsed]=useState(false);
 useEffect(()=>setCollapsed(localStorage.getItem("quantlab.sidebar.collapsed")==="true"),[]);
 const toggle=()=>{const next=!collapsed;setCollapsed(next);localStorage.setItem("quantlab.sidebar.collapsed",String(next))};
 const title=labels[pathname.slice(1)]||"Overview";
 return <div className={`shell shell-v2 ${collapsed?"is-collapsed":""}`}>
  <aside className="sidebar" aria-label="Primary navigation">
   <div className="brand-row"><div className="brand-mark" aria-hidden="true">Q</div><div className="brand">QuantLab<small>RESEARCH MONITOR</small></div><button className="icon-button collapse-button" onClick={toggle} aria-label={collapsed?"Expand sidebar":"Collapse sidebar"} aria-expanded={!collapsed}>{collapsed?">":"<"}</button></div>
   <nav className="nav">{groups.map(group=><section className="nav-group" key={group.name}><h2>{group.name}</h2>{group.items.map(slug=><Link key={slug} href={`/${slug}`} title={labels[slug]} aria-current={pathname===`/${slug}`?"page":undefined}><span className="nav-icon" aria-hidden="true">{labels[slug].slice(0,1)}</span><span className="nav-label">{labels[slug]}</span></Link>)}</section>)}</nav>
   <div className="safety"><span>RESEARCH SIMULATION ONLY<br/>NO BROKERAGE CONNECTION</span></div>
  </aside>
  <main className="main"><header className="topbar">
   <select className="control mobile-menu" aria-label="Page" value={pathname.slice(1)||"overview"} onChange={event=>router.push(`/${event.target.value}`)}>{pages.map(([slug,label])=><option key={slug} value={slug}>{label}</option>)}</select>
   <h1 className="top-title">{title}</h1><div className="top-status"><span className="run-pill"><span className="status-dot"/>Phase 8 Cost-Inclusive</span><span className="top-meta">Synthetic</span><span className="status-rejected">Rejected · 0/24</span></div>
   <GlobalSearch/><span className="top-refresh">Last refresh: 29 Feb 2020 UTC</span><button className="icon-button" onClick={()=>router.refresh()} aria-label="Refresh accepted outputs" title="Refresh accepted outputs">↻</button><button className="icon-button" disabled title="Saved simulation is complete; only running or paused simulations support this control" aria-label="Pause or resume unavailable">Ⅱ</button>
  </header>{children}</main>
 </div>
}
