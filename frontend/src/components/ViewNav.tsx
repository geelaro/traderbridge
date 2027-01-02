import { followLink, navigate } from "../navigation";
import { useState, useEffect, useRef } from "react";
import "./viewNav.css";
import {
  Activity, BookOpen, ChevronDown, Building2, ChartColumn, ChartLine, ChartPie, ClipboardCheck,
  Compass, Dice5, FileChartColumn, Files, History, LibraryBig, ListChecks, Newspaper,
  NotebookPen, ReceiptText, ScrollText, ShieldCheck, SlidersHorizontal, Target,
  TrendingUp, Waypoints, type LucideIcon,
} from "lucide-react";
import { localToday } from "../format";

const icons: Record<string, LucideIcon> = {
  "/research/catalog": LibraryBig, "/research/briefings": Newspaper, "/research/evidence": Files,
  "/research/studies": BookOpen, "/research/r18": Activity,
  "/research/coverage": ChartColumn, "/research/company": Building2, "/research/opportunities": Compass,
  "/research/execution": ListChecks, "/research/reviews": NotebookPen, "/research/knowledge": BookOpen,
  "/research": ChartLine, "/research/portfolio": ChartPie, "/research/signals": History,
  "/research/forward": Target, "/research/analog": Waypoints, "/research/cards": ClipboardCheck,
  "/research/brinson": ChartColumn, "/research/factors": SlidersHorizontal, "/research/monte-carlo": Dice5,
  "/performance": TrendingUp, "/performance/decisions": ReceiptText, "/performance/operations": ScrollText,
  "/risk": ShieldCheck, "/risk/analytics": Activity, "/risk/what-if": SlidersHorizontal,
  "/risk/report": FileChartColumn,
};

type Link = [string, string];

function grouped(links: Link[]) {
  const review = links.some(([href]) => href === "/research/cards");
  const main = review
    ? ["/research/cards", "/research/reviews", "/research/knowledge", "/performance"]
    : ["/research/catalog", "/research/briefings", "/research/evidence", "/research/coverage", "/research/company"];
  return [
    {title: review ? "持仓与判断" : "研究资料", items:links.filter(([href])=>main.includes(href))},
    {title: review ? "归因与记录" : "高级研究", items:links.filter(([href])=>!main.includes(href))},
  ];
}

function ResearchMenu({links, active, suffix, label}: {label:string; links:Link[]; active:string; suffix:string}) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const dismiss = (event: Event) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("focusin", dismiss);
    return () => {
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("focusin", dismiss);
    };
  }, [open]);
  const Icon = icons[active] ?? LibraryBig;
  return <div ref={root} className="research-picker" onKeyDown={e => {
    if (e.key === "Escape" && open) { setOpen(false); trigger.current?.focus(); }
  }}>
    <button ref={trigger} type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
      <Icon size={16}/>{links.find(([href]) => href === active)?.[1]}
      <span>切换视图</span><ChevronDown size={15}/>
    </button>
    {open && <nav aria-label={label} className="research-options">
      {grouped(links).map(({title,items}) => <div key={title}>
        <strong>{title}</strong>
        {items.map(([href,name]) => {
          const Icon = icons[href] ?? LibraryBig;
          return <a onClick={followLink} key={href} href={href+suffix} aria-current={active===href?"page":undefined}>
            <Icon size={16}/>{name}
          </a>;
        })}
      </div>)}
    </nav>}
  </div>;
}

type Props = {
  title: string;
  tabs: Record<string,string>;
  active: string;
  date: string;
  note?: string;
};

export default function ViewNav({title,tabs,active,date,note}: Props) {
  const suffix = date === localToday() ? "" : "?date=" + encodeURIComponent(date);
  const links = Object.entries(tabs);
  const research = links.length > 4;
  const label = title + "视图";
  return <div className="view-bar">
    <h1>{title}</h1>
    {research ? <ResearchMenu label={label} links={links} active={active} suffix={suffix}/> : <nav className="research-nav" aria-label={label}>
      {links.map(([href,name]) => {
        const Icon = icons[href];
        return <a onClick={followLink} key={href} href={href+suffix} aria-current={active===href?"page":undefined}>
          {Icon && <Icon size={15} aria-hidden="true"/>}{name}
        </a>;
      })}
    </nav>}
    <select aria-label={label} value={active} onChange={e=>navigate(e.target.value+suffix)}>
      {research ? grouped(links).map(({title, items}) => <optgroup key={title} label={title}>
        {items.map(([href,name])=><option key={href} value={href}>{name}</option>)}
      </optgroup>) : links.map(([href,name])=><option key={href} value={href}>{name}</option>)}
    </select>
    {note && <span className="page-date">{note}</span>}
  </div>;
}
