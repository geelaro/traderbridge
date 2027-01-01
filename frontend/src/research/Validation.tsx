import {useRef, useState} from "react";
import {Activity, ArrowRight, CircleAlert, Database, LockKeyhole} from "lucide-react";
import {CartesianGrid, Line, LineChart, ReferenceArea, ResponsiveContainer, Tooltip, XAxis, YAxis} from "recharts";
import {useApiResource} from "../api";
import type {ViewProps} from "../components/AnalysisView";
import {ErrorBlock, LoadingBlock} from "../components/Shared";
import "./validation.css";

const arms = [
  {key:"P0", title:"VIX 两阶段", color:"var(--accent)"},
  {key:"B0", title:"原组合", color:"var(--r18-blue)"},
  {key:"B2", title:"固定现金 20%", color:"var(--qqq)"},
] as const;
const moreArms = [
  {key:"B1", title:"SPY 买入持有"},
  {key:"B3", title:"仅下穿 20"},
  {key:"B4", title:"仅下穿 16"},
  {key:"B5p", title:"趋势与波动代理"},
  {key:"B6", title:"200 日均线"},
];
type Arm = typeof arms[number]["key"];
type Metric = {
  first:string; last:string; n:number; cumulative:number; cagr:number; mdd:number; vol:number;
  sharpe:number|null; dSharpe_B0:number|null; trades:number; completed:number; annual_turnover:number;
  net_cost:string; finance:string; interest:string;
};
type Check = {value:number|boolean|null; threshold:number|boolean; op:string; passed:boolean};
type Monitor = {
  state:string; level:string; side:"U"|"L"|null; coverage:number|null; first_review:string|null;
  first_invalid:string|null; cost_review:boolean|null;
  windows:Record<string,{n:number;sharpe0:number|null;sharpe2:number|null;excess:number;mdd:number;trades:number}>;
};
type Results = {
  evidence:string; checks:Record<string,Check>; blockers:string[]; monitor:Monitor|null;
  metrics:Record<string,Record<string,Metric>>;
  paths:Record<Arm, {day:string;nav:string;exposure:number}[]>;
};
type Report = {
  level:"L0"|"L1"; state:string; protocol:string; core:string; side:string;
  snapshot:string; run_id:string; results:Results|null;
  watch_error:boolean;
  watch:null|{
    checked_at:string; collecting:boolean; monitor:string; session:string|null;
    expected:number; complete:number; pairs:number; gaps:string[]; feeds:Record<string,string>;
  };
};
const tabs = ["样本外表现","成本压力","验证条件","前瞻监控"];
const folds = ["F1","F2","F3","F4","F5"];
const pct = (v:number)=> (v*100).toFixed(2)+"%";
const num = (v:number|null)=> v == null ? "—" : v.toFixed(3);
const usd = (v:number|string)=> Number(v).toLocaleString("zh-CN",{minimumFractionDigits:2,maximumFractionDigits:2});
const sideName = {U:"无融资",L:"初始融资 20%"};
const states:Record<string,string> = {
  BLOCKED:"数据不全，研究已阻断", FAIL:"离线计算失败", RUNNING:"离线计算中", INTERRUPTED:"离线计算中断",
  NOT_ENOUGH_OBSERVATIONS:"观测不足", PROSPECTIVE_OBSERVING:"持续观察", REVIEW_REQUIRED:"需人工复核",
  INVALIDATED:"已失效", DATA_INSUFFICIENT:"证据不足",
};

function Chart({results, metric, full}:{results:Results;metric:Metric;full:boolean}) {
  const [exposure, setExposure] = useState(false);
  const [hidden, hide] = useState<Arm[]>([]);
  const {paths,metrics} = results;
  const points = paths.P0.map(({day},i)=>{
    const value = (key:Arm)=> exposure ? paths[key][i].exposure : Number(paths[key][i].nav);
    return {day,P0:value("P0"), B0:value("B0"), B2:value("B2")};
  }).filter(p=>p.day>=metric.first && p.day<=metric.last);
  const tick = {fill:"var(--muted)",fontSize:12};
  return <div className="v-path">
    <div className="v-row">
      <div role="group" aria-label="曲线指标" className="v-switch">
        <button aria-pressed={!exposure} onClick={()=>setExposure(false)}>净资产</button>
        <button aria-pressed={exposure} onClick={()=>setExposure(true)}>风险敞口</button>
      </div>
      <div className="v-legend" role="group" aria-label="显示对照曲线">
        {arms.map(a=><button key={a.key} aria-pressed={!hidden.includes(a.key)}
          disabled={hidden.length===2&&!hidden.includes(a.key)}
          onClick={()=>hide(hidden.includes(a.key)?hidden.filter(k=>k!==a.key):[...hidden,a.key])}>
          <i style={{background:a.color}}/>{a.title}
        </button>)}
      </div>
    </div>
    <div className="v-chart" role="group" aria-label={exposure?"股票市值占净资产比例":"模拟净资产（美元）"}>
      <ResponsiveContainer width="100%" height="100%" minWidth={0}>
        <LineChart data={points} margin={{left:0,right:12,top:16,bottom:0}}>
          <CartesianGrid vertical={false} stroke="var(--line)" strokeDasharray="3 4"/>
          <XAxis dataKey="day" tick={tick} tickLine={false} axisLine={false} minTickGap={32}
            tickMargin={9} tickFormatter={d=>String(d).slice(2).replaceAll("-","/")}/>
          <YAxis width={58} tick={tick} tickLine={false} axisLine={false} domain={["auto","auto"]}
            tickFormatter={v=>exposure?Math.round(Number(v)*100)+"%":"$"+Number(v)/1000+"k"}/>
          {full && <ReferenceArea x1={metrics["C1.P0"].locked.first} x2={metric.last}
            fill="var(--accent)" fillOpacity={0.065} label={{value:"锁定期",position:"insideTopLeft",fill:"var(--link)",fontSize:12}}/>}
          <Tooltip isAnimationActive={false} contentStyle={{background:"var(--surface)",border:"1px solid var(--line)",borderRadius:8}}
            formatter={v=>exposure?pct(Number(v)):"$"+usd(Number(v))}/>
          {arms.map(a=><Line key={a.key} name={a.title} dataKey={a.key} hide={hidden.includes(a.key)}
            stroke={a.color} strokeWidth={a.key==="P0"?2.4:1.6} strokeDasharray={a.key==="B2"?"5 3":undefined}
            dot={false} activeDot={{r:3}} isAnimationActive={false}/>)}
        </LineChart>
      </ResponsiveContainer>
    </div>
    <p>{exposure?"风险敞口为股票市值占模拟净资产的比例，融资时可能超过 100%。":
      "模拟净资产以美元计，沿用连续路径，各窗口不重置本金。"}{full && " 阴影为最后两折的锁定期。"}</p>
  </div>;
}

function Performance({results, period, pick}:{results:Results;period:string;pick:(period:string)=>void}) {
  const [expanded, expand] = useState(false);
  const primary = results.metrics["C1.P0"];
  const m = primary[period];
  return <>
    <div className="v-summary">
      {[["累计收益",pct(m.cumulative)],["年化收益",pct(m.cagr)],["最大回撤",pct(m.mdd)],
        ["夏普比率",num(m.sharpe)],["调仓次数",m.trades],["完整周期",m.completed]].map(([k,v])=>
        <div key={k}><span>{k}</span><strong>{v}</strong></div>)}
    </div>
    <Chart results={results} metric={m} full={period==="OOS"}/>
    <div className="v-scroll" role="region" aria-label="策略与基准对照" tabIndex={0}>
      <table><thead><tr><th>策略与基准 · C1</th><th>累计收益</th><th>年化收益</th><th>最大回撤</th><th>年化波动</th><th>夏普比率</th><th>年化换手</th></tr></thead>
      <tbody>{[...arms,...(expanded?moreArms:[])].map(a=>{
        const r=results.metrics["C1."+a.key][period];
        return <tr key={a.key}><th><i style={{background:"color" in a?a.color:"transparent"}}/>{a.title} <small>{a.key}</small></th>
          <td>{pct(r.cumulative)}</td><td>{pct(r.cagr)}</td><td>{pct(r.mdd)}</td><td>{pct(r.vol)}</td><td>{num(r.sharpe)}</td><td>{pct(r.annual_turnover)}</td></tr>;
      })}</tbody></table>
    </div>
    <button className="v-more" aria-expanded={expanded} onClick={()=>expand(!expanded)}>
      {expanded?"收起其他对照":"展开其他 5 组对照"}
    </button>
    {expanded && <p>B1 不使用融资。B5p 仅使用趋势和波动率作为代理，缺少时点估值和持仓数据的完整 B5 尚未检验。</p>}
    <p>P0 按 VIX 下穿 20、16 分两阶段调整。B0 保持原组合，B2 每月再平衡至 80% SPY 与 20% 现金，不使用融资。</p>
    <h3>五折滚动检验</h3>
    <p>各折 126 个交易日，比较 P0 与 B0 的夏普比率差。选择一折查看对应曲线。</p>
    <div className="v-folds">
      {folds.map((key,i)=>{
        const f=primary[key],delta=f.dSharpe_B0;
        return <button key={key} aria-pressed={key===period} onClick={()=>pick(key===period?"OOS":key)}>
          <span>{key} {i>=3&& <><LockKeyhole size={13} aria-hidden/> 锁定</>}</span>
          <strong>{delta!=null && delta>0?"+":""}{num(delta)}</strong>
          <small>{f.first} 至 {f.last}</small>
        </button>;
      })}
    </div>
  </>;
}

function Costs({results,period}:{results:Results;period:string}) {
  return <>
    <h3>交易成本与融资压力</h3>
    <p>按冻结方案比较同一 P0 策略。净成本包含开仓费、交易费与融资利息，扣除现金利息，负数表示利息收入超过费用。金额单位为美元。</p>
    <div role="region" aria-label="成本情景" className="v-scroll" tabIndex={0}>
      <table><thead><tr><th>情景</th><th>单边费用</th><th>年化收益</th><th>最大回撤</th><th>夏普比率</th><th>融资利息</th><th>现金利息</th><th>净成本</th></tr></thead>
      <tbody>{[0,5,10,25,50].map((bp,i)=>{
        const m=results.metrics["C"+i+".P0"][period];
        return <tr key={i} className={i===1?"v-main":""}><th>C{i}{i===1?" · 主情景":""}</th>
          <td>{bp} bp</td><td>{pct(m.cagr)}</td><td>{pct(m.mdd)}</td><td>{num(m.sharpe)}</td>
          <td>{usd(m.finance)}</td><td>{usd(m.interest)}</td><td>{usd(m.net_cost)}</td></tr>;
      })}</tbody></table>
    </div>
    <p>单边费用包括佣金、半价差与滑点。各情景的现金和融资利率也会变化，不能把收益差全部归因于交易费。</p>
  </>;
}

const labels:Record<string,string> = {
  complete:"数据完整性", oos:"样本外交易日", locked:"锁定期交易日", cycles:"完整周期", locked_cycles:"锁定期完整周期",
  stage1:"第一阶段信号", stage2:"第二阶段信号", trades:"实际调仓", regimes:"覆盖市场状态",
  sharpe0:"夏普差 · 对 B0", sharpe2:"夏普差 · 对 B2", mdd:"回撤改善 · 对 B0", relative:"回撤相对降幅 · 对 B0",
  cagr0:"年化收益差 · 对 B0",cagr2:"年化收益差 · 对 B2",positive:"夏普优于 B0 的折数",
  lock0:"锁定期夏普差 · 对 B0",lock2:"锁定期夏普差 · 对 B2",lock_mdd:"锁定期回撤改善 · 对 B0",
  lock_cagr:"锁定期年化收益差 · 对 B0",c2_sharpe:"C2 夏普差 · 对 B0",c2_mdd:"C2 回撤改善 · 对 B0",
  robust:"通过稳健性检查的阈值组合",ci0:"夏普差 95% 区间下限 · 对 B0",ci2:"夏普差 95% 区间下限 · 对 B2",
};
function checkValue(k:string,v:Check["value"]) {
  if(v==null) return "缺失";
  if(typeof v==="boolean") return v?"完整":"不完整";
  if(["mdd","cagr0","cagr2","lock_mdd","lock_cagr","c2_mdd"].includes(k)) return (v*100).toFixed(2)+" 个百分点";
  if(k==="relative") return pct(v);
  return Number.isInteger(v)?String(v):num(v);
}
function Conditions({results}:{results:Results}) {
  const [all, show] = useState(false);
  const keys = Object.keys(labels).filter(k=>all||!results.checks[k].passed);
  return <>
    <div className="v-row">
      <h3>冻结协议 · {keys.length} 项{all?"条件":"未通过"}</h3>
      <label><input type="checkbox" checked={all} onChange={e=>show(e.target.checked)}/> 显示全部条件</label>
    </div>
    <p>条件覆盖整个实验，逐项使用离线报告的判定结果。即使部分指标达标，也不能据此确认策略有效。</p>
    <div className="v-scroll" role="region" aria-label="验证条件明细" tabIndex={0}>
      <table><thead><tr><th>条件</th><th>实际值</th><th>要求</th><th>结果</th></tr></thead>
      <tbody>{keys.map(k=>{
        const c=results.checks[k];
        return <tr key={k}><th>{labels[k]}</th><td>{checkValue(k,c.value)}</td>
          <td>{k!=="complete" && (c.op===">"?"> ":"≥ ")}{checkValue(k,c.threshold)}</td>
          <td className={c.passed?"v-ok":"v-warn"}>{c.passed?"通过":"未通过"}</td></tr>;
      })}</tbody></table>
    </div>
    <p>完整 B5 与 R17 四维历史尚未检验。历史窗口已知，锁定的是检验流程，前瞻有效性仍待观察。</p>
  </>;
}

const receiptStates:Record<string,string> = {
  TIMELY:"按时收到", MISSING:"缺失", EARLY:"过早", LATE:"迟到", PENDING:"等待采集",
  NETWORK_ERROR:"网络异常",HTTP_ERROR:"来源异常",STALE:"行情过旧",INVALID:"格式异常",
  WAITING_INPUT:"等待已批准的策略观测", INPUT_BLOCKED:"观测校验失败，保留此前结果", OFF:"未处理策略观测",
  INPUT_BEHIND:"观测尚未覆盖最新收盘日，以下为上次评估",
};

function Receipts({report}:{report:Report}) {
  const w=report.watch;
  return <section className="v-receipts">
    <h3>前瞻行情采集</h3>
    {report.watch_error ? <p role="alert">采集记录不可用，请核对运行编号与报告目录。</p> :
      !w ? <p>尚无采集检查记录。请在本机运行 R18 前瞻采集工具。</p> : <>
        <p>上次检查 {new Date(w.checked_at).toLocaleString("zh-CN",{hour12:false})} · {w.collecting?"已检查采集窗口":"仅核对已有回执"}</p>
        <div className="v-feed">
          <span>双源齐全 <b>{w.complete} / {w.expected} 日</b></span>
          <span>相邻完整 <b>{w.pairs} 对</b></span>
          {Object.entries(w.feeds).map(([symbol,status])=><span key={symbol}>{w.session} · {symbol} <b className={status==="TIMELY"?"v-ok":"v-warn"}>{receiptStates[status]??status}</b></span>)}
        </div>
        {w.gaps.length>0 && <p>最近未齐日期　{w.gaps.join("、")}</p>}
        <p>含冻结日收盘基线。仅核对本机接收时间，未认证行情终值或官方首次发布时间。</p>
        <p role="status" className={w.monitor==="INPUT_BLOCKED"?"v-warn":""}>上次观测处理 · {receiptStates[w.monitor]??states[w.monitor]??w.monitor}</p>
      </>}
  </section>;
}

function Monitoring({monitor:m}:{monitor:Monitor|null}) {
  return <>
    <h3><Activity size={18} aria-hidden/> 前瞻监控 · {m?states[m.state]:"尚未启动"}</h3>
    {!m ? <p>当前研究库没有冻结后的观测记录。历史回测不会填入前瞻窗口。</p> :
      <p>{m.level==="L0"?"合成演练":m.level==="L3"?"前瞻观测":"数据受阻"} · {m.side?sideName[m.side]:"未指定情景"}
        {" · "}覆盖 {m.coverage??"未知"} 个交易日。监控使用记录中固定的情景，独立于上方的历史对照。</p>}
    <div role="region" aria-label="前瞻监控窗口" tabIndex={0} className="v-scroll">
      <table><thead><tr><th>滚动窗口</th><th>对 B0 超额收益</th><th>夏普差 · B0</th><th>夏普差 · B2</th><th>最大回撤</th><th>调仓</th></tr></thead>
      <tbody>{["63","126","252"].map(n=>{
        const w=m?.windows[n];
        return <tr key={n}><th>{n} 个交易日</th>{w?<><td>{pct(w.excess)}</td><td>{num(w.sharpe0)}</td>
          <td>{num(w.sharpe2)}</td><td>{pct(w.mdd)}</td><td>{w.trades}</td></>:<td colSpan={5}>暂无完整窗口</td>}</tr>;
      })}</tbody></table>
    </div>
    {m && <p>首次复核 {m.first_review??"—"}　首次失效 {m.first_invalid??"—"}　成本复核 {m.cost_review==null?"未知":m.cost_review?"需复核":"未触发"}</p>}
    <p>常规评估至少需要 126 个交易日和 5 次执行。此处只读展示离线结果，不会自动暂停交易或调整仓位。</p>
  </>;
}

export default function Validation({refreshKey,onRetry}:ViewProps) {
  const [side, choose] = useState<"U"|"L">("U");
  const [period,pick] = useState("OOS");
  const [tab,select] = useState(0);
  const windowSelect = useRef<HTMLSelectElement>(null);
  const {data,loading,error}=useApiResource<Report>("/api/v1/research/r18?side="+side,refreshKey);
  const report=data?.side===side?data:null;
  const results=report?.results;
  const metric=results?.metrics["C1.P0"][period];
  const count=results?Object.values(results.checks).filter(c=>!c.passed).length:0;
  return <section className="validation">
    <div className="v-row v-head">
      <div><h2>VIX 两阶段策略</h2><p>R18 · SPY 样本外验证 {report && " · "+(report.level==="L0"?"L0 合成样本":"L1 历史价格")}</p></div>
      <div role="group" aria-label="初始资金情景" className="v-switch">
        {(["U","L"] as const).map(s=><button key={s} aria-pressed={side===s} onClick={()=>choose(s)}>{sideName[s]}</button>)}
      </div>
    </div>
    {loading || (data&&!report) ? <LoadingBlock rows={7}/> : error ? <ErrorBlock message={error} onRetry={onRetry}/> :
      !report || !results || !metric ? <div className="v-empty" role="status">
        <Database size={28} aria-hidden/>
        <h3>{report?states[report.state]:"暂无离线研究报告"}</h3>
        <p>{report?"请检查离线计算记录，完成后刷新页面。":"请先生成 R18 研究库并配置报告目录。此页面不会启动回测或下载行情。"}</p>
      </div> : <>
      <div className="v-alert">
        <CircleAlert size={18} aria-hidden/>
        <div><strong>{states[results.evidence]}</strong>　{report.level==="L0"?"仅供合成样本演练。":"仅含价格收益，分红和历史首次可得时间未核实。"}
          {results.blockers.includes("INCOMPLETE_OPEN")&&"开盘价不完整。"}不能据此确认策略有效。</div>
        {tab!==2 && <button onClick={()=>select(2)}>查看 {count} 项未通过条件 <ArrowRight size={15}/></button>}
      </div>
      <div className="v-tabs" role="group" aria-label="报告内容">
        {tabs.map((name,i)=><button key={name} aria-pressed={tab===i} onClick={()=>select(i)}>{name}</button>)}
      </div>
      {tab<2 && <div className="v-row v-period">
        <select ref={windowSelect} aria-label="评估窗口" value={period} onChange={e=>pick(e.target.value)}>
          <option value="OOS">完整样本外</option><option value="locked">锁定期 F4–F5</option>
          {folds.map(f=><option key={f} value={f}>{f} · 第 {f.slice(1)} 折</option>)}
        </select>
        <span aria-live="polite">{metric.first} 至 {metric.last}　{metric.n} 个交易日</span>
      </div>}
      {tab===0 && <Performance results={results} period={period} pick={value=>{
        pick(value);
        windowSelect.current?.focus({preventScroll:true});
        windowSelect.current?.scrollIntoView({block:"start"});
      }}/>}
      {tab===1 && <Costs results={results} period={period}/>}
      {tab===2 && <Conditions results={results}/>}
      {tab===3 && <><Receipts report={report}/><Monitoring monitor={results.monitor}/></>}
      <details className="v-source"><summary>报告来源与版本</summary>
        <p>工程计算通过 · {report.protocol} · 生成时 pios_core {report.core}</p>
        <p>运行编号　{report.run_id}</p><p>数据快照　{report.snapshot}</p>
      </details>
    </>}
  </section>;
}
