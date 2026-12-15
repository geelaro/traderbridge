from datetime import date

from data.asset_catalog import Asset, describe, directory

DAY = date(2026, 12, 14)


def test_market_and_date_scope_aliases():
    first = Asset("a", "AAA", "us", ("holding",), ("OLD",), valid_until=DAY)
    second = Asset("b", "BBB", "us", ("holding",), ("OLD",), valid_from=DAY)
    assert first.matches("OLD", "us", DAY)
    assert not first.matches("OLD", "cn", DAY)
    assert describe("OLD", DAY, catalog=[first, second])["status"] == "ambiguous"
    assert describe("OLD", date(2026, 12, 15), catalog=[first])["status"] == "inactive"
    assert describe("OLD", date(2026, 12, 13), catalog=[second])["status"] == "inactive"
    assert describe("OLD", date(2026, 12, 15), catalog=[first, second])["asset_id"] == "b"


def test_directory_keeps_roles_separate():
    rows = directory({"watchlist": [{"symbol": "googl"}, {"symbol": "BRK-B"},
                                     {"symbol": "BRK.B"}, {"symbol": "ABC", "name": "New ETF"}]}, DAY)
    assert rows["GOOGL"]["eligible"] and rows["GOOGL"]["exchange"] == "XNAS"
    assert rows["BRK-B"]["asset_id"] == rows["BRK.B"]["asset_id"]
    assert rows["BRK.B"]["eligible"] and not rows["BRK-B"]["eligible"]
    assert rows["ABC"]["status"] == "pending" and rows["ABC"]["eligible"]
    assert describe("XYZ", DAY)["asset_id"] is None
    assert describe("510300.SS", DAY, listed=True)["roles"] == ("indicator",)
    assert describe("510500.SH", DAY, listed=True)["currency"] == "CNY"


def test_index_and_etf_holdings_keep_their_research_roles():
    for symbol in ("SPY", "QQQ", "SMH", "VGT", "EUV", "DRAM", "^GSPC", "510050"):
        row = describe(symbol, DAY, listed=True)
        assert row["eligible"] and "holding" in row["roles"]
        assert not describe(symbol, DAY)["eligible"]
    for symbol in ("510300", "510500"):
        for code in (symbol, "sh" + symbol, symbol + ".SS", symbol + ".SH"):
            assert not describe(code, DAY, listed=True)["eligible"]
