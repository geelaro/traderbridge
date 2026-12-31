"""Mixed-market risk uses a common unit while execution keeps the local quote."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from broker import Account, MockBroker, OrderSide, Position
from live.valuation import RiskValuation
from live_trader import LiveTrader


def _account():
    return Account(100_000, 50_000, 0, 0, "USD", {"HKD": (2, 1200), "USD": (1, 48800)})


def _fx():
    return {"as_of": date.today().isoformat(), "HKDUSD": "0.125", "CNHUSD": "0.14"}


def _broker():
    broker = MockBroker()
    broker.quote_currency = lambda s: "HKD" if s.startswith("HK.") else "USD"
    broker.last_prices = {"HK.00700": 400, "HK.09988": 400, "AAPL": 100}
    broker.get_account = _account
    broker.get_positions = lambda: []
    return broker


def test_usd_contract_matches_decimal():
    core = pytest.importorskip("pios_core")
    for currency, rate in [("HKD", "0.1290123456"), ("CNH", "0.1398")]:
        for amount in ("1111.123456", "-371.08", "0", "0.0000000001"):
            assert Decimal(core.usd_value(currency, amount, rate)) == Decimal(amount) * Decimal(rate)
    with pytest.raises(ValueError):
        core.usd_value("EUR", "1", "1")


def test_signed_position_and_entry_share_rate():
    pytest.importorskip("pios_core")
    view = RiskValuation(_broker(), _account(), _fx())
    raw = Position("HK.00700", -10, 390, -4000, -100, currency="HKD")
    position = view.positions([raw])[raw.symbol]
    assert (position.market_value, position.unrealized_pnl) == (-500, -12.5)
    assert raw.market_value == -4000 and position.avg_price == 390
    signal = dict(symbol=raw.symbol, signal=1, price=400, atr=8)
    converted, = view.signals([signal], {})
    assert (converted["price"], converted["atr"], converted["_quote_price"]) == (50, 1, 400)
    assert signal["price"] == 400


@pytest.mark.parametrize("override", [
    {"as_of": "2000-01-01"}, {"HKDUSD": None}, {"HKDUSD": "-1"},
    {"HKDUSD": "NaN"}, {"HKDUSD": 0.125}, {"HKDUSD": "0"},
])
def test_unusable_rates_block_entry_but_preserve_cover(override):
    view = RiskValuation(_broker(), _account(), dict(_fx(), **override))
    signal = dict(symbol="HK.00700", signal=1, price=400, atr=8)
    assert not view.signals([signal], {})
    positions = view.positions([Position("HK.00700", -10, 390, -4000, -100, currency="HKD")])
    assert view.signals([signal], positions) == [signal]
    from math import isnan
    assert isnan(positions["HK.00700"].market_value)


def test_missing_core_only_blocks_fx(monkeypatch):
    monkeypatch.setitem(__import__("sys").modules, "pios_core", SimpleNamespace(API_VERSION=2))
    view = RiskValuation(_broker(), _account(), _fx())
    signals = [dict(symbol=s, signal=1, price=100, atr=2) for s in ("AAPL", "HK.00700")]
    assert [s["symbol"] for s in view.signals(signals, {})] == ["AAPL"]


def test_preview_caps_matched_account_without_converting_fill_price(tmp_path, monkeypatch):
    pytest.importorskip("pios_core")
    monkeypatch.setenv("TRADERBRIDGE_DB", str(tmp_path / "mixed.db"))
    config = tmp_path / "watchlist.toml"
    config.write_text('[execution.fx]\nas_of = "2000-01-01"\nHKDUSD = "0.125"\n')
    trader = LiveTrader(_broker(), config_path=str(config), dry_run=True, notifier=MagicMock())
    trader._refresh_market_prices = lambda *_: None
    trader._classify_market_state = lambda *_: None
    trader._scan_signals = lambda *_: [
        dict(symbol=s, signal=1, price=400, atr=0.08, strategy="w") for s in ("HK.00700", "HK.09988")
    ]
    assert trader.run() == []
    config.write_text(f'[execution.fx]\nas_of = "{date.today()}"\nHKDUSD = "0.125"\n')
    order, = trader.run()
    assert order.side == OrderSide.BUY and order.quantity == 24
    assert order.avg_fill_price == pytest.approx(400 * 1.0005)
    signal = dict(symbol=order.symbol, price=50, _quote_price=400, _currency="HKD")
    assert trader.risk_ctrl.passes_risk(signal, 24, _account())
    assert not trader.risk_ctrl.passes_risk(signal, 25, _account())
    assert not trader.risk_ctrl.passes_risk(dict(signal, _quote_price=430), 24, _account())


def test_failed_fx_refresh_blocks_exposure_but_allows_closing(tmp_path, monkeypatch):
    monkeypatch.setenv("TRADERBRIDGE_DB", str(tmp_path / "missing.db"))
    config = tmp_path / "watchlist.toml"
    config.write_text(f'[execution.fx]\nas_of = "{date.today()}"\nHKDUSD = "0.125"')
    broker = _broker()
    broker.get_positions = lambda: [Position("HK.00700", 10, 390, 4000, 100, currency="HKD")]
    trader = LiveTrader(broker, config_path=str(config), dry_run=True, notifier=MagicMock())
    trader._refresh_market_prices = lambda *_: None
    trader._classify_market_state = lambda *_: None
    trader._scan_signals = lambda *_: [
        dict(symbol="HK.00700", signal=-1, price=400, atr=2),
        dict(symbol="AAPL", signal=1, price=100, atr=2),
    ]
    config.write_text("[incomplete")
    order, = trader.run()
    assert trader.risk_ctrl.trading_paused
    assert order.side == OrderSide.SELL and order.quantity == 10


def test_auto_refresh_keeps_current_manual_override(tmp_path, monkeypatch):
    monkeypatch.setenv("TRADERBRIDGE_DB", str(tmp_path / "auto.db"))
    config = tmp_path / "auto.toml"
    config.write_text('[execution.fx]\nauto=true\nas_of="2001-01-01"\nHKDUSD="2"')
    trader = LiveTrader(_broker(), config_path=str(config), dry_run=True)
    query = MagicMock(side_effect=["0.125", None])
    monkeypatch.setattr("live_trader.direct_usd_quote", query)
    assert trader._tick_rates(_account())["HKDUSD"] == "0.125"
    assert "HKDUSD" not in trader._tick_rates(_account())
    config.write_text(f'[execution.fx]\nauto=true\nas_of="{date.today()}"\nHKDUSD="0.13"')
    assert trader._tick_rates(_account())["HKDUSD"] == "0.13"
    assert query.call_count == 2


def test_yahoo_direct_rate_requires_exact_pair_currency_and_date(monkeypatch):
    import time
    from data import realtime

    session = MagicMock()
    monkeypatch.setattr(realtime, "_realtime_session", lambda: session)
    meta = dict(symbol="HKDUSD=X", currency="USD", regularMarketTime=int(time.time()),
                regularMarketPrice=Decimal("0.125"))
    for change in ({}, {"symbol": "USDHKD=X"}, {"currency": "HKD"}, {"regularMarketTime": 1},
                   {"regularMarketTime": int(time.time()) + 600}, {"regularMarketPrice": "NaN"},
                   {"regularMarketPrice": "-1"}, {"regularMarketPrice": "0.00000000001"}):
        session.get.return_value.json.return_value = {"chart": {"result": [{"meta": dict(meta, **change)}]}}
        assert realtime.direct_usd_quote("HKDUSD", str(date.today())) == (None if change else "0.125")
