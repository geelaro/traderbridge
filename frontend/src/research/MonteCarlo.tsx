import { useState } from "react";
import { AnalysisView, SymbolField, type ViewProps } from "../components/AnalysisView";
import { Metrics } from "../components/Records";
import { EmptyState, SectionHeader } from "../components/Shared";
import StrategyField, { defaultStrategy } from "./StrategyField";
import { percent, shortDate } from "../format";

const initial = {symbol:"AAPL",strategy:defaultStrategy,years:"6",simulations:"1000"};
type Simulation = {
  symbol:string; strategy:string; start:string; data_as_of:string; n_trades:number; simulations:number; seed:number;
  sufficient_trades:boolean; win_rate_pct:number|null; median_max_drawdown_pct:number|null; p95_max_drawdown_pct:number|null;
  risk_level:"low"|"medium"|"high"|null; max_drawdowns_pct:number[];
};

function Distribution({samples,median}:{samples:number[];median:number}) {
  const [threshold,setThreshold] = useState(Math.round(median*100)/100);
  const above = samples.filter(v=>v>threshold).length;
  const maximum = Math.max(...samples);
  const width = Math.max(1,Math.ceil(maximum*10))/100;
  const bins = Array<number>(10).fill(0);
  for (const value of samples) bins[Math.min(9,Math.floor(value/width))]++;
  const largest = Math.max(...bins);
  return <section className="workspace-section">
    <SectionHeader title="最大回撤分布" subtitle="按历史交易顺序随机重排，非未来损失概率"/>
    <div className="simulation-threshold">
      <label>回撤阈值（%）<input type="range" min={0} max={width*10} step={0.01} value={threshold}
        onChange={e=>setThreshold(Number(e.target.value))}/>{percent(threshold,2)}</label>
      <span>超过阈值 {above} / {samples.length} 次 · <strong>{percent(above/samples.length*100,1)}</strong></span>
    </div>
    {bins.map((count,i)=><div className="simulation-bin" key={i}>
      <span>{percent(i*width,2)} 至 {percent((i+1)*width,2)}</span>
      <span className="attribution-track"><span style={{width:count/largest*100+"%"}}/></span>
      <span>{count} 次</span><strong>{percent(count/samples.length*100,1)}</strong>
    </div>)}
  </section>;
}

function Results({data:d}:{data:Simulation}) {
  return <>
    <SectionHeader title={d.symbol+" · "+d.strategy} subtitle={shortDate(d.start)+" 至 "+shortDate(d.data_as_of)+" · 随机种子 "+d.seed}/>
    <Metrics items={{历史交易:d.n_trades,历史胜率:percent(d.win_rate_pct),模拟次数:d.max_drawdowns_pct.length,
      回撤中位数:percent(d.median_max_drawdown_pct,2),"回撤 95 分位":percent(d.p95_max_drawdown_pct,2),
      风险等级:d.risk_level?{low:"低",medium:"中",high:"高"}[d.risk_level]:"—"}}/>
    {d.sufficient_trades && d.max_drawdowns_pct.length ?
      <Distribution samples={d.max_drawdowns_pct} median={d.median_max_drawdown_pct ?? 0}/> :
      <EmptyState title="历史交易不足" detail="模拟至少需要 5 笔已平仓交易。"/>}
  </>;
}

export default function MonteCarlo(props:ViewProps) {
  return <AnalysisView<Simulation> {...props} endpoint="research/monte-carlo" initial={initial} render={data=><Results data={data}/>}>
    <SymbolField symbol={initial.symbol}/>
    <StrategyField refreshKey={props.refreshKey}/>
    <label>回看年数<input name="years" type="number" required min={2} max={8} defaultValue={initial.years}/></label>
    <label>模拟次数<input name="simulations" type="number" required min={100} max={5000} defaultValue={initial.simulations}/></label>
  </AnalysisView>;
}
