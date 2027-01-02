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

export function marketCards() {
  return (tree:Root)=>{
    const nodes=tree.children.filter(n=>n.type!=="text" || n.value.trim());
    const output:RootContent[]=[];
    for(let i=0;i<nodes.length;) {
      const title=block(nodes[i]), summary=block(nodes[i+1]);
      if(!title || !summary || !/^市场状态[：:]?$/.test(text(title)) || !/^.{1,100}$/.test(text(summary))) {
        output.push(nodes[i++]);
        continue;
      }
      const metrics:Element[]=[];
      let end=i+2;
      while(end+1<nodes.length) {
        const label=block(nodes[end]), value=block(nodes[end+1]);
        const number=text(value);
        if(!label || !value || !/^.{1,36}$/.test(text(label)) ||
          !/^[+−-]?\d[\d,]*(?:\.\d+)?(?:[%％]|\s*(?:bp|bps|点))?$/i.test(number)) break;
        const tone=/^[−-]/.test(number) ? "market-down" : number.startsWith("+") ? "market-up" : "market-number";
        metrics.push(box("div","market-metric",[
          box("dt","market-label",label.children),box("dd",tone,value.children),
        ]));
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
