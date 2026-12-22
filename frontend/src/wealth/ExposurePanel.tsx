import StressPanel from "./StressPanel";
import {useState} from "react";
import {postLocal} from "../api";

const dimensions = {symbol:"个股",industry:"行业",region:"地区",currency:"币种",ai:"AI 产业链",factor:"共同因子"};
type Dimension = keyof typeof dimensions;
type Row = {label:string|null;direct:string;indirect:string;total:string;pct:string|null};
type Fund = {name:string;exchange:string;identifier:string;source:string;
  edition:{disclosed:string;available:string;revision:number}|null};
type Report = {version:number;adjustable:string[];day:string;base:string;net:string|null;issues:string[];
  coverage_pct:string|null;unknown:string;fund_value:string;residuals:Record<string,string>;
  selected:Record<string,Fund>;groups:Record<Dimension,Row[]>;
  unpriced:{symbol:string;currency:string;quantity:string;original:string|null}[]};
const pretty = (v:string|null)=>v==null?"—":v.replace(/(\.\d*?)0+$/,"$1").replace(/\.$/,"");
const pct = (v:string|null)=>v==null?"—":pretty(v)+"%";
const example = {stocks:{NVDA:{industry:"芯片",region:"美国",currency:"USD",ai:"算力",factors:["科技","成长"]}},
  funds:{TESTA:{name:"测试基金 A",exchange:"TEST",identifier:"TEST-A",source:"测试披露",valid_from:"2025-01-01",
    editions:[{disclosed:"2025-02-25",available:"2025-02-27",revision:1,components:[{symbol:"NVDA",weight_pct:"8"}]}]}}};

export default function ExposurePanel({version,back}:{version:number;back:()=>void}) {
  const [upload,reset]=useState(0);
  const [source,setSource]=useState<object|null>(null);
  const [report,setReport] = useState<Report|null>(null);
  const [dim,choose] = useState<Dimension>("symbol");
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  async function load(file:File) {
    setBusy(true);setError("");setReport(null);setSource(null);reset(n=>n+1);
    try {
      const body=JSON.parse(await file.text());
      if (!body?.stocks || !body?.funds || "version" in body) throw new Error("请使用包含 stocks 和 funds 的成分文件，估值版本由页面指定。");
      setReport(await postLocal<Report>("accounts/wealth/exposure",{...body,version}));
      setSource(body);
    } catch(e) {
      setError(e instanceof SyntaxError?"文件不是有效的 JSON":e instanceof Error?e.message:"读取失败");
    } finally {setBusy(false);}
  }
  const rows=report?.groups[dim].slice().sort((a,b)=>a.label===null?1:b.label===null?-1:Number(b.total)-Number(a.total));
  return <>
    <div className="w-actions">
      <button onClick={back}>← 财富战略</button>
      <span>已保存估值 V{version}</span>
      <a download="etf-example.json" href={"data:application/json;charset=utf-8,"+encodeURIComponent(JSON.stringify(example,null,2))}>下载示例文件</a>
    </div>
    <section>
      <h2>导入基金成分与股票分类</h2>
      <p>将快照中的每只证券列入 stocks 或 funds。只使用估值日已可获知的披露。文件仅用于本次计算，请保留原件以便重放。</p>
      <input aria-label="成分文件" disabled={busy} type="file" accept=".json,application/json"
        onChange={e=>{const file=e.target.files?.[0];if(file)void load(file);e.target.value="";}}/>
      {busy && <p role="status">正在核对成分…</p>}
      {error && <p role="alert">{error}</p>}
    </section>
    {report && <>
      <section>
        <div className="w-row"><h2>{report.day} · {report.base}</h2>
          <select aria-label="敞口维度" value={dim} onChange={e=>choose(e.target.value as Dimension)}>
            {Object.entries(dimensions).map(([k,v])=><option key={k} value={k}>{v}</option>)}
          </select>
        </div>
        <div className="w-grid">
          <div>组合净值<strong>{pretty(report.net)}</strong></div>
          <div>已计价 ETF 覆盖率<strong>{pct(report.coverage_pct)}</strong></div>
          <div>待穿透金额<strong>{pretty(report.unknown)}</strong></div>
        </div>
        {report.issues.map(t=><p className="w-warning" key={t}>{t}</p>)}
        {report.unpriced.map((r,i)=><p key={i}>未折算 · {r.symbol}　{r.original===null?r.quantity+" 份，缺少报价，市值未知":pretty(r.original)+" "+r.currency}</p>)}
        <p>仅统计已计价证券。未披露时，已知敞口仅为下限。未知项包括未披露余额及缺少分类的部分。{dim==="factor"?"因子可重叠，请勿相加。":""}</p>
        <div className="ex-row budget-head"><span>{dimensions[dim]}</span><span>直接</span><span>间接</span><span>合计</span><span>占净值</span></div>
        {rows?.map(r=><div className="ex-row" key={JSON.stringify(r.label)}>
          <b className={r.label===null?"w-warning":""}>{r.label??"未知"}</b>
          <span><small>直接</small>{pretty(r.direct)}</span><span><small>间接</small>{pretty(r.indirect)}</span>
          <span><small>合计</small>{pretty(r.total)}</span><span><small>占净值</small>{pct(r.pct)}</span>
        </div>)}
      </section>
      {Object.entries(report.selected).map(([symbol,f])=><section key={symbol}>
        <h2>{symbol} · {f.name}</h2>
        <p>{f.exchange} · {f.identifier} · {f.source}</p>
        <p>{f.edition?"披露 "+f.edition.disclosed+" · 可获知 "+f.edition.available+" · 修订 V"+f.edition.revision:"估值日无可用披露"} · 待穿透 {pretty(report.residuals[symbol])}</p>
      </section>)}
    </>}
    <StressPanel key={upload} version={version} file={source}
      symbols={report?.net && Number(report.net)>0?report.adjustable:[]}/>
  </>;
}
