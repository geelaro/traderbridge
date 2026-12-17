"""Local PIOS asset roles. Never rewrite watchlist symbols or ledger keys."""

import re
from dataclasses import dataclass
from datetime import date

from data.protocol import classify_symbol

WATCHLIST_SYMBOL = re.compile(r"[A-Z0-9^][A-Z0-9.^=_-]{0,31}")


@dataclass(frozen=True)
class Asset:
    key: str
    symbol: str
    market: str
    roles: tuple[str, ...]
    aliases: tuple[str, ...] = ()
    exchange: str | None = None
    valid_from: date | None = None
    valid_until: date | None = None
    pending: bool = False

    def matches(self, symbol, market, day):
        return (self.market == market and symbol in (self.symbol, *self.aliases)
                and (self.valid_from is None or self.valid_from <= day)
                and (self.valid_until is None or day <= self.valid_until))


# Internal IDs only. No fund identifiers or listing dates inferred from tickers.
CATALOG = (
    Asset("research:alphabet-a", "GOOGL", "us", ("research", "holding"), exchange="XNAS"),
    Asset("research:amazon", "AMZN", "us", ("research", "holding"), exchange="XNAS"),
    Asset("research:nvidia", "NVDA", "us", ("research", "holding"), exchange="XNAS"),
    Asset("research:intel", "INTC", "us", ("research", "holding"), exchange="XNAS"),
    Asset("research:spcx", "SPCX", "us", ("research", "holding")),
    Asset("research:micron", "MU", "us", ("research", "holding"), exchange="XNAS"),
    Asset("research:sndk", "SNDK", "us", ("research", "holding")),
    Asset("research:dram", "DRAM", "us", ("research", "holding"), pending=True),
    Asset("research:euv", "EUV", "us", ("research", "holding"), pending=True),
    *(Asset(f"benchmark:{symbol}", symbol, "us", ("benchmark", "holding"), pending=True)
      for symbol in ("SPY", "QQQ", "SMH", "VGT")),
    *(Asset(f"indicator:{symbol}", symbol, "cn", ("indicator",),
            ("SH" + symbol, symbol + ".SS", symbol + ".SH"), exchange="XSHG")
      for symbol in ("510300", "510500")),
    Asset("equity:berkshire-b", "BRK.B", "us", ("holding",), ("BRK-B",), "XNYS"),
)


def indicator_only(symbol: str) -> bool:
    code = symbol.strip().upper().removeprefix("SH.")
    return any("indicator" in a.roles and code in (a.symbol, *a.aliases) for a in CATALOG)


def describe(symbol, day, *, name="", listed=False, catalog=CATALOG):
    """Resolve one exact symbol as of day. Ambiguous or expired mappings fail closed."""
    symbol = symbol.strip().upper()
    market = classify_symbol(symbol)
    if re.fullmatch(r"\d{6}\.(SS|SH)", symbol):
        market = "cn"
    candidates = [a for a in catalog if symbol in (a.symbol, *a.aliases)]
    matches = [a for a in candidates if a.matches(symbol, market, day)]
    asset = matches[0] if len(matches) == 1 else None
    if asset:
        status = "pending" if asset.pending else "local"
    elif candidates:
        status = "ambiguous" if matches else "inactive"
    elif listed and WATCHLIST_SYMBOL.fullmatch(symbol):
        # Match the Watchlist editor, including index symbols. A local ledger
        # entry does not certify the instrument's identity or currency.
        pending = "ETF" in name.upper() or market not in ("us", "cn")
        asset = Asset(f"watchlist:{market}:{symbol}", symbol, market,
                      ("holding",), pending=pending)
        status = "pending" if pending else "local"
    else:
        status = "unknown"
    roles = asset.roles if asset else ()
    eligible = bool(asset and listed and "holding" in roles and symbol == asset.symbol)
    return dict(symbol=symbol, name=name or symbol, market=market,
                currency={"cn": "CNY", "us": "USD"}.get(market, "XXX"),
                asset_id=asset.key if asset else None, status=status, roles=roles,
                canonical=asset.symbol if asset else None, aliases=asset.aliases if asset else (),
                exchange=asset.exchange if asset else None,
                valid_from=asset.valid_from if asset else None,
                valid_until=asset.valid_until if asset else None,
                listed=listed, eligible=eligible)


def directory(config, day):
    rows = {}
    for item in config.get("watchlist", []):
        symbol = item["symbol"].strip().upper()
        rows[symbol] = describe(symbol, day, name=item.get("name") or "", listed=True)
    for asset in CATALOG:
        if asset.symbol not in rows:
            rows[asset.symbol] = describe(asset.symbol, day)
    return rows
