import {useState, type FormEvent} from "react";
import {postLocal, useApiResource} from "../api";

const endpoint="accounts/wealth/stress";
const shocks=["stock","market","rates","tech","liquidity"] as const;
const names={stock:"单股",market:"全市场",rates:"利率敏感",tech:"科技估值",liquidity:"流动性"};
const defaults=["30","10","5","20","2"];
type Column={
  holding:string;cash:string;weight_pct:string;gap:string;direction:"above"|"below"|"at";
  losses:Record<typeof shocks[number],{base:string;loss:string;pct:string}>;
};
type Snapshot={
  day:string;base:string;symbol:string;unknown:string;unclassified:string;engine:string;
  rates_factor:string;tech_factor:string;comparison:Column[];
  inputs:{net:string;target:string;manual:string|null;shocks:[string,string,boolean][]};
};
type Preview={token:string;snapshot:Snapshot};
type Entry={id:number;recorded_at:string;snapshot:Snapshot & {decision:string;reason:string}};
const fmt=(s:string)=>s.replace(/(\.\d*?)0+$/,"$1").replace(/\.$/,"");
const gap={above:"高于",below:"低于",at:"达标"};

function Comparison({value:v}:{value:Snapshot}) {
  const line=(title:string,read:(c:Column)=>string)=> <tr key={title}><th scope="row">{title}</th>
    {v.comparison.map((c,i)=><td key={i}>{read(c)}</td>)}</tr>;
  return <>
    <h2>{v.symbol} · 目标 {v.inputs.target}%</h2>
    <p>{v.day} · 净值 {fmt(v.inputs.net)} {v.base} · 利率因子「{v.rates_factor}」 · 科技因子「{v.tech_factor}」</p>
    <table className="stress-table">
      <thead><tr><th>调整对比</th><th>当前</th><th>建议</th><th>{v.inputs.manual===null?"采用建议":"人工调整"}</th></tr></thead>
      <tbody>
        {line("可调直持",c=>fmt(c.holding))}
        {line("综合占比",c=>fmt(c.weight_pct)+"%")}
        {line("偏离金额",c=>gap[c.direction]+(c.direction==="at"?"":" "+fmt(c.gap)))}
        {line("可用现金",c=>fmt(c.cash))}
      </tbody>
      <tbody>{shocks.map((key,i)=>line(names[key]+" −"+v.inputs.shocks[i][1]+"%",c=>{
        const r=c.losses[key];
        return r.base==="0.000000"?"—":fmt(r.loss)+"\n"+fmt(r.pct)+"%";
      }))}</tbody>
    </table>
    <p>各情景分别显示损失金额及其占净值比例，不可相加。破折号表示无已知敞口。市场和流动性覆盖全部已计价证券。</p>
    <p className="w-warning">待穿透 {fmt(v.unknown)}，缺因子分类（含待穿透）{fmt(v.unclassified)}。个股和因子仅计已知部分。</p>
  </>;
}

export default function StressPanel({version,file,symbols}:{version:number;file:object|null;symbols:string[]}) {
  const [preview,setPreview]=useState<Preview|null>(null);
  const [error,fail]=useState("");
  const [busy,setBusy]=useState(false);
  const [count,reload]=useState(0);
  const history=useApiResource<Entry[]>("/api/v1/"+endpoint+"?version="+version,count);
  async function submit(e:FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data=Object.fromEntries(new FormData(e.currentTarget));
    setBusy(true);fail("");
    try {
      if (preview) {
        await postLocal(endpoint+"/confirm",{token:preview.token,...data});
        reload(n=>n+1);setPreview(null);
      } else {
        setPreview(await postLocal<Preview>(endpoint+"/preview",{
          exposure:{...file,version},...data,manual:data.manual||null,
        }));
      }
    } catch(err) {
      fail(err instanceof Error?err.message:"试算失败");
    } finally {setBusy(false);}
  }
  return <>
    {file && <section>
      <h2>压力测试与再平衡</h2>
      {symbols.length===0?<p>当前估值没有可试算的直持股票，或净值不完整。</p>:
      <form onSubmit={submit}>
        <fieldset hidden={!!preview} disabled={busy||!!preview}>
          <p>以可用现金调整一只直持股票，基金份额保持不变。以下跌幅仅作情景示例，可按研究假设修改。</p>
          <div className="w-grid">
            <label>直持股票<select name="symbol">{symbols.map(s=><option key={s}>{s}</option>)}</select></label>
            <label>目标净值占比 (%)<input required name="target" type="number" min="0" max="100" step="0.0001" defaultValue="10"/></label>
            <label>调整后可调直持金额<input name="manual" type="number" min="0" step="0.000001" placeholder="留空采用建议"/></label>
          </div>
          <div className="w-grid">{shocks.map((k,i)=><label key={k}>{names[k]}跌幅 (%)
            <input name={k} required type="number" min="0.0001" max="100" step="0.0001" defaultValue={defaults[i]}/>
          </label>)}</div>
          <div className="w-grid">
            <label>利率敏感因子<input name="rates_factor" required maxLength={60} defaultValue="利率敏感"/></label>
            <label>科技估值因子<input name="tech_factor" required maxLength={60} defaultValue="科技"/></label>
          </div>
          <p>因子名称需与导入文件中的 factors 一致。利率情景填写相关资产的跌幅。未计交易费用、滑点及整手限制。</p>
          <button className="w-primary">试算调整</button>
        </fieldset>
        {preview && <fieldset disabled={busy}>
          <Comparison value={preview.snapshot}/>
          <label>人工决定<select required name="decision" defaultValue="">
            <option disabled value="">请选择</option><option value="approved">批准试算方案</option><option value="declined">不采用</option>
          </select></label>
          <label>决定及调整理由<input required name="reason" maxLength={500}/></label>
          <p>首次保存将分户库升级至 v9，请先备份。仅保存分析和决定，不改变持仓，不生成订单。</p>
          <div className="w-actions"><button type="button" onClick={()=>{setPreview(null);fail("");}}>返回修改</button>
            <button className="w-primary">确认归档</button></div>
        </fieldset>}
        {error && <p role="alert">{error}</p>}
      </form>}
    </section>}
    {history.error && <p role="alert">{history.error} <button onClick={()=>reload(n=>n+1)}>重试</button></p>}
    {!!history.data?.length && <section>
      <h2>压力测试记录 · 估值 V{version}</h2>
      {history.data.map(({id,snapshot:s,recorded_at})=><details key={id}>
        <summary>#{id} · {s.symbol} · {s.decision==="approved"?"已批准":"未采用"} · {recorded_at} UTC</summary>
        <p>{s.reason}</p><Comparison value={s}/>
        <small>pios_core {s.engine}</small>
      </details>)}
    </section>}
  </>;
}
