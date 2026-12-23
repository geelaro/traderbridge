import { useRef, useState } from "react";
import { useApiResource } from "../api";
import { ErrorBlock, LoadingBlock } from "../components/Shared";
import { Ledger } from "./SimulationOrders";
import "./evidence.css";
import "./simulationPlan.css";
import "./execution.css";

type Notice = { check_id: number; status: "blocked" | "alert"; reason: string };
type Change = {
  check_id: number; plan_id: number; asset_id: string; recorded_at: string;
  started?: Notice; ended?: Notice;
};
type Feed = { events: Change[]; cursor: number; through: number; has_more: boolean };
type Page = { after: number; through?: number };
const time = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Singapore", month: "2-digit", day: "2-digit", year: "numeric",
  hour: "2-digit", minute: "2-digit", hour12: false,
});

function Notices() {
  const [pages, setPages] = useState<Page[]>([{ after: 0 }]);
  const [retry, reload] = useState(0);
  const heading = useRef<HTMLHeadingElement>(null);
  function navigate(next: Page[]) {
    setPages(next);
    heading.current?.focus();
  }
  const page = pages[pages.length - 1];
  const query = new URLSearchParams({ after: String(page.after), limit: "20" });
  if (page.through !== undefined) query.set("through", String(page.through));
  const { data, loading, error } = useApiResource<Feed>("/api/v1/accounts/sim-plans/notices?" + query, retry);
  const pinned = pages.map(p => ({ ...p, through: data?.through ?? p.through }));
  return <section className="execution-history">
    <h3 ref={heading} tabIndex={-1}>提醒变化</h3>
    <p>按检查顺序显示，时间为新加坡时间。历史提醒不代表当前可入场。</p>
    {loading ? <LoadingBlock rows={2} /> : !data ?
      <ErrorBlock message={error ?? "读取提醒失败"} onRetry={() => reload(n => n + 1)} /> :
    <div className="execution-list" aria-live="polite">
      {data.events.map(event => {
        const blocked = event.started?.status === "blocked";
        return <div className="execution-event" key={event.check_id}>
          <time dateTime={event.recorded_at}>{time.format(new Date(event.recorded_at))}</time>
          <strong>计划 #{event.plan_id}</strong>
          <span className={blocked ? "tone-text-red" : "execution-state"}>
            {blocked ? "入场拦截" : event.started ? "区间提醒" : "提醒结束"}
          </span>
          <div>{event.started?.reason}
            {event.ended && <small>已结束 · {event.ended.reason}</small>}
          </div>
        </div>;
      })}
      {!data.events.length && <p>{data.through ? "本页检查没有新的提醒变化。" : "还没有模拟报价检查记录。"}</p>}
    </div>}
    {(pages.length > 1 || data?.has_more) && <div className="ev-actions">
      <button disabled={loading || pages.length === 1} onClick={() => navigate(pinned.slice(0, -1))}>上一页</button>
      <small>第 {pages.length} 页</small>
      <button disabled={!data?.has_more} onClick={() => data?.has_more && navigate([...pinned, { after: data.cursor, through: data.through }])}>下一页</button>
    </div>}
  </section>;
}

export default function Execution({ refreshKey }: { refreshKey: number }) {
  return <section className="evidence execution">
    <div className="ev-heading"><h2>交易执行 · 仅模拟</h2><a href="/wealth">返回投资总览</a></div>
    <p>在<a href="/research/opportunities">机会池</a>中建立模拟计划并检查报价。此页不连接券商。</p>
    <div className="sim-plan sim-orders">
      <Ledger refreshKey={refreshKey}>
        <Notices key={refreshKey} />
        <h3 className="execution-orders-title">模拟订单与成交</h3>
      </Ledger>
    </div>
  </section>;
}
