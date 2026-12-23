import { pools, type Horizon } from "./labels";
import OpportunityReviews from "./OpportunityReviews";
import Comparison from "./Comparison";
import SimulationOrders from "./SimulationOrders";
import DecisionReview from "./DecisionReview";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { postLocal, useApiResource } from "../api";
import { ErrorBlock, LoadingBlock } from "../components/Shared";
import "./evidence.css";
import "./opportunities.css";

const root = "research/opportunities";
const periods = { short: "数日到数周", medium: "数月到一年", core: "五至十年或更久" };
const cases = [["bear","悲观"], ["base","基准"], ["bull","乐观"]] as const;

type Scenario = { target:string; probability_pct:string; assumption:string; basis:string };
type Estimate = Record<"bear"|"base"|"bull", Scenario> & {
  current:string; source:string; fees:string|null; dividend:string|null;
};
type Snapshot = {
  item:{asset_id:string; horizon:Horizon; as_of:string; due:string; thesis:string; uncertainty:string; estimate:Estimate|null};
  result:{weighted:string; price_pct:string; net_pct:string|null}|null;
};
type Revision = Snapshot & {version:number; recorded_at:string};
type Board = {can_edit:boolean; can_decide:boolean; assets:Record<string,string>; rows:Revision[]};
type Props = {targetDate:string; refreshKey:number; onRetry:()=>void};

function Returns({result}:Pick<Snapshot,"result">) {
  return result ? <div className="opp-result">
    <span>加权目标价 <b>{result.weighted}</b></span>
    <span>预期价格收益 <b>{result.price_pct}%</b></span>
    <span>含息扣费收益 <b>{result.net_pct === null ? "未估算" : result.net_pct+"%"}</b></span>
  </div> : <p>定性观察 · 暂不计算收益</p>;
}

function Detail({item,result}:Snapshot) {
  const m = item.estimate;
  return <div className="ev-detail">
    <p>{item.as_of} 至 {item.due} {m && " · 现价 "+m.current+" USD · "+m.source}</p>
    <dl><div><dt>判断与变更理由</dt><dd>{item.thesis}</dd></div>
      <div><dt>上下行与不确定性</dt><dd>{item.uncertainty}</dd></div></dl>
    {m && <>
      {cases.map(([k,label])=><div key={k} className="opp-line">
        <strong>{label} · {m[k].target} USD · {m[k].probability_pct}%</strong>
        <span>{m[k].assumption}</span><p>概率依据 · {m[k].basis}</p>
      </div>)}
      <p>每股股息 {m.dividend ?? "未知"} · 往返费用 {m.fees ?? "未知"} USD</p>
    </>}
    <Returns result={result}/>
  </div>;
}

function Editor({board,horizon,prior,today,close,saved}:{
  board:Board; horizon:Horizon; prior?:Revision; today:string; close:()=>void; saved:(v:number)=>void;
}) {
  const item = prior?.item;
  const m = item?.estimate;
  const [numeric,setNumeric] = useState(!!m);
  const [preview,setPreview] = useState<(Snapshot & {token:string})|null>(null);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(()=>{
    heading.current?.focus({preventScroll:true});
    heading.current?.scrollIntoView({block:"start"});
  },[preview]);
  const choices = Object.entries(board.assets).filter(([id])=>item ? id===item.asset_id :
    !board.rows.some(r=>r.item.horizon===horizon && r.item.asset_id===id));
  async function submit(e:FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const get = (name:string)=>String(form.get(name) ?? "").trim();
    setBusy(true); setError("");
    try {
      if (preview) {
        const done = await postLocal<{version:number}>(root+"/confirm",{token:preview.token});
        saved(done.version);
        return;
      }
      const estimate = numeric ? {
        current:get("current"), source:get("source"), dividend:get("dividend") || null, fees:get("fees") || null,
        ...Object.fromEntries(cases.map(([k])=>[k,{
          target:get(k+"Target"), probability_pct:get(k+"Pct"),
          assumption:get(k+"Assumption"), basis:get(k+"Basis"),
        }])),
      } : null;
      setPreview(await postLocal<Snapshot & {token:string}>(root+"/preview",{
        horizon, previous:prior?.version ?? 0, asset_id:get("asset_id"), as_of:get("as_of"),
        due:get("due"), thesis:get("thesis"), uncertainty:get("uncertainty"), estimate,
      }));
    } catch (err) {
      setPreview(null); setError(err instanceof Error ? err.message.replace(/^Value error, /,"") : "未能保存");
    } finally { setBusy(false); }
  }
  return <form className="ev-editor" onSubmit={submit} onChange={()=>setError("")}>
    <h3 ref={heading} tabIndex={-1}>{pools[horizon]} · {preview ? board.assets[preview.item.asset_id]+" 预览" : prior ? "修订判断" : "新增机会"}</h3>
    <fieldset disabled={busy || !!preview} hidden={!!preview}>
      <div className="ev-fields">
        <label>研究标的<select name="asset_id" required>{choices.map(([id,s])=><option value={id} key={id}>{s}</option>)}</select></label>
        <label>观察日<input name="as_of" type="date" required max={today} defaultValue={item?.as_of ?? today}/></label>
        <label>目标日<input name="due" type="date" required defaultValue={item?.due}/></label>
      </div>
      <div className="ev-fields">
        <label>判断与变更理由<textarea name="thesis" required maxLength={600} defaultValue={item?.thesis}/></label>
        <label>上下行与不确定性<textarea name="uncertainty" required maxLength={600} defaultValue={item?.uncertainty}/></label>
      </div>
      <label><input type="checkbox" checked={numeric} onChange={e=>setNumeric(e.target.checked)}/> 有概率依据，计算三情景收益</label>
      <fieldset hidden={!numeric} disabled={!numeric}>
        <p>均按每股美元填写。股息和费用未知可留空，确定没有请填 0。</p>
        <div className="ev-fields opp-price">
          <label>观察日现价<input name="current" required inputMode="decimal" defaultValue={m?.current}/></label>
          <label>价格来源<input name="source" required maxLength={600} defaultValue={m?.source}/></label>
          <label>期内股息<input name="dividend" inputMode="decimal" defaultValue={m?.dividend ?? ""}/></label>
          <label>往返费用<input name="fees" inputMode="decimal" defaultValue={m?.fees ?? ""}/></label>
        </div>
        {cases.map(([k,label])=><div className="opp-case" key={k} role="group" aria-label={label+"情景"}>
          <strong>{label}</strong>
          <label>目标价<input name={k+"Target"} required inputMode="decimal" defaultValue={m?.[k].target}/></label>
          <label>概率 %<input name={k+"Pct"} required inputMode="decimal" defaultValue={m?.[k].probability_pct}/></label>
          <label>核心假设<input name={k+"Assumption"} required maxLength={600} defaultValue={m?.[k].assumption}/></label>
          <label>概率依据<input name={k+"Basis"} required maxLength={600} defaultValue={m?.[k].basis}/></label>
        </div>)}
        <small>三项概率合计须为 100%。价格收益不含股息与费用，均为期内收益。</small>
      </fieldset>
    </fieldset>
    {preview && <Detail {...preview}/>}
    {error && <p role="alert">{error}</p>}
    <div className="ev-actions">
      <button className="primary-button" disabled={busy}>{preview ? "确认保存" : "预览判断"}</button>
      {preview && <button type="button" disabled={busy} onClick={()=>setPreview(null)}>返回修改</button>}
      <button type="button" disabled={busy} onClick={close}>取消</button>
    </div>
  </form>;
}

function Pool({targetDate,refreshKey,onRetry}:Props) {
  const params = new URLSearchParams(window.location.search);
  const requested = params.get("horizon");
  const [horizon,pick] = useState<Horizon>(requested === "medium" || requested === "core" ? requested : "short");
  const target = useRef<HTMLElement>(null);
  const [asset,selectAsset] = useState(params.get("asset"));
  const [compare,toggleCompare] = useState(false);
  const [decisions,refreshDecisions] = useState(0);
  const [edit,setEdit] = useState<{prior?:Revision}|null>(null);
  const [version,reload] = useState(0);
  const [message,notify] = useState("");
  const {data,loading,error} = useApiResource<Board>("/api/v1/"+root+"?day="+targetDate, refreshKey+version);
  useEffect(() => {
    if (data && target.current) {
      target.current.focus({preventScroll:true});
      target.current.scrollIntoView({block:"center"});
      selectAsset(null);
    }
  }, [data]);
  if (loading) return <LoadingBlock/>;
  if (!data) return <ErrorBlock message={error ?? "读取失败"} onRetry={onRetry}/>;
  const rows = data.rows.filter(r=>r.item.horizon===horizon);
  const ids = [...new Set(rows.map(r=>r.item.asset_id))];
  return <section className="evidence opportunities">
    <div className="ev-heading"><h2>机会池</h2>
      <p>仅供研究 · 不占用预算，不提交订单</p>
      <a href="/wealth">返回投资总览</a>
    </div>
    {message && <p role="status">{message}</p>}
    {edit && data.can_edit ? <Editor board={data} horizon={horizon} prior={edit.prior} today={targetDate}
      close={()=>setEdit(null)} saved={v=>{setEdit(null); notify("已保存判断 V"+v); reload(n=>n+1);}}/> : <>
      <div className="ev-tools">
        {(Object.keys(pools) as Horizon[]).map(k=><button key={k} aria-pressed={horizon===k}
          onClick={()=>{pick(k); notify("");}}>{pools[k]}</button>)}
        <small>{periods[horizon]} · {ids.length} 个标的</small>
        {data.can_edit && ids.length<Object.keys(data.assets).length && <button className="primary-button"
          onClick={()=>{setEdit({}); notify("");}}>新增机会</button>}
      </div>
      {data.can_decide && <>
        <button aria-expanded={compare} onClick={()=>toggleCompare(!compare)}>
          {compare ? "收起机会比较" : "跨期限比较机会"}
        </button>
        {compare && <Comparison revision={decisions+refreshKey+version} onRefresh={()=>reload(n=>n+1)}/>}
        <SimulationOrders/>
      </>}
      {data.can_decide && <OpportunityReviews/>}
      {!ids.length && <div className="ev-empty">截至 {targetDate}，暂无{pools[horizon]}机会</div>}
      {ids.map(id=>{
        const [latest,...past] = rows.filter(r=>r.item.asset_id===id);
        return <article key={id} ref={id===asset ? target : undefined} tabIndex={-1}>
          <div className="ev-heading">
            <h3>{data.assets[id]} <small>V{latest.version} · {latest.item.due} 到期</small></h3>
            {data.can_edit && <button onClick={()=>{setEdit({prior:latest}); notify("");}}>修订判断</button>}
          </div>
          <div>{latest.item.thesis}</div>
          <Returns {...latest}/>
          <details><summary>查看假设与历史版本</summary>
            {[latest,...past].map(row=><section key={row.version}>
              <h4>V{row.version} · {row.recorded_at.slice(0,16).replace("T"," ")} 新加坡时间</h4>
              <Detail {...row}/>
            </section>)}
          </details>
          {data.can_decide && <DecisionReview key={horizon+":"+latest.version} asset={id} horizon={horizon}
            version={latest.version} onRetry={onRetry} onSaved={()=>refreshDecisions(n=>n+1)}/>}
        </article>;
      })}
    </>}
  </section>;
}

export default function Opportunities(props:Props) {
  return <Pool key={props.targetDate} {...props}/>;
}
