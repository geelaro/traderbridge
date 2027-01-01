import assert from "node:assert/strict";
import { readFileSync, statSync } from "node:fs";
import { test } from "node:test";

const dist = new URL("../dist/", import.meta.url);
const manifest = JSON.parse(readFileSync(new URL(".vite/manifest.json", dist), "utf8"));

function staticFiles(entries) {
  const files = new Set();
  function visit(key) {
    const chunk = manifest[key];
    assert.ok(chunk, `Missing manifest entry: ${key}`);
    if (files.has(chunk.file)) return;
    files.add(chunk.file);
    for (const imported of chunk.imports ?? []) visit(imported);
  }
  entries.forEach(visit);
  return files;
}

function checkRoutes(parent, pages) {
  const common = staticFiles(["index.html", parent]);
  for (const key of pages) {
    assert.ok(manifest[parent].dynamicImports?.includes(key), `${key} should load on demand`);
    assert.ok(!common.has(manifest[key].file), `${key} loaded by ${parent}`);
    const files = staticFiles(["index.html", parent, key]);
    const bytes = [...files].reduce((sum, file) => sum + statSync(new URL(file, dist)).size, 0);
    console.log(`${key}: ${bytes} JS bytes including shared dependencies`);
  }
}

test("today keeps other dashboard pages out of the initial module graph", () => {
  checkRoutes("index.html", [
    "src/wealth/WealthPage.tsx", "src/holdings/HoldingsPage.tsx",
    "src/settings/SettingsPage.tsx", "src/risk/RiskPage.tsx",
    "src/performance/PerformancePage.tsx", "src/research/ResearchPage.tsx",
  ]);
});

test("research loads independent views only when selected", () => {
  const views = [
    "ResearchCatalog", "Briefings", "Evidence", "Coverage", "Company", "Opportunities",
    "Execution", "OpportunityReviews", "PortfolioResearch", "SignalHistory", "ForwardReturns",
    "Analog", "DecisionCards", "Brinson", "Factors", "MonteCarlo", "Validation",
  ];
  checkRoutes("src/research/ResearchPage.tsx", views.map(name => `src/research/${name}.tsx`));
  const catalog = staticFiles(["index.html", "src/research/ResearchPage.tsx", "src/research/ResearchCatalog.tsx"]);
  for (const view of views.slice(1)) {
    assert.ok(!catalog.has(manifest[`src/research/${view}.tsx`].file), `Catalog loads ${view}`);
  }
});

test("secondary panels stay out of their parent page bundles", () => {
  checkRoutes("index.html", ["src/today/TodayPage.tsx"]);
  for (const [folder, pages] of [
    ["holdings", ["FundsPanel", "ImportLab", "OwnerSetup"]],
    ["risk", ["RiskAnalytics", "RiskReport", "WhatIf"]],
    ["performance", ["Decisions", "Operations"]],
    ["wealth", ["BudgetPanel", "ExposurePanel"]],
    ["research", ["SingleResearch"]],
  ]) {
    const page = folder[0].toUpperCase() + folder.slice(1) + "Page";
    checkRoutes(`src/${folder}/${page}.tsx`, pages.map(name => `src/${folder}/${name}.tsx`));
  }
});

// Uncompressed JS including shared dependencies. Leave headroom for dependency updates.
// Panel code opened by an explicit action is measured separately by checkRoutes.
test("dashboard entry points stay within their initial JS budgets", () => {
  const research = "src/research/ResearchPage.tsx";
  const routes = [
    [320_000, "src/today/TodayPage.tsx"],
    [310_000, "src/wealth/WealthPage.tsx"],
    [345_000, "src/holdings/HoldingsPage.tsx"],
    [310_000, research, "src/research/ResearchCatalog.tsx"],
    [330_000, research, "src/research/DecisionCards.tsx"],
    [300_000, "src/performance/PerformancePage.tsx"],
    [300_000, "src/risk/RiskPage.tsx"],
    [295_000, "src/settings/SettingsPage.tsx"],
  ];
  for (const [limit, ...entries] of routes) {
    const files = staticFiles(["index.html", ...entries]);
    const bytes = [...files].reduce((sum, file) => sum + statSync(new URL(file, dist)).size, 0);
    assert.ok(bytes <= limit, `${entries.at(-1)} loaded ${bytes} bytes before compression, limit ${limit}`);
  }
  assert.ok(!manifest["src/today/TrendChart.tsx"], "The trend chart must not trigger another chunk request");
});
