import { useEffect, useId, useRef } from "react";
import { createPortal } from "react-dom";
import { AlertCircle, Crosshair, RefreshCw, ShieldCheck, TriangleAlert, X } from "lucide-react";
import { riskText, riskTone, sentimentTone } from "../format";
import type { Sentiment, Tone } from "../types";

export function RiskBadge({ level }: { level: string | null | undefined }) {
  const tone = riskTone(level);
  const Icon = { red: TriangleAlert, yellow: Crosshair, green: ShieldCheck, neutral: AlertCircle }[tone];
  return <span className={`status-chip tone-${tone}`}><Icon size={14} aria-hidden="true" />{riskText(level)}</span>;
}

export function SentimentTag({ sentiment }: { sentiment: Sentiment | null | undefined }) {
  if (!sentiment || sentiment.score == null) return <span className="text-muted">—</span>;
  return (
    <span className={`sentiment-tag tone-${sentimentTone(sentiment)}`} title={`数据截至 ${sentiment.as_of ?? "未知"}`}>
      {sentiment.label} <strong>{Math.round(sentiment.score)}</strong>
    </span>
  );
}

export function SectionHeader({ title, subtitle, children }: {
  title: string;
  subtitle?: string;
  children?: React.ReactNode;
}) {
  return (
    <div className="section-header">
      <div className="section-title-wrap">
        <h2>{title}</h2>
        {subtitle && <span className="section-subtitle">{subtitle}</span>}
      </div>
      {children && <div className="section-actions">{children}</div>}
    </div>
  );
}

export function LoadingBlock({ rows = 3 }: { rows?: number }) {
  return (
    <div className="loading-block" role="status" aria-label="加载中">
      {Array.from({ length: rows }, (_, index) => <div className="skeleton-line" key={index} />)}
    </div>
  );
}

export function ErrorBlock({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="error-block" role="alert">
      <AlertCircle size={18} aria-hidden="true" />
      <span>{message}</span>
      <button type="button" className="text-command" onClick={onRetry}>
        <RefreshCw size={15} aria-hidden="true" />重试
      </button>
    </div>
  );
}

export function ErrorsNotice({ errors }: { errors: string[] }) {
  if (!errors.length) return null;
  return (
    <details className="errors-notice">
      <summary><AlertCircle size={15} aria-hidden="true" />部分数据不可用 ({errors.length})</summary>
      <ul>{errors.map((error, index) => <li key={`${error}-${index}`}>{error}</li>)}</ul>
    </details>
  );
}

export function EmptyState({ title, detail }: { title: string; detail?: string }) {
  return <div className="empty-state"><strong>{title}</strong>{detail && <span>{detail}</span>}</div>;
}

export function ToneValue({ tone, children }: { tone: Tone; children: React.ReactNode }) {
  return <span className={`tone-text-${tone}`}>{children}</span>;
}

export function Drawer({ title, subtitle, onClose, children, centered = false }: {
  title: string;
  subtitle?: string;
  centered?: boolean;
  onClose: () => void;
  children: React.ReactNode;
}) {
  const titleId = useId();
  const closeRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const priorOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    closeRef.current?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.body.style.overflow = priorOverflow;
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [onClose]);

  return createPortal(
    <div className={centered ? "drawer-backdrop drawer-centered" : "drawer-backdrop"} onMouseDown={onClose}>
      <aside className="drawer-panel" role="dialog" aria-modal="true" aria-labelledby={titleId}
        onMouseDown={(event) => event.stopPropagation()}>
        <div className="drawer-header">
          <div><h2 id={titleId}>{title}</h2>{subtitle && <p>{subtitle}</p>}</div>
          <button ref={closeRef} type="button" className="icon-button" onClick={onClose} title="关闭详情" aria-label="关闭详情">
            <X size={19} />
          </button>
        </div>
        <div className="drawer-content">{children}</div>
      </aside>
    </div>,
    document.body,
  );
}
