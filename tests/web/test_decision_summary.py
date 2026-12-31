import json
from datetime import date
from unittest.mock import MagicMock

import numpy as np
import pandas as pd
import pytest

from api.services.risk_analytics import RiskDataUnavailable
from data.protocol import DataSource
from api.services.decision_summary import (
    _operational_state,
    _rejected,
    _risk_snapshot,
    _verdict,
    build_decision_summary,
)


class TestLiveRiskSnapshot:
    def test_returns_snapshot_for_requested_day(self):
        cache = MagicMock()
        cache.load_risk_state_many.return_value = {"risk_operational_snapshot": json.dumps({"as_of": "2026-11-07", "paused": True})}

        snapshot = _operational_state(cache, date(2026, 11, 7))[0]

        assert snapshot["paused"] is True

    def test_ignores_snapshot_from_another_day(self):
        cache = MagicMock()
        cache.load_risk_state_many.return_value = {"risk_operational_snapshot": json.dumps({"as_of": "2026-11-06", "paused": True})}

        assert _operational_state(cache, date(2026, 11, 7))[0] is None


# ===================================================================
# _verdict — 5 branches
# ===================================================================


class TestVerdict:
    def test_paused_wins_over_everything(self):
        code, text = _verdict({"level": "red"}, True, "daily_loss", [{"signal": 1}], [])
        assert code == "paused"
        assert "daily_loss" in text

    def test_red_risk_blocks_when_not_paused(self):
        code, text = _verdict({"level": "red"}, False, "", [{"signal": 1}], [])
        assert code == "red"

    def test_no_signals(self):
        code, text = _verdict({"level": "green", "top_risk_level": "low"}, False, "", [], [])
        assert code == "no_signal"

    def test_all_signals_blocked(self):
        signals = [{"signal": 1}, {"signal": 1}]
        rejected = [{"symbol": "A", "strategy": "s", "reason": "X"},
                    {"symbol": "B", "strategy": "s", "reason": "X"}]
        code, text = _verdict({"level": "green", "top_risk_level": "low"}, False, "", signals, rejected)
        assert code == "all_blocked"

    def test_actionable_when_some_pass(self):
        signals = [{"signal": 1}, {"signal": 1}]
        rejected = [{"symbol": "A", "strategy": "s", "reason": "X"}]
        code, text = _verdict({"level": "green", "top_risk_level": "low"}, False, "", signals, rejected)
        assert code == "actionable"
        assert "1" in text

    def test_top_risk_changes_action_to_no_chasing(self):
        code, text = _verdict(
            {"level": "green", "top_risk_level": "high"}, False, "", [{"signal": 1}], [],
        )
        assert code == "top_caution"
        assert "过热" in text


# ===================================================================
# _rejected — regime-block path (v1 scope)
# ===================================================================


class TestRejectedSignals:
    def test_ranging_blocks_trend_strategy(self):
        config = {"market_state": {"enabled": True}}
        ms = {"regime": "RANGING", "volatility": "NORMAL"}
        signals = [{"symbol": "AAPL", "strategy": "turtle_trading", "action": "open_long"}]

        rejected = _rejected(config, ms, signals)
        assert len(rejected) == 1
        assert rejected[0]["symbol"] == "AAPL"
        assert "RANGING_BLOCK" in rejected[0]["reason"]

    def test_trending_market_allows_trend_strategy(self):
        config = {"market_state": {"enabled": True}}
        ms = {"regime": "TRENDING_UP", "volatility": "NORMAL"}
        signals = [{"symbol": "AAPL", "strategy": "turtle_trading", "action": "open_long"}]

        rejected = _rejected(config, ms, signals)
        assert rejected == []

    def test_sell_signals_never_blocked(self):
        config = {"market_state": {"enabled": True}}
        ms = {"regime": "RANGING", "volatility": "NORMAL"}
        signals = [{"symbol": "AAPL", "strategy": "turtle_trading", "action": "close_long"}]

        rejected = _rejected(config, ms, signals)
        assert rejected == []

    def test_empty_signals_short_circuits(self):
        assert _rejected({}, {}, []) == []

    def test_market_state_disabled_never_blocks(self):
        config = {"market_state": {"enabled": False}}
        ms = {"regime": "RANGING", "volatility": "NORMAL"}
        signals = [{"symbol": "AAPL", "strategy": "turtle_trading", "action": "open_long"}]

        rejected = _rejected(config, ms, signals)
        assert rejected == []


# ===================================================================
# _risk_snapshot — snapshot round-trip via the analysis snapshot store
# ===================================================================


class _MockPriceSource(DataSource):
    """Deterministic multi-symbol OHLCV so correlation/VaR math is stable."""

    def __init__(self, name: str):
        self._name = name

    @property
    def name(self) -> str:
        return self._name

    def supports(self, symbol: str) -> bool:
        return True

    def fetch(self, symbol: str, start: str, end: str) -> pd.DataFrame:
        dates = pd.bdate_range("2023-01-01", periods=280)
        rng = np.random.default_rng(abs(hash(symbol)) % (2**32))
        close = 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.012, len(dates))))
        df = pd.DataFrame({
            "Open": close * 0.99, "High": close * 1.02,
            "Low": close * 0.98, "Close": close,
            "Volume": rng.integers(1_000_000, 10_000_000, len(dates)),
        }, index=dates)
        df.index.name = "date"
        return df


@pytest.fixture
def price_provider(temp_cache):
    """DataProvider wired to synthetic data only.

    data/provider.py._fetch_from_sources looks sources up *by name*
    against the hardcoded SOURCE_PRIORITY list (data/protocol.py) — it
    does not just use whatever's in ``sources``. So the mock must be
    registered under the real source names ("sina_us" for US equities,
    "cboe" for ^VIX, "tencent" as the default fallback) or lookups miss
    it entirely and silently fall through to empty data / real network
    calls.
    """
    from data import DataProvider
    sources = [_MockPriceSource(n) for n in ("sina_us", "cboe", "tencent")]
    return DataProvider(cache=temp_cache, sources=sources)


@pytest.fixture
def two_symbol_config():
    # active="no_such_strategy" makes compute_hypothetical_positions skip
    # both symbols deterministically (see analysis/hypothetical_positions.py:
    # `if strat_name not in STRATEGY_MAP: continue`), so _build_weights
    # reliably falls back to equal-weight watchlist instead of depending
    # on whether the synthetic random walk happens to have an open
    # Chandelier-stop position on a given symbol.
    return {
        "scanner": {"lookback_years": 1},
        "watchlist": [
            {"symbol": "AAA", "name": "AAA", "active": "no_such_strategy", "monitor": []},
            {"symbol": "BBB", "name": "BBB", "active": "no_such_strategy", "monitor": []},
        ],
    }


class TestRiskDelta:
    def test_no_prior_snapshot_returns_none_delta(self, temp_cache, price_provider, two_symbol_config):
        target = date(2023, 10, 2)
        snapshot, delta = _risk_snapshot(two_symbol_config, target, price_provider, temp_cache)
        assert snapshot is not None
        assert delta is None

    def test_previews_snapshot_without_polluting_live_risk_state(self, temp_cache, price_provider, two_symbol_config):
        target = date(2023, 10, 2)
        snapshot, _ = _risk_snapshot(two_symbol_config, target, price_provider, temp_cache)

        stored = temp_cache.load_risk_snapshot(target.isoformat())
        assert stored is None
        assert "var_pct" in snapshot
        assert "hhi" in snapshot
        assert temp_cache.load_risk_state(f"risk_snapshot:{target.isoformat()}") is None

    def test_delta_uses_latest_prior_snapshot(self, temp_cache, price_provider, two_symbol_config):
        friday = date(2023, 9, 29)
        today = date(2023, 10, 2)

        temp_cache.save_risk_snapshot(
            friday.isoformat(),
            {"var_pct": 1.0, "hhi": 5000.0, "sector_hhi": 6000.0, "effective_n": 2.0},
        )

        snapshot, delta = _risk_snapshot(two_symbol_config, today, price_provider, temp_cache)
        assert snapshot is not None
        assert delta is not None
        assert delta["comparison_date"] == friday.isoformat()
        assert delta["hhi"] == pytest.approx(snapshot["hhi"] - 5000.0)
        assert delta["var_pct"] == pytest.approx(snapshot["var_pct"] - 1.0)

    def test_insufficient_symbols_raise_unavailable(self, temp_cache, price_provider):
        config = {
            "scanner": {"lookback_years": 1},
            "watchlist": [{"symbol": "AAA", "name": "AAA", "active": "weekly_macd", "monitor": []}],
        }
        with pytest.raises(RiskDataUnavailable):
            _risk_snapshot(config, date(2023, 10, 2), price_provider, temp_cache)


# ===================================================================
# build_decision_summary — end-to-end smoke test (no crash, well-formed shape)
# ===================================================================


class TestBuildDecisionSummarySmoke:
    def test_returns_well_formed_dict_without_raising(self, temp_cache, price_provider, two_symbol_config):
        summary = build_decision_summary(
            two_symbol_config, date(2023, 10, 2), price_provider, temp_cache,
        )
        for key in (
            "verdict_code", "verdict_text", "risk_level", "risk_reasons",
            "regime", "volatility", "signals", "signals_total",
            "rejected", "rejected_count", "risk_snapshot", "risk_delta",
            "trading_paused", "pause_reason", "errors",
        ):
            assert key in summary
        assert isinstance(summary["verdict_text"], str) and summary["verdict_text"]

    def test_empty_watchlist_does_not_raise(self, temp_cache, price_provider):
        summary = build_decision_summary(
            {"watchlist": []}, date(2023, 10, 2), price_provider, temp_cache,
        )
        assert summary["verdict_code"] == "no_signal"
