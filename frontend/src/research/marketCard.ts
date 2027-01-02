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

function metric(nodes:RootContent[], index:number) {
  const label=block(nodes[index]), value=block(nodes[index+1]);
  const number=text(value);
  if(!label || !value || !/^.{1,36}$/.test(text(label)) || !numeric.test(number)) return;
  const tone=/^[−-]/.test(number) ? "market-down" : number.startsWith("+") ? "market-up" : "market-number";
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

export function marketCards() {
  return (tree:Root)=>{
    const nodes=tree.children.filter(n=>n.type!=="text" || n.value.trim());
    const output:RootContent[]=[];
    for(let i=0;i<nodes.length;) {
      const pair=comparison(nodes,i);
      if(pair) {
        output.push(pair.element);
        i=pair.end;
        continue;
      }
      const title=block(nodes[i]), summary=block(nodes[i+1]);
      if(!title || !summary || !/^市场状态[：:]?$/.test(text(title)) || !/^.{1,100}$/.test(text(summary))) {
        output.push(nodes[i++]);
        continue;
      }
      const metrics:Element[]=[];
      let end=i+2;
      while(end+1<nodes.length) {
        const item=metric(nodes,end);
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
      for(const pattern of [/^(?:截至|数据截至|注[：:])/,/^来源[：:]/]) {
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
