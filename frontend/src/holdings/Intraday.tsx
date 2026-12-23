import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { postLocal, useApiResource } from "../api";
import { Metrics } from "../components/Records";
import { ErrorBlock, LoadingBlock, SectionHeader, ToneValue } from "../components/Shared";
import { signedTone } from "../format";
import "./intraday.css";

const endpoint = "holdings/intraday";
type Fill = {id:number; buy:boolean; quantity:string; price:string; fee:string};
type Link = {buy_id:number; sell_id:number; quantity:string};
type Match = Link & {gross:string; net:string; buy_fee:string; sell_fee:string; return_pct:string};
export type Day = {
  symbol:string; day:string; version:number; manual:boolean; issue:string|null;
  invalid_pairs?:Link[]; pairs:Match[]; fills:Fill[]; remaining:{id:number; quantity:string}[];
};
type Totals = {count:number; wins:number; gross:string; fees:string; net:string};
type Board = {
  revision:number; writable:boolean; symbols:string[];
  sections:{currency:string; totals:Totals|null; days:Day[]}[];
};

function gain(amount:string) {
  return <ToneValue tone={signedTone(Number(amount))}>{Number(amount)>0 ? "+" : ""}{amount}</ToneValue>;
}

export function Details({day}:{day:Day}) {
  const byId = new Map(day.fills.map(f=>[f.id,f]));
  return <>
    {!day.pairs.length && <p className="ledger-note">没有已配对的成交，当日不计入做 T 收益。</p>}
    {day.pairs.map(pair=><div className="trip-match" key={pair.buy_id+":"+pair.sell_id}>
      <div><b>{pair.buy_id<pair.sell_id ? "先买后卖" : "先卖后买"}</b><small>{pair.quantity} 股</small></div>
      <div>买入 {byId.get(pair.buy_id)?.price}<small>#{pair.buy_id} · 费用 {pair.buy_fee}</small></div>
      <div>卖出 {byId.get(pair.sell_id)?.price}<small>#{pair.sell_id} · 费用 {pair.sell_fee}</small></div>
      <div>毛收益 {gain(pair.gross)}<small>净收益率 {pair.return_pct}%</small></div>
      <div>净收益 <strong>{gain(pair.net)}</strong></div>
    </div>)}
    {!!day.remaining.length && <p className="ledger-note">未配对 · {day.remaining.map(r=>
      "#"+r.id+" "+(byId.get(r.id)?.buy ? "买入 " : "卖出 ")+r.quantity+" 股").join("，")}</p>}
  </>;
}

function InvalidPairs({day}:{day:Day}) {
  return <>
    <p role="alert">{day.issue}，此日未计入做 T 汇总。</p>
    {day.invalid_pairs?.map((pair,i)=><p className="ledger-note" key={i}>
      原配对 · 买入 #{pair.buy_id} / 卖出 #{pair.sell_id} · {pair.quantity} 股
    </p>)}
  </>;
}

export function ReviewDay({day,currency,writable,revision,saved,account}:{
  day:Day; currency:string; writable:boolean; account?:string; revision:number; saved:()=>void;
}) {
  const [editing,edit]=useState(false);
  return <div className="trip-day">
    <div className="holding-actions">
      <strong>{day.symbol}</strong><span>{day.day}</span><span>{day.manual?"手动配对":"自动配对"}</span>
      {writable && (currency!=="XXX" || day.issue) &&
        <button type="button" className="text-command" onClick={()=>edit(true)}>
          {day.issue?"核对失效配对":"调整配对"}
        </button>}
    </div>
    {day.issue?<InvalidPairs day={day}/>:<Details day={day}/>}
    {editing && <Editor account={account} day={day} currency={currency} revision={revision} close={()=>edit(false)}
      saved={()=>{edit(false);saved()}}/>}
  </div>;
}

function Editor({day,currency,revision,close,saved,account}:{
  day:Day;currency:string;account?:string;revision:number;close:()=>void;saved:()=>void;
}) {
  const ref=useRef<HTMLDialogElement>(null);
  const [pairs,setPairs]=useState<Link[]>(()=>day.pairs.map(({buy_id,sell_id,quantity})=>({buy_id,sell_id,quantity})));
  const [preview,setPreview]=useState<{day:Day;totals:Totals;selection:Link[]|null}|null>(null);
  const [error,setError]=useState("");
  const [busy,setBusy]=useState(false);
  const buys=day.fills.filter(f=>f.buy), sells=day.fills.filter(f=>!f.buy);
  const canPair=currency!=="XXX" && !!buys.length && !!sells.length;
  useEffect(()=>{ref.current?.showModal();},[]);
  function update(i:number,patch:Partial<Link>){
    setError("");setPairs(pairs.map((r,j)=>j===i ? {...r,...patch} : r));
  }
  async function submit(selection:Link[]|null,save=false){
    setBusy(true);setError("");
    try {
      const result=await postLocal<{day:Day;totals:Totals}>(account?"accounts/"+account+"/intraday":endpoint,{
        symbol:day.symbol,day:day.day,revision,version:day.version,pairs:selection,save,
      });
      if(save) saved();
      else {setPreview({...result,selection});ref.current?.scrollTo(0,0);}
    } catch(err){setError((err as Error).message);}
    finally{setBusy(false);}
  }
  return <dialog ref={ref} className="watch-editor ledger-editor trip-dialog" aria-labelledby="trip-title"
    onCancel={e=>{e.preventDefault();if(!busy) close();}}>
    <form onSubmit={e=>{e.preventDefault();if(!busy && (preview || canPair)) void (preview ? submit(preview.selection,true) : submit(pairs));}}>
      <header><h2 id="trip-title">{preview ? "核对配对" : "调整做 T 配对"}</h2>
        <button type="button" className="icon-button" aria-label="关闭" disabled={busy} onClick={close}><X size={18}/></button>
      </header>
      <strong>{day.symbol} · {day.day} · {currency}</strong>
      {preview ? <>
        <p className="ledger-note">{preview.selection===null ? "恢复自动配对" : "手动配对"} · 本日净收益 {gain(preview.totals.net)} · 双边费用 {preview.totals.fees}</p>
        <Details day={preview.day}/>
      </> : <>
        {day.issue && <InvalidPairs day={day}/>}
        {canPair && <p className="ledger-note">手动配对会替换这一天的全部配对。未配对数量不计收益，移除所有配对可排除这一天。原始流水和持仓不会改变。</p>}
        {canPair ? <>
          {pairs.map((r,i)=><div className="trip-input" key={i}>
            {(["buy_id","sell_id"] as const).map(key=><label key={key}>{key==="buy_id"?"买入":"卖出"}流水
              <select value={r[key]} required disabled={busy} onChange={e=>update(i,{[key]:Number(e.target.value)})}>
                {(key==="buy_id"?buys:sells).map(f=><option key={f.id} value={f.id}>#{f.id} · {f.quantity} 股 × {f.price} · 费 {f.fee}</option>)}
              </select></label>)}
            <label>配对数量<input required type="number" min="0.000001" step="0.000001" value={r.quantity}
              disabled={busy} onChange={e=>update(i,{quantity:e.target.value})}/></label>
            <button type="button" className="text-command" disabled={busy}
              onClick={()=>{setPairs(pairs.filter((_,j)=>i!==j));setError("");}}>移除</button>
          </div>)}
          {!pairs.length && <p>当前未选择配对，保存后将排除这一天。</p>}
          <button type="button" className="secondary-button" disabled={busy}
            onClick={()=>setPairs([...pairs,{buy_id:buys[0].id,sell_id:sells[0].id,quantity:""}])}>添加配对</button>
        </> : <p>恢复自动配对只会重置当日配对设置，保留原流水和历史版本。</p>}
        <button type="button" className="text-command" disabled={busy} onClick={()=>submit(null)}>恢复自动配对</button>
      </>}
      {!!error && <div role="alert">{error}</div>}
      <footer>
        <button type="button" className="text-command" disabled={busy} onClick={()=>{if(preview){setPreview(null);setError("");}else close();}}>
          {preview ? "返回调整" : "取消"}
        </button>
        {(preview || canPair) && <button className="primary-button" disabled={busy}>
          {busy?"处理中…":preview?"确认保存":"预览收益"}
        </button>}
      </footer>
    </form>
  </dialog>;
}

export function Intraday({revision}:{revision:number}) {
  const [symbol,filter]=useState("");
  const [tick,reload]=useState(0);
  const [editing,edit]=useState<{day:Day;currency:string}|null>(null);
  const [message,notify]=useState("");
  const {data,loading,error}=useApiResource<Board>("/api/v1/"+endpoint+"?current=true"+(symbol?"&symbol="+encodeURIComponent(symbol):""),tick);
  return <section className="workspace-section trip-board">
    <SectionHeader title="做 T 收益" subtitle="独立统计 · 不重复计入累计盈亏">
      <select aria-label="做 T 标的" value={symbol} onChange={e=>{filter(e.target.value);notify("");}}>
        <option value="">全部标的</option>
        {(data?.symbols ?? (symbol?[symbol]:[])).map(s=><option key={s} value={s}>{s}</option>)}
      </select>
    </SectionHeader>
    <p className="ledger-note">按同日流水顺序就近匹配反向成交，部分配对按数量分摊买卖双方费用。净收益率以含费买入金额为基数。</p>
    {message && <p role="status">{message}</p>}
    {loading ? <LoadingBlock/> : !data ? <ErrorBlock message={error ?? "读取失败"} onRetry={()=>reload(t=>t+1)}/> :
      data.revision!==revision ? <p role="alert">持仓已变化，请刷新页面后查看。</p> :
      !data.sections.length ? <p className="ledger-note">暂无同一标的在同一天的买入和卖出记录。期初持仓不参与配对。</p> :
      data.sections.map(s=><div key={s.currency}>
        <h3>{s.currency==="XXX" ? "币种待核对" : s.currency}</h3>
        {s.days.some(d=>d.issue) && <p role="alert">有配对需要复核，下方统计已排除有问题的日期。</p>}
        {s.totals && <Metrics items={{"做 T 净收益":gain(s.totals.net),毛收益:gain(s.totals.gross),
          双边佣金及费用:s.totals.fees,盈利配对数:s.totals.wins+" / "+s.totals.count}}/>}
        {s.days.map(d=><div key={d.symbol+d.day} className="trip-day">
          <div className="holding-actions"><strong>{d.symbol}</strong><span>{d.day}</span>
            <span>{d.manual?"手动配对":"自动配对"}</span>
            {data.writable && s.totals && <button className="text-command" onClick={()=>{edit({day:d,currency:s.currency});notify("");}}>调整配对</button>}
          </div>
          {d.issue ? <InvalidPairs day={d}/> : <Details day={d}/>}
        </div>)}
      </div>)}
    {editing && <Editor {...editing} revision={revision} close={()=>edit(null)}
      saved={()=>{edit(null);notify("配对已保存，原始流水和持仓未变。");reload(t=>t+1);}}/>}
  </section>;
}
