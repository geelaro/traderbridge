import { localToday } from "../format";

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
      {links.map(([href,name])=><a key={href} href={href+suffix}
        aria-current={active===href?"page":undefined}>{name}</a>)}
    </nav>
    <select aria-label={label} value={active} onChange={e=>window.location.assign(e.target.value+suffix)}>
      {links.map(([href,name])=><option key={href} value={href}>{name}</option>)}
    </select>
    {note && <span className="page-date">{note}</span>}
  </div>;
}
