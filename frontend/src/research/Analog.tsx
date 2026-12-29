import { useState } from "react";
import { money, percent, shortDate } from "../format";
import { AnalysisView, ReturnValue, SymbolField, type ViewProps } from "../components/AnalysisView";
import { SectionHeader } from "../components/Shared";
import { Metrics, Records } from "../components/Records";

const periods = [3,5,10,20,60];
const initial = {symbol:"QQQ",years:"20",threshold_pct:"-3",top_n:"10"};
type AnalogData = {
  symbol:string; close:number; data_as_of:string; start:string; drop_pct:number; threshold_pct:number; threshold_met:boolean;
  macro_tag:string; historical_event_count:number;
  closest:Array<{date:string; drop_pct:number; macro_tag:string} & Record<`fwd_${number}d`,number|null>>;
  summary_by_tag:Array<{tag:string; n:number} & Record<`${number}d_${string}`,number|null>>;
  same_tag_stats:Array<{horizon:number; n:number; mean_pct:number|null; median_pct:number|null; win_rate_pct:number|null}>;
};
function Results({data:d}:{data:AnalogData}) {
  const [period,setPeriod] = useState(20);
  return <>
    <SectionHeader title={d.symbol+" · "+shortDate(d.data_as_of)} subtitle={"查询起点 "+shortDate(d.start)}/>
    <Metrics items={{收盘价:money(d.close,d.symbol),日涨跌幅:<ReturnValue value={d.drop_pct}/>,事件阈值:"≤ "+percent(d.threshold_pct),
      当日状态:d.threshold_met?"达到阈值":"未达到阈值",宏观标签:d.macro_tag,历史事件:d.historical_event_count}}/>
    <SectionHeader title="相似下跌日" subtitle="优先匹配宏观标签，再按跌幅差排序 · 不含当日"/>
    <Records headers={["日期","标签","当日涨跌",...periods.map(n=>n+" 日后")]} empty="没有符合跌幅阈值的历史事件"
      rows={d.closest} renderRow={r=>[shortDate(r.date),r.macro_tag,<ReturnValue value={r.drop_pct}/>,
        ...periods.map(n=><ReturnValue value={r[`fwd_${n}d`]}/>)]}/>
    {!!d.summary_by_tag.length && <section className="workspace-section">
      <SectionHeader title="按宏观标签统计" subtitle="事件数含尚未走完周期的样本">
        <select className="episode-select" aria-label="统计周期" value={period} onChange={e=>setPeriod(Number(e.target.value))}>
          {periods.map(n=><option key={n} value={n}>{n} 日后</option>)}
        </select>
      </SectionHeader>
      <Records headers={["标签","事件数","平均收益","中位数","上涨占比"]} rows={d.summary_by_tag} renderRow={r=>[
        r.tag,r.n,<ReturnValue value={r[`${period}d_mean`]}/>,<ReturnValue value={r[`${period}d_median`]}/>,percent(r[`${period}d_winrate`])]}/>
    </section>}
    {d.macro_tag!=="OTHER" && <section className="workspace-section">
      <SectionHeader title={"同标签 · "+d.macro_tag}/>
      <Records headers={["交易日","有效样本","平均收益","中位数","上涨占比"]} rows={d.same_tag_stats} renderRow={r=>[
        r.horizon,r.n,<ReturnValue value={r.mean_pct}/>,<ReturnValue value={r.median_pct}/>,percent(r.win_rate_pct)]}/>
    </section>}
  </>;
}
export default function Analog(props:ViewProps) {
  return <AnalysisView<AnalogData> {...props} endpoint="research/historical-analog" initial={initial} render={data=><Results data={data}/>}>
    <SymbolField symbol={initial.symbol}/>
    <label>回看年数<input name="years" type="number" required min={5} max={25} defaultValue={initial.years}/></label>
    <label>跌幅阈值（%）<input name="threshold_pct" type="number" required min={-10} max={-1} step={0.1} defaultValue={initial.threshold_pct}/></label>
    <label>相似事件数<input name="top_n" type="number" required min={5} max={30} defaultValue={initial.top_n}/></label>
  </AnalysisView>;
}
