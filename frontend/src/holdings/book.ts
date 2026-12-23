export const kinds = { opening: "期初持仓", buy: "买入", sell: "卖出" };
export type Kind = keyof typeof kinds;
export const accountKinds = { ...kinds, split: "拆股 / 合股" };
export type AccountKind = keyof typeof accountKinds;
type Asset = { symbol: string; name: string; currency: "USD" | "CNY" | "XXX"; listed: boolean; eligible: boolean };
export type Balance = Asset & {
  quantity: number; basis: number; realized: number; last_day: string; last_id: number;
};
export type Entry = {
  id: number; day: string; symbol: string; kind: Kind; quantity: number; price: number;
  fee: number; realized: number | null; cancelled: boolean;
  editable?: boolean;
  edits?: {changed_at:string; day:string; kind:Kind; quantity:string; price:string; fee:string}[];
};
export type Book = { account_books: boolean; account_setup: boolean; sandbox_imports: boolean; revision: number; choices: Asset[]; balances: Balance[]; history: Entry[] };

export function decimal(n: number, minimumFractionDigits = 0) {
  return n.toLocaleString("en-US", { minimumFractionDigits, maximumFractionDigits: 6 });
}
