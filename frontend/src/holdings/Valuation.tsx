import { Metrics } from "../components/Records";
import { SectionHeader, ToneValue } from "../components/Shared";
import { signedTone } from "../format";

export type Totals = {
  basis:string;fees:string;realized:string;value:string|null;floating:string|null;cumulative:string|null;
};
export function exactMoney(value: string | null | undefined, currency: string) {
  if (value == null || currency === "XXX") return "—";
  const [whole, cents] = value.replace(/^-/, "").split(".");
  return (value.startsWith("-") ? "-" : "") + (currency === "USD" ? "$" : "¥")
    + whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + "." + cents;
}

export function cumulative(value: string | null | undefined, currency: string) {
  if (value == null) return "—";
  return <ToneValue tone={signedTone(value === "0.00" ? 0 : value.startsWith("-") ? -1 : 1)}>
    {exactMoney(value,currency)}
  </ToneValue>;
}

export type Valuation = {
  revisions:Record<string,number>; missing:string[]; unknown:string[];
  currencies:Record<string,{totals:Totals;symbols:Record<string,Totals>}>;
  quotes:Record<string,{day:string;close:number}>;
};

export function MarkTotals({totals,currency}:{totals:Totals;currency:string}) {
  const amount=(n?:string|null)=>exactMoney(n,currency);
  const profit=(n?:string|null)=>cumulative(n,currency);
  return <Metrics items={{
      累计盈亏: profit(totals.cumulative), 持仓市值: amount(totals.value), 持仓成本: amount(totals.basis),
      浮动盈亏: profit(totals.floating), 已实现毛盈亏: profit(totals.realized), 交易费用: amount(totals.fees),
  }}/>;
}

export function CombinedMarks({report}:{report:Valuation}) {
  return <section className="combined-marks">
    <p className="ledger-note">全部账户按币种汇总，含已清仓周期。按成交价计算成本，累计盈亏已扣除交易费用。搜索仅筛选下方明细。</p>
    {Object.entries(report.currencies).sort(([a],[b])=>b.localeCompare(a)).map(([currency,group])=>{
      const missing=report.missing.filter(s=>Object.hasOwn(group.symbols,s));
      return <div key={currency}>
        <SectionHeader title={currency==="USD"?"美元 · USD":currency==="CNY"?"人民币 · CNY":currency}
          subtitle={Object.keys(group.symbols).length+" 个标的 · 全部周期"}/>
        <MarkTotals totals={group.totals} currency={currency}/>
        {!!missing.length && <p className="ledger-note">{missing.join("、")} 缺少有效收盘价，暂不汇总该币种的市值、浮动盈亏和累计盈亏。</p>}
      </div>;
    })}
    {!!report.unknown.length && <p className="ledger-note">{report.unknown.join("、")} 币种待核对，未计入合并估值。</p>}
  </section>;
}
