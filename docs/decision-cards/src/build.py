"""Build the simulated-holdings HTML snapshot offline using Python 3.10+."""

import argparse
import json
import re
from datetime import date
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT.parent / "output"
COLLECTION = "portfolio-decision-cards"
AS_OF = date(2026, 12, 11)
QUARTERS = ("25 Q4", "26 Q1", "26 Q2", "26 Q3")


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


def money(value):
    return f"{value:,.2f}".replace("-", "−")


def percent(value):
    return f"{value:+.2f}%".replace("-", "−")


def anchor(url, label):
    if not url.startswith("https://"):
        raise ValueError("Source links must use HTTPS")
    return f'<a href="{escape(url)}" rel="noopener noreferrer" target="_blank">{escape(label)}</a>'


def cash_chart(values, annual):
    """Reconcile quarterly cash flow, inferring at most one missing quarter."""
    if len(values) != len(QUARTERS) or values.count(None) > 1:
        raise ValueError("Provide at least three of four quarterly cash flows")
    missing = values.index(None) if None in values else -1
    flows = values.copy()
    if missing >= 0:
        flows[missing] = annual - sum(v for v in values if v is not None)
    if abs(sum(flows) - annual) > 0.01:
        raise ValueError("Quarterly cash flows do not add up to annual cash flow")
    low, high = min(0, *flows), max(0, *flows)
    span = (high - low) * 1.04 or 1
    axis = 2 - low * 100 / span
    bars = []
    for i, value in enumerate(flows):
        label = QUARTERS[i] + ("*" if i == missing else "")
        left = axis + min(0, value) * 100 / span
        width = abs(value) * 100 / span
        loss = " loss" if value < 0 else ""
        bars.append(
            f'<div class="bar-row{loss}"><span>{label}</span>'
            f'<div class="track" style="--axis:{axis:.2f}%">'
            f'<i style="left:{left:.2f}%;right:auto;width:{width:.2f}%"></i></div>'
            f'<b>{money(value)}</b></div>'
        )
    return "".join(bars)


def fields(symbol, item):
    if not re.fullmatch(r"[A-Z0-9]+(?:[.-][A-Z0-9]+)*", symbol):
        raise ValueError(f"Invalid ticker {symbol!r}")
    key = symbol.replace(".", "-")
    pos, fin = item["position"], item["financials"]
    price, entry = pos["current_price"], pos["entry_price"]
    reported, shares = fin["reported"], fin["shares"]
    profit = reported - fin["unusual"] + fin["tax_effect"]
    if min(price, entry, profit, reported, shares) <= 0:
        raise ValueError(f"{symbol} needs positive prices, earnings and share count")
    pnl = (price / entry - 1) * 100
    distance = (price - pos["stop_price"]) / price * 100
    # This baseline matches the 5-year, 10% return and 25x P/E inputs in card.html.
    eps = profit / shares
    implied = (1.10 * (price / eps / 25) ** 0.2 - 1) * 100
    raw = (1.10 * (price * shares / reported / 25) ** 0.2 - 1) * 100
    raw_html = f'<b id="{key}-rawGrowth">{money(raw)}%</b>'
    base = f"<b>{money(profit)} 亿美元</b>，每股 {money(eps)} 美元。"
    if symbol == "BRK.B":
        label = "报表"
        sharelabel = f"B 股等值股本 {shares:.4f}"
        note = f"近四季报表利润为 {base}模型反推的年增速为 {raw_html}。"
        modelnote = "投资损益随市场波动，须结合每股净资产复核。"
    else:
        label = "调整后"
        sharelabel = "普通股 " + money(shares)
        note = f"按报表利润 {money(reported)} 亿美元反推，隐含年增速为 {raw_html}。调整后利润为 {base}"
        modelnote = "调整后利润扣除数据商列示的税后非常规损益。"

    fcf = fin["ocf"] - fin["capex"]
    watch = "".join(
        "<tr>" + "".join(f"<td>{escape(text)}</td>" for text in row) + "</tr>"
        for row in item["monitor"]
    )
    text = {k: escape(v) for k, v in item.items() if isinstance(v, str)}
    return dict(
        **text, sym=symbol, key=key, price=price, entry_price=money(entry),
        entry_date=date.fromisoformat(pos["entry_date"]).isoformat(),
        days_held=(AS_OF - date.fromisoformat(pos["entry_date"])).days,
        price_display=money(price), pnl=percent(pnl), pnl_class="warn" if pnl < 0 else "",
        stop_price=money(pos["stop_price"]), distance=percent(distance), gap=distance,
        em="warn" if distance < 5 else "", priority="优先复核" if distance < 5 else "跟踪",
        riskword="低于参考线" if distance < 0 else ("临近参考线" if distance < 5 else "距参考线"),
        profit=profit, reported=reported, shares=shares, implied=money(implied),
        multiple=money(price / eps), needed=money(price * 1.1 ** 5 * shares / 25),
        scenario_price=money(eps * 25 * (1.12 / 1.1) ** 5 * 0.85),
        note=note, label=label, sharelabel=sharelabel, modelnote=modelnote,
        ocf=money(fin["ocf"]), capex=money(fin["capex"]), fcf=money(fcf),
        loss=" loss" if fcf < 0 else "", bars=cash_chart(fin["quarterly_fcf"], fcf),
        watch=watch, ir_link=anchor(item["ir"], "公司披露"),
        chart_link=anchor(item["chart"], "日线行情"),
        links="、".join(anchor(url, label) for label, url in item["sources"].items()),
    )


def overview(cards):
    labels = ("入场日期", "入场价", "收盘价", "模拟浮盈亏", "参考线", "距参考线")
    rows, briefs = [], []
    for c in cards:
        values = [c[k] for k in ("entry_date", "entry_price", "price_display", "pnl", "stop_price", "distance")]
        colors = ("", "", "", c["pnl_class"] or "gain", "", c["em"])
        cells = "".join(
            f'<td data-label="{label}" class="{color}">{value}</td>'
            for label, color, value in zip(labels, colors, values)
        )
        rows.append(
            '<tr><td><button data-open="{key}" aria-label="查看 {sym} 决策卡">{sym}</button>'
            '<span class="pdf-only">{sym}</span></td>{cells}</tr>'.format(cells=cells, **c)
        )
        briefs.append(
            '<div class="brief"><b>{sym}</b><span>{focus}</span><span>{implied}%</span></div>'.format(**c)
        )
    return read("overview.html").rstrip().format(
        count=len(cards), rows="".join(rows), briefs="".join(briefs),
        below="、".join(c["sym"] for c in cards if c["gap"] < 0) or "无",
        near="、".join(c["sym"] for c in cards if 0 <= c["gap"] < 5) or "无",
    )


def generate():
    records = json.loads(read("cards.json"))
    cards = sorted((fields(k, v) for k, v in records.items()), key=lambda c: c["gap"])
    if not cards or len({c["key"] for c in cards}) != len(cards):
        raise ValueError("Expected at least one card and unique HTML identifiers")
    page, card = read("index.html").rstrip(), read("card.html").rstrip()
    css, js = read("styles.css"), read("app.js")
    nav = (
        '<nav aria-label="选择决策卡" class="tabbar"><b>TraderBridge　/　模拟持仓</b>'
        '<button data-open="all">总览</button>'
        + "".join('<button data-open="{key}">{sym}</button>'.format(**c) for c in cards)
        + "</nav>"
    )
    pages = {}
    for c in cards:
        name = c["sym"] + "-decision-card"
        pages[name] = page.format(
            title=c["sym"] + " 投资决策卡", view=c["key"], filename=name, nav="",
            intro="请保存副本以保留测算参数和复盘记录。", save_label="保存副本",
            content=card.format(hidden="", **c), css=css, js=js,
        )
    pages[COLLECTION] = page.format(
        title="持仓个股决策卡", view="all", filename=COLLECTION, nav=nav,
        intro="每张卡可单独测算和复盘。离开前请保存整套，保留全部修改。", save_label="保存整套",
        content=overview(cards) + "".join(card.format(hidden=" hidden", **c) for c in cards),
        css=css, js=js,
    )
    return pages


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Compare with the published HTML without writing files")
    args = parser.parse_args()
    pages = generate()
    if args.check:
        if pages[COLLECTION] != read("../" + COLLECTION + ".html"):
            raise SystemExit("Generated HTML differs from the published snapshot")
        print("Generated HTML matches the published snapshot")
        return
    OUT.mkdir(exist_ok=True)
    for name, html in pages.items():
        (OUT / (name + ".html")).write_text(html, encoding="utf-8", newline="\n")
    print(f"Wrote {len(pages)} HTML files to {OUT}")


if __name__ == "__main__":
    main()
