import { AnalysisView, type ViewProps } from "../components/AnalysisView";
import { initialRisk, PortfolioBasis, rate, RiskInputs, type Portfolio } from "./RiskInputs";
import { number, percent } from "../format";
import { Records } from "../components/Records";
import { SectionHeader } from "../components/Shared";

const presets:Record<string,string> = {
  risk_parity:"风险平价",drop_top:"移除风险贡献最大标的",halve_top:"最大风险贡献标的权重减半后归一化",
  equal_weight:"等权配置",current:"保持基准"
};
type Weights = Record<string,number>;
type Snapshot = {var_pct:number; hhi:number; sector_hhi:number; effective_n:number; top_3_weight:number; sector_exposure:Weights};
type Result = Portfolio & {
  preset:string; before_weights:Weights; after_weights:Weights;
  comparison:{before:Snapshot; after:Snapshot; deltas:Omit<Snapshot,"sector_exposure">};
};

function change(delta:number,unit="") {
  if (!Number.isFinite(delta)) return "—";
  return (delta>=0.005?"+":"")+number(delta,2)+unit;
}

function WeightsTable({label,before,after}:{label:string;before:Weights;after:Weights}) {
  const names = [...new Set([...Object.keys(before),...Object.keys(after)])];
  const diff = (key:string) => (after[key] ?? 0)-(before[key] ?? 0);
  const rows = names.sort((a,b)=>Math.abs(diff(b))-Math.abs(diff(a)));
  return <Records headers={[label,"基准","模拟","变化（百分点）"]} rows={rows.map(key=>[
    key,rate(before[key] ?? 0),rate(after[key] ?? 0),
    <span className={diff(key)>0?"tone-text-green":diff(key)<0?"tone-text-red":"text-muted"}>{change(diff(key)*100)}</span>])}/>;
}

function Results({data}:{data:Result}) {
  const {before:b,after:a,deltas:d} = data.comparison;
  return <>
    <PortfolioBasis data={data}/>
    <section className="workspace-section">
      <SectionHeader title={presets[data.preset]} subtitle="模拟组合 · 非账户仓位"/>
      <Records headers={["风险指标","基准","模拟","变化"]} rows={[
        ["95% 参数 VaR",percent(b.var_pct,2),percent(a.var_pct,2),change(d.var_pct," 个百分点")],
        ["标的集中度 HHI",number(b.hhi),number(a.hhi),change(d.hhi)],
        ["行业集中度 HHI",number(b.sector_hhi),number(a.sector_hhi),change(d.sector_hhi)],
        ["有效标的数",number(b.effective_n,2),number(a.effective_n,2),change(d.effective_n)],
        ["前三大权重",rate(b.top_3_weight),rate(a.top_3_weight),change(d.top_3_weight*100," 个百分点")],
      ]}/>
    </section>
    <section className="workspace-section">
      <SectionHeader title="权重变化" subtitle="按变化绝对值排序"/>
      <div className="portfolio-attribution-grid">
        <WeightsTable label="标的" before={data.before_weights} after={data.after_weights}/>
        <WeightsTable label="行业" before={b.sector_exposure ?? {}} after={a.sector_exposure ?? {}}/>
      </div>
    </section>
  </>;
}

export default function WhatIf(props:ViewProps) {
  return <AnalysisView<Result> {...props} endpoint="risk/what-if" initial={{...initialRisk,preset:"risk_parity"}} render={data=><Results data={data}/>}>
    <RiskInputs/>
    <label>模拟方案<select name="preset">{Object.entries(presets).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
  </AnalysisView>;
}
