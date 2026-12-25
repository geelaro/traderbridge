import { useState } from "react";
import { localToday } from "../format";

export const targets = { safety: "安全线", freedom: "自由线", ideal: "理想线" };
export const kinds: Record<string,string> = {cash:"可用现金", investment:"其他投资", locked:"自用或锁定资产", debt:"负债"};
type Mark = { value:string; day:string; source:string };
type Other = { name:string; kind:string; amount:string };
type Goal = { target:string; deadline:string; contribution:string; liquidity:string };
export type Plan = {
  base:string; day:string; complete:boolean; reserve:string; scope:Record<string,string>;
  prices:Record<string,Mark>; rates:Record<string,Mark>; goals:Record<string,Goal>; other:Other[];
};
export type Account = {id:string; alias:string; broker:string};
export type Item = {name:string; kind:string; account_id:string|null; currency:string; quantity:string};
export type Book = {accounts:Account[]; items:Item[]; plan:Plan|null; currencies:string[]; last_day:string; revision:string};

const money = {type:"number", min:"0", step:"0.000001", required:true};

export function PlanEditor({book, draft, submit, cancel, busy}:{
  book:Book; draft:Plan|null; submit:(p:Plan)=>void; cancel:()=>void; busy:boolean;
}) {
  const localDay = localToday();
  const [resetBase,reset] = useState(false);
  const [base,setBase] = useState(draft?.base ?? "");
  const [day,setDay] = useState(draft?.day ?? localDay);
  const initial = !resetBase && draft?.base === base ? draft : null;
  const [rows,setRows] = useState((draft?.other ?? []).map((_,i)=>i));
  const [next,setNext] = useState(rows.length);
  const [enabled,setEnabled] = useState(Object.keys(draft?.goals ?? {}));
  const prices = [...new Set(book.items.filter(r=>r.kind==="security").map(r=>r.name))];
  const rates = [...new Set(book.items.map(r=>r.currency).filter(c=>c!==base && c!=="XXX"))];
  function fields(group:"prices"|"rates", keys:string[]) {
    return keys.map(key=>{
      const mark = (group==="prices"?draft:initial)?.[group][key];
      const id = group+"."+key;
      return <div className="w-grid" key={id}>
        <label>{group==="rates" ? "1 "+key+" 折合 "+base : key+" · "+book.items.find(r=>r.name===key)?.currency}
          <input name={id} type="number" step="0.0000000001" min="0.0000000001" defaultValue={mark?.value} placeholder="缺失可留空"/></label>
        <label>数据日期<input name={id+".day"} type="date" max={day} defaultValue={mark?.day ?? draft?.day ?? localDay}/></label>
        <label>数据来源<input name={id+".source"} maxLength={60} defaultValue={mark?.source} placeholder="填写数值时必填"/></label>
      </div>;
    });
  }
  return <form onSubmit={e=>{
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const get = (key:string)=>String(form.get(key) ?? "").trim();
    const marks = (group:string, keys:string[])=>Object.fromEntries(keys.flatMap(key=>{
      const id=group+"."+key;
      return get(id) ? [[key,{value:get(id),day:get(id+".day"),source:get(id+".source")}]] : [];
    }));
    submit({base,day,complete:form.has("complete"),reserve:get("reserve"),
      scope:Object.fromEntries(book.accounts.map(a=>[a.id,get(a.id)])),
      prices:marks("prices",prices),rates:marks("rates",rates),
      other:rows.map(i=>({name:get("name"+i),kind:get("kind"+i),amount:get("amount"+i)})),
      goals:Object.fromEntries(enabled.map(k=>[k,{target:get(k),deadline:get(k+"date"),contribution:get(k+"add"),liquidity:get(k+"cash")}]))});
  }}>
    <fieldset disabled={busy}>
      <section><h2>估值口径</h2><p>持仓、现金与负债随账本更新，无需重复填写。财富目标可选。人工方案单独保留现金和负债，确认前请核对估值日。</p><div className="w-grid">
        <label>基准币种<select name="base" required value={base} onChange={e=>{
          if(base && !window.confirm("切换币种将重置汇率、预留、账外项目和目标，继续吗？")) return;
          if(base) reset(true); setBase(e.target.value); setRows([]); setEnabled([]);
        }}><option value="" disabled>请选择</option>{book.currencies.map(c=><option key={c}>{c}</option>)}</select></label>
        <label>估值日<input required type="date" name="day" max={localDay} min={book.last_day} value={day} onChange={e=>setDay(e.target.value)}/></label>
        <label key={base}>生活预留 · {base}<input {...money} name="reserve" defaultValue={initial?.reserve}/></label>
      </div><p>仅从可用现金扣除生活预留。个人自用账户只计入净资产，全部负债均扣除。</p>
      <div className="w-grid">{book.accounts.map(a=><label key={a.id}>{a.alias} · {a.broker}
        <select required name={a.id} defaultValue={draft?.scope[a.id] ?? ""}><option value="" disabled>选择用途</option>
          <option value="invest">可投资</option><option value="personal">个人自用</option></select></label>)}</div></section>
      {base && <div key={base}>
        {(prices.length+rates.length)>0 && <section><h2>证券价格与汇率</h2><p>已带入可用行情。人工确认需使用估值日的原币单价和汇率。缺失或日期不一致时，暂停计算总额。</p>
          {fields("prices",prices)}{fields("rates",rates)}</section>}
        <section><h2>账外资产与负债 · {base}</h2><p>仅填未记入券商分户的项目，金额按估值日折算。</p>
          {rows.map(i=><div className="w-grid" key={i}><label>名称<input name={"name"+i} required maxLength={60} defaultValue={initial?.other[i]?.name}/></label>
            <label>类别<select name={"kind"+i} defaultValue={initial?.other[i]?.kind}>{Object.entries(kinds).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
            <label>金额<input {...money} name={"amount"+i} defaultValue={initial?.other[i]?.amount}/></label>
            <button type="button" onClick={()=>setRows(rows.filter(x=>x!==i))}>移除项目</button></div>)}
          <button type="button" onClick={()=>{setRows([...rows,next]);setNext(next+1)}}>＋ 添加项目</button></section>
        <section><h2>财富目标 · {base}</h2><p>按可投资资产计算进度，预计追加投入不计入当前资产。</p>
          {Object.entries(targets).map(([k,title])=>{
            const g=initial?.goals[k];
            return <div key={k}><label><input type="checkbox" name={"goal-"+k} checked={enabled.includes(k)}
              onChange={e=>setEnabled(e.target.checked?[...enabled,k]:enabled.filter(x=>x!==k))}/> {title}</label>
              {enabled.includes(k) && <div className="w-grid">
                <label>目标金额<input {...money} min="0.000001" name={k} defaultValue={g?.target}/></label>
                <label>目标日期<input type="date" required name={k+"date"} defaultValue={g?.deadline}/></label>
                <label>预计追加总额<input {...money} name={k+"add"} defaultValue={g?.contribution}/></label>
                <label>流动性要求<input {...money} name={k+"cash"} defaultValue={g?.liquidity}/></label>
              </div>}</div>})}</section>
      </div>}
      <label><input type="checkbox" name="complete" defaultChecked={draft!==book.plan && draft?.complete}/> 已核对全部账户、持仓、现金和账外资产负债，无遗漏或重复</label>
      <div className="w-actions"><button className="w-primary">预览估值</button><button type="button" onClick={cancel}>取消</button></div>
    </fieldset>
  </form>;
}
