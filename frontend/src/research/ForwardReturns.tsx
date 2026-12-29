import { useApiResource } from "../api";
import type { ConfigurationResponse } from "../types";
import { number, percent, shortDate } from "../format";
import { AnalysisView, ReturnValue, SymbolField, type ViewProps } from "../components/AnalysisView";
import { Records } from "../components/Records";
import { SectionHeader, ErrorsNotice } from "../components/Shared";

type Result = {
  symbol:string; strategy:string; direction:string; start:string; data_as_of:string; n_signals:number;
  requested_horizons:number[];
  horizons:Array<{horizon:number; n:number; mean:number; median:number; p25:number; p75:number; win_rate:number; sharpe:number}>;
  samples:Array<{date:string; returns:Record<string,number|null>}>;
};
const initial = {symbol:"AAPL",strategy:"weekly_macd_kdj",direction:"1",years:"4"};
const cell = (v:number|null) => <ReturnValue value={v == null ? null : v*100}/>;

function Results({data:d}:{data:Result}) {
  return <>
    <SectionHeader title={d.symbol+" · "+(d.direction==="long"?"买入信号":"卖出信号")} subtitle={d.strategy+" · "+shortDate(d.start)+" 至 "+shortDate(d.data_as_of)}/>
    {d.direction==="short" && <p className="inline-warning">卖出信号按标的涨跌幅取反统计，不代表实际开空。</p>}
    <Records headers={["交易日","有效样本","正收益占比","平均收益","中位数","25 分位","75 分位","周期夏普"]}
      rows={d.horizons} renderRow={h=>[h.horizon,h.n,percent(h.win_rate*100),cell(h.mean),cell(h.median),cell(h.p25),cell(h.p75),h.n>1?number(h.sharpe,2):"—"]}
      empty={d.n_signals?"暂无走完所选周期的样本":"区间内无匹配信号"}/>
    {!!d.n_signals && <section className="workspace-section">
      <SectionHeader title="信号后收益" subtitle={d.n_signals+" 次 · 未满周期留空"}/>
      <Records headers={["信号日",...d.requested_horizons.map(h=>h+" 日")]}
        rows={d.samples.slice().reverse()} renderRow={s=>[shortDate(s.date),...d.requested_horizons.map(h=>cell(s.returns[h]))]}/>
    </section>}
  </>;
}

export default function ForwardReturns(props:ViewProps) {
  const config = useApiResource<ConfigurationResponse>("/api/v1/config",props.refreshKey);
  return <>
    {config.error && <ErrorsNotice errors={[config.error]}/>}
    <AnalysisView<Result> {...props} endpoint="research/forward-returns" initial={initial} render={data=><Results data={data}/>}>
      <SymbolField symbol={initial.symbol}/>
      <label>策略<select name="strategy" defaultValue={initial.strategy}>
        {[...new Set([initial.strategy,...(config.data?.strategy_names ?? [])])].map(s=><option key={s}>{s}</option>)}
      </select></label>
      <label>信号方向<select name="direction"><option value="1">买入</option><option value="-1">卖出</option></select></label>
      <label>回看年数<input type="number" name="years" min={1} max={10} required defaultValue={initial.years}/></label>
      <label>统计周期<select name="horizon" defaultValue="">
        <option value="">30 / 90 / 180 日</option>{[1,5,10,20,30,60,90,180,252].map(h=><option key={h} value={h}>{h} 日</option>)}
      </select></label>
    </AnalysisView>
  </>;
}
