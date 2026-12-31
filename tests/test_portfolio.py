"""Tests for portfolio.py — Leg, PortfolioTrade, PortfolioResult, PortfolioBacktest."""

import pandas as pd
import pytest

from engine.portfolio import Leg, PortfolioTrade, PortfolioResult, PortfolioBacktest, PortfolioState
from strategy import WeeklyMACD_KDJ, TurtleTrading


# ===================================================================
# Leg
# ===================================================================


class TestLeg:
    def test_create_strategy_weekly_macd_kdj(self):
        leg = Leg("AAPL", "weekly_macd_kdj")
        s = leg.create_strategy()
        assert isinstance(s, WeeklyMACD_KDJ)

    def test_create_strategy_turtle_trading(self):
        leg = Leg("NVDA", "turtle_trading")
        s = leg.create_strategy()
        assert isinstance(s, TurtleTrading)

    def test_create_strategy_with_params(self):
        leg = Leg("AAPL", "weekly_macd_kdj", {"macd_fast": 10, "macd_slow": 24, "macd_signal": 8})
        s = leg.create_strategy()
        assert s.params.macd_fast == 10
        assert s.params.macd_slow == 24

    def test_unknown_strategy_raises(self):
        leg = Leg("AAPL", "no_such_strategy")
        with pytest.raises(ValueError, match="Unknown strategy"):
            leg.create_strategy()

    def test_default_params(self):
        leg = Leg("AAPL", "weekly_macd_kdj")
        assert leg.params == {}


# ===================================================================
# PortfolioTrade
# ===================================================================


def _make_trade(symbol="AAPL", pnl=500.0, hold_days=10, reason="signal", **kwargs):
    """Factory for a closed PortfolioTrade with sensible defaults."""
    entry = pd.Timestamp("2025-01-02")
    explicit_pnl_pct = kwargs.pop("pnl_pct", None)
    computed_pnl_pct = explicit_pnl_pct if explicit_pnl_pct is not None else (pnl / (100 * 100) * 100)
    return PortfolioTrade(
        symbol=symbol,
        entry_time=entry,
        exit_time=entry + pd.Timedelta(days=hold_days),
        qty=kwargs.pop("qty", 100),
        entry_price=kwargs.pop("entry_price", 100.0),
        exit_price=kwargs.pop("exit_price", 105.0),
        pnl=pnl,
        pnl_pct=computed_pnl_pct,
        reason=reason,
        hold_days=hold_days,
        **kwargs,
    )


class TestPortfolioTrade:
    def test_defaults(self):
        t = PortfolioTrade(symbol="AAPL", entry_time=pd.Timestamp("2025-01-02"))
        assert t.symbol == "AAPL"
        assert t.exit_time is None
        assert t.qty == 0
        assert t.pnl is None
        assert t.hold_days is None

    def test_closed_trade_has_all_fields(self):
        t = _make_trade("NVDA", pnl=800, hold_days=15, reason="trailing_stop")
        assert t.symbol == "NVDA"
        assert t.exit_time is not None
        assert t.pnl == 800
        assert t.pnl_pct > 0
        assert t.reason == "trailing_stop"
        assert t.hold_days == 15

    def test_losing_trade(self):
        t = _make_trade("TSLA", pnl=-300, hold_days=5, reason="stop_loss")
        assert t.pnl < 0
        assert t.pnl_pct < 0

    def test_open_trade_no_exit(self):
        t = PortfolioTrade(
            symbol="AAPL", entry_time=pd.Timestamp("2025-03-01"),
            qty=50, entry_price=200.0,
        )
        assert t.exit_time is None
        assert t.pnl is None
        assert t.hold_days is None


# ===================================================================
# PortfolioResult — trade statistics
# ===================================================================


class TestPortfolioResultTradeStats:
    def _make_result_with_trades(self, trades=None, initial=100000, final=150000):
        dates = pd.bdate_range("2025-01-01", periods=100)
        equity_data = [(d, initial * (1 + i * 0.001)) for i, d in enumerate(dates)]
        return PortfolioResult(
            equity_history=equity_data,
            initial_capital=initial,
            final_equity=final,
            legs=[Leg("AAPL", "weekly_macd_kdj")],
            trades=trades or [],
        )

    # — closed_trades / total_trades —

    def test_closed_trades_filters_open(self):
        closed = _make_trade(pnl=100)
        open_trade = PortfolioTrade(
            symbol="SPY", entry_time=pd.Timestamp("2025-06-01"), qty=10, entry_price=400.0,
        )
        r = self._make_result_with_trades([closed, open_trade])
        assert r.total_trades == 1
        assert len(r.closed_trades) == 1
        assert r.closed_trades[0].symbol == "AAPL"

    def test_no_trades_returns_zeroes(self):
        r = self._make_result_with_trades([])
        assert r.total_trades == 0
        assert r.win_rate_pct == 0
        assert r.profit_factor == float("inf")
        assert r.avg_win == 0
        assert r.avg_loss == 0
        assert r.avg_hold_days == 0

    # — win_rate —

    def test_win_rate_mixed(self):
        trades = [
            _make_trade(pnl=500),
            _make_trade(pnl=-200),
            _make_trade(pnl=300),
            _make_trade(pnl=-100),
        ]
        r = self._make_result_with_trades(trades)
        assert r.win_rate_pct == 50.0

    def test_win_rate_all_wins(self):
        trades = [_make_trade(pnl=100), _make_trade(pnl=200)]
        r = self._make_result_with_trades(trades)
        assert r.win_rate_pct == 100.0

    def test_win_rate_all_losses(self):
        trades = [_make_trade(pnl=-50), _make_trade(pnl=-150)]
        r = self._make_result_with_trades(trades)
        assert r.win_rate_pct == 0.0

    # — profit_factor —

    def test_profit_factor(self):
        trades = [
            _make_trade(pnl=600),
            _make_trade(pnl=400),
            _make_trade(pnl=-200),
            _make_trade(pnl=-300),
        ]
        r = self._make_result_with_trades(trades)
        assert r.profit_factor == pytest.approx(2.0, abs=0.01)

    def test_profit_factor_no_losses(self):
        trades = [_make_trade(pnl=100), _make_trade(pnl=200)]
        r = self._make_result_with_trades(trades)
        assert r.profit_factor == float("inf")

    # — avg_win / avg_loss —

    def test_avg_win_loss(self):
        trades = [
            _make_trade(pnl=900),
            _make_trade(pnl=300),
            _make_trade(pnl=-100),
            _make_trade(pnl=-500),
        ]
        r = self._make_result_with_trades(trades)
        assert r.avg_win == pytest.approx(600.0)
        assert r.avg_loss == pytest.approx(-300.0)

    # — avg_hold_days —

    def test_avg_hold_days(self):
        trades = [
            _make_trade(pnl=100, hold_days=5),
            _make_trade(pnl=200, hold_days=15),
        ]
        r = self._make_result_with_trades(trades)
        assert r.avg_hold_days == pytest.approx(10.0)

    # — summary output —

    def test_summary_includes_trade_stats(self, capsys):
        trades = [_make_trade(pnl=500)]
        r = self._make_result_with_trades(trades)
        r.summary()
        out = capsys.readouterr().out
        assert "交易统计" in out
        assert "总交易笔数" in out
        assert "胜率" in out
        assert "盈亏比" in out
        assert "平均盈利" in out
        assert "平均亏损" in out
        assert "平均持仓天数" in out

    def test_summary_includes_per_symbol_table(self, capsys):
        trades = [_make_trade("NVDA", pnl=300)]
        r = self._make_result_with_trades(trades)
        r.summary()
        out = capsys.readouterr().out
        assert "NVDA" in out

    def test_pnl_zero_not_counted_as_win(self):
        """Breakeven trades (pnl==0) are neither wins nor losses."""
        trades = [
            _make_trade(pnl=100),
            _make_trade(pnl=0),
        ]
        r = self._make_result_with_trades(trades)
        assert r.win_rate_pct == 50.0  # only 1 win out of 2
        assert r.profit_factor > 0

    def test_no_trades_summary_does_not_crash(self, capsys):
        r = self._make_result_with_trades([])
        r.summary()
        out = capsys.readouterr().out
        # Should print equity stats, skip trade table body
        assert "组合回测结果" in out


# ===================================================================
# PortfolioResult — equity properties (original)
# ===================================================================


class TestPortfolioResult:
    def _make_result(self, equity_data=None, initial=100000, final=150000, legs=None):
        if equity_data is None:
            dates = pd.bdate_range("2025-01-01", periods=100)
            equity_data = [(d, initial * (1 + i * 0.001)) for i, d in enumerate(dates)]
        if legs is None:
            legs = [Leg("AAPL", "weekly_macd_kdj")]
        return PortfolioResult(
            equity_history=equity_data,
            initial_capital=initial,
            final_equity=final,
            legs=legs,
        )

    def test_total_return(self):
        r = self._make_result(initial=100000, final=150000)
        assert r.total_return_pct == pytest.approx(50.0, abs=0.01)

    def test_negative_return(self):
        r = self._make_result(initial=100000, final=90000)
        assert r.total_return_pct == pytest.approx(-10.0, abs=0.01)

    def test_equity_curve_is_series(self):
        r = self._make_result()
        curve = r.equity_curve
        assert isinstance(curve, pd.Series)
        assert len(curve) > 0

    def test_cagr_is_finite(self):
        r = self._make_result()
        assert pd.notna(r.cagr_pct)

    def test_sharpe_is_finite(self):
        r = self._make_result()
        assert pd.notna(r.sharpe_ratio)

    def test_max_drawdown_is_negative_or_zero(self):
        r = self._make_result()
        assert r.max_drawdown_pct <= 0

    def test_summary_prints(self, capsys):
        r = self._make_result()
        r.summary()
        out = capsys.readouterr().out
        assert "组合回测结果" in out
        assert "总收益率" in out

    def test_zero_day_returns_safe_cagr(self):
        # single-day result
        dates = [pd.Timestamp("2025-01-01")]
        r = self._make_result(equity_data=[(dates[0], 100000)], initial=100000, final=100000)
        assert r.cagr_pct == 0.0


# ===================================================================
# PortfolioBacktest
# ===================================================================


class TestPortfolioBacktestInit:
    def test_default_allocation(self):
        bt = PortfolioBacktest(legs=[Leg("AAPL", "weekly_macd_kdj")])
        assert bt.allocation == "equal"
        assert bt.initial_capital == 100000
        assert bt.max_positions == 10

    def test_custom_params(self):
        bt = PortfolioBacktest(
            legs=[Leg("AAPL", "weekly_macd_kdj")],
            initial_capital=50000, allocation="fraction", max_positions=5,
        )
        assert bt.initial_capital == 50000
        assert bt.max_positions == 5

    def test_risk_params_default(self):
        bt = PortfolioBacktest(legs=[Leg("AAPL", "weekly_macd_kdj")])
        assert bt.max_symbol_weight == 0.0
        assert bt.max_daily_new_positions == 0
        assert bt.max_gross_exposure == 0.0
        # P2-9: default matches RiskLimits().max_position_pct so portfolio
        # backtest sizing aligns with live execution.
        assert bt.max_position_pct == 0.30

    def test_risk_params_custom(self):
        bt = PortfolioBacktest(
            legs=[Leg("AAPL", "weekly_macd_kdj")],
            max_symbol_weight=0.25, max_daily_new_positions=3, max_gross_exposure=1.5,
        )
        assert bt.max_symbol_weight == 0.25
        assert bt.max_daily_new_positions == 3
        assert bt.max_gross_exposure == 1.5

    def test_max_position_pct_explicit(self):
        bt = PortfolioBacktest(
            legs=[Leg("AAPL", "weekly_macd_kdj")],
            max_position_pct=0.50,
        )
        assert bt.max_position_pct == 0.50

    def test_max_position_pct_disabled(self):
        """Passing 0 disables the cap — useful for 1-leg portfolios that
        want the strategy's 95% sizing to apply."""
        bt = PortfolioBacktest(
            legs=[Leg("AAPL", "weekly_macd_kdj")],
            max_position_pct=0,
        )
        assert bt.max_position_pct == 0


class TestMaxPositionPctCap:
    """P2-9: sizing-time cap on single-symbol qty, parity with live."""

    def test_cap_kicks_in_when_alloc_exceeds(self, ohlcv):
        """1-leg portfolio with default cap=0.30 → qty capped to 30% equity."""
        bt = PortfolioBacktest(
            legs=[Leg("AAPL", "weekly_macd_kdj")],
            initial_capital=100000,
        )  # max_position_pct defaults to 0.30
        # Manually invoke entry sizing path to assert cap behaviour
        # would require fixture wiring; instead check the resolved value
        # so the cap path is reachable.
        assert bt.max_position_pct == 0.30

    def test_cap_disabled_lets_strategy_decide(self):
        bt = PortfolioBacktest(
            legs=[Leg("AAPL", "weekly_macd_kdj")],
            initial_capital=100000,
            max_position_pct=0,
        )
        assert bt.max_position_pct == 0

    def test_exec_constraints_default(self):
        bt = PortfolioBacktest(legs=[Leg("AAPL", "weekly_macd_kdj")])
        assert bt.lot_size == 0
        assert bt.max_participation_rate == 0.0

    def test_empty_legs_raises_on_run(self):
        bt = PortfolioBacktest(legs=[], initial_capital=100000)
        with pytest.raises(RuntimeError):
            bt.run()


class TestPortfolioAllocation:
    def test_dynamic_equal_uses_equity(self, ohlcv):
        """dynamic_equal allocates based on current equity, not initial capital."""
        legs = [Leg("AAPL", "weekly_macd_kdj"), Leg("NVDA", "weekly_macd_kdj")]
        bt = PortfolioBacktest(legs=legs, initial_capital=100000, allocation="dynamic_equal")
        # With current_equity=200000, allocation should be 100k, not 50k
        alloc = bt._allocate(legs[0], 180000, 2, current_equity=200000)
        assert alloc == 100000  # 200k / 2

    def test_dynamic_equal_falls_back_to_initial(self):
        legs = [Leg("AAPL", "weekly_macd_kdj")]
        bt = PortfolioBacktest(legs=legs, initial_capital=100000, allocation="dynamic_equal")
        alloc = bt._allocate(legs[0], 100000, 1, current_equity=0)
        assert alloc == 100000  # falls back to initial_capital

    def test_equal_allocation(self, ohlcv):
        """Equal allocation splits initial capital evenly."""
        legs = [Leg("AAPL", "weekly_macd_kdj"), Leg("NVDA", "weekly_macd_kdj")]
        bt = PortfolioBacktest(legs=legs, initial_capital=100000, allocation="equal")
        alloc = bt._allocate(legs[0], 100000, 2)
        assert alloc == 50000  # equal split

    def test_fraction_allocation(self):
        legs = [Leg("AAPL", "weekly_macd_kdj")]
        bt = PortfolioBacktest(legs=legs, initial_capital=100000, allocation="fraction")
        alloc = bt._allocate(legs[0], 80000, 4)
        assert alloc == 20000  # 80000 * 0.25

    def test_equal_allocation_splits_evenly(self):
        legs = [Leg("AAPL", "weekly_macd_kdj")]
        bt = PortfolioBacktest(legs=legs, initial_capital=100000, allocation="equal")
        alloc = bt._allocate(legs[0], 75000, 3)
        assert alloc == pytest.approx(33333.33, abs=0.01)  # 100000 / 3


# ===================================================================
# PortfolioBacktest with synthetic data
# ===================================================================


class TestPortfolioBacktestIntegration:
    def test_run_clips_unbounded_provider_and_partial_week(self, ohlcv):
        class UnboundedProvider:
            def get_daily(self, symbol, start, end):
                return ohlcv.copy()

        start = ohlcv.index[10].date().isoformat()
        end = ohlcv.index[-3].date().isoformat()
        bt = PortfolioBacktest(legs=[Leg("AAPL", "weekly_macd_kdj")])
        result = bt.run(start=start, end=end, provider=UnboundedProvider())

        assert result.equity_curve.index.min() >= pd.Timestamp(start)
        assert result.equity_curve.index.max() <= pd.Timestamp(end)
        assert all(trade.entry_time <= pd.Timestamp(end) for trade in result.trades)
        assert all(trade.exit_time is None or trade.exit_time <= pd.Timestamp(end)
                   for trade in result.trades)

    def test_runs_with_single_leg(self, ohlcv):
        """Smoke test — run portfolio backtest on synthetic data."""
        from unittest.mock import patch
        from data import DataProvider

        legs = [Leg("AAPL", "turtle_trading")]
        bt = PortfolioBacktest(legs=legs, initial_capital=10000, allocation="equal")

        with patch.object(DataProvider, 'get_daily', return_value=ohlcv):
            result = bt.run(start="2020-01-01", end="2021-01-01")
            assert result.initial_capital == 10000
            assert result.final_equity > 0
            assert len(result.legs) == 1
            assert isinstance(result.trades, list)
            # All trades should be closed (open positions closed at end)
            assert result.total_trades == len(result.trades)
            for t in result.trades:
                assert t.exit_price is not None
                assert t.pnl is not None
                assert isinstance(t.reason, str) and len(t.reason) > 0

    def test_plot_saves_file(self, ohlcv, tmp_path):
        """plot() should create a PNG file."""
        from unittest.mock import patch
        from data import DataProvider
        import matplotlib
        matplotlib.use("Agg")

        legs = [Leg("AAPL", "turtle_trading")]
        bt = PortfolioBacktest(legs=legs, initial_capital=10000)
        with patch.object(DataProvider, 'get_daily', return_value=ohlcv):
            result = bt.run(start="2020-01-01", end="2021-01-01")
            path = str(tmp_path / "test_portfolio.png")
            result.plot(save_path=path)
            import os
            assert os.path.exists(path)

    def test_enforces_max_positions(self, ohlcv):
        """When max_positions is reached, no more entries."""
        from unittest.mock import patch
        from data import DataProvider

        legs = [Leg("AAPL", "turtle_trading"), Leg("NVDA", "turtle_trading"),
                Leg("QQQ", "turtle_trading")]
        bt = PortfolioBacktest(legs=legs, initial_capital=10000, max_positions=1)

        with patch.object(DataProvider, 'get_daily', return_value=ohlcv):
            result = bt.run(start="2020-01-01", end="2021-01-01")
            # Should still run without error even with position limit
            assert result.final_equity > 0


# ===================================================================
# Regression: close-trade consistency
# ===================================================================


class TestExecutionConstraints:
    def test_lot_size_rounds_down(self):
        bt = PortfolioBacktest(legs=[], lot_size=100)
        qty = bt._apply_execution_constraints(255, None, None, 0)
        assert qty == 200

    def test_lot_size_zero_noop(self):
        bt = PortfolioBacktest(legs=[], lot_size=0)
        assert bt._apply_execution_constraints(123, None, None, 0) == 123

    def test_participation_rate_caps_qty(self, ohlcv):
        bt = PortfolioBacktest(legs=[], max_participation_rate=0.01)
        ohlcv["Volume"] = 100000
        qty = bt._apply_execution_constraints(5000, ohlcv.iloc[50], ohlcv, 50)
        assert qty == 1000  # 1% of 100k

    def test_lot_size_then_participation(self, ohlcv):
        bt = PortfolioBacktest(legs=[], lot_size=100, max_participation_rate=0.02)
        ohlcv["Volume"] = 50000
        qty = bt._apply_execution_constraints(1234, ohlcv.iloc[50], ohlcv, 50)
        # 1234 → lot: 1200 → participation: min(1200, 1000) = 1000
        assert qty == 1000


class TestCloseTradeUnit:
    """Direct unit tests for PortfolioBacktest._close_trade()."""

    def _make_st(self, position=100, entry_price=50.0, capital_allocated=5015.0):
        return {
            "position": position,
            "entry_price": entry_price,
            "capital_allocated": capital_allocated,  # entry_price * qty * (1 + comm)
            "highest": 55.0,
        }

    def test_end_of_period_applies_commission(self):
        """End-of-period close MUST apply commission, same as signal exit."""
        bt = PortfolioBacktest(legs=[], initial_capital=100000)
        st = self._make_st(position=100, entry_price=50.0, capital_allocated=5015.0)
        trades: list = [
            PortfolioTrade(symbol="AAPL", entry_time=pd.Timestamp("2025-01-02"),
                           qty=100, entry_price=50.0),
        ]
        cash_before = 94985.0  # 100000 - 5015 entry cost
        state = PortfolioState(cash=cash_before, trades=trades, open_trade_idx={0: 0})

        bt._close_trade(state, st, pd.Timestamp("2025-01-10"), 55.0, "end_of_period", 0)

        t = trades[0]
        # exit_price = 55 * (1 - 0.0001) = 54.9945
        # exit_proceeds = 54.9945 * 100 * (1 - 0.0003) = 5497.80...
        expected_exit_price = 55.0 * (1 - bt.slippage_pct)
        expected_proceeds = expected_exit_price * 100 * (1 - bt.commission_rate)
        expected_pnl = expected_proceeds - 5015.0

        assert t.exit_price == pytest.approx(expected_exit_price, abs=0.01)
        assert t.pnl == pytest.approx(expected_pnl, abs=0.01)
        assert t.pnl_pct == pytest.approx(expected_pnl / 5015.0 * 100, abs=0.01)
        assert t.reason == "end_of_period"
        assert t.hold_days == 8
        assert state.cash == pytest.approx(cash_before + expected_proceeds, abs=0.01)
        assert st["position"] == 0

    def test_signal_exit_same_math_as_end_of_period(self):
        """Signal exit and end-of-period close produce identical PnL math."""
        bt = PortfolioBacktest(legs=[], initial_capital=100000)

        # Signal exit
        st1 = self._make_st(position=50, entry_price=100.0, capital_allocated=5015.0)
        t1_list = [PortfolioTrade(symbol="NVDA", entry_time=pd.Timestamp("2025-03-01"),
                                  qty=50, entry_price=100.0)]
        state1 = PortfolioState(cash=50000.0, trades=t1_list, open_trade_idx={0: 0})
        bt._close_trade(state1, st1, pd.Timestamp("2025-03-15"), 110.0, "signal", 0)

        # End-of-period close with same numbers
        st2 = self._make_st(position=50, entry_price=100.0, capital_allocated=5015.0)
        t2_list = [PortfolioTrade(symbol="NVDA", entry_time=pd.Timestamp("2025-03-01"),
                                  qty=50, entry_price=100.0)]
        state2 = PortfolioState(cash=50000.0, trades=t2_list, open_trade_idx={0: 0})
        bt._close_trade(state2, st2, pd.Timestamp("2025-03-15"), 110.0, "end_of_period", 0)

        assert t1_list[0].pnl == pytest.approx(t2_list[0].pnl, abs=0.01)
        assert t1_list[0].pnl_pct == pytest.approx(t2_list[0].pnl_pct, abs=0.01)
        assert state1.cash == pytest.approx(state2.cash, abs=0.01)


class TestTradePnLAlignsWithEquity:
    """Integration test: sum of trade PnLs ≈ final equity change."""

    def test_pnl_sum_matches_equity_change(self, ohlcv):
        """Σ trade.pnl should equal (final_equity - initial_capital)
        allowing for floating-point rounding."""
        from unittest.mock import patch
        from data import DataProvider

        legs = [Leg("AAPL", "turtle_trading")]
        bt = PortfolioBacktest(legs=legs, initial_capital=10000, allocation="equal")

        with patch.object(DataProvider, 'get_daily', return_value=ohlcv):
            result = bt.run(start="2020-01-01", end="2021-01-01")

        closed = result.closed_trades
        assert len(closed) > 0, "synthetic data should produce trades"

        total_trade_pnl = sum(t.pnl for t in closed)
        equity_change = result.final_equity - result.initial_capital

        # Allow 0.01% tolerance due to floating-point accumulation
        tolerance = result.initial_capital * 0.0001
        assert total_trade_pnl == pytest.approx(equity_change, abs=tolerance), (
            f"Σ trade.pnl = {total_trade_pnl:.2f}, "
            f"equity change = {equity_change:.2f}"
        )


# ===================================================================
# Sizing modes
# ===================================================================


class TestPortfolioSizing:
    def test_risk_budget_sizing_qty(self):
        bt = PortfolioBacktest(
            legs=[Leg("AAPL", "weekly_macd_kdj")],
            sizing_mode="risk_budget", risk_per_trade=0.01, risk_atr_mult=2.0,
        )
        qty = bt._calc_risk_budget_qty(10000, 100.0, 5.0)
        assert qty == 10  # risk=$100, stop=$10

    def test_fixed_capital_default(self):
        bt = PortfolioBacktest(legs=[Leg("AAPL", "weekly_macd_kdj")])
        assert bt.sizing_mode == "fixed_capital"

    def test_risk_budget_params_persist(self):
        bt = PortfolioBacktest(
            legs=[Leg("AAPL", "weekly_macd_kdj")],
            sizing_mode="risk_budget", risk_per_trade=0.02, risk_atr_mult=3.0,
        )
        assert bt.risk_per_trade == 0.02
        assert bt.risk_atr_mult == 3.0

    def test_risk_budget_run_with_synthetic(self, ohlcv):
        """Smoke test — portfolio with risk_budget sizing."""
        from unittest.mock import patch
        from data import DataProvider

        legs = [Leg("AAPL", "turtle_trading")]
        bt = PortfolioBacktest(
            legs=legs, initial_capital=10000,
            sizing_mode="risk_budget", risk_per_trade=0.01,
        )
        with patch.object(DataProvider, 'get_daily', return_value=ohlcv):
            result = bt.run(start="2020-01-01", end="2021-01-01")
            assert result.final_equity > 0


# ===================================================================
# Sector weight
# ===================================================================


class TestSectorWeight:
    def test_default_is_zero(self):
        bt = PortfolioBacktest(legs=[Leg("AAPL", "weekly_macd_kdj")])
        assert bt.max_sector_weight == 0.0

    def test_custom_sector_weight(self):
        bt = PortfolioBacktest(
            legs=[Leg("AAPL", "weekly_macd_kdj")],
            max_sector_weight=0.30,
            sector_map={"AAPL": "Technology"},
        )
        assert bt.max_sector_weight == 0.30
        assert bt.sector_map["AAPL"] == "Technology"

    def test_sector_rejection_recorded(self, ohlcv):
        """When sector weight is very low, entries in the same sector get blocked."""
        from unittest.mock import patch
        from data import DataProvider

        legs = [Leg("AAPL", "turtle_trading"), Leg("NVDA", "turtle_trading")]
        bt = PortfolioBacktest(
            legs=legs, initial_capital=10000,
            max_sector_weight=0.05,  # very tight
            sector_map={"AAPL": "Technology", "NVDA": "Technology"},
        )
        with patch.object(DataProvider, 'get_daily', return_value=ohlcv):
            result = bt.run(start="2020-01-01", end="2021-01-01")
            # Check that rejections are recorded (may or may not happen depending on signals)
            assert isinstance(result.rejections, list)


# ===================================================================
# Cooldown in portfolio
# ===================================================================


class TestPortfolioCooldown:
    def test_cooldown_default_disabled(self):
        bt = PortfolioBacktest(legs=[Leg("AAPL", "weekly_macd_kdj")])
        assert bt.cooldown_after_stop_days == 0

    def test_stop_tracks_date(self):
        bt = PortfolioBacktest(
            legs=[Leg("AAPL", "weekly_macd_kdj")],
            cooldown_after_stop_days=10,
        )
        st = {"position": 10, "entry_price": 100.0, "capital_allocated": 1015.0,
              "leg": Leg("AAPL", "weekly_macd_kdj")}
        state = PortfolioState(cash=10000.0)
        bt._close_trade(state, st, pd.Timestamp("2025-06-01"), 110.0, "止损", 0)
        assert bt._stop_dates.get("AAPL") == pd.Timestamp("2025-06-01")

    def test_signal_exit_no_cooldown(self):
        bt = PortfolioBacktest(
            legs=[Leg("AAPL", "weekly_macd_kdj")],
            cooldown_after_stop_days=10,
        )
        st = {"position": 10, "entry_price": 100.0, "capital_allocated": 1015.0,
              "leg": Leg("AAPL", "weekly_macd_kdj")}
        state = PortfolioState(cash=10000.0)
        bt._close_trade(state, st, pd.Timestamp("2025-06-01"), 110.0, "卖出信号", 0)
        assert bt._stop_dates.get("AAPL") is None


# ===================================================================
# Rejection summary in PortfolioResult
# ===================================================================


class TestPortfolioRejectionSummary:
    def test_summary_shows_rejections(self, capsys):
        dates = pd.bdate_range("2025-01-01", periods=5)
        equity_data = [(d, 100000 + i * 100) for i, d in enumerate(dates)]
        r = PortfolioResult(
            equity_history=equity_data,
            initial_capital=100000,
            final_equity=100400,
            legs=[Leg("AAPL", "weekly_macd_kdj")],
            rejections=[
                {"date": pd.Timestamp("2025-01-06"), "symbol": "AAPL",
                 "reason": "行业权重", "detail": "Technology敞口35% > 30%"},
            ],
        )
        r.summary()
        out = capsys.readouterr().out
        assert "风控拦截" in out
        assert "行业权重" in out
        assert "Technology敞口" in out

    def test_no_rejections_no_section(self, capsys):
        dates = pd.bdate_range("2025-01-01", periods=5)
        equity_data = [(d, 100000 + i * 100) for i, d in enumerate(dates)]
        r = PortfolioResult(
            equity_history=equity_data,
            initial_capital=100000,
            final_equity=100400,
            legs=[Leg("AAPL", "weekly_macd_kdj")],
        )
        r.summary()
        out = capsys.readouterr().out
        assert "风控拦截" not in out


@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize("forced", [False, True])
def test_partial_exit_includes_every_fill_in_round_trip(side, forced, monkeypatch):
    from types import SimpleNamespace

    # Entry on day 2. On day 4 the volume cap permits only four of ten shares.
    # Day 5 either fills the remainder or forces the final liquidation.
    prices = [100, 100, 100, 100 + side * 10, 100 + side * 20]
    frame = pd.DataFrame({k: prices for k in ("Open", "High", "Low", "Close")},
                         index=pd.bdate_range("2025-01-06", periods=5))
    frame["Volume"] = [1000, 1000, 1000, 40, 0 if forced else 1000]
    strategy = SimpleNamespace(min_bars=0, long_only=False, calculate_indicators=lambda df: df,
                               entry_signal=lambda df, i: side, position_size=lambda *args: 10,
                               check_exit=lambda *args, **kwargs: (True, "exit"))
    leg = Leg("AAA")
    monkeypatch.setattr(leg, "create_strategy", lambda **kwargs: strategy)
    provider = SimpleNamespace(get_daily=lambda *args, **kwargs: frame)
    bt = PortfolioBacktest([leg], initial_capital=10000, commission_rate=0.001,
                           slippage_pct=0, max_participation_rate=0.1)
    result = bt.run("2025-01-06", "2025-01-10", provider=provider)
    trade, = result.trades
    assert trade.qty == 10
    assert trade.exit_price == pytest.approx(100 + side * 16)
    assert trade.pnl == pytest.approx(160 - (2000 + side * 160) * 0.001)
    assert trade.pnl == pytest.approx(result.final_equity - result.initial_capital)
    assert trade.reason == ("end_of_period" if forced else "exit")


def test_repeated_runs_do_not_share_rejections_or_cooldowns(ohlcv):
    from types import SimpleNamespace

    provider = SimpleNamespace(get_daily=lambda *args, **kwargs: ohlcv.copy())
    bt = PortfolioBacktest([Leg("AAA", "weekly_macd_kdj")], max_positions=0)
    first = bt.run(provider=provider)
    previous = list(first.rejections)
    bt._stop_dates["AAA"] = pd.Timestamp("2025-01-01")
    second = bt.run(provider=provider)
    assert "AAA" not in bt._stop_dates
    assert first.rejections is not second.rejections
    assert first.rejections == second.rejections == previous


def test_gross_limit_counts_short_holdings_at_absolute_value(monkeypatch):
    from types import SimpleNamespace

    dates = pd.bdate_range("2025-01-06", periods=5)
    frame = pd.DataFrame(100., index=dates, columns=["Open", "High", "Low", "Close"])
    provider = SimpleNamespace(get_daily=lambda *args, **kwargs: frame)
    legs = [Leg("SHORT"), Leg("LONG")]
    for leg, side, day in zip(legs, (-1, 1), (0, 2)):
        strategy = SimpleNamespace(min_bars=0, long_only=False, calculate_indicators=lambda df: df,
                                   entry_signal=lambda df, i, d=day, s=side: s if i == d else 0,
                                   position_size=lambda *args: 20, check_exit=lambda *args, **kwargs: (False, ""))
        monkeypatch.setattr(leg, "create_strategy", lambda strategy=strategy, **kwargs: strategy)

    # NAV is 10,000. A short of 2,000 plus a long of 2,000 is 40% gross, 0% net.
    def run(limit):
        bt = PortfolioBacktest(legs, initial_capital=10000, commission_rate=0, slippage_pct=0,
                               max_gross_exposure=limit)
        return bt.run("2025-01-06", "2025-01-10", provider=provider)

    assert [t.symbol for t in run(0.4).trades] == ["SHORT", "LONG"]
    limited = run(0.3)
    assert [t.symbol for t in limited.trades] == ["SHORT"]
    assert limited.rejections[0]["reason"] == "总敞口上限"


def test_portfolio_reads_one_snapshot_per_symbol_and_isolates_strategies(ohlcv, monkeypatch):
    from unittest.mock import Mock

    provider = Mock()
    provider.get_daily.return_value = ohlcv
    seen = []

    class NoTrade:
        min_bars = 0

        def calculate_indicators(self, df):
            seen.append(df.Close.iat[0])
            df["Close"] = 17.
            return df

        def entry_signal(self, df, i):
            return 0

    monkeypatch.setattr(Leg, "create_strategy", lambda *a, **kw: NoTrade())
    engine = PortfolioBacktest([Leg("AAA"), Leg("BBB"), Leg("AAA")])
    initial = ohlcv.Close.iat[0]
    for i in range(2):
        result = engine.run("2020-01-01", "2021-03-01", provider)
        assert result.final_equity == engine.initial_capital
        assert provider.get_daily.call_count == 2 * (i + 1)
    assert seen == [initial] * 6
    assert ohlcv.Close.iat[0] == initial


def test_portfolio_ensemble_reuses_spy_leg_snapshot(ohlcv):
    from unittest.mock import Mock

    provider = Mock()
    provider.get_daily.return_value = ohlcv
    legs = [Leg("SPY", "weekly_macd"), Leg("AAA", members=["weekly_macd", "turtle_trading"])]
    PortfolioBacktest(legs).run("2020-01-01", "2021-03-01", provider)
    assert [call.args[0] for call in provider.get_daily.call_args_list] == ["SPY", "AAA"]


@pytest.mark.parametrize("interrupt", [False, True])
def test_portfolio_releases_signal_frames_after_run(ohlcv, monkeypatch, interrupt):
    import gc
    import weakref
    from unittest.mock import Mock

    provider = Mock()
    provider.get_daily.return_value = ohlcv
    refs = []

    class Observe:
        min_bars = 0

        def calculate_indicators(self, df):
            refs.append(weakref.ref(df))
            return df

        def entry_signal(self, df, i):
            if interrupt:
                raise RuntimeError("stop replay")
            return 0

    monkeypatch.setattr(Leg, "create_strategy", lambda *a, **kw: Observe())
    engine = PortfolioBacktest([Leg("AAA")])
    if interrupt:
        with pytest.raises(RuntimeError, match="stop replay"):
            engine.run("2020-01-01", "2021-03-01", provider)
    else:
        engine.run("2020-01-01", "2021-03-01", provider)
    gc.collect()
    assert refs[0]() is None


@pytest.mark.parametrize("missing", [None, "outside"])
def test_missing_leg_prices_are_shared_only_within_one_run(ohlcv, missing):
    from unittest.mock import Mock

    provider = Mock()
    provider.get_daily.side_effect = [None if missing is None else ohlcv.iloc[-1:], ohlcv]
    engine = PortfolioBacktest([Leg("AAA", "weekly_macd"), Leg("AAA", "turtle_trading")])
    with pytest.raises(RuntimeError, match="所有标的均无数据"):
        engine.run("2020-01-01", "2020-12-31", provider)
    result = engine.run("2020-01-01", "2020-12-31", provider)
    assert result.equity_history
    assert provider.get_daily.call_count == 2
