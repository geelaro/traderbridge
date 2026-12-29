import { lazy, Suspense } from "react";
import { AnalysisView, ReturnValue, type ViewProps } from "../components/AnalysisView";
import { Metrics, Records } from "../components/Records";
import { EmptyState, SectionHeader } from "../components/Shared";
import StrategyField, { defaultStrategy } from "./StrategyField";
import { number, percent, shortDate } from "../format";

const AlphaChart = lazy(()=>import("./AlphaChart"));
const initial = {strategy:defaultStrategy,allocation:"dynamic_equal",mode:"full",years:"4",rolling_window:"252"};
type FactorData = {
  strategy:string; allocation:string; mode:string; symbols:string[]; portfolio_data_as_of:string; factor_data_as_of:string;
  portfolio:{total_return_pct:number|null; max_drawdown_pct:number|null; total_trades:number};
  regression:{alpha_annual:number|null; alpha_tstat:number|null; alpha_pvalue:number|null; alpha_is_significant:boolean;
    r_squared:number|null; adj_r_squared:number|null; n_obs:number; verdict:string;
    factors:Array<{name:string; beta:number|null; tstat:number|null; pvalue:number|null; significant:boolean}>};
  rolling_window:number; rolling_warning:string|null;
  rolling:Array<{date:string;alpha_annual:number|null;alpha_tstat:number|null;r_squared:number|null}>;
  annual_contribution:Array<{year:number; values:Record<string,number|null>}>;
};
const pct = (v:number|null) => <ReturnValue value={v==null?null:v*100}/>;

function Results({data:d}:{data:FactorData}) {
  const r=d.regression;
  const columns=[...new Set(d.annual_contribution.flatMap(row=>Object.keys(row.values)))];
  const names:Record<string,string> = {alpha:"Alpha",residual:"残差",total:"合计"};
  return <>
    <SectionHeader title={d.mode==="full"?"六因子回归":"三因子回归"}
      subtitle={d.strategy+" · "+(d.allocation==="equal"?"固定等权":"动态等权")+" · 组合截至 "+shortDate(d.portfolio_data_as_of)+" · 因子截至 "+shortDate(d.factor_data_as_of)}/>
    {d.symbols.some(s=>/^\d{6}$/.test(s)) && <p className="inline-warning">组合包含 A 股标的，未做汇率换算。</p>}
    <Metrics items={{年化Alpha:pct(r.alpha_annual),"R²":number(r.r_squared,3),"调整后 R²":number(r.adj_r_squared,3),
      样本数:r.n_obs,组合总收益:percent(d.portfolio.total_return_pct,2),最大回撤:percent(d.portfolio.max_drawdown_pct,2)}}/>
    <SectionHeader title="因子暴露" subtitle={r.verdict}/>
    <Records headers={["因子","系数","t 统计量","p 值","显著性"]} rows={[
      ["Alpha（年化）",pct(r.alpha_annual),number(r.alpha_tstat,2),number(r.alpha_pvalue,4),r.alpha_tstat==null?"—":r.alpha_is_significant?"显著":"不显著"],
      ...r.factors.map(f=>[f.name,number(f.beta,3),number(f.tstat,2),number(f.pvalue,4),f.tstat==null?"—":f.significant?"显著":"不显著"])
    ]}/>
    <section className="workspace-section">
      <SectionHeader title="滚动年化 Alpha" subtitle={d.rolling_window+" 个交易日窗口"}/>
      {d.rolling.length ? <>
        <div className="research-chart"><Suspense fallback={<div className="chart-loading"/>}><AlphaChart points={d.rolling}/></Suspense></div>
        <details className="research-disclosure"><summary>滚动估计明细</summary>
          <Records headers={["窗口截止日","年化 Alpha","t 统计量","R²"]}
            rows={d.rolling.slice().reverse()} renderRow={p=>[shortDate(p.date),pct(p.alpha_annual),number(p.alpha_tstat,2),number(p.r_squared,3)]}/>
        </details>
      </> : <EmptyState title="暂无滚动估计" detail={d.rolling_warning ?? undefined}/>}
    </section>
    <section className="workspace-section">
      <SectionHeader title="年度收益贡献" subtitle="逐期加总，非复合收益"/>
      <Records headers={["年份",...columns.map(k=>names[k] ?? k)]}
        rows={d.annual_contribution} renderRow={row=>[row.year,...columns.map(k=>pct(row.values[k]))]}/>
    </section>
  </>;
}

export default function Factors(props:ViewProps) {
  return <AnalysisView<FactorData> {...props} endpoint="research/factor-attribution" initial={initial} render={data=><Results data={data}/>}>
    <StrategyField refreshKey={props.refreshKey}/>
    <label>配置<select name="allocation"><option value="dynamic_equal">动态等权</option><option value="equal">固定等权</option></select></label>
    <label>因子模型<select name="mode"><option value="full">六因子</option><option value="ff3">三因子</option></select></label>
    <label>回看年数<input name="years" type="number" required min={1} max={10} defaultValue={initial.years}/></label>
    <label>滚动窗口（交易日）<input name="rolling_window" type="number" required min={60} max={750} defaultValue={initial.rolling_window}/></label>
  </AnalysisView>;
}
