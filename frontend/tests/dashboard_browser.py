"""Optional smoke test: npm run build, then python tests/dashboard_browser.py.

Requires Python Playwright with Chromium. Serves dist and fixtures in memory.
"""
from pathlib import Path
import shutil
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

DIST = Path(__file__).resolve().parents[1] / "dist"
DAY = "2026-01-05"
ROWS = [
    dict(symbol=f"T{i}", asset_id=f"stock{i}", name=f"标的{i}", group="fixed",
         kind="stock", listed=True, status="local", active="demo")
    for i in range(1500)
]


def check(browser, width):
    page = browser.new_page(viewport={"width": width, "height": 800})
    errors = []
    requests = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    def serve(route):
        path = urlsplit(route.request.url).path
        requests.append(path)
        if path in ("/settings", "/research/catalog", "/", "/wealth"):
            route.fulfill(path=DIST / "index.html")
        elif path.startswith("/assets/"):
            route.fulfill(path=DIST / "assets" / Path(path).name)
        elif path == "/api/v1/pnl/realized":
            route.fulfill(json=dict(until=DAY, since=None, realized=dict(n_trades=0, by_symbol={})))
        elif path == "/api/v1/pnl/strategy":
            route.fulfill(json=dict(unrealized=dict(n_positions=0, by_symbol=[])))
        elif path == "/api/v1/market-state":
            route.fulfill(json=dict(level="yellow", volatility="NORMAL", vix=31.2,
                                    vix_source="eod", vix_eod_as_of=DAY, vix_spy_warning="both_up",
                                    reasons=[], top_risk_reasons=[], errors=[], trend=[], benchmarks=[]))
        elif path == "/api/v1/accounts/wealth/vix":
            coverage = dict(count=2, latest=DAY, sources=["fixture"], gaps=[])
            market = dict(day=DAY, current=dict(close="15"), previous=dict(close="18"), stages=[16],
                          changes=[-0.16, None, None], ranks=[None]*3, issues=[], sessions=2,
                          vix=coverage, spy=coverage)
            route.fulfill(json=dict(market=market, portfolio=dict(issues=["隔离样本"])))
        elif path == "/api/v1/config":
            route.fulfill(json=dict(watchlist=ROWS, revision="a", strategy_names=["demo"],
                                    strategy_params={}, settings={}))
        elif path == "/api/v1/config/watchlist/trends":
            route.fulfill(json={})
        elif path == "/api/v1/research/catalog":
            route.fulfill(json=dict(rows=ROWS, as_of=DAY))
        else:
            route.abort()

    page.route("**/*", serve)
    page.goto(f"http://localhost/settings?date={DAY}")
    expect(page.locator("tbody tr")).to_have_count(12)
    for _ in range(2):
        page.keyboard.press("Control+k")
        expect(page.locator("#quick-0")).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.locator(".quick-search")).not_to_be_visible()
    assert requests.count("/api/v1/config") == 1
    with page.expect_response("**/api/v1/config"):
        page.get_by_label("刷新全部数据").click()
    expect(page.locator("tbody tr")).to_have_count(12)
    assert requests.count("/api/v1/config") == 2

    page.keyboard.press("Control+k")
    page.keyboard.press("ArrowUp")
    selected = page.locator('#quick-options [aria-selected="true"]')
    expect(selected).to_contain_text("T1499")
    expect(selected).to_be_in_viewport()
    assert page.locator("#quick-options a").count() < 50
    page.keyboard.press("Enter")
    expect(page.locator(".catalog-entry")).to_have_count(1)
    tablet = 760 < width <= 1100
    if tablet:
        page.get_by_label("打开导航").click()
    nav = page.locator(".workspace-drawer nav" if tablet else ".workspace-rail nav" if width > 1100 else ".mobile-nav")
    expect(nav.locator("a")).to_have_count(8 if width > 760 else 5)
    expect(nav.locator('a[aria-current]')).to_have_text("研究")
    expect(nav.get_by_role("link", name="决策", exact=True)).to_have_attribute("href", f"/research/opportunities?date={DAY}")
    if tablet:
        page.keyboard.press("Escape")
    if width > 940:
        picker = page.locator(".research-picker button")
        picker.click()
        menu = page.get_by_role("navigation", name="研究视图")
        expect(menu.get_by_text("样本外验证")).to_be_visible()
        expect(menu.get_by_text("交易执行")).to_have_count(0)
        page.keyboard.press("Escape")
        expect(picker).to_be_focused()
    else:
        expect(page.get_by_label("研究视图").locator("option")).to_have_count(13)
    assert f"date={DAY}" in page.url and "symbol=T1499" in page.url
    page.locator(".catalog-name").click()
    expect(page.locator(".catalog-info")).to_be_visible()
    page.go_back()
    expect(page.locator("tbody tr")).to_have_count(12)
    page.go_forward()
    expect(page.locator(".catalog-entry")).to_have_count(1)
    assert requests.count("/settings") == 1 and "/research/catalog" not in requests
    page.keyboard.press("Control+k")
    page.get_by_role("combobox", name="输入代码、名称或页面").fill("绩效")
    page.keyboard.press("Enter")
    expect(nav.locator("a[aria-current]")).to_have_text("复盘")
    expect(page.get_by_text("该区间暂无平仓成交")).to_be_visible()
    expect(page.get_by_text("策略持仓", exact=True)).to_be_visible()
    with page.expect_response("**/pnl/realized?*period=7d"):
        page.get_by_label("盈亏区间").select_option("7d")
    assert requests.count("/api/v1/pnl/strategy") == 1
    assert requests.count("/api/v1/pnl/realized") == 2
    with page.expect_response("**/pnl/strategy?*"):
        page.get_by_label("刷新全部数据").click()
    assert requests.count("/api/v1/pnl/strategy") == 2
    page.goto(f"http://localhost/?date={DAY}")
    expect(page.locator(".market-meta-row")).to_contain_text("VIX/SPY 背离 · 收盘同涨")
    page.goto("http://localhost/wealth")
    expect(page.locator(".budget").first).to_contain_text("下穿 16")
    page.get_by_role("button", name="VIX 与逆周期仓位 →").click()
    expect(page.get_by_text("高波动研究", exact=False)).to_contain_text("VIX ≥ 30")
    assert page.evaluate("document.documentElement.scrollWidth") <= width
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=shutil.which("chromium"))
        for width in (1440, 768, 390):
            check(browser, width)
            print(f"{width}px passed")
        browser.close()
