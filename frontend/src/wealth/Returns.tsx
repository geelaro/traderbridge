import { useMemo, useState, type PointerEvent } from "react";
import { useApiResource } from "../api";
import "./returns.css";

type Rate = number|null;
type Point = {day:string;version:number|null;nav:string|null;flow:string;twr:Rate;benchmark:Rate;
  mark:{close:string;source:string}|null};
type Report = {
  symbol:string;base?:string;issues:string[];points:Point[];
  metrics:{twr:Rate;annual_mwr:Rate;benchmark:Rate;excess:Rate;profit:string;net_flow:string;
    drawdown:Rate;volatility:Rate;sharpe:Rate}|null;
  attribution:{stocks:Record<string,string>;sectors:Record<string,string>;residual:string;
    dividends:string;costs:string;turnover:Rate;sales:number;wins:number;losses:number;
    avg_win:string|null;avg_loss:string|null;expectancy:string|null}|null;
};
const pct = (rate:Rate)=>rate==null?"—":(rate*100).toLocaleString("zh-CN",{maximumFractionDigits:2}).replace(/^-0$/,"0")+"%";
const cash = (amount:string|null)=>amount==null?"—":Number(amount).toLocaleString("zh-CN",{maximumFractionDigits:6});

export function useReturns() {
  const [benchmark,select]=useState("SPY");
  const [period,setPeriod]=useState({start:"",end:""});
  const [revision,retry]=useState(0);
  const params=new URLSearchParams({benchmark});
  if(period.start) params.set("start",period.start);
  if(period.end) params.set("end",period.end);
  const response=useApiResource<Report>("/api/v1/accounts/performance?"+params,revision);
  const data=response.loading || response.error ? null : response.data;
  const points=data?.points??[];
  const range=points.length ? points[0].day+" – "+points[points.length-1].day : "投资账户 · 自动归档与人工快照";
  return {...response,data,range,benchmark,select,period,setPeriod,refresh:()=>retry(n=>n+1)};
}

function Trend({points,symbol}:{points:Point[];symbol:string}) {
  const [day,setDay]=useState<string|null>(null);
  const geometry=useMemo(()=>{
    if (!points.length) return null;
    const dates=points.map(p=>Date.parse(p.day));
    const start=dates[0], span=dates[dates.length-1]-start;
    const xs=dates.map(date=>span===0?50:100*(date-start)/span);
    const indices=new Map(points.map((point,i)=>[point.day,i]));
    let high=0, low=0;
    for (const p of points) {
      high=Math.max(high,p.twr??0,p.benchmark??0);
      low=Math.min(low,p.twr??0,p.benchmark??0);
    }
    const y=(n:number)=>high===low?50:100*(high-n)/(high-low);
    function line(key:"twr"|"benchmark") {
      return points.map((p,i)=>p[key]==null?"":(points[i-1]?.[key]==null?"M":"L")+xs[i]+" "+y(p[key])).join(" ");
    }
    return {xs,indices,y,high,low,twr:line("twr"),benchmark:line("benchmark")};
  },[points]);
  if (!geometry) return null;
  const {xs,indices,y,high,low}=geometry;
  const current=indices.get(day??"")??points.length-1;
  const point=points[current];
  function inspect(event:PointerEvent<HTMLDivElement>) {
    const rect=event.currentTarget.getBoundingClientRect();
    const target=100*(event.clientX-rect.left)/rect.width;
    // Valuations are chronological but weekends and missing dates leave gaps.
    let left=0, right=xs.length-1;
    while (left<right) {
      const mid=(left+right)>>>1;
      if (xs[mid]<target) left=mid+1;
      else right=mid;
    }
    const nearest=left>0 && target-xs[left-1]<=xs[left]-target?left-1:left;
    setDay(points[nearest].day);
  }
  return <>
    <div className="return-legend">
      <time>{point.day}</time>
      <span>投资账户 <strong>{pct(point.twr)}</strong></span>
      <span>{symbol} 收盘价收益 <strong>{pct(point.benchmark)}</strong></span>
    </div>
    <div className="return-plot" role="slider" tabIndex={0} aria-label="按估值日查看累计收益"
      aria-valuemin={1} aria-valuemax={points.length} aria-valuenow={current+1}
      aria-valuetext={point.day+" 投资账户 "+pct(point.twr)+" "+symbol+" "+pct(point.benchmark)}
      onPointerDown={inspect} onPointerMove={inspect}
      onKeyDown={event=>{
        const targets:Record<string,number>={
          ArrowLeft:current-1,ArrowDown:current-1,ArrowRight:current+1,ArrowUp:current+1,
          Home:0,End:points.length-1,
        };
        if (targets[event.key]===undefined) return;
        event.preventDefault();
        setDay(points[Math.max(0,Math.min(points.length-1,targets[event.key]))].day);
      }}>
      {(high===low?[0]:[high,low]).map(n=><small key={n} style={{top:y(n)+"%"}}>{pct(n)}</small>)}
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        <path d={"M0 "+y(0)+" H100"} stroke="#a5b4ba"/>
        <path d={"M"+xs[current]+" 0 V100"} stroke="var(--muted)" strokeDasharray="3 3"/>
        <path d={geometry.twr} stroke="var(--accent)" strokeWidth="2.5"/>
        <path d={geometry.benchmark} stroke="var(--qqq)" strokeWidth="2" strokeDasharray="6 5"/>
      </svg>
      {(["twr","benchmark"] as const).map(key=>point[key]!=null &&
        <i key={key} style={{left:xs[current]+"%",top:y(point[key])+"%",background:key==="twr"?"var(--accent)":"var(--qqq)"}}/>)}
    </div>
    <div className="w-row"><small>{points[0].day}</small><small>{points[points.length-1].day}</small></div>
  </>;
}

function Figures({rows}:{rows:[string,string][]}) {
  return <dl className="return-figures">{rows.map(([name,value])=>
    <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>;
}

export function ReturnsPanel({state:s}:{state:ReturnType<typeof useReturns>}) {
  const {data,period,benchmark}=s;
  const [showDays,setShowDays]=useState(false);
  const m=data?.metrics, a=data?.attribution;
  return <section className="returns-panel">
    <div className="w-row"><h2>组合绩效与基准</h2>
      <select value={benchmark} aria-label="比较基准" onChange={e=>s.select(e.target.value)}>
        {["SPY","QQQ","SMH"].map(name=><option key={name}>{name}</option>)}
      </select>
    </div>
    <details><summary>估值区间 · {s.range}</summary>
      <form className="w-actions" onSubmit={e=>{
        e.preventDefault();
        const form=new FormData(e.currentTarget);
        s.setPeriod({start:String(form.get("start")),end:String(form.get("end"))});
      }}>
        <label>开始日期<input type="date" name="start" defaultValue={period.start}/></label>
        <label>结束日期<input type="date" name="end" defaultValue={period.end}/></label>
        <button>应用区间</button>
        <button type="reset" onClick={()=>s.setPeriod({start:"",end:""})}>全部日期</button>
      </form>
    </details>
    {s.loading && <p role="status">正在核对估值与资金流水…</p>}
    {s.error && <p role="alert">{s.error} <button onClick={s.refresh}>重试</button></p>}
    {data && m && <>
      {m.twr!=null && <Trend points={data.points} symbol={benchmark}/>}
      <Figures rows={[["净盈亏 · "+data.base,cash(m.profit)],["基准收益",pct(m.benchmark)],
        ["超额收益",m.excess==null?"—":(100*m.excess).toFixed(2)+" 个百分点"]]}/>
      <details><summary>收益与风险</summary>
        <Figures rows={[["净流入",cash(m.net_flow)],["时间加权收益",pct(m.twr)],["资金加权年化",pct(m.annual_mwr)],
          ["最大回撤",pct(m.drawdown)],["年化波动率",pct(m.volatility)],["夏普比率",m.sharpe?.toFixed(2)??"—"]]}/>
        <p>按投资账户日终净值计算，入出金视为日终发生。收益含已登记分红和费用，基准仅计价格变动。按 365 天年化，夏普比率以零利率计算。</p>
      </details>
      {a && <details><summary>交易与收益归因 · {data.base}</summary>
        <Figures rows={[["分红",cash(a.dividends)],["交易及账户费用",cash(a.costs)],["双边折半换手率",pct(a.turnover)],
          ["卖出胜率",a.sales?pct(a.wins/a.sales):"—"],["平均盈利",cash(a.avg_win)],["平均亏损",cash(a.avg_loss)],
          ["每笔期望",cash(a.expectancy)],["卖出笔数",String(a.sales)],["未分配盈亏",cash(a.residual)]]}/>
        <p>卖出按移动平均成本逐笔统计。个股贡献已扣交易费用，未分配部分包括未关联个股的分红与账户费用。</p>
        {Object.entries({行业:a.sectors,个股:a.stocks}).map(([title,items])=>
          <div key={title}>{Object.entries(items).map(([name,value])=>
            <p className="w-row" key={name}><span>{title} · {name}</span><b>{cash(value)}</b></p>)}</div>)}
      </details>}
      <details onToggle={event=>setShowDays(event.currentTarget.open)}><summary>估值明细 · {data.points.length} 日</summary>
        {showDays && data.points.map(p=><div className="return-day" key={p.day}>
          <b>{p.day} · {p.version?"V"+p.version:p.nav!=null?"自动归档":"缺估值"}</b>
          <p>净值 {cash(p.nav)}　净流入 {cash(p.flow)}　累计收益 {pct(p.twr)}</p>
          <small>{benchmark} {pct(p.benchmark)}　{p.mark?cash(p.mark.close)+" · "+p.mark.source:"缺收盘价"}</small>
        </div>)}
      </details>
    </>}
    {data?.issues.map(issue=><p key={issue} className="w-warning">{issue}</p>)}
  </section>;
}
