import {useRef, useState} from "react";
import {CircleAlert, CircleCheck, Clock3, MinusCircle} from "lucide-react";
import {postLocal,useApiResource} from "../api";
import {ErrorBlock, LoadingBlock} from "../components/Shared";
import "./briefingSync.css";

const endpoint="config/briefing-sync";
type Tier = "archive" | "briefings";
type Result = {
  status: "complete" | "waiting" | "attention" | "empty" | "idle";
  counts: Record<string, number>;
  visible_counts?: Record<string, number>;
  due_missing: number;
};
type Settings={
  allow_archive:boolean; allow_import:boolean;
  unavailable?:string; configured:boolean; revision:string; repository:string;
  repository_id:number; allowed_sources:string[]; pull_times:string[]; automatic:boolean;
  last?:{at:string; automatic:boolean; tiers?:Partial<Record<Tier, Result>>; issue:string; code:number};
};
const labels:Record<string,string>={
  source_conflict:"来源冲突",missing_version:"版本缺失",unlisted_version:"版本未列入清单",
  unauthorized_source:"来源未获授权",invalid_export:"格式不符",missing_links:"缺少引用链接",
  invalid_manifest:"清单异常",missing_manifest:"缺少清单",missing_manifest_version:"清单版本缺失",
  retry:"等待重试",digest_mismatch:"摘要不一致",github_unavailable:"GitHub 读取失败",
  archive_mismatch:"归档核对失败",incomplete:"原文不完整",invalid_capture:"原文格式不符"
};

function FeedStatus({tier, state}:{tier:Tier; state:Settings}) {
  const archive = tier === "archive";
  const enabled = archive ? state.allow_archive : state.allow_import;
  const last = state.last;
  const result = last?.tiers?.[tier];
  const counts = result?.visible_counts ?? result?.counts ?? {};
  const added = counts[archive ? "archived_unverified" : "archived"] ?? 0;
  const {duplicate: existing=0, not_acquired: pending=0, pending_baseline: baseline=0,
    not_generated: future=0} = counts;
  const total = added + existing;
  const status = !enabled ? "off" : last?.code === 2 ? "interrupted" : result?.status ?? "unknown";
  if (archive && result?.visible_counts && status === "complete" && !total) return null;
  const titles = {
    off: "未开启", unknown: last ? "暂无分项记录" : "尚未同步", interrupted: "同步中断",
    complete: archive ? "归档完成" : "导入完成", empty: "暂无清单", idle: "尚未生成",
    waiting: counts.pending_baseline ? "等待晨报基线" : archive ? "等待原文" : "等待发布",
    attention: "需要核对",
  };
  const Icon = status === "complete" ? CircleCheck : status === "waiting" ? Clock3 :
    status === "attention" || status === "interrupted" ? CircleAlert : MinusCircle;
  const headline = total ? `${archive ? "已归档" : "已导入"} ${total} 份` :
    pending ? `${archive ? "待获取" : "待核验"} ${pending} 期` : "";
  const details: string[] = [];
  if (added) details.push(`新增 ${added} 份`);
  if (existing) details.push(`跳过重复 ${existing} 份`);
  if (total && pending) details.push(`${archive ? "待获取" : "待核验"} ${pending} 期`);
  if (baseline) details.push(`${baseline} 份缺少对应晨报`);
  if (future) details.push(`未生成 ${future} 期`);
  if (result?.due_missing && !pending && !baseline && status === "waiting") {
    details.push(`到期未同步 ${result.due_missing} 期`);
  }
  for (const [reason, n] of Object.entries(counts)) {
    if (!["archived_unverified","archived","duplicate","not_acquired","pending_baseline","not_generated","empty_source"].includes(reason)) {
      details.push(`${labels[reason] ?? "核验异常"} ${n} 项`);
    }
  }
  return <section className="sync-feed" aria-label={archive ? "待核原文" : "正式研究版"}>
    <div className="sync-feed-heading">
      <h3>{archive ? "待核原文" : "正式研究版"}</h3>
      <span data-state={status}><Icon size={16} aria-hidden/>{titles[status]}</span>
    </div>
    {enabled && result && status !== "interrupted" && <>
      {headline && <strong>{headline}</strong>}
      {details.length > 0 && <p>{details.join("，")}</p>}
    </>}
  </section>;
}

function Editor({initial,refresh}:{initial:Settings;refresh:()=>void}) {
  const [state,setState]=useState(initial);
  const [busy,setBusy]=useState("");
  const [dirty,change]=useState(false);
  const [message,notify]=useState("");
  const [error,fail]=useState("");
  const [auto,toggle]=useState(state.automatic);
  const form=useRef<HTMLFormElement>(null);
  const last=state.last;
  async function act(action:string){
    if(!form.current || busy)return;
    if(action==="clear" && !window.confirm("清除本机保存的令牌和同步配置？已导入的简报会保留。"))return;
    const fields=new FormData(form.current);
    const read=(key:string)=>String(fields.get(key)??"").trim();
    const editing=action==="save" || action==="test";
    const body={action,revision:state.revision,...(editing?{
      repository:read("repo"),repository_id:Number(read("repoId")),token:read("token"),
      allowed_sources:action==="test"?[]:read("sources").split(/\s+/).filter(Boolean),
      allow_archive:fields.has("archive"),allow_import:fields.has("research"),
      pull_times:[read("morning"),read("noon")],automatic:auto,
    }:{})};
    setBusy(action);fail("");notify("");
    try {
      const result=await postLocal<{message:string;state:Settings}>(endpoint,body);
      if(action!=="test"){
        setState(result.state);toggle(result.state.automatic);change(false);
      }
      if(action!=="sync") notify(result.message);
    }catch(e){fail(e instanceof Error?e.message:"操作失败，请重试");}
    finally{setBusy("");}
  }
  return <section className="sync-panel">
    <header><h2>每日简报同步</h2><button disabled={!!busy||dirty} onClick={refresh}>刷新状态</button></header>
    <div className="sync-summary">
      <div><small>自动同步 · 新加坡时间</small><strong>{state.automatic?state.pull_times.join(" / "):"已关闭"}</strong></div>
      <div><small>最近同步</small><strong>{last?last.at.slice(0,19).replace("T"," ")+" · "+(last.automatic?"自动":"手动"):"暂无记录"}</strong></div>
      <button className="primary-button" disabled={!state.configured||(!state.allow_archive&&!state.allow_import)||dirty||!!busy} onClick={()=>act("sync")}>
        {busy==="sync"?"正在同步…":"立即同步"}</button>
    </div>
    <div aria-live="polite" aria-atomic="true" aria-busy={busy==="sync"}>
      <div className="sync-feeds">
        <FeedStatus tier="archive" state={state}/>
        <FeedStatus tier="briefings" state={state}/>
      </div>
      {last?.code===2 ? <p role="alert">{last.issue}</p> :
        last && !last.tiers && <p>上次同步没有分项记录，点击「立即同步」查看最新结果。</p>}
    </div>
    <p>待核原文仅供阅读。正式研究版核验通过后，才可用于研究和午报基线。</p>
    {error&&<p role="alert">{error}</p>}
    <form ref={form} key={state.revision} onChange={()=>{change(true);notify("");fail("")}}
      onSubmit={e=>{e.preventDefault();act("save")}}>
      <fieldset disabled={!!busy}>
        <legend>GitHub 私有仓库</legend>
        <div className="sync-grid">
          <label>仓库地址或名称<input required name="repo" defaultValue={state.repository}/></label>
          <label>仓库数字 ID<input required name="repoId" inputMode="numeric" pattern="[0-9]+" defaultValue={state.repository_id}/></label>
        </div>
        <label>只读令牌<input name="token" type="password" autoComplete="new-password" required={!state.configured}
          placeholder={state.configured?"已加密保存，留空沿用":"粘贴仅有内容和元数据读取权限的令牌"}/></label>
        <p>令牌由 Windows 当前用户加密保存。更换仓库时请重新填写。</p>
        <button type="button" onClick={()=>act("test")}>{busy==="test"?"正在连接…":"测试连接"}</button>
        <label>允许导入的 ChatGPT 链接，每行一个<textarea required name="sources" rows={3}
          placeholder="https://chatgpt.com/c/…" defaultValue={state.allowed_sources.join("\n")}/></label>
        <label className="sync-auto"><input type="checkbox" name="archive" defaultChecked={state.allow_archive}/>保存待核原文</label>
        <label className="sync-auto"><input type="checkbox" name="research" defaultChecked={state.allow_import}/>导入符合严格规则的研究版</label>
        <label className="sync-auto"><input type="checkbox" checked={auto} onChange={e=>toggle(e.target.checked)}/>开启自动同步</label>
        <div className="sync-grid">
          <label>晨报检查时间<input name="morning" type="time" required defaultValue={state.pull_times[0]}/></label>
          <label>午报检查时间<input name="noon" type="time" required defaultValue={state.pull_times[1]}/></label>
        </div>
        {auto && <p>保存后将加密保存当前所有者登录凭据，立即补录并在后端运行时定时检查。关闭后移除后台登录凭据。</p>}
        <footer><button className="primary-button">{busy==="save"?"正在验证并保存…":"保存配置"}</button>
          {state.automatic&&<button type="button" onClick={()=>act("disable")}>立即停用</button>}
          {state.configured&&<button type="button" onClick={()=>act("clear")}>清除配置</button>}
        </footer>
      </fieldset>
    </form>
    {dirty&&<p>有尚未保存的修改，保存后可立即同步。</p>}
    {message&&<p role="status">{message}</p>}
  </section>;
}

export default function BriefingSync(){
  const [version,reload]=useState(0);
  const refresh=()=>reload(n=>n+1);
  const {data,loading,error}=useApiResource<Settings>("/api/v1/"+endpoint,version);
  if(loading)return <LoadingBlock/>;
  if(!data)return <ErrorBlock message={error??"无法读取同步设置"} onRetry={refresh}/>;
  return data.unavailable?<p>{data.unavailable}</p>:<Editor initial={data} refresh={refresh}/>;
}
