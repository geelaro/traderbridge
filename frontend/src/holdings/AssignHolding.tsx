import {useState} from "react";
import {postLocal} from "../api";
import {label, type Account, type Balance} from "./AccountEditor";
import {decimal, type Book} from "./book";

type Plan = {token:string; first:string; last:string; count:number; reviews:number; balance:Balance; others:string[]};

export function AssignHolding({pending,accounts,saved}:{
  pending:Book["balances"];accounts:Account[];saved:(message:string,id:string)=>void;
}) {
  const [symbol,pick]=useState(pending[0].symbol);
  const [id,select]=useState("");
  const [plan,preview]=useState<Plan>();
  const [error,report]=useState("");
  const [busy,wait]=useState(false);
  const account=accounts.find(a=>a.account===id);
  async function submit(){
    if(!account || busy)return;
    wait(true);report("");
    try{
      const result=await postLocal<Plan>("accounts/assign",{account:id,symbol,token:plan?.token});
      if(plan) saved(symbol+" 已归入 "+label(account)+"，原记录已保留。",id);
      else preview(result);
    }catch(err){preview(undefined);report((err as Error).message)}
    finally{wait(false)}
  }
  return <section className="origin-panel">
    <strong>原持仓待归户 · {pending.length} 个标的</strong>
    <p className="ledger-note">每个标的的全部有效流水和历史周期将归入同一账户。未归户的持仓暂不计入合并。请勿重复录入期初。</p>
    {accounts.length ? <div className="book-tools">
      <select aria-label="待归户标的" disabled={busy||!!plan} value={symbol} onChange={e=>{pick(e.target.value);report("")}}>
        {pending.map(b=><option key={b.symbol} value={b.symbol}>{b.symbol} · {b.quantity?decimal(b.quantity)+" 股":"已清仓"}</option>)}
      </select>
      <select aria-label="归入券商账户" disabled={busy||!!plan} value={id} onChange={e=>{select(e.target.value);report("")}}>
        <option value="">选择归入账户</option>
        {accounts.map(a=><option key={a.account} value={a.account}>{label(a)}</option>)}
      </select>
      {!plan && <button className="secondary-button" disabled={busy||!account} onClick={submit}>预览归户</button>}
    </div> : <p className="ledger-note">先添加券商并确认登记，再选择原持仓。</p>}
    {plan && account && <>
      <p>{symbol} → {label(account)} · {plan.first} 至 {plan.last} · {plan.count} 笔有效流水 · {plan.reviews} 条复盘</p>
      <p>持仓 {plan.balance.quantity} 股 · 含费成本 {plan.balance.basis} · 已实现净盈亏 {plan.balance.realized}（标的原币）</p>
      {!!plan.others.length && <p role="alert">{plan.others.join("、")} 也有此标的记录，请确认不是同一笔持仓。</p>}
      <p className="ledger-note">确认后原记录留作存档，后续交易和复盘在该账户继续。归户无法直接撤销，请先备份两份账本。</p>
      <div className="account-actions">
        <button className="primary-button" disabled={busy} onClick={submit}>确认归户</button>
        <button className="text-command" disabled={busy} onClick={()=>preview(undefined)}>取消</button>
      </div>
    </>}
    {error && <p role="alert">{error}</p>}
  </section>;
}
