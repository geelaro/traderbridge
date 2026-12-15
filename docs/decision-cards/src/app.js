(()=>{
'use strict';
function updatePrintText(){
 for(const field of document.querySelectorAll('input,textarea')){
  let copy=field.nextElementSibling;
  if(!copy || !copy.classList.contains('print-text')){
   copy=document.createElement('span');
   copy.className='print-text';
   field.after(copy);
  }
  copy.textContent=field.value || (field.id.endsWith('-other')?'未提供':field.getAttribute('aria-label')==='初始判断的后续结果'?'待下期财报验证':'');
 }
}
function saveCopy(){
 updatePrintText();
 const clone=document.documentElement.cloneNode(true);
 const fields=document.querySelectorAll('input,textarea');
 clone.querySelectorAll('input,textarea').forEach((item,i)=>{
  if(item.tagName==='INPUT')item.setAttribute('value',fields[i].value);
  else item.textContent=fields[i].value;
 });
 const blob=new Blob(['<!doctype html>\n',clone.outerHTML],{type:'text/html;charset=utf-8'});
 const url=URL.createObjectURL(blob);
 const link=document.createElement('a');
 link.href=url;
 link.download=document.body.dataset.filename+'-'+new Date().toISOString().slice(0,10)+'.html';
 link.click();
 setTimeout(()=>URL.revokeObjectURL(url),1000);
}

function register(root){
 const byId = id => document.getElementById(root.dataset.prefix+id);
 const profit = Number(root.dataset.profit);
 const shares = Number(root.dataset.shares);
 const reported = Number(root.dataset.reported);
const perShare = profit / shares;
const formatter = new Intl.NumberFormat('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2});
const number = n => formatter.format(n);
const percent = n => number(n * 100) + '%';
const valid = names => names.every(id => byId(id).validity.valid);
const getNumber = id => byId(id).valueAsNumber;
const show = (id, text) => { byId(id).textContent = text; };
const defaults = {price:Number(root.dataset.price),years:5,rate:10,pe:25,shock:25,targetRisk:0.75,maxRisk:1.25,other:''};
function valuation(){
 const table=byId('sensitivity');
 table.replaceChildren();
 if(!valid(['price','years','rate','pe'])){
  show('valuationError','请输入正股价、1 至 30 个整年、0% 至 60% 的回报率和 1 至 100 倍的市盈率。');
  for(const key of ['growth','needed','multiple','rawGrowth','entry'])show(key,'—');
  return;
 }
 show('valuationError','');
 const price=getNumber('price'), years=getNumber('years'), rate=getNumber('rate')/100, pe=getNumber('pe');
 const requiredPrice=price*(1+rate)**years;
 const impliedGrowth=(multiple, earnings) => (requiredPrice/(multiple*earnings))**(1/years)-1;
 show('growth',percent(impliedGrowth(pe,perShare)));
 show('needed',number(requiredPrice*shares/pe));
 show('multiple',number(price/perShare)+' 倍');
 show('rawGrowth',percent(impliedGrowth(pe,reported/shares)));
 show('entry',number(perShare*pe*(1.12/(1+rate))**years*0.85)+' 美元');
 for(const ratio of [0.8,1,1.2]){
  const multiple=pe*ratio;
  const row=table.insertRow();
  if(ratio===1)row.className='focus';
  const projectedReturn=1.12*(perShare*multiple/price)**(1/years)-1;
  for(const value of [Number(multiple.toFixed(2))+' 倍',percent(impliedGrowth(multiple,perShare)),'$'+number(requiredPrice/multiple),percent(projectedReturn)]){
   row.insertCell().textContent=value;
  }
 }
}
function risk(){
 const target=getNumber('targetRisk'), max=getNumber('maxRisk'), shock=getNumber('shock');
 if(!valid(['targetRisk','maxRisk','shock','other']) || target>max){
  show('riskError','请检查 0% 至 100% 的输入范围，跌幅须大于零，目标损失预算须小于或等于上限。');
  for(const key of ['target','cap','loss'])show(key,'—');
  show('exposureNote','');
  return;
 }
 show('riskError','');
 const provided=byId('other').value!=='';
 const space=provided ? Math.max(0,0.80-getNumber('other')/100) : 0.80;
 const cap=Math.min(max/shock,0.30,space);
 show('target',percent(Math.min(target/shock,cap)));
 show('cap',percent(cap));
 show('loss',percent(cap*shock/100));
 show('exposureNote',provided ? '按其他仓位计算，组合剩余空间为 '+percent(space)+'。' : '其他仓位尚未填写，示例暂按组合有充足空间计算。');
}
function addRecord(){
 const row=byId('records').insertRow();
 const names=['日期','判断或调整','理由与待验证事项','后续结果'];
 const hints=['','观察、增持或减持','写下依据和下次要验证的事实','财报或实际结果'];
 names.forEach((name,i)=>{
  const cell=row.insertCell();
  cell.dataset.label=name;
  const field=document.createElement(i===0?'input':'textarea');
  if(i===0)field.type='date';
  else field.rows=2;
  field.placeholder=hints[i];
  field.setAttribute('aria-label',name);
  cell.append(field);
 });
 return row;
}
root.querySelectorAll('.inputs input').forEach(field=>field.addEventListener('input',()=>{valuation();risk();}));
byId('add').addEventListener('click',()=>addRecord().querySelector('input').focus());

function clearQuoteDate(){
 byId('price').parentElement.firstChild.textContent='测算股价（美元）';
}
byId('price').addEventListener('input',clearQuoteDate);
byId('reset').addEventListener('click',()=>{
 clearQuoteDate();
 for(const [name,value] of Object.entries(defaults))byId(name).value=value;
 valuation();risk();
});

 if(byId('records').rows.length===1)addRecord();
 valuation();
 risk();
}
document.querySelectorAll('.card').forEach(register);
function selectView(name){
 const panel=document.getElementById('panel-'+name);
 if(!panel)return;
 document.querySelectorAll('.view').forEach(item=>{item.hidden=item!==panel});
 document.querySelectorAll('.tabbar button').forEach(item=>item.setAttribute('aria-pressed',String(item.dataset.open===name)));
 document.body.dataset.view=name;
 document.title=panel.querySelector('h1').textContent+' · TraderBridge';
 window.scrollTo(0,0);
}
// Only the same-site dashboard may supply a quote to this sandboxed report.
window.addEventListener('message',event=>{
 if(window.parent===window || event.source!==window.parent || event.origin!==location.origin || !/^https?:$/.test(location.protocol))return;
 const quote=event.data;
 if(quote?.type!=='card-close' || !Number.isFinite(quote.price) || !/^\d{4}-\d{2}-\d{2}$/.test(quote.day))return;
 const key=String(quote.symbol).replaceAll('.','-');
 const input=document.getElementById(key+'-price');
 if(!input || quote.price<Number(input.min) || quote.price>Number(input.max))return;
 selectView(key);
 input.value=quote.price;
 input.dispatchEvent(new Event('input'));
 const label=input.parentElement.firstChild;
 label.textContent=quote.day+' 收盘价（美元）';
 input.focus({preventScroll:true});
 input.scrollIntoView({block:'center'});
});
document.querySelectorAll('button[data-open]').forEach(button=>button.addEventListener('click',()=>selectView(button.dataset.open)));
document.getElementById('print').addEventListener('click',()=>window.print());
document.getElementById('save').addEventListener('click',saveCopy);
window.addEventListener('beforeprint',updatePrintText);
selectView(document.body.dataset.view);
updatePrintText();
})();
