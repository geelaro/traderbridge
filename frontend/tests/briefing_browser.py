"""Run after npm run build with Python Playwright and Chromium. No live API."""
from pathlib import Path
import shutil
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

DIST = Path(__file__).resolve().parents[1] / "dist"
DAY = "2025-01-02"
STAMP = DAY + "T08:00:00+08:00"
TEXT = "本周行业订单呈现分化，设备交付与客户验收仍有时间差，需要结合后续公告核对实际需求。" * 4
REPORT = f"""# 每日观察与午间更新

{TEXT}

## 今日核心结论

市场状态

# 关注需求变化

行业甲本周

# -1.23%

行业乙本周

# -3.21%

长期债券收益率

# 3.45%

波动指数

# 18.54

截至上一交易日。

来源：[示例](https://example.org)

### 区域观察

工业PMI

# 48.0

前值47.8

服务业PMI

# 52.0

前值51.6

---

产出指数

**51.0**

订单指数：49.0

数据发布时间：示例时间，二手来源。

来源：[公开报告](https://example.org/report)

### 当前风险传导路径

**原材料价格波动**

采购预算调整

供应链交付周期变化

**库存管理压力上升**

**现金周转放缓**

这是研究情景，尚未发生。

### 近期重要日历

以下均为新加坡时间。

1月

# 04

周一

**行业景气报告**

关注订单变化。

**22:30 市场恢复交易**

[数据日历](https://example.org/calendar)、[交易日历](https://example.org/trading)

1月

# 08

周五

**就业报告**

具体时间以公告为准。

[公开资料](https://example.org/news)

## 重点变化

- **需求**：{TEXT}
- [合成来源](https://example.org) citeref

|板块|变动|趋势|订单|交付|成本|风险|待核实信息|观察条件|下次更新|
|---|---|---|---|---|---|---|---|---|---|
|设备|+1.2%|回升|平稳|正常|未变|汇率|{TEXT}|{TEXT}|明天|
|材料|-0.7%|平稳|下降|正常|未变|库存|期末库存需要核对|下周再看|后天|

{TEXT}

[{'x'*180}](https://example.org)

**研究任务**

/

---

<script>window.unsafe=true</script>
"""
REPORT += '\n## PIOS 同步元数据\n```json\n{"source_id":"test","event_at":null,"source_version":null}\n```'
NOON_REPORT = """## 午报独立保存

市场状态更新

# 关注需求变化

材料成本

# 近3%

行业政策

## 逐步明确

**潜在风险传导：**

**供应减少**

成本上升

利润分化

上游行业

潜在受益

下游行业

潜在承压

以上是研究情景。

**下一交易日研究清单**

/4

### PIOS 单向同步元数据
```json
{"source_id":"example","source_version":null,"event_at":null}
```
"""
BASE = dict(day=DAY, source="合成样本", event_at=STAMP, acquired_at=STAMP, imported_at=STAMP,
            digest="0"*64, version=1, slot="08:00", baseline=None)
NOON = dict(BASE, slot="14:00", baseline=1)


def serve(route):
    url = urlsplit(route.request.url)
    path = url.path
    if path == "/research/briefings":
        route.fulfill(path=DIST / "index.html")
    elif path.startswith("/assets/"):
        route.fulfill(path=DIST / "assets" / Path(path).name)
    elif path.endswith("/briefings"):
        route.fulfill(json=dict(day=DAY, can_import=False, rows=[BASE, dict(NOON, version=2), NOON]))
    elif path.endswith("/archive"):
        item = dict(BASE, message_url="https://example.org/source", published_at=STAMP, message_id="synthetic", capture_version=1,
                    missing={"event_at":"未知"}, content=REPORT, research_version=None)
        route.fulfill(json=[item, dict(item, research_version=1)])
    elif path.endswith("/edition"):
        version = parse_qs(url.query)["version"][0]
        route.fulfill(json=dict(content=REPORT + "\n\n版本 " + version))
    elif path.endswith("/review"):
        route.fulfill(json=dict(previous=0, selected=None, delta=None, checks=[], fields=[], draft={}))
    else:
        route.abort()


def measure(body):
    expect(body.locator("tbody")).to_be_visible()
    return body.evaluate("""el => {
      const p = el.querySelector('p'), cell = el.querySelector('td:nth-child(8)');
      const scroller = el.querySelector('.brief-table');
      const width = node => Math.round(node.getBoundingClientRect().width);
      const chars = node => {
        const s = getComputedStyle(node);
        return Math.floor((width(node)-parseFloat(s.paddingLeft)-parseFloat(s.paddingRight))/parseFloat(s.fontSize));
      };
      return [width(p), chars(p), chars(cell), scroller.scrollWidth > scroller.clientWidth,
              document.documentElement.scrollWidth <= innerWidth, el.scrollWidth <= el.clientWidth+1];
    }""")


def check(browser, width):
    page = browser.new_page(viewport=dict(width=width, height=920))
    page.set_default_timeout(5000)
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.route("**/*", serve)
    page.goto(f"http://localhost/research/briefings?date={DAY}")
    capture = page.locator(".brief-captures")
    expect(capture.locator("article")).to_have_count(1)
    expect(page.locator(".briefings")).not_to_contain_text("待核验")
    expect(page.locator(".brief-reading")).to_have_count(1)
    expect(capture).not_to_contain_text("同步元数据")
    expect(capture).not_to_contain_text("source_id")
    cards = capture.locator(".brief-market")
    expect(cards).to_have_count(2)
    card = cards.first
    comparison = cards.last
    expect(comparison.locator(".market-previous")).to_have_text(["前值47.8", "前值51.6"])
    expect(comparison.locator(".market-details dd")).to_have_text(["51.0", "49.0"])
    expect(comparison.locator(".market-note")).to_contain_text("二手来源")
    assert comparison.evaluate("""el => {
      const [a,b] = [...el.querySelectorAll(".market-previous")].map(n=>n.getBoundingClientRect());
      const [c,d] = [...el.querySelectorAll(".market-details dd")].map(n=>n.getBoundingClientRect());
      return a.y===b.y && b.x>a.x && c.y>a.bottom && d.y>c.y && c.right===d.right
        && el.scrollWidth<=el.clientWidth;
    }""")
    expect(card.locator("dd")).to_have_count(4)
    expect(card.locator("a")).to_have_text("示例")
    assert card.evaluate("""el => {
      const [a,b,c,d] = [...el.querySelectorAll("dt")].map(x=>x.getBoundingClientRect());
      const values = el.querySelectorAll("dd");
      return a.y===b.y && c.y===d.y && b.x>a.x && c.y>a.y && el.scrollWidth<=el.clientWidth
        && getComputedStyle(values[0]).color!==getComputedStyle(values[2]).color;
    }""")
    flow = capture.get_by_role("figure", name="当前风险传导路径")
    expect(flow.locator(".risk-step")).to_have_count(2)
    expect(flow).not_to_contain_text("这是研究情景")
    assert flow.evaluate("""el => {
      const [a,b,c,d,e] = [...el.querySelectorAll(".risk-cause,.risk-step,.risk-result")].map(n=>n.getBoundingClientRect());
      return a.bottom<b.y && b.bottom<c.y && c.bottom<d.y && d.y===e.y && d.right<e.x
        && getComputedStyle(el.querySelector(".risk-step"),"before").content.includes("↓")
        && el.scrollWidth<=el.clientWidth;
    }""")
    days = capture.locator(".brief-calendar-day")
    expect(days).to_have_count(2)
    expect(days.first.locator(".calendar-event")).to_have_count(2)
    expect(days.first.locator("a")).to_have_count(2)
    expect(days.last.locator(".calendar-number")).to_have_text("08")
    assert days.evaluate_all("""rows => rows.every(el => {
      const [date,events] = [...el.children].map(n=>n.getBoundingClientRect());
      return date.right<events.x && events.width>el.clientWidth*.7 && el.scrollWidth<=el.clientWidth;
    })""")
    gap = capture.locator(".brief-task-gap")
    expect(gap.locator("a")).to_have_attribute("href", "https://example.org/source")
    gap.locator("summary").click()
    def load_tasks(day):
        gap.locator("input").set_input_files(dict(name="tasks.txt", mimeType="text/plain",
            buffer=(day + " 08:00 V1\n任务甲\n任务乙\n任务丙\n任务丁\n任务戊").encode()))
    load_tasks("2000-01-01")
    expect(gap.locator("[role=alert]")).to_be_visible()
    load_tasks(DAY)
    expect(gap.locator("li")).to_have_count(5)
    first = measure(capture.locator(".brief-reading"))
    expect(capture.locator(".brief-citation")).to_be_visible()
    assert not page.evaluate("window.unsafe")
    capture.get_by_role("button", name="原文", exact=True).click()
    expect(capture.locator("pre")).to_have_text(REPORT)
    capture.get_by_role("button", name="阅读", exact=True).click()
    page.locator(".brief-slots button").last.click()
    page.locator(".brief-actions select").select_option("r1")
    expect(page.locator(".brief-reading")).to_contain_text("版本 1")
    page.get_by_role("button", name="对照晨报").click()
    bodies = page.locator(".brief-reading")
    expect(bodies).to_have_count(2)
    metrics = [first, measure(bodies.first), measure(bodies.last)]
    print(width, metrics)
    for pixels, paragraph, column, scroll, fits, contained in metrics:
        assert pixels >= min(630, width - 100) and paragraph >= 17
        assert column >= 12 and scroll and fits and contained
    table = bodies.last.locator(".brief-table")
    table.focus()
    table.press("ArrowRight")
    page.wait_for_function("document.activeElement.scrollLeft > 0")
    page.route("**/briefings?day=*", lambda route: route.fulfill(json=dict(day=DAY, can_import=False, rows=[])))
    page.route("**/archive?day=*", lambda route: route.fulfill(json=[
        dict(NOON, capture_version=1, published_at=STAMP, content=NOON_REPORT, message_url="https://example.org/noon", research_version=None)]))
    page.reload()
    expect(page.locator(".brief-empty")).to_contain_text("暂无晨报")
    page.locator(".brief-slots button").last.click()
    expect(page.locator(".brief-reading")).to_contain_text("午报独立保存")
    expect(page.locator(".briefings")).not_to_contain_text("基线")
    noon = page.locator(".brief-reading")
    expect(noon.locator(".market-metric dd")).to_have_text(["近3%", "逐步明确"])
    expect(noon.locator(".risk-step")).to_have_count(2)
    expect(noon.locator(".risk-impact")).to_have_text(["潜在受益", "潜在承压"])
    expect(noon.locator(".brief-task-gap a")).to_have_attribute("href", "https://example.org/noon")
    expect(noon).not_to_contain_text("同步元数据")
    expect(noon).not_to_contain_text("/4")
    assert noon.evaluate("el=>el.scrollWidth<=el.clientWidth+1")
    page.get_by_role("button", name="原文", exact=True).click()
    expect(page.locator(".brief-body pre")).to_have_text(NOON_REPORT)
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=shutil.which("chromium"))
        for viewport in (1440, 1200, 1024, 768, 390):
            check(browser, viewport)
        browser.close()
