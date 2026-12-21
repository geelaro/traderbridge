"""Differential checks for the optional release binary."""
from dataclasses import asdict
from unittest.mock import patch

import pandas as pd
import pytest

from engine import daily_grid as native
from engine.optimize import grid_search
from engine.trader import BacktestEngine
from strategy.macd_kdj import DailyMACD_KDJ, DailyMACDKDJParams
from tests.conftest import make_ohlcv


requires_binary = pytest.mark.skipif(not native.BINARY.is_file(), reason="build tb-daily-grid first")


def test_explicit_rust_cannot_silently_run_python(tmp_path, monkeypatch):
    monkeypatch.setattr(native, "BINARY", tmp_path / "missing")
    with pytest.raises(RuntimeError, match="cargo build"):
        grid_search("daily_macd_kdj", "TEST", backend="rust")
    monkeypatch.setattr(DailyMACDKDJParams, "grid", {"macd_slow": [21, 31]})
    with patch("engine.optimize.DataProvider") as provider:
        provider.return_value.get_daily.return_value = make_ohlcv(300, 71)
        opts = dict(strategy_name="daily_macd_kdj", symbol="TEST", metric="composite")
        manual = grid_search(**opts, backend="python")
        assert manual and manual == grid_search(**opts)
    with pytest.raises(ValueError, match="daily_macd_kdj"):
        grid_search("weekly_macd_kdj", "TEST", backend="rust")


def test_watchlist_rust_switch_only_affects_daily_macd(tmp_path):
    from scripts import optimize

    path = tmp_path / "watchlist.toml"
    path.write_text('[[watchlist]]\nsymbol="A"\nactive="daily_macd_kdj"\n'
                    '[[watchlist]]\nsymbol="B"\nactive="weekly_macd_kdj"\n')
    with patch.object(native, "require_binary"), patch.object(optimize, "walk_forward") as run:
        run.return_value = {"windows": []}
        optimize.main(["--config", str(path), "--daily-backend", "rust"])
        assert [call.kwargs["backend"] for call in run.call_args_list] == ["rust", "python"]


@requires_binary
@pytest.mark.parametrize("seed,capital", [(42, 10000), (17, 2173.85), (9, 1)])
def test_full_curves_and_fills(seed, capital):
    bars = make_ohlcv(750, seed)
    cases = [{}, {"trail_atr_mult": 2., "kdj_k": 2, "macd_slow": 31},
             {"trail_atr_mult": 4., "macd_fast": 16, "kdj_n": 14}]
    results = list(native.daily_grid(bars, cases, capital))
    assert [p for p, _ in results] == cases
    for params, actual in results:
        strategy = DailyMACD_KDJ(**params)
        engine = BacktestEngine(initial_capital=capital)
        expected = engine.get_result(engine.run(strategy, strategy.calculate_indicators(bars)))
        a, b = asdict(actual), asdict(expected)
        pd.testing.assert_series_equal(a.pop("equity_curve"), b.pop("equity_curve"), check_exact=True)
        assert a == b


@requires_binary
@pytest.mark.parametrize("size", [25, 34, 300])
def test_ranking_with_warmup_ties_and_missing_bars(monkeypatch, size):
    bars = make_ohlcv(size, 71)
    bars.iloc[4, 0] = float("nan")
    monkeypatch.setattr(DailyMACDKDJParams, "grid", {
        "macd_slow": [21, 31], "kdj_d": [2, 3], "trail_atr_mult": [2., 3.],
    })
    with patch("engine.optimize.DataProvider") as provider:
        provider.return_value.get_daily.return_value = bars
        opts = dict(strategy_name="daily_macd_kdj", symbol="TEST", metric="composite")
        assert grid_search(**opts, backend="rust") == grid_search(**opts)


@requires_binary
def test_reject_unsupported_rules(ohlcv):
    with pytest.raises(ValueError, match="Unsupported"):
        list(native.daily_grid(ohlcv, [{"use_atr_stop": False}], 10000))


@requires_binary
def test_window_index_and_independent_curves():
    bars = make_ohlcv(300, 17).iloc[::2].copy()
    bars.index = bars.index.tz_localize("America/New_York").rename("session")
    params = {"macd_slow": 31}
    results = list(native.daily_grid(bars, [params, {}, params], 10000))
    first, last = results[0][1].equity_curve, results[2][1].equity_curve
    strategy = DailyMACD_KDJ(**params)
    engine = BacktestEngine(initial_capital=10000)
    engine.run(strategy, strategy.calculate_indicators(bars))
    expected = engine.get_result().equity_curve
    pd.testing.assert_series_equal(first, expected, check_exact=True)
    first.iloc[0] = -1
    pd.testing.assert_series_equal(last, expected, check_exact=True)
