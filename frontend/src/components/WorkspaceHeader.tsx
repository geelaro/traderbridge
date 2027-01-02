import { followLink } from "../navigation";
import QuickSearch from "./QuickSearch";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { workspace } from "./researchTitles";
import {
  BookOpen, BriefcaseBusiness, ChevronRight, ChevronsLeft, ChevronsRight,
  ClipboardCheck, Compass, House, Menu, Moon, Sun, PieChart, Settings, ShieldCheck,
  Wallet, X, type LucideIcon,
} from "lucide-react";

type Link = { path: string; title: string; icon: LucideIcon };
const shortcuts: Link[] = [
  {path:"/", title:"今日", icon:House},
  {path:"/holdings", title:"持仓", icon:Wallet},
  {path:"/research/catalog", title:"研究", icon:BookOpen},
  {path:"/research/opportunities", title:"决策", icon:Compass},
  {path:"/research/cards", title:"复盘", icon:ClipboardCheck},
];
const groups = [
  {name:"工作台", links:shortcuts},
  {name:"资产与风险", links:[
    {path:"/wealth", title:"投资总览", icon:PieChart},
    {path:"/risk", title:"风控", icon:ShieldCheck},
  ]},
  {name:"系统", links:[{path:"/settings", title:"设置", icon:Settings}]},
];
const links = groups.flatMap(group => group.links);

const preference = "traderbridge.nav.compact";

export default function WorkspaceHeader({path, section, suffix, children}: {
  path: string; section: string; suffix: string; children: ReactNode;
}) {
  const [dark, setDark] = useState(document.documentElement.dataset.theme === "dark");
  const ThemeIcon = dark ? Sun : Moon;
  const themeLabel = dark ? "切换到浅色" : "切换到深色";
  function toggleTheme() {
    const next = dark ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    setDark(!dark);
    try { localStorage.setItem("traderbridge.theme", next); } catch { /* Current tab only. */ }
  }
  const drawer = useRef<HTMLDialogElement>(null);
  const [compact, setCompact] = useState(() => {
    try { return localStorage.getItem(preference) === "1"; } catch { return false; }
  });
  useEffect(() => {
    const desktop = matchMedia("(min-width: 1101px)");
    const close = () => { if (desktop.matches) drawer.current?.close(); };
    desktop.addEventListener("change", close);
    return () => desktop.removeEventListener("change", close);
  }, []);
  const parent = section === "/research" || section === "/performance" ? workspace(path).path : section;
  const active = links.find(item => item.path === parent) ?? shortcuts[0];
  const mobilePath = parent === "/wealth" ? "/holdings" : parent === "/risk" ? "/" : parent;
  const group = groups.find(item => item.links.includes(active))!;
  function toggle() {
    setCompact(!compact);
    try { localStorage.setItem(preference, compact ? "0" : "1"); } catch { /* Session only. */ }
  }

  function navigation(mobile: boolean) {
    const Toggle = mobile ? X : compact ? ChevronsRight : ChevronsLeft;
    const label = mobile ? "关闭导航" : compact ? "展开导航" : "折叠导航";
    return <>
      <div className="workspace-brand">
        <a onClick={followLink} href={"/" + suffix} aria-label="TraderBridge 首页">
          <svg width="26" height="26" viewBox="0 0 28 28" fill="currentColor" aria-hidden="true">
            <path d="M2 21V11l6-4v18zm9 4V5l6-4v20zm9-6V7l6-4v12z"/>
          </svg>
          <strong>TraderBridge</strong>
        </a>
        <button title={label} aria-label={label} onClick={mobile ? () => drawer.current?.close() : toggle}>
          <Toggle size={16}/>
        </button>
      </div>
      <nav aria-label="主导航">
        {groups.map(({name, links}) => <div className="workspace-group" key={name}>
          <div className="workspace-label">{name}</div>
          {links.map(item => <a onClick={followLink} key={item.path} href={item.path + suffix}
            title={item.title} aria-label={item.title} aria-current={active === item ? (path === item.path ? "page" : "location") : undefined}>
            <item.icon size={17} aria-hidden="true"/><span>{item.title}</span>
          </a>)}
          {name === "系统" && <button type="button" className="theme-toggle" onClick={toggleTheme}
            aria-label={themeLabel} title={themeLabel}>
            <ThemeIcon size={17} aria-hidden/><span>{themeLabel}</span>
          </button>}
        </div>)}
      </nav>
    </>;
  }

  return <>
    <aside className={"workspace-rail" + (compact ? " compact" : "")}>{navigation(false)}</aside>
    <dialog ref={drawer} className="workspace-drawer" aria-label="工作台导航"
      onClick={event => { if (event.target === event.currentTarget) drawer.current?.close(); }}>
      <div>{navigation(true)}</div>
    </dialog>
    <header className="app-header">
      <div className="header-inner">
        <button className="workspace-menu" aria-label="打开导航" aria-haspopup="dialog"
          onClick={() => drawer.current?.showModal()}><Menu size={20}/></button>
        <div className="workspace-trail">
          <BriefcaseBusiness size={15}/>{group.name}<ChevronRight size={14}/>
        </div>
        <div className="workspace-current"><active.icon size={16}/>{active.title}</div>
        <QuickSearch links={links} suffix={suffix}/>
        {children}
      </div>
    </header>
    <nav className="mobile-nav" aria-label="快捷导航">
      {shortcuts.map(item => <a onClick={followLink} key={item.path} href={item.path + suffix}
        aria-current={mobilePath === item.path ? (path === item.path ? "page" : "location") : undefined}>
        <item.icon size={19} aria-hidden="true"/>{item.title}
      </a>)}
    </nav>
  </>;
}
