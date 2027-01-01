import { followLink } from "../navigation";
import QuickSearch from "./QuickSearch";
import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  BookOpen, BriefcaseBusiness, Building2, ChartNoAxesCombined, ChevronRight,
  ChevronsLeft, ChevronsRight, ClipboardCheck, Compass, FileChartColumn,
  House, LibraryBig, Menu, Moon, Sun, Newspaper, PieChart, Settings, ShieldCheck,
  Wallet, X, type LucideIcon,
} from "lucide-react";

type Link = { path: string; title: string; icon: LucideIcon; nested?: boolean };
const groups: {name: string; links: Link[]}[] = [
  { name: "工作台", links: [
    {path: "/", title: "今日概览", icon: House},
    {path: "/wealth", title: "投资总览", icon: PieChart},
  ]},
  { name: "投资组合", links: [
    {path: "/holdings", title: "真实持仓", icon: Wallet},
    {path: "/research/cards", title: "持仓复盘", icon: ClipboardCheck, nested: true},
  ]},
  { name: "投资研究", links: [
    {path: "/research", title: "研究", icon: BookOpen},
    {path: "/research/catalog", title: "研究目录", icon: LibraryBig, nested: true},
    {path: "/research/briefings", title: "每日简报", icon: Newspaper, nested: true},
    {path: "/research/studies", title: "策略与事件", icon: ClipboardCheck, nested: true},
    {path: "/research/r18", title: "样本外验证", icon: ChartNoAxesCombined, nested: true},
    {path: "/research/company", title: "公司深研", icon: Building2, nested: true},
    {path: "/research/opportunities", title: "机会池", icon: Compass, nested: true},
  ]},
  { name: "分析与风险", links: [
    {path: "/performance", title: "绩效", icon: ChartNoAxesCombined},
    {path: "/risk", title: "风控", icon: ShieldCheck},
    {path: "/risk/report", title: "综合报告", icon: FileChartColumn, nested: true},
  ]},
  { name: "系统", links: [{path: "/settings", title: "设置", icon: Settings}] },
];

const links = groups.flatMap(group => group.links);
const shortcuts = [
  {path: "/", title: "今日", icon: House},
  {path: "/wealth", title: "总览", icon: PieChart},
  {path: "/holdings", title: "持仓", icon: Wallet},
  {path: "/research", title: "研究", icon: BookOpen},
  {path: "/performance", title: "绩效", icon: ChartNoAxesCombined},
];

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
  const active = links.find(item => item.path === path) ?? links.find(item => item.path === section)!;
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
            title={item.title} aria-label={item.title} aria-current={active === item ? "page" : undefined}
            className={item.nested ? "sub-link" : undefined}>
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
        aria-current={active.path === item.path ? "page" :
          group.links[0].path === item.path && (item.path === "/holdings" || item.path === "/research") ? "location" : undefined}>
        <item.icon size={19} aria-hidden="true"/>{item.title}
      </a>)}
    </nav>
  </>;
}
