import { useState, type FormEvent } from "react";
import { submitLocal } from "../api";

export default function OwnerSetup() {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function enable(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const fields = new FormData(form);
    const password = String(fields.get("password"));
    if (password.trim().length < 12) return setError("请至少使用 12 个字符。");
    if (password !== fields.get("repeat")) return setError("两次密码不一致，请重新输入。");
    setBusy(true);
    setError("");
    try {
      await submitLocal("accounts/setup", { password });
      form.reset();
      window.location.reload();
    } catch (err) {
      setError(err instanceof TypeError ? "连接中断，请刷新后确认启用状态。" : (err as Error).message);
      setBusy(false);
    }
  }

  return <details className="origin-panel owner-setup">
    <summary>启用多券商账户</summary>
    <p className="ledger-note">账本位置已自动配置。设置工作台密码后，使用用户名 <strong>owner</strong> 登录。
      原持仓会保留，可逐个选择归属账户。无需提供券商密码。</p>
    <form onSubmit={enable}>
      <input type="hidden" name="username" value="owner" autoComplete="username"/>
      <label>工作台密码<input name="password" type="password" minLength={12} maxLength={128}
        autoComplete="new-password" required placeholder="至少 12 个字符"/></label>
      <label>确认密码<input name="repeat" type="password" minLength={12} maxLength={128}
        autoComplete="new-password" required/></label>
      <button className="primary-button" disabled={busy}>{busy ? "正在启用…" : "启用并登录"}</button>
    </form>
    {error && <p role="alert">{error}</p>}
  </details>;
}
