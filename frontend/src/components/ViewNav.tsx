import {
  Activity, BookOpen, Building2, ChartColumn, ChartLine, ChartPie, ClipboardCheck,
  Compass, Dice5, FileChartColumn, Files, History, LibraryBig, ListChecks, Newspaper,
  NotebookPen, ReceiptText, ScrollText, ShieldCheck, SlidersHorizontal, Target,
  TrendingUp, Waypoints, type LucideIcon,
} from "lucide-react";
import { localToday } from "../format";

const icons: Record<string, LucideIcon> = {
  "/research/catalog": LibraryBig, "/research/briefings": Newspaper, "/research/evidence": Files,
  "/research/coverage": ChartColumn, "/research/company": Building2, "/research/opportunities": Compass,
  "/research/execution": ListChecks, "/research/reviews": NotebookPen, "/research/knowledge": BookOpen,
  "/research": ChartLine, "/research/portfolio": ChartPie, "/research/signals": History,
  "/research/forward": Target, "/research/analog": Waypoints, "/research/cards": ClipboardCheck,
  "/research/brinson": ChartColumn, "/research/factors": SlidersHorizontal, "/research/monte-carlo": Dice5,
  "/performance": TrendingUp, "/performance/decisions": ReceiptText, "/performance/operations": ScrollText,
  "/risk": ShieldCheck, "/risk/analytics": Activity, "/risk/what-if": SlidersHorizontal,
  "/risk/report": FileChartColumn,
};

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
  const label = title + "视图";
  return <div className="view-bar">
    <h1>{title}</h1>
    <nav className="research-nav" aria-label={label}>
      {links.map(([href,name]) => {
        const Icon = icons[href];
        return <a key={href} href={href+suffix} aria-current={active===href?"page":undefined}>
          {Icon && <Icon size={15} aria-hidden="true"/>}{name}
        </a>;
      })}
    </nav>
    <select aria-label={label} value={active} onChange={e=>window.location.assign(e.target.value+suffix)}>
      {links.map(([href,name])=><option key={href} value={href}>{name}</option>)}
    </select>
    {note && <span className="page-date">{note}</span>}
  </div>;
}
