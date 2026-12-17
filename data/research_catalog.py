"""Dated US research universe. No strategy, ledger or execution mappings."""
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
import re

from data.asset_catalog import directory


# Stable R01 key, display ticker, research group, company label (None for funds).
UNIVERSE = (
    ("research:amazon", "AMZN", "fixed", "Amazon.com, Inc."),
    ("research:euv", "EUV", "fixed", None),
    ("research:nvidia", "NVDA", "fixed", "NVIDIA Corporation"),
    ("research:intel", "INTC", "fixed", "Intel Corporation"),
    ("research:alphabet-a", "GOOGL", "fixed", "Alphabet Inc. · Class A"),
    ("research:spcx", "SPCX", "fixed", "Space Exploration Technologies Corp. · Class A"),
    ("research:micron", "MU", "tracking", "Micron Technology, Inc."),
    ("research:sndk", "SNDK", "tracking", "Sandisk Corporation"),
    ("benchmark:SPY", "SPY", "benchmark", None),
    ("benchmark:QQQ", "QQQ", "benchmark", None),
    ("benchmark:VGT", "VGT", "benchmark", None),
    ("benchmark:SMH", "SMH", "benchmark", None),
)

REVIEW = date(2026, 12, 17)


@dataclass(frozen=True)
class Fund:
    key: str
    symbol: str
    name: str
    exchange: str
    cusip: str
    issuer: str
    url: str
    checked: date = REVIEW
    # Local review window, not the legal life or listing period of the fund.
    days: int = 90

    @property
    def until(self):
        return self.checked + timedelta(days=self.days - 1)


FUNDS = (
    Fund("research:euv", "EUV", "Corgi Lithography & Semiconductor Photonics ETF",
         "Cboe BZX", "218946663", "Corgi Asset Management", "https://corgiam.com/euv"),
    Fund("benchmark:SPY", "SPY", "State Street SPDR S&P 500 ETF Trust", "NYSE Arca",
         "78462F103", "State Street",
         "https://www.ssga.com/us/en/intermediary/etfs/state-street-spdr-sp-500-etf-trust-spy"),
    Fund("benchmark:QQQ", "QQQ", "Invesco QQQ Trust, Series 1", "Nasdaq",
         "46090E103", "Invesco",
         "https://www.invesco.com/us/en/financial-products/etfs/invesco-qqq-trust-series-1.html"),
    Fund("benchmark:VGT", "VGT", "Vanguard Information Technology ETF", "NYSE Arca",
         "92204A702", "Vanguard", "https://fund-docs.vanguard.com/F0958.pdf"),
    Fund("benchmark:SMH", "SMH", "VanEck Semiconductor ETF", "Nasdaq",
         "92189F676", "VanEck", "https://www.vaneck.com/us/en/investments/semiconductor-etf-smh/overview/"),
)


def _valid_cusip(code):
    if not re.fullmatch(r"[0-9A-Z]{8}[0-9]", code):
        return False
    weights = (int(c, 36) * (1 + i % 2) for i, c in enumerate(code))
    return sum(n // 10 + n % 10 for n in weights) % 10 == 0


def research_catalog(config, day, funds=FUNDS):
    assets = directory(config, day)
    known = [f for f in funds if f.checked <= day]
    active = [f for f in known if day <= f.until]
    counts = Counter(f.cusip for f in active)
    rows = []
    for key, symbol, group, company in UNIVERSE:
        asset = assets.get(symbol, {})
        matched = asset.get("asset_id") == key and asset.get("canonical") == symbol
        row = dict(asset_id=key, symbol=symbol, group=group, name=company,
                   kind="stock" if company else "etf", listed=bool(asset.get("listed")),
                   status="local" if company and matched else "pending")
        rows.append(row)
        if company:
            continue
        candidates = [f for f in active if f.key == key or f.symbol == symbol]
        if not candidates:
            if any(f.key == key for f in known):
                row["status"] = "expired"
            continue
        if len(candidates) != 1:
            row["status"] = "conflict"
            continue
        fund = candidates[0]
        if not matched or fund.key != key or fund.symbol != symbol or counts[fund.cusip] != 1:
            row["status"] = "conflict"
            continue
        if (not _valid_cusip(fund.cusip) or not fund.url.startswith("https://")
                or not all(s.strip() for s in (fund.name, fund.exchange, fund.issuer))):
            continue
        row.update(name=fund.name, exchange=fund.exchange, cusip=fund.cusip, status="verified",
                   source=fund.issuer, url=fund.url, checked=fund.checked, valid_until=fund.until)
    return dict(as_of=day, rows=rows)
