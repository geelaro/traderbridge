import "./receiptGaps.css";

type MissingFeed = {status:string; last_status:string|null; last_attempt:string|null};
type Gap = {day:string; deadline:string; missing:Record<string,MissingFeed>};
export type Coverage = {
  checked_at:string; session:string|null; feeds:Record<string,string>;
  expected:number; complete:number; pairs:number; gaps:string[]; gap_details?:Gap[]; monitor:string;
};

export const feedLabels:Record<string,string> = {
  TIMELY:"按时收到", MISSING:"缺失", EARLY:"过早", LATE:"迟到", PENDING:"等待采集",
  NETWORK_ERROR:"网络异常", HTTP_ERROR:"来源异常", STALE:"行情过旧", INVALID:"格式异常",
  REDIRECT:"来源跳转", OBSERVED:"已收到",
};

const clock = new Intl.DateTimeFormat("zh-CN", {
  timeZone:"Asia/Singapore", year:"numeric", month:"2-digit", day:"2-digit",
  hour:"2-digit", minute:"2-digit", hourCycle:"h23",
});

export default function ReceiptGaps({watch}: {watch: Coverage}) {
  if (!watch.gaps.length) return null;
  const details = new Map(watch.gap_details?.map(item => [item.day, item]));
  if (!details.size) return <p>最近未齐日期　{watch.gaps.join("、")}</p>;
  return <details className="receipt-gaps">
    <summary>未齐交易日 {watch.expected-watch.complete} 天 · 查看最近 {watch.gaps.length} 天</summary>
    <p>交易日按美股日历，时间为新加坡时间。窗口状态以最近检查为准，过期后补录不能计为按时回执。</p>
    <ul>
      {[...watch.gaps].reverse().map(day => {
        const gap = details.get(day);
        if (!gap) return <li key={day}>{day} · 暂无来源明细</li>;
        const expired = Date.parse(watch.checked_at) >= Date.parse(gap.deadline);
        return <li key={day}>
          <div className="gap-session">
            <b>{day}</b>
            <span>{expired ? "已截止" : "检查时未截止"} · {clock.format(new Date(gap.deadline))}</span>
          </div>
          {Object.entries(gap.missing).map(([symbol,feed]) =>
            <div key={symbol} className="gap-source">
              <b>{symbol} · {feedLabels[feed.status] ?? feed.status}</b>
              <span>{feed.last_attempt && feed.last_status
                ? "最近尝试 "+clock.format(new Date(feed.last_attempt))+" · "+(feedLabels[feed.last_status] ?? feed.last_status)
                : "尚无采集尝试"}</span>
            </div>)}
        </li>;
      })}
    </ul>
  </details>;
}
