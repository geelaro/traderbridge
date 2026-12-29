import { AnalysisView, ReturnValue, type ViewProps } from "../components/AnalysisView";
import { PortfolioBasis, rate, type Portfolio } from "../risk/RiskInputs";
import { Metrics, Records } from "../components/Records";
import { SectionHeader } from "../components/Shared";
import { shortDate } from "../format";

type Effects = {allocation:number; selection:number; interaction:number};
type BrinsonData = Omit<Portfolio,"used_symbols"> & {
  symbols:string[]; benchmark_data_as_of:Record<string,string>; missing_benchmark_etfs:string[];
  totals:Effects & {portfolio_return:number; benchmark_return:number; active_return:number};
  by_sector:Array<Effects & {sector:string; w_p:number; w_b:number; r_p:number; r_b:number; total:number}>;
};
const contribution = (v:number) => <ReturnValue value={v*100}/>;

function Results({data:d}:{data:BrinsonData}) {
  const t = d.totals;
  const sectors = d.by_sector.slice().sort((a,b)=>Math.abs(b.total)-Math.abs(a.total));
  return <>
    <PortfolioBasis data={{...d,used_symbols:d.symbols}}/>
    <details className="research-disclosure"><summary>行业基准 · 可用行业 ETF 等权</summary>
      <div className="research-indicators">{Object.entries(d.benchmark_data_as_of).map(([s,date])=>
        <div key={s}><span>{s}</span><strong>{shortDate(date)}</strong></div>)}</div>
    </details>
    {!!d.missing_benchmark_etfs.length && <p className="inline-warning">缺少行业基准：{d.missing_benchmark_etfs.join("、")}</p>}
    <Metrics items={{组合收益:contribution(t.portfolio_return),行业基准收益:contribution(t.benchmark_return),
      超额收益:contribution(t.active_return),配置效应:contribution(t.allocation),选股效应:contribution(t.selection),交互效应:contribution(t.interaction)}}/>
    <SectionHeader title="行业贡献" subtitle="按超额贡献绝对值排序"/>
    <Records headers={["行业","组合权重","基准权重","组合收益","基准收益","配置","选股","交互","超额贡献"]}
      rows={sectors} renderRow={s=>[s.sector,rate(s.w_p),rate(s.w_b),s.w_p?contribution(s.r_p):"—",s.w_b?contribution(s.r_b):"—",
        contribution(s.allocation),contribution(s.selection),contribution(s.interaction),contribution(s.total)]}/>
  </>;
}

export default function Brinson(props:ViewProps) {
  return <AnalysisView<BrinsonData> {...props} endpoint="research/brinson" initial={{source:"hypothetical",period:"180d"}} render={data=><Results data={data}/>}>
    <label>组合来源<select name="source"><option value="hypothetical">策略持仓（多头）</option><option value="watchlist">观察列表</option></select></label>
    <label>归因区间<select name="period" defaultValue="180d">
      {Object.entries({"30d":"近 30 天","90d":"近 90 天","180d":"近 180 天","1y":"近一年",ytd:"今年以来"}).map(([k,v])=>
        <option key={k} value={k}>{v}</option>)}
    </select></label>
  </AnalysisView>;
}
