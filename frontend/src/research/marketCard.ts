import type {Element, ElementContent, Root, RootContent} from "hast";

function box(tagName:string, name:string, children:ElementContent[]):Element {
  return {type:"element", tagName, properties:{className:[name]}, children};
}

// Only group adjacent top-level Markdown blocks. Never interpret HTML or code.
function block(node?:RootContent) {
  return node?.type==="element" && /^(p|h[1-6])$/.test(node.tagName) ? node : undefined;
}
function text(node?:Element):string {
  return node?.children.map(child=>child.type==="text" ? child.value :
    child.type==="element" && ["strong","em","a"].includes(child.tagName) ? text(child) : "\n").join("").trim() ?? "";
}

const numeric=/^[+−-]?\d[\d,]*(?:\.\d+)?(?:[%％]|\s*(?:bp|bps|点))?$/i;

function metric(nodes:RootContent[], index:number, overview=false) {
  const label=block(nodes[index]), value=block(nodes[index+1]);
  const number=text(value);
  if(!label || !value || !/^.{1,36}$/.test(text(label))) return;
  const approximate=overview && numeric.test(number.replace(/^(?:近|约|超过)\s*/,""));
  const qualitative=overview && !/[：:。！？]/.test(text(label)) && label.tagName==="p" && emphasized(value) && /^[^。！？\n]{1,18}$/.test(number);
  if(!numeric.test(number) && !approximate && !qualitative) return;
  const tone=qualitative && !approximate ? "market-text" : /^[−-]/.test(number) ? "market-down" : number.startsWith("+") ? "market-up" : "market-number";
  return box("div","market-metric",[
    box("dt","market-label",label.children),box("dd",tone,value.children),
  ]);
}

// A repeated label / reading / previous value sequence identifies a comparison.
function comparison(nodes:RootContent[], start:number) {
  let end=start;
  const metrics:Element[]=[];
  while(end+2<nodes.length) {
    const previous=block(nodes[end+2]);
    if(!previous || !/^前值\s*[：:]?\s*[+−-]?\d/.test(text(previous))) break;
    const item=metric(nodes,end);
    if(!item) break;
    item.children.push(box("dd","market-previous",previous.children));
    metrics.push(item);
    end+=3;
  }
  if(metrics.length<2) return;
  const card=[box("dl","market-metrics",metrics)];
  const details:Element[]=[];
  const divider=nodes[end];
  let cursor=end+Number(divider?.type==="element" && divider.tagName==="hr");
  while(cursor<nodes.length) {
    const label=block(nodes[cursor]);
    if(label?.tagName!=="p" || /^(来源|数据发布|注[：:])/.test(text(label))) break;
    const item=metric(nodes,cursor);
    if(item) {
      details.push(item);
      cursor+=2;
      continue;
    }
    // Some exports keep the label and value together on one line.
    const match=label.children.length===1 && label.children[0].type==="text" &&
      text(label).match(/^(.{1,32}?)(?:[：:]\s*|\s+)(\S+)$/);
    if(!match || !numeric.test(match[2])) break;
    details.push(box("div","market-metric",[
      box("dt","market-label",[{type:"text",value:match[1]}]),
      box("dd","market-number",[{type:"text",value:match[2]}]),
    ]));
    cursor++;
  }
  if(details.length) {
    card.push(box("dl","market-details",details));
    end=cursor;
  }
  const note=block(nodes[end]);
  if(note?.tagName==="p" && /^(?:数据发布时间|发布时间|数据截至|截至|注[：:])/.test(text(note))) {
    card.push(box("div","market-note",note.children));
    end++;
  }
  return {end,element:box("section","brief-market",card)};
}

function emphasized(node:Element) {
  const [child]=node.children;
  return node.tagName!=="p" || (node.children.length===1 && child.type==="element" && child.tagName==="strong");
}

// Accept two emphasized outcomes or two consecutive subject / potential-impact pairs.
function riskPath(nodes:RootContent[], start:number) {
  const heading=block(nodes[start]);
  if(!heading || !/^(?:当前|主要|潜在)?风险传导(?:路径)?[：:]?$/.test(text(heading))) return;
  const cause=block(nodes[start+1]);
  if(!cause || !emphasized(cause) || !/^[^。！？\n]{1,60}$/.test(text(cause))) return;
  const stages=[box("div","risk-cause",cause.children)];
  let end=start+2;
  const outcomes:Element[]=[];
  while(end<nodes.length && stages.length<=6) {
    const step=block(nodes[end]);
    if(!step || emphasized(step) || !/^[^。！？\n]{1,80}$/.test(text(step))) break;
    const impact=block(nodes[end+1]);
    if(impact?.tagName==="p" && /^潜在[^。！？\n]{1,20}$/.test(text(impact))) {
      outcomes.push(box("div","risk-result",[
        box("span","risk-subject",step.children),box("span","risk-impact",impact.children),
      ]));
      end+=2;
      if(outcomes.length===2) break;
      continue;
    }
    if(outcomes.length) return;
    stages.push(box("div","risk-step",step.children));
    end++;
  }
  if(stages.length<2) return;
  if(outcomes.length===1 || (outcomes.length && /^潜在/.test(text(block(nodes[end+1]))))) return;
  while(end<nodes.length && outcomes.length<3) {
    const result=block(nodes[end]);
    if(!result || !emphasized(result) || !/^[^。！？\n]{1,48}$/.test(text(result))) break;
    outcomes.push(box("div","risk-result",result.children));
    end++;
  }
  if(outcomes.length!==2) return;
  stages.push(box("div","risk-outcomes",outcomes));
  const diagram=box("figure","brief-risk-path",stages);
  diagram.properties.ariaLabel=text(heading);
  return {end,diagram};
}

const monthPattern=/^(?:0?[1-9]|1[0-2])月$/;

function calendarDay(nodes:RootContent[], start:number) {
  const month=block(nodes[start]);
  if(!month || !monthPattern.test(text(month))) return;
  const day=block(nodes[start+1]), weekday=block(nodes[start+2]);
  if(!day || !weekday || !/^(?:0?[1-9]|[12]\d|3[01])日?$/.test(text(day)) ||
    !/^(?:周|星期|礼拜)[一二三四五六日天]$/.test(text(weekday))) return;
  const events:Element[]=[];
  let end=start+3;
  while(end<nodes.length) {
    const title=block(nodes[end]);
    if(!title || !emphasized(title) || monthPattern.test(text(title)) ||
      (title.tagName!=="p" && !/^\d{1,2}:\d{2}/.test(text(title)) && events.length)) break;
    events.push(box("div","calendar-event",title.children));
    end++;
    const detail=block(nodes[end]);
    if(detail?.tagName==="p" && !emphasized(detail) && !monthPattern.test(text(detail)) &&
      !detail.children.some(n=>n.type==="element" && n.tagName==="a")) {
      events.push(box("div","calendar-detail",detail.children));
      end++;
    }
    const source=block(nodes[end]);
    if(source?.tagName==="p" && !emphasized(source) &&
      source.children.some(n=>n.type==="element" && n.tagName==="a")) {
      events.push(box("div","calendar-source",source.children));
      end++;
      break;
    }
  }
  if(!events.length) return;
  return {end,element:box("div","brief-calendar-day",[
    box("div","calendar-date",[
      box("span","calendar-month",month.children),
      box("strong","calendar-number",day.children),
      box("span","calendar-weekday",weekday.children),
    ]),
    box("div","calendar-events",events),
  ])};
}

export function marketCards() {
  return (tree:Root)=>{
    const nodes=tree.children.filter(n=>n.type!=="text" || n.value.trim());
    const output:RootContent[]=[];
    for(let i=0;i<nodes.length;) {
      const heading=block(nodes[i]);
      const placeholder=block(nodes[i+1]);
      if(heading && emphasized(heading) && /^(?:研究任务|(?:下一交易日|今日|午间|周末)?研究清单)[：:]?$/.test(text(heading)) &&
        placeholder?.tagName==="p" && placeholder.children.length===1 &&
        placeholder.children[0].type==="text" && /^\/(?:\d{1,3})?$/.test(text(placeholder))) {
        output.push(heading,box("div","brief-task-gap",[]));
        i+=2;
        continue;
      }
      const date=calendarDay(nodes,i);
      if(date) {
        output.push(date.element);
        i=date.end;
        continue;
      }
      const path=riskPath(nodes,i);
      if(path) {
        output.push(nodes[i],path.diagram);
        i=path.end;
        continue;
      }
      const pair=comparison(nodes,i);
      if(pair) {
        output.push(pair.element);
        i=pair.end;
        continue;
      }
      const title=block(nodes[i]), summary=block(nodes[i+1]);
      if(!title || !summary || !/^市场状态(?:更新)?[：:]?$/.test(text(title)) || !/^.{1,100}$/.test(text(summary))) {
        output.push(nodes[i++]);
        continue;
      }
      const metrics:Element[]=[];
      let end=i+2;
      while(end+1<nodes.length) {
        const item=metric(nodes,end,metrics.length<2);
        if(!item) break;
        metrics.push(item);
        end+=2;
      }
      if(metrics.length<2) {
        output.push(nodes[i++]);
        continue;
      }
      const card=[
        box("div","market-label",title.children),
        box("div","market-summary",summary.children),
        box("dl","market-metrics",metrics),
      ];
      for(const pattern of [/^(?:截至|数据截至|注[：:]|.{1,60}并非.{0,16}价格)/,/^来源[：:]/]) {
        const note=block(nodes[end]);
        if(note?.tagName==="p" && pattern.test(text(note))) {
          card.push(box("div","market-note",note.children));
          end++;
        }
      }
      output.push(box("section","brief-market",card));
      i=end;
    }
    tree.children=output;
  };
}
