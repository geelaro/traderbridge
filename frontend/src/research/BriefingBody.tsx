import {marketCards} from "./marketCard";
import {createContext, memo, useContext, useState} from "react";
import Markdown, {type Components} from "react-markdown";
import remarkGfm from "remark-gfm";
import "./briefingBody.css";

function webUrl(raw = "") {
  if (!/^https?:\/\//i.test(raw)) return "";
  try {
    const url = new URL(raw);
    return url.username || url.password ? "" : url.href;
  } catch { return ""; }
}

// Only translate the reading copy. Fingerprints and imports always use the source text.
function inlineMarkers(text:string) {
  return text.replace(/\uE200([^\uE201]*)\uE201/g, (_, body:string) => {
    const [type, value, target] = body.split("\uE202");
    const escape = (s:string) => s.replace(/([\\\[\]*_|<>])/g, "\\$1");
    if (type === "cite") return " [引用待核](#citation-pending)";
    if (type === "url" && value) {
      const url = webUrl(target);
      return url ? "[" + escape(value) + "](<" + url + ">)" : escape(value) + "（链接待核）";
    }
    if (type === "entity") {
      try {
        const entity = JSON.parse(value);
        if (Array.isArray(entity) && typeof entity[1] === "string") return escape(entity[1]);
      } catch { /* Unrecognized native marker. */ }
    }
    return "〔请查看原文〕";
  });
}

const unsupported = <small>此图表暂不支持，请查看原文。</small>;

function BarChart({raw}:{raw:string}) {
  try {
    const chart = JSON.parse(raw)?.charts_widget_v2?.content;
    if (chart?.chartType !== "bar" || chart.series?.length !== 1 || !Array.isArray(chart.data)
      || !chart.data.length || chart.data.length > 100) return unsupported;
    const series = chart.series[0];
    const rows = chart.data.map((row:Record<string,unknown>) => {
      const name=row[chart.xKey], value=row[series.dataKey];
      if (typeof name !== "string" || typeof value !== "number" || !Number.isFinite(value)) throw Error();
      return {name,value};
    }) as {name:string;value:number}[];
    const peak = Math.max(...rows.map(r=>Math.abs(r.value))) || 1;
    const suffix = typeof series.valueSuffix === "string" ? series.valueSuffix : "";
    return <figure className="brief-bars">
      {typeof series.label === "string" && <figcaption>{series.label}</figcaption>}
      {rows.map(({name,value},i) => <div key={i}>
        <span>{name}</span>
        <span className="brief-scale" aria-hidden>
          <i style={{width:Math.abs(value)/peak*50+"%", [value<0?"right":"left"]:"50%",
            background:value<0?"var(--red)":"var(--green)"}}/>
        </span>
        <b>{value>0?"+":""}{value}{suffix}</b>
      </div>)}
    </figure>;
  } catch { return unsupported; }
}

// Rebuild the simple comparison plots used in briefings. No source markup,
// style, event handler, URI or external SVG resource is inserted into the DOM.
function StaticChart({raw}:{raw:string}) {
  if (raw.length>30000 || /<!|<\?/.test(raw)) return unsupported;
  const svg = new DOMParser().parseFromString(raw,"image/svg+xml").documentElement;
  const box = svg.getAttribute("viewBox")?.trim().split(/[\s,]+/).map(Number);
  if (svg.localName!=="svg" || !box || box.length!==4 || !box.every(Number.isFinite)
    || box[2]<=0 || box[3]<=0 || box[3]>box[2]*2 || !svg.children.length || svg.children.length>200) return unsupported;
  const shapes = Array.from(svg.children);
  if (shapes.some(el=>el.children.length || !["line","rect","text"].includes(el.localName))) return unsupported;
  return <svg className="brief-plot" role="img" viewBox={box.join(" ")}
    aria-label={shapes.filter(e=>e.localName==="text").map(e=>e.textContent).join(" ") || "简报图表"}>
    {shapes.map((el,i)=>{
      const n=(k:string)=>{
        const value=Number(el.getAttribute(k));
        return Number.isFinite(value) ? value : 0;
      };
      const color=el.getAttribute("fill")??"";
      const fill=/^#[0-9a-f]{6}$/i.test(color)?color:"currentColor";
      if (el.localName==="line") return <line key={i} x1={n("x1")} y1={n("y1")} x2={n("x2")} y2={n("y2")} stroke="currentColor" opacity=".3"/>;
      if (el.localName==="rect") return <rect key={i} x={n("x")} y={n("y")} width={n("width")} height={n("height")} rx={n("rx")} fill={fill}/>;
      const anchor=el.getAttribute("text-anchor");
      return <text key={i} x={n("x")} y={n("y")} fontSize={n("font-size")||11} fill={fill}
        textAnchor={anchor==="end"||anchor==="middle"?anchor:"start"}>{el.textContent}</text>;
    })}
  </svg>;
}

type Supplement = {source?:string;edition?:string;tasks:string[];setTasks:(tasks:string[])=>void};
const TaskContext=createContext<Supplement|null>(null);

function MissingTasks() {
  const context=useContext(TaskContext);
  const [error,setError]=useState("");
  const url=webUrl(context?.source);
  async function load(file:File) {
    try {
      if(file.size>32000) throw Error();
      const [id,...items]=(await file.text()).trim().split(/\r?\n/);
      if(!context || id!==context.edition || !items.length || items.some(line=>!line.trim())) throw Error();
      context.setTasks(items);
      setError("");
    } catch {
      setError("请使用与本期日期、时段和版本匹配的清单文件。");
    }
  }
  return <div className="brief-task-gap">
    {context?.tasks.length ? <>
      <small>本地补充 · 仅本次查看</small>
      <ul>{context.tasks.map((task,i)=><li key={i}>{task}</li>)}</ul>
    </> : <span>归档中没有清单内容。</span>}
    {url && <a href={url} target="_blank" rel="noopener noreferrer">查看原消息</a>}
    {context?.edition && <details><summary>加载本地清单</summary>
      <label>选择文本文件，首行填写 {context.edition}，其后每行一项。
        <input type="file" accept=".txt" onChange={e=>{
          const file=e.target.files?.[0];
          if(file) void load(file);
          e.target.value="";
        }}/>
      </label>
      {error && <div role="alert">{error}</div>}
    </details>}
  </div>;
}

const components: Components = {
  div: ({className,children})=>className==="brief-task-gap" ? <MissingTasks/> : <div className={className}>{children}</div>,
  a({href,children}) {
    if(href==="#citation-pending") return <small className="brief-citation">引用待核</small>;
    const url=webUrl(href);
    return url ? <a href={url} target="_blank" rel="noopener noreferrer">{children}</a> : <>{children}</>;
  },
  img: ({alt}) => <span>{alt || "图片"}（见来源）</span>,
  table: ({children}) => <div className="brief-table" tabIndex={0} role="region" aria-label="简报表格"><table>{children}</table></div>,
  h1: ({children}) => <h4 className="brief-highlight">{children}</h4>,
  h2: ({children}) => <h4 className="brief-section">{children}</h4>,
  h3: ({children}) => <h5>{children}</h5>,
};

// Hide only a recognizable trailing sync payload. Keep the stored and raw views intact.
function readingText(content:string) {
  const text=content.trimEnd();
  if(!text.endsWith("```")) return content;
  const start=text.lastIndexOf("\n```",text.length-5);
  if(start<0) return content;
  const block=text.slice(start+1,-3);
  if(!/^```(?:json)?[ \t]*\r?\n/i.test(block)) return content;
  try {
    const meta=JSON.parse(block.slice(block.indexOf("\n")+1));
    if(!meta || typeof meta.source_id!=="string" || !("event_at" in meta) ||
       !("source_version" in meta || "version_mode" in meta)) return content;
    return text.slice(0,start).trimEnd().replace(/\n(?:#{1,6} +)?(?:PIOS *|简报 *)?(?:单向)?同步元数据[：:]?$/i,"");
  } catch { return content; }
}

const Reading = memo(function Reading({content}:{content:string}) {
  const parts=readingText(content).split(/\uE200genui\uE202([^\uE201]*)\uE201|^\x60{3}svg[ \t]*\r?\n([\s\S]*?)^\x60{3}[ \t]*\r?$/gm);
  return <div className="brief-reading">
    {parts.map((part,i)=>!part ? null : i%3===1 ? <BarChart key={i} raw={part}/> :
      i%3===2 ? <StaticChart key={i} raw={part}/> :
      <Markdown key={i} skipHtml components={components} remarkPlugins={[remarkGfm]} rehypePlugins={[marketCards]}>{inlineMarkers(part)}</Markdown>)}
  </div>;
});

export default function BriefingBody({content,source,edition}:{content:string;source?:string;edition?:string}) {
  const [tasks,setTasks]=useState<string[]>([]);
  const [raw,setRaw] = useState(false);
  return <div className="brief-body">
    <div className="brief-mode" role="group" aria-label="正文显示方式">
      <button type="button" aria-pressed={!raw} onClick={()=>setRaw(false)}>阅读</button>
      <button type="button" aria-pressed={raw} onClick={()=>setRaw(true)}>原文</button>
    </div>
    {raw ? <pre>{content}</pre> : <TaskContext.Provider value={{source,edition,tasks,setTasks}}><Reading content={content}/></TaskContext.Provider>}
  </div>;
}
