"""Tests for strategy/signal_scanner.py — SignalScanner + enrich_scan_items."""

from unittest.mock import MagicMock

import pandas as pd
import pytest

from tests.conftest import make_ohlcv
from strategy.signal_scanner import SignalScanner, enrich_scan_items


@pytest.fixture
def minimal_config():
    return {
        "watchlist": [
            {"symbol": "AAPL", "name": "Apple", "active": "weekly_macd", "monitor": []},
        ],
        "strategy": {
            "weekly_macd": {"macd_fast": 8, "macd_slow": 17, "macd_signal": 9},
        },
    }


@pytest.fixture
def multi_config():
    return {
        "watchlist": [
            {"symbol": "AAPL", "name": "Apple", "active": "weekly_macd", "monitor": ["turtle_trading"]},
            {"symbol": "NVDA", "name": "NVIDIA", "active": "weekly_macd", "monitor": []},
        ],
        "strategy": {
            "weekly_macd": {"macd_fast": 8, "macd_slow": 17, "macd_signal": 9},
        },
    }


@pytest.fixture
def empty_config():
    return {"watchlist": []}


@pytest.fixture
def synthetic_ohlcv():
    return make_ohlcv(300)


@pytest.fixture
def mock_provider(synthetic_ohlcv):
    provider = MagicMock()
    provider.get_daily.return_value = synthetic_ohlcv
    return provider


@pytest.fixture
def scanner(mock_provider):
    return SignalScanner(provider=mock_provider, lookback_years=1)


# ---------------------------------------------------------------------------
# scan
# ---------------------------------------------------------------------------


class TestSignalScannerScan:
    def test_scan_with_valid_config_returns_signals(self, scanner, minimal_config):
        results = scanner.scan(minimal_config, target_date="2021-01-04")
        assert len(results) > 0
        for r in results:
            assert "symbol" in r
            assert "strategy" in r
            assert "signal" in r
            assert r["symbol"] == "AAPL"
            assert r["strategy"] == "weekly_macd"

    def test_scan_with_empty_watchlist_returns_empty(self, scanner, empty_config):
        results = scanner.scan(empty_config, target_date="2021-01-04")
        assert results == []

    def test_orphan_positions_are_scanned(self, scanner, minimal_config):
        orphans = [
            {"symbol": "MSFT", "name": "Microsoft", "strategy": "weekly_macd"},
        ]
        results = scanner.scan(minimal_config, target_date="2021-01-04", orphan_positions=orphans)
        msft_results = [r for r in results if r["symbol"] == "MSFT"]
        assert len(msft_results) > 0
        assert msft_results[0]["orphan"] is True

    def test_duplicate_orphan_not_rescanned(self, scanner, minimal_config):
        orphans = [
            {"symbol": "AAPL", "name": "Apple", "strategy": "weekly_macd"},
        ]
        results = scanner.scan(minimal_config, target_date="2021-01-04", orphan_positions=orphans)
        apple_results = [r for r in results if r["symbol"] == "AAPL"]
        # AAPL is in watchlist, orchans should not duplicate it
        assert all(r["orphan"] is False for r in apple_results)

    def test_data_fetch_failure_returns_empty(self, scanner, minimal_config):
        scanner.provider.get_daily.return_value = None
        results = scanner.scan(minimal_config, target_date="2021-01-04")
        assert results == []

    def test_data_fetch_empty_df_returns_empty(self, scanner, minimal_config):
        scanner.provider.get_daily.return_value = pd.DataFrame()
        results = scanner.scan(minimal_config, target_date="2021-01-04")
        assert results == []

    def test_signal_persistence_when_cache_provided(self, synthetic_ohlcv, minimal_config, temp_cache):
        provider = MagicMock()
        provider.get_daily.return_value = synthetic_ohlcv
        scanner = SignalScanner(provider=provider, cache=temp_cache, lookback_years=1)
        results = scanner.scan(minimal_config, target_date="2021-01-04")
        assert len(results) > 0

    def test_strategy_type_error_is_not_retried_without_weekly_data(
        self, scanner, minimal_config, monkeypatch,
    ):
        import strategy.signal_scanner as scanner_module

        calls = []

        class BrokenStrategy:
            def __init__(self, **kwargs):
                pass

            def calculate_indicators(self, df, df_weekly=None):
                calls.append(df_weekly)
                raise TypeError("strategy implementation bug")

        monkeypatch.setitem(scanner_module.STRATEGY_MAP, "weekly_macd", BrokenStrategy)

        assert scanner.scan(minimal_config, target_date="2021-01-04") == []
        assert len(calls) == 1


# ---------------------------------------------------------------------------
# Missing target date — falls back to latest bar, never skips
# ---------------------------------------------------------------------------


class TestSignalScannerMissingData:
    """SignalScanner._scan_symbol — target_date not in cached data."""

    def test_missing_target_date_uses_latest_bar(self, scanner, minimal_config):
        """target_date beyond synthetic data range → fall back to last bar."""
        results = scanner.scan(minimal_config, target_date="2025-01-01")
        assert len(results) > 0
        for r in results:
            assert r["symbol"] == "AAPL"
            assert "bar_date" in r
            # bar_date should be the last available date, not 2025-01-01
            assert r["bar_date"] != "2025-01-01"

    def test_missing_target_date_multiple_strategies(self, scanner, multi_config):
        results = scanner.scan(multi_config, target_date="2025-01-01")
        assert len(results) == 3  # AAPL: weekly_macd+turtle, NVDA: weekly_macd
        for r in results:
            assert r["bar_date"] != "2025-01-01"

    def test_missing_target_date_still_generates_valid_signals(self, scanner, minimal_config):
        results = scanner.scan(minimal_config, target_date="2025-01-01")
        for r in results:
            assert "signal" in r
            assert r["signal"] in (-1, 0, 1)
            assert r["price"] > 0
            assert r["atr"] >= 0


class TestSignalScannerMulti:
    def test_multi_symbol_scan(self, scanner, multi_config):
        results = scanner.scan(multi_config, target_date="2021-01-04")
        symbols = {r["symbol"] for r in results}
        assert "AAPL" in symbols
        assert "NVDA" in symbols

    def test_monitor_strategies_included(self, scanner, multi_config):
        results = scanner.scan(multi_config, target_date="2021-01-04")
        aapl_strategies = {r["strategy"] for r in results if r["symbol"] == "AAPL"}
        assert "weekly_macd" in aapl_strategies
        assert "turtle_trading" in aapl_strategies

    def test_orphan_scanned_when_active_in_params(self, scanner, multi_config):
        orphans = [
            {"symbol": "TSLA", "name": "Tesla", "strategy": "weekly_macd"},
        ]
        results = scanner.scan(multi_config, target_date="2021-01-04", orphan_positions=orphans)
        tsla_results = [r for r in results if r["symbol"] == "TSLA"]
        assert len(tsla_results) > 0
        assert all(r["orphan"] is True for r in tsla_results)


# ---------------------------------------------------------------------------
# enrich_scan_items
# ---------------------------------------------------------------------------


class TestEnrichScanItems:
    def test_bakes_strategy_params_into_items(self, minimal_config):
        items = enrich_scan_items(minimal_config)
        assert len(items) == 1
        assert items[0]["params"] == {"macd_fast": 8, "macd_slow": 17, "macd_signal": 9}

    def test_empty_watchlist_returns_empty(self, empty_config):
        items = enrich_scan_items(empty_config)
        assert items == []

    def test_missing_strategy_params_defaults_to_empty_dict(self):
        config = {
            "watchlist": [
                {"symbol": "SPY", "active": "turtle_trading", "monitor": []},
            ],
        }
        items = enrich_scan_items(config)
        assert items[0]["params"] == {}

    def test_preserves_original_item_fields(self):
        config = {
            "watchlist": [
                {"symbol": "QQQ", "name": "Nasdaq ETF", "active": "weekly_macd", "monitor": ["turtle_trading"]},
            ],
            "strategy": {
                "weekly_macd": {"macd_fast": 10},
            },
        }
        items = enrich_scan_items(config)
        assert items[0]["symbol"] == "QQQ"
        assert items[0]["name"] == "Nasdaq ETF"
        assert items[0]["active"] == "weekly_macd"
        assert items[0]["monitor"] == ["turtle_trading"]
        assert items[0]["params"] == {"macd_fast": 10}


def test_scanner_logs_new_symbol_once_and_continues_after_fetch_error(scanner, caplog):
    frame = make_ohlcv(300)
    scanner.provider.get_daily.side_effect = [TimeoutError("offline"), pd.DataFrame(), frame]
    config = {"watchlist": [
        {"symbol": s, "active": "weekly_macd", "monitor": ["turtle_trading"]}
        for s in ("FAIL", "EMPTY", "SPCX")
    ]}
    with caplog.at_level("INFO", logger="scanner"):
        results = scanner.scan(config, target_date="2021-01-04")
    assert {row["symbol"] for row in results} == {"SPCX"}
    assert "[FAIL] 读取日线失败" in caplog.text
    assert "[EMPTY] 2020-01-04 至 2021-01-04 行情为空" in caplog.text
    assert caplog.text.count("[SPCX] 请求日线") == 1
    assert "[SPCX] 读取" in caplog.text and "最新交易日 2021-01-04" in caplog.text


def test_legacy_signal_imports_share_implementations():
    from strategy.signal_gate import SignalGate
    from utils import signal_gate, signal_scanner

    assert signal_gate.SignalGate is SignalGate
    assert signal_scanner.SignalScanner is SignalScanner
    assert signal_scanner.enrich_scan_items is enrich_scan_items


def test_failed_ensemble_does_not_reuse_proxy_on_next_scan(scanner, mock_provider, monkeypatch):
    from strategy.ensemble import StrategyEnsemble

    def interrupt(*args, **kwargs):
        raise RuntimeError("scan interrupted")

    monkeypatch.setattr(StrategyEnsemble, "calculate_indicators", interrupt)
    config = {"watchlist": [{"symbol": "AAPL", "active": ["weekly_macd", "turtle_trading"]}]}
    for day in ["2021-01-04", "2021-01-05"]:
        with pytest.raises(RuntimeError, match="scan interrupted"):
            scanner.scan(config, target_date=day)
    assert [call.kwargs["end"] for call in mock_provider.get_daily.call_args_list
            if call.args[0] == "SPY"] == ["2021-01-04", "2021-01-05"]


def test_only_weekly_consumers_request_resampling(scanner, monkeypatch):
    import strategy.signal_scanner as module

    calls = []
    original = scanner._fetch_weekly

    def weekly(symbol, start, end):
        calls.append(symbol)
        return original(symbol, start, end)

    monkeypatch.setattr(scanner, "_fetch_weekly", weekly)
    items = [
        {"symbol": "ONE", "active": "rsi2_mean_reversion", "monitor": ["turtle_trading"]},
        {"symbol": "TWO", "active": "daily_macd_kdj", "monitor": ["weekly_macd"]},
        {"symbol": "THREE", "active": "weekly_macd_kdj"},
    ]
    assert len(scanner.scan({"watchlist": items}, "2021-01-04")) == 5
    assert calls == ["THREE"]

    class Extension:
        def __init__(self, **kwargs):
            pass

        def calculate_indicators(self, df, df_weekly=None):
            calls.append(df_weekly.index.freqstr)
            return df.iloc[:0]

    monkeypatch.setitem(module.STRATEGY_MAP, "extension", Extension)
    scanner.weekly_anchor = "W-WED"
    scanner.scan({"watchlist": [{"symbol": "NEW", "active": "extension"}]}, "2021-01-04")
    assert calls[-2:] == ["NEW", "W-WED"]


def test_scan_keeps_frames_only_until_last_use(scanner, mock_provider, synthetic_ohlcv):
    live = []

    def fetch(symbol, **kwargs):
        live.append((symbol, set(scanner._data_cache), set(scanner._weekly_cache)))
        return synthetic_ohlcv

    mock_provider.get_daily.side_effect = fetch
    symbols = ["AAPL", "MSFT", "AAPL", "NVDA"]
    config = {"watchlist": [{"symbol": s, "active": "weekly_macd_kdj"} for s in symbols]}
    rows = scanner.scan(config, "2021-01-04")
    assert [row["symbol"] for row in rows] == symbols
    assert live == [("AAPL", set(), set()), ("MSFT", {"AAPL"}, {"AAPL"}), ("NVDA", set(), set())]
    assert not scanner._data_cache and not scanner._weekly_cache


@pytest.mark.parametrize("proxy_first", [False, True])
def test_ensemble_shares_spy_and_excludes_future_proxy_bars(
    mock_provider, synthetic_ohlcv, temp_cache, monkeypatch, proxy_first,
):
    from strategy.ensemble import StrategyEnsemble

    cutoff = "2021-01-03"  # Sunday, with later bars present in the provider response.
    seen = []
    calculate = StrategyEnsemble.calculate_indicators

    def observe(self, df, **kwargs):
        seen.append(self._classifier.df.index[-1])
        return calculate(self, df, **kwargs)

    monkeypatch.setattr(StrategyEnsemble, "calculate_indicators", observe)
    items = [{"symbol": "SPY", "active": "weekly_macd"},
             {"symbol": "AAA", "active": ["weekly_macd", "turtle_trading"]}]
    if not proxy_first:
        items.reverse()
    results = SignalScanner(mock_provider, temp_cache).scan({"watchlist": items}, cutoff)
    assert seen == [synthetic_ohlcv.loc[:cutoff].index[-1]]
    assert sum(c.args[0] == "SPY" for c in mock_provider.get_daily.call_args_list) == 1
    ensemble, = [r for r in results if r["strategy"] == "ensemble"]
    stored, = temp_cache.query_signals(symbol="AAA")
    assert ensemble["bar_date"] == stored["bar_date"] == "2021-01-01"
    assert ensemble["signal"] == stored["signal"]
