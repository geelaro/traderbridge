import { useState, type ReactNode } from "react";
import { Play } from "lucide-react";
import { useApiResource } from "../api";
import { ErrorBlock, LoadingBlock } from "./Shared";
import { percent, signedTone } from "../format";

export type ViewProps = {targetDate:string; refreshKey:number; onRetry:()=>void};
export function ReturnValue({value}:{value:number|null}) {
  return <span className={"tone-text-"+signedTone(value)}>{percent(value,2,true)}</span>;
}

export function AnalysisView<T>({targetDate,refreshKey,onRetry,endpoint,initial,children,render}:ViewProps & {
  endpoint:string; initial:Record<string,string>; children:ReactNode; render:(data:T)=>ReactNode;
}) {
  const [query,setQuery] = useState(() => new URLSearchParams(initial));
  const [revision,setRevision] = useState(0);
  const params = new URLSearchParams(query);
  params.set("date",targetDate);
  const {data,loading,error} = useApiResource<T>("/api/v1/"+endpoint+"?"+params,refreshKey+revision);
  return <>
    <form className="research-form analysis-form" onSubmit={event=>{
      event.preventDefault();
      const next = new URLSearchParams();
      new FormData(event.currentTarget).forEach((value,key)=>{ if (value !== "") next.append(key,String(value).trim()); });
      setQuery(next);
      setRevision(n=>n+1);
    }}>
      {children}
      <button type="submit" className="primary-button" disabled={loading}><Play size={14}/>运行分析</button>
    </form>
    {loading ? <LoadingBlock/> : !data ? <ErrorBlock message={error ?? "暂无数据"} onRetry={onRetry}/> :
      <div key={params.toString()}>{render(data)}</div>}
  </>;
}

export function SymbolField({symbol}:{symbol:string}) {
  return <label>标的<input name="symbol" required maxLength={20} pattern="[A-Za-z0-9^._\-]+" defaultValue={symbol}
    onInput={e=>{e.currentTarget.value=e.currentTarget.value.toUpperCase();}} /></label>;
}
