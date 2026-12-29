import type { Sentiment, Tone } from "./types";

export function localToday(): string {
  const today = new Date();
  const month = String(today.getMonth() + 1).padStart(2, "0");
  const day = String(today.getDate()).padStart(2, "0");
  return `${today.getFullYear()}-${month}-${day}`;
}

export function shortDate(value: string | null | undefined): string {
  return value ? value.slice(0, 10).replaceAll("-", ".") : "—";
}

export function currencyCode(symbol: string) {
  return /^(?:(?:sh|sz)?\d{6}|CNY)$/i.test(symbol) ? "CNY" : "USD";
}

const priceFormat = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2, minimumFractionDigits: 2 });

export function money(value: number | null | undefined, symbol = ""): string {
  if (value == null || !Number.isFinite(value)) return "—";
  const currency = currencyCode(symbol) === "CNY" ? "¥" : "$";
  return `${currency}${priceFormat.format(value)}`;
}

export function number(value: number | null | undefined, digits = 1): string {
  return value == null || !Number.isFinite(value) ? "—" : value.toFixed(digits);
}

export function percent(value: number | null | undefined, digits = 1, signed = false): string {
  if (value == null || !Number.isFinite(value)) return "—";
  return `${signed && value > 0 ? "+" : ""}${value.toFixed(digits)}%`;
}

export function riskTone(value: string | null | undefined): Tone {
  return value === "green" || value === "yellow" || value === "red" ? value : "neutral";
}

export function riskText(value: string | null | undefined): string {
  return { green: "低风险", yellow: "需观察", red: "高风险" }[value ?? ""] ?? "数据不足";
}

export function sentimentTone(sentiment: Sentiment | null | undefined): Tone {
  if (!sentiment || sentiment.score == null) return "neutral";
  if (sentiment.label.includes("超卖")) return "red";
  if (sentiment.label.includes("超买")) return "green";
  return "yellow";
}

export function actionTone(action: string): Tone {
  if (action === "open_long") return "green";
  if (action === "open_short") return "red";
  return "yellow";
}

export function signedTone(value: number | null | undefined): Tone {
  if (value == null) return "neutral";
  return value > 0 ? "green" : value < 0 ? "red" : "neutral";
}

export function regimeText(value: string | null | undefined): string {
  return {
    TRENDING_UP: "上升趋势",
    TRENDING_DOWN: "下降趋势",
    RANGING: "震荡",
    TRANSITIONAL: "过渡",
  }[value ?? ""] ?? "趋势待定";
}

export function actionReasonText(value: string, action: string): string {
  if (value === "entry_signal") return "策略入场信号";
  if (value === "invalid_price") return "价格无效";
  if (/^[a-z_]+$/.test(value)) return action.startsWith("close_") ? "策略退出信号" : "策略信号";
  return value;
}

export function positionActionText(value: string | null): string {
  return {
    hold: "持有 / 观望",
    open_long: "做多",
    open_short: "做空",
    close_long: "多头平仓",
    close_short: "空头平仓",
  }[value ?? ""] ?? value ?? "—";
}

export function isIndicatorOnly(symbol: string): boolean {
  return symbol === "510300" || symbol === "510500";
}
