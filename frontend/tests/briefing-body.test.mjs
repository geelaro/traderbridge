import assert from "node:assert/strict";
import { after, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

const vite = await createServer({
  root: fileURLToPath(new URL("../", import.meta.url)),
  configFile: false,
  server: { middlewareMode: true, hmr: false, watch: null },
  optimizeDeps: { noDiscovery: true },
});
after(() => vite.close());
const { default: Body } = await vite.ssrLoadModule("/src/research/BriefingBody.tsx");
const read = content => renderToStaticMarkup(createElement(Body, {content}));

test("default reading mode formats headings, tables and source markers", () => {
  const html = read("# 晨报\n\n|项目|值|\n|---|---|\n|**变化**|0|\n\n" +
    "\uE200url\uE202来源\uE202https://example.org/doc\uE201\uE200cite\uE202ref\uE201");
  assert.match(html, /<h4[^>]*>晨报<\/h4>/);
  assert.match(html, /<table>.*<td><strong>变化<\/strong><\/td>/s);
  assert.match(html, /href="https:\/\/example.org\/doc"/);
  assert.match(html, /引用待核/);
  assert.doesNotMatch(html, /[\uE200-\uE202]/);
});

test("chart markers keep signed numbers and fall back for unknown data", () => {
  const content = {chartType:"bar", xKey:"label", series:[{dataKey:"change",valueSuffix:"%"}],
    data:[{label:"A",change:-2},{label:"B",change:1}]};
  const json = JSON.stringify({charts_widget_v2:{content}});
  const html = read("\uE200genui\uE202" + json + "\uE201\n尾段\n\uE200genui\uE202{}\uE201");
  assert.match(html, /<figure.*-2%.*\+1%.*尾段.*请查看原文/s);
});

test("reading does not embed remote images, raw HTML or unsafe links", () => {
  const html = read("![图](https://example.org/image) [链接](javascript:alert)\n\n" +
    "<script>test()</script>\n\n\uE200url\uE202来源\uE202https://user@example.org\uE201");
  assert.doesNotMatch(html, /<img|<script|href=|example\.org|javascript:/i);
  assert.match(html, /链接待核/);
});

test("market card groups signed figures, keeps sources and leaves incomplete blocks alone", () => {
  const start="市场状态\n\n# 观察行业轮动\n\n指数甲\n\n# −1.20%";
  assert.doesNotMatch(read(start), /brief-market/);
  const html=read(start+"\n\n指数乙\n\n**+2.30%**\n\n来源：[公告](https://example.org/doc)\n\n## 风险");
  assert.match(html,/brief-market.*market-down.*−1.20%.*market-up.*\+2.30%.*href="https:\/\/example.org\/doc".*<\/section>.*风险/s);
});

test("comparison cards require two complete groups and keep following sources outside", () => {
  const first="指数甲\n\n# 50.0\n\n前值49.0";
  const second="\n\n指数乙\n\n# 51.0";
  assert.doesNotMatch(read(first+second),/brief-market/);
  const html=read(first+second+"\n\n前值：50.5\n\n来源：[报告](https://example.org/report)");
  assert.match(html,/market-previous.*49.0.*51.0.*前值：50.5.*<\/section>.*href="https:\/\/example.org\/report"/s);
});

test("risk paths preserve the caveat outside and skip ambiguous branches", () => {
  const path="### 当前风险传导路径\n\n**供应变化**\n\n成本变化\n\n**结果甲**";
  assert.doesNotMatch(read(path), /brief-risk-path/);
  const pair=path+"\n\n**结果乙**";
  assert.match(read(pair+"\n\n这是研究情景。"), /brief-risk-path.*成本变化.*结果甲.*结果乙.*<\/figure>.*这是研究情景。/s);
  assert.doesNotMatch(read(pair+"\n\n**结果丙**"), /brief-risk-path/);
  assert.doesNotMatch(read(pair.replace("风险传导路径","市场观察")), /brief-risk-path/);
});

test("calendar groups dates without inventing missing events or times", () => {
  const date="2月\n\n# 09\n\n星期二";
  const entry=date+"\n\n**行业数据**\n\n具体时间未定。";
  assert.doesNotMatch(read(date),/brief-calendar-day/);
  assert.doesNotMatch(read(entry.replace("星期二","其他信息")),/brief-calendar-day/);
  assert.match(read(entry+"\n\n## 下节"), /calendar-number[^>]*>09.*calendar-event.*具体时间未定。<\/div><\/div><\/div>.*下节/s);
});

test("flag a missing task widget only after its heading and preserve real lists", () => {
  assert.match(read("**研究任务**\n\n/\n\n---\n\n后文"),/brief-task-gap.*后文/s);
  assert.doesNotMatch(read("其他内容\n\n/"),/brief-task-gap/);
  assert.match(read("**研究任务**\n\n- [ ] 项目甲\n- [x] 项目乙"),/contains-task-list.*项目甲.*项目乙/s);
});

test("numbered checklist placeholders require a task heading and preserve real checklists", () => {
  assert.match(read("**下一交易日研究清单**\n\n/4"), /brief-task-gap/);
  assert.doesNotMatch(read("**下一交易日研究清单**\n\n- [ ] 事件甲"), /brief-task-gap/);
  assert.doesNotMatch(read("**其他**\n\n/4"), /brief-task-gap/);
});
