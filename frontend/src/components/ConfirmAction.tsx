import { useState } from "react";
import { Save, Send } from "lucide-react";
import { submitLocal } from "../api";

export default function ConfirmAction({ token, day, send = false }: {
  token: string; day: string; send?: boolean;
}) {
  const [state, setState] = useState<"idle" | "pending" | "done" | "failed">("idle");
  const [message, setMessage] = useState("");
  const Icon = send ? Send : Save;
  async function confirm() {
    const prompt = send ? "确认将 " + day + " 当前报告推送至已配置的飞书接收方？"
      : "保存 " + day + " 当前风险快照？同日已有快照将被覆盖。";
    if (!window.confirm(prompt)) return;
    setState("pending");
    try {
      setMessage(await submitLocal(send ? "risk-report/send" : "decision-summary/snapshot", {token}));
      setState("done");
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "请刷新后重试");
      setState("failed");
    }
  }
  return <span className="local-action" role="status">
    {state === "done" || state === "failed" ? <span className={state === "done" ? "tone-text-green" : "tone-text-red"}>{message}</span> :
      <button type="button" disabled={state === "pending"} className="secondary-button" onClick={confirm}>
        <Icon size={15}/>{state === "pending" ? "提交中" : send ? "推送飞书" : "保存快照"}
      </button>}
  </span>;
}
