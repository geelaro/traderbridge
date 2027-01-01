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
