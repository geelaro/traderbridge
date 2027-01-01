// Pipe tests.benchmark_project --worker fixture into this optional Edge benchmark.
const { chromium } = require("playwright-core");
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");

const dist = path.resolve(__dirname, "../frontend/dist");
const fixture = JSON.parse(fs.readFileSync(0, "utf8")).check;

async function measure(browser, width) {
  const page = await browser.newPage({ viewport: { width, height: 950 } });
  const errors = [];
  const seen = new Set();
  page.on("pageerror", error => errors.push(error.message));
  const session = await page.context().newCDPSession(page);
  await page.route("**/*", route => {
    const { pathname } = new URL(route.request().url());
    if (pathname === "/") return route.fulfill({ path: path.join(dist, "index.html") });
    if (pathname.startsWith("/assets/")) {
      return route.fulfill({ path: path.join(dist, "assets", path.basename(pathname)) });
    }
    const key = pathname.slice("/api/v1/".length);
    if (pathname.startsWith("/api/v1/") && Object.hasOwn(fixture, key)) {
      seen.add(key);
      return route.fulfill({ json: fixture[key] });
    }
    return route.abort();
  });
  await page.addInitScript(() => {
    new MutationObserver(() => {
      if (!window.done && document.querySelector('.refresh-button[aria-busy="false"]')
          && document.querySelector('.summary-verdict') && document.querySelector('.market-readings')) {
        window.done = performance.now();
      }
    }).observe(document, { childList: true, attributes: true, subtree: true });
  });
  await page.goto("http://localhost/?date=" + fixture.signals.target_date);
  await page.waitForFunction(() => window.done, null, { timeout: 15000 });
  assert.equal(seen.size, 4);
  assert.equal(await page.locator(".error-block").count(), 0);
  assert.deepEqual(errors, []);
  const ms = await page.evaluate(() => window.done);
  const heap = await session.send("Runtime.getHeapUsage");
  await page.close();
  return { width, ms, heap_mib: heap.usedSize / 1048576 };
}

(async () => {
  const browser = await chromium.launch({ channel: "msedge", headless: true });
  try {
    for (let round = 0; round < 5; round++) {
      for (const width of [1440, 768, 390]) {
        console.log(JSON.stringify({ round, ...await measure(browser, width) }));
      }
    }
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
