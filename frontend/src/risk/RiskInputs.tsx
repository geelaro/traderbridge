import { percent, shortDate } from "../format";
import { SectionHeader } from "../components/Shared";

export type Portfolio = {
  source:string; fallback_to_watchlist:boolean; end:string; start:string;
  used_symbols:string[]; missing_symbols:string[]; excluded_short_symbols:string[];
  symbol_data_as_of:Record<string,string>;
};
export const rate = (value:number|null|undefined) => value==null ? "—" : percent(value*100,2);
export const initialRisk = {source:"hypothetical",years:"5"};

export function RiskInputs() {
  return <>
    <label>组合来源<select name="source"><option value="hypothetical">策略持仓（多头）</option><option value="watchlist">观察列表</option></select></label>
    <label>回看年数<input name="years" type="number" min={1} max={15} required defaultValue={initialRisk.years}/></label>
  </>;
}

export function PortfolioBasis({data,start}:{data:Portfolio;start?:string}) {
  return <>
    <SectionHeader title={(data.source==="watchlist"?"观察列表":"策略持仓（多头）")+" · 等权基准"}
      subtitle={data.used_symbols.length+" 个标的 · "+shortDate(start ?? data.start)+" 至 "+shortDate(data.end)}/>
    {data.fallback_to_watchlist && <p className="inline-warning">无策略持仓，已改用观察列表。</p>}
    {!!data.excluded_short_symbols.length && <p className="inline-warning">未纳入空头：{data.excluded_short_symbols.join("、")}</p>}
    {!!data.missing_symbols.length && <p className="inline-warning">行情不足：{data.missing_symbols.join("、")}</p>}
    <details className="research-disclosure"><summary>标的与行情截止日</summary>
      <div className="research-indicators">{Object.entries(data.symbol_data_as_of).map(([s,date])=>
        <div key={s}><span>{s}</span><strong>{shortDate(date)}</strong></div>)}</div>
    </details>
  </>;
}
