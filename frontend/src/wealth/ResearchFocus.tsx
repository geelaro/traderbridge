import { useState } from "react";
import { useApiResource } from "../api";
import { categories, pools, type Horizon } from "../research/labels";

type Row = {
  asset_id: string;
  symbol: string;
  categories: (keyof typeof categories)[];
  evidence_count: number;
  due: Partial<Record<Horizon, string>>;
};
type Focus = { day: string; rows: Row[] };
const total = Object.keys(categories).length;
const horizons = Object.keys(pools) as Horizon[];

function FocusRow({row, day}: {row: Row; day: string}) {
  const asset = encodeURIComponent(row.asset_id);
  const count = row.categories.length;
  const covered = row.categories.map(key => categories[key][0]).join("、");
  return <div className="w-focus-row">
    <a href={"/research/evidence?asset="+asset} aria-label={row.symbol+" 研究证据"}>{row.symbol} ↗</a>
    <div>
      <div className="w-focus-meter">
        <progress aria-label={row.symbol+" 当前证据覆盖"} value={count} max={total}/>
        <small>{count}/{total}</small>
      </div>
      <small>{covered || (row.evidence_count ? "已有资料，暂无可计入的当前证据" : "尚无研究证据")}</small>
    </div>
    <div className="w-focus-dates">
      {!Object.keys(row.due).length && <small>暂无机会记录</small>}
      {horizons.map(key => {
        const due = row.due[key];
        if (!due) return null;
        const status = due < day ? "已到期" : due === day ? "今日到期" : "到期";
        return <a key={key} href={"/research/opportunities?asset="+asset+"&horizon="+key}>
          {pools[key]} · {due} <span className={due <= day ? "w-warning" : undefined}>{status}</span>
        </a>;
      })}
    </div>
  </div>;
}

export default function ResearchFocus() {
  const [retry, refresh] = useState(0);
  const {data, loading, error} = useApiResource<Focus>("/api/v1/research/focus", retry);
  return <section aria-label="重点研究与投资机会">
    <div className="w-row"><h2>重点研究与投资机会</h2><a href="/research/opportunities">机会池 ↗</a></div>
    {loading ? <p role="status">正在读取研究记录…</p> : !data ?
      <p role="alert">{error ?? "研究摘要暂不可用"} <button onClick={()=>refresh(n=>n+1)}>重试</button></p> :
      !data.rows.length ? <p>暂无研究证据或机会记录。<a href="/research/evidence">查看研究证据 ↗</a></p> : <>
        <p>截至 {data.day} · 仅统计当前证据，待核实资料不计入，覆盖度不代表买入倾向。</p>
        {data.rows.map(row => <FocusRow key={row.asset_id} row={row} day={data.day}/>)}
      </>}
  </section>;
}
