import { AnalysisView, ReturnValue, type ViewProps } from "../components/AnalysisView";
import { initialRisk, PortfolioBasis, rate, RiskInputs, type Portfolio } from "./RiskInputs";
import { Metrics, Records } from "../components/Records";
import { ErrorsNotice, SectionHeader } from "../components/Shared";
import { number, percent } from "../format";

type Coverage = {n_oos:number; n_violations:number; observed_rate:number; expected_rate:number;
  kupiec:{p_value:number}; conditional_coverage:{p_value:number}; christoffersen:{p_value:number}};
type Analytics = Portfolio & {
  risk_start:string; n_return_bars:number; coverage_confidence:number; errors:string[];
  concentration:{hhi:number; hhi_label:string; top_3_weight:number; sector_exposure:Record<string,number>};
  correlation:{max_pair:{symbols:string[]; correlation:number}|null; effective_bets:{effective_n:number};
    clusters:{clusters:Record<string,string[]>}}|null;
  var:Record<string,{historical:number; parametric:number; cvar:number}>|null;
  forward_var:Record<string,{ewma:number; gjr:number}>|null;
  evt:{comparison:Array<{confidence:string; historical:number; historical_es:number; evt:number; evt_es:number}>}|null;
  coverage:Record<string,Coverage|null>|null;
  stress:Record<string,{name:string; start:string; end:string; return_pct:number|null; max_dd_pct:number|null; missing_symbols:string[]}>|null;
  decomposition:{by_symbol:Array<{symbol:string; mvar_pct:number; cvar_pct:number; rc_pct:number}>}|null;
  weights:Record<string,number>; risk_parity_weights:Record<string,number>|null;
};

function Results({data:d}:{data:Analytics}) {
  const c = d.concentration;
  const pair = d.correlation?.max_pair;
  const contributions = new Map(d.decomposition?.by_symbol.map(row=>[row.symbol,row]));
  return <>
    <PortfolioBasis data={d} start={d.risk_start}/>
    <ErrorsNotice errors={d.errors}/>
    <Metrics items={{收益样本:d.n_return_bars,"95% 历史 VaR":rate(d.var?.["95%"]?.historical),
      "95% CVaR":rate(d.var?.["95%"]?.cvar),前三大权重:rate(c.top_3_weight),
      集中度:number(c.hhi,0)+" · "+c.hhi_label,有效独立押注:number(d.correlation?.effective_bets?.effective_n,2)}}/>
    <SectionHeader title="单日损失风险" subtitle="前瞻估计采用 EWMA 和 GJR 模型"/>
    <Records headers={["置信度","历史 VaR","参数 VaR","历史 CVaR","前瞻 EWMA","前瞻 GJR"]}
      rows={["95%","99%"].map(k=>[k,rate(d.var?.[k]?.historical),rate(d.var?.[k]?.parametric),rate(d.var?.[k]?.cvar),
        rate(d.forward_var?.[k]?.ewma),rate(d.forward_var?.[k]?.gjr)])}/>
    <section className="workspace-section">
      <SectionHeader title="尾部风险" subtitle="历史分布与极值模型对照"/>
      <Records headers={["置信度","历史 VaR","历史 ES","极值 VaR","极值 ES"]}
        rows={(d.evt?.comparison ?? []).map(r=>[r.confidence,rate(r.historical),rate(r.historical_es),
          r.evt>0?rate(r.evt):"—",r.evt_es>0?rate(r.evt_es):"—"])}/>
    </section>
    <section className="workspace-section">
      <SectionHeader title="覆盖率回测" subtitle={percent(d.coverage_confidence*100,0)+" 置信度 · 250 日滚动窗"}/>
      <Records headers={["模型","样本外天数","突破次数","预期突破率","实际突破率","频率检验 p","独立性 p","联合检验 p"]}
        empty={d.n_return_bars<500?"收益样本不足 500 条":"覆盖率不可用"}
        rows={Object.entries(d.coverage ?? {}).map(([key,r])=>[key,r?.n_oos,r?.n_violations,rate(r?.expected_rate),rate(r?.observed_rate),
          number(r?.kupiec.p_value,4),number(r?.christoffersen.p_value,4),number(r?.conditional_coverage.p_value,4)])}/>
    </section>
    <section className="workspace-section">
      <SectionHeader title="历史压力测试" subtitle="仅含场景内可用标的，覆盖不足时不代表完整组合"/>
      <Records headers={["场景","区间","覆盖标的","收益","最大回撤","缺失标的"]}
        rows={Object.values(d.stress ?? {}).map(r=>[r.name,r.start+" 至 "+r.end,
          (d.used_symbols.length-(r.missing_symbols?.length ?? 0))+" / "+d.used_symbols.length,
          <ReturnValue value={r.return_pct}/>,percent(r.max_dd_pct,2),r.missing_symbols?.join("、") || "无"])}/>
    </section>
    <section className="workspace-section">
      <SectionHeader title="风险贡献" subtitle="按贡献占比排序"/>
      <Records headers={["标的","基准权重","边际 VaR","成分 VaR","贡献占比","风险平价权重"]}
        rows={[...d.used_symbols].sort((a,b)=>(contributions.get(b)?.rc_pct ?? 0)-(contributions.get(a)?.rc_pct ?? 0)).map(s=>{
          const r=contributions.get(s);
          return [s,rate(d.weights[s]),percent(r?.mvar_pct,2),percent(r?.cvar_pct,2),percent(r?.rc_pct,2),rate(d.risk_parity_weights?.[s])];
        })}/>
    </section>
    <section className="workspace-section">
      <SectionHeader title="行业与相关性" subtitle={pair?.symbols?.length ? "最高相关："+pair.symbols.join(" / ")+" · "+number(pair.correlation,3):undefined}/>
      <div className="portfolio-attribution-grid">
        <Records headers={["行业","权重"]} rows={Object.entries(c.sector_exposure ?? {}).map(([s,w])=>[s,rate(w)])}/>
        <Records headers={["相关组","标的"]} rows={Object.entries(d.correlation?.clusters?.clusters ?? {}).map(([k,list])=>[k,list.join(" · ")])}/>
      </div>
    </section>
  </>;
}

export default function RiskAnalytics(props:ViewProps) {
  return <AnalysisView<Analytics> {...props} endpoint="risk/analytics" initial={{...initialRisk,coverage_confidence:"0.95"}} render={data=><Results data={data}/>}>
    <RiskInputs/>
    <label>覆盖率检验置信度<select name="coverage_confidence"><option value="0.95">95%</option><option value="0.99">99%</option></select></label>
  </AnalysisView>;
}
