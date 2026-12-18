"""Tests for live/order_manager.py — OrderManager order generation and submission."""

from dataclasses import dataclass, replace
from datetime import date, timedelta
from unittest.mock import MagicMock, patch

import pytest

from broker import Order, OrderSide, OrderStatus, OrderType, Position, Account
from engine.execution import ExecutionConfig, ExecutionModel, ExecutionTiming, ExecutionStyle
from live.order_manager import OrderManager
from live.risk_controller import RiskController
from utils.risk import RiskLimits
from utils.signal_gate import SignalGate


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@dataclass
class FakePosition:
    symbol: str
    quantity: int
    avg_price: float = 100.0
    market_value: float = 10000.0
    unrealized_pnl: float = 0.0
    realized_pnl: float = 0.0


@pytest.fixture
def mock_broker():
    broker = MagicMock()
    broker.name = "test"
    broker.last_prices = {"AAPL": 195.0, "NVDA": 850.0}
    broker.submit_order.return_value = MagicMock(status=OrderStatus.FILLED)
    broker.get_order.return_value = MagicMock(status=OrderStatus.FILLED)
    return broker


@pytest.fixture
def mock_cache():
    cache = MagicMock()
    return cache


@pytest.fixture
def mock_execution_model():
    config = ExecutionConfig(
        timing=ExecutionTiming.NEXT_OPEN,
        style=ExecutionStyle.MARKET,
        slippage_pct=0.0001,
        commission_rate=0.0003,
    )
    return ExecutionModel(config)


@pytest.fixture
def mock_notifier():
    return MagicMock()


@pytest.fixture
def mock_gate():
    gate = SignalGate()
    return gate


@pytest.fixture
def mock_risk_ctrl():
    rc = MagicMock()
    rc.calc_position_size.return_value = 100
    rc.passes_risk.return_value = True
    return rc


@pytest.fixture
def account():
    return Account(total_equity=100_000.0, available_cash=90_000.0, frozen_margin=0, total_pnl=0)


@pytest.fixture
def order_mgr(mock_broker, mock_cache, mock_execution_model, mock_notifier, mock_gate, mock_risk_ctrl):
    return OrderManager(
        broker=mock_broker,
        cache=mock_cache,
        execution_model=mock_execution_model,
        notifier=mock_notifier,
        gate=mock_gate,
        risk_ctrl=mock_risk_ctrl,
        dry_run=False,
    )


# ---------------------------------------------------------------------------
# generate_orders
# ---------------------------------------------------------------------------


class TestGenerateOrders:
    @pytest.mark.parametrize("symbol", ["510300", "510500", "SH.510300", "510500.SS", "SH510300"])
    def test_indicator_is_never_traded(self, order_mgr, account, symbol):
        sig = dict(symbol=symbol, signal=1, price=5, atr=0.1)
        assert not order_mgr.generate_orders([sig], {}, account)
        assert not order_mgr.generate_orders([dict(sig, signal=-1)], {symbol: FakePosition(symbol, 20)}, account)
        with pytest.raises(ValueError):
            order_mgr.submit_and_wait(Order(symbol, OrderSide.BUY, OrderType.MARKET, 20))
        order_mgr.broker.submit_order.assert_not_called()

    def test_cumulative_exposure_uses_scaled_order_quantity(self, order_mgr, account):
        signals = [dict(symbol=s, signal=1, price=100, atr=1) for s in ("AAPL", "MSFT")]
        pos = FakePosition("SPY", 700, market_value=70000)
        orders = order_mgr.generate_orders(signals, {"SPY": pos}, account)
        assert [o.symbol for o in orders] == ["AAPL"]
        pos.market_value = 79000
        assert not order_mgr.generate_orders(signals, {"SPY": pos}, account)

    def test_creates_buy_order_for_buy_signal_without_position(self, order_mgr, account):
        signals = [{"symbol": "AAPL", "signal": 1, "price": 195.0, "atr": 5.0, "strategy": "weekly_macd"}]
        orders = order_mgr.generate_orders(signals, {}, account)
        assert len(orders) == 1
        assert orders[0].symbol == "AAPL"
        assert orders[0].side == OrderSide.BUY

    def test_creates_sell_order_for_sell_signal_with_position(self, order_mgr, account):
        signals = [{"symbol": "AAPL", "signal": -1, "price": 195.0, "atr": 5.0, "strategy": "weekly_macd"}]
        positions = {"AAPL": FakePosition(symbol="AAPL", quantity=50, market_value=9750.0)}
        orders = order_mgr.generate_orders(signals, positions, account)
        assert len(orders) == 1
        assert orders[0].symbol == "AAPL"
        assert orders[0].side == OrderSide.SELL
        assert orders[0].quantity == 50

    def test_skips_hold_signal(self, order_mgr, account):
        signals = [{"symbol": "AAPL", "signal": 0, "price": 195.0, "atr": 5.0, "strategy": "weekly_macd"}]
        orders = order_mgr.generate_orders(signals, {}, account)
        assert len(orders) == 0

    def test_blocks_buy_when_orphan_true(self, order_mgr, account):
        order_mgr.gate = SignalGate()
        signals = [{"symbol": "AAPL", "signal": 1, "price": 195.0, "atr": 5.0, "strategy": "weekly_macd", "orphan": True}]
        orders = order_mgr.generate_orders(signals, {}, account)
        assert len(orders) == 0

    def test_blocks_buy_when_gate_rejects(self, order_mgr, account):
        order_mgr.gate = SignalGate(trading_paused=True, pause_reason="test pause")
        signals = [{"symbol": "AAPL", "signal": 1, "price": 195.0, "atr": 5.0, "strategy": "weekly_macd"}]
        orders = order_mgr.generate_orders(signals, {}, account)
        assert len(orders) == 0

    def test_blocks_buy_when_risk_fails(self, order_mgr, account):
        order_mgr.risk_ctrl.passes_risk.return_value = False
        signals = [{"symbol": "AAPL", "signal": 1, "price": 195.0, "atr": 5.0, "strategy": "weekly_macd"}]
        orders = order_mgr.generate_orders(signals, {}, account)
        assert len(orders) == 0

    def test_signal_dedup_prefers_nonzero_over_hold(self, order_mgr, account):
        signals = [
            {"symbol": "AAPL", "signal": 0, "price": 195.0, "atr": 5.0, "strategy": "turtle_trading"},
            {"symbol": "AAPL", "signal": 1, "price": 195.0, "atr": 5.0, "strategy": "weekly_macd"},
        ]
        orders = order_mgr.generate_orders(signals, {}, account)
        assert len(orders) == 1
        assert orders[0].side == OrderSide.BUY

    def test_no_buy_when_already_have_position(self, order_mgr, account):
        signals = [{"symbol": "AAPL", "signal": 1, "price": 195.0, "atr": 5.0, "strategy": "weekly_macd"}]
        positions = {"AAPL": FakePosition(symbol="AAPL", quantity=50, market_value=9750.0)}
        orders = order_mgr.generate_orders(signals, positions, account)
        assert len(orders) == 0

    def test_short_entry_when_no_position(self, order_mgr, account):
        """Short research signals never open a broker position."""
        signals = [{"symbol": "AAPL", "signal": -1, "price": 195.0, "atr": 5.0, "strategy": "turtle_trading"}]
        orders = order_mgr.generate_orders(signals, {}, account)
        assert orders == []
        order_mgr.cache.log_ops.assert_called_with(
            "gate_reject", symbol="AAPL", detail="SHORT_ENTRY_RESEARCH_ONLY", level="INFO",
        )

    def test_no_sell_when_long_only_strategy(self, order_mgr, account):
        """Long-only strategy with signal=-1 on long position → close long."""
        pos = FakePosition("AAPL", 100, 190.0)
        signals = [{"symbol": "AAPL", "signal": -1, "price": 195.0, "atr": 5.0, "strategy": "weekly_macd"}]
        orders = order_mgr.generate_orders(signals, {"AAPL": pos}, account)
        assert len(orders) == 1
        assert orders[0].side == OrderSide.SELL  # close long

    def test_zero_qty_signal_skipped(self, order_mgr, account):
        order_mgr.risk_ctrl.calc_position_size.return_value = 0
        signals = [{"symbol": "AAPL", "signal": 1, "price": 195.0, "atr": 5.0, "strategy": "weekly_macd"}]
        orders = order_mgr.generate_orders(signals, {}, account)
        assert len(orders) == 0

    def test_multiple_symbols_generate_separate_orders(self, order_mgr, account):
        order_mgr.risk_ctrl.calc_position_size.return_value = 50
        order_mgr.gate.max_total_exposure_pct = 0.99
        signals = [
            {"symbol": "AAPL", "signal": 1, "price": 195.0, "atr": 5.0, "strategy": "weekly_macd"},
            {"symbol": "NVDA", "signal": 1, "price": 850.0, "atr": 30.0, "strategy": "weekly_macd"},
        ]
        orders = order_mgr.generate_orders(signals, {}, account)
        assert len(orders) == 2
        symbols = {o.symbol for o in orders}
        assert symbols == {"AAPL", "NVDA"}


# ---------------------------------------------------------------------------
# submit_and_wait
# ---------------------------------------------------------------------------


class TestSubmitAndWait:
    @pytest.fixture(autouse=True)
    def durable_store(self, order_mgr, temp_cache):
        order_mgr.cache = temp_cache

    def test_immediate_fill_returns_immediately(self, order_mgr):
        filled_order = Order(
            symbol="AAPL", side=OrderSide.BUY, order_type=OrderType.MARKET,
            quantity=100, status=OrderStatus.FILLED, avg_fill_price=195.0,
        )
        order_mgr.broker.submit_order.return_value = filled_order
        order = Order(
            symbol="AAPL", side=OrderSide.BUY, order_type=OrderType.MARKET, quantity=100,
        )
        result = order_mgr.submit_and_wait(order)
        assert result.status == OrderStatus.FILLED
        order_mgr.broker.get_order.assert_not_called()

    def test_immediate_rejected_returns_immediately(self, order_mgr):
        rejected = Order(
            symbol="AAPL", side=OrderSide.BUY, order_type=OrderType.MARKET,
            quantity=100, status=OrderStatus.REJECTED,
        )
        order_mgr.broker.submit_order.return_value = rejected
        order = Order(
            symbol="AAPL", side=OrderSide.BUY, order_type=OrderType.MARKET, quantity=100,
        )
        result = order_mgr.submit_and_wait(order)
        assert result.status == OrderStatus.REJECTED

    @pytest.mark.parametrize("accepted,final", [
        (True, OrderStatus.CANCELLED), (False, OrderStatus.FILLED),
        (False, OrderStatus.SUBMITTED), (True, OrderStatus.PARTIAL),
    ])
    def test_timeout_uses_broker_status(self, order_mgr, accepted, final, monkeypatch):
        monkeypatch.setattr("time.sleep", lambda _: None)
        order_mgr.execution_model.config = ExecutionConfig(market_timeout_seconds=1)
        submitted = Order(
            symbol="AAPL", side=OrderSide.BUY, order_type=OrderType.MARKET,
            quantity=100, status=OrderStatus.SUBMITTED, order_id="ord-1",
        )
        order_mgr.broker.submit_order.return_value = submitted
        order_mgr.broker.cancel_order.return_value = accepted
        updated = Order(
            symbol="AAPL", side=OrderSide.BUY, order_type=OrderType.MARKET,
            quantity=100, status=final, order_id="ord-1",
        )
        order_mgr.broker.get_order.side_effect = [submitted, updated]
        order = Order(
            symbol="AAPL", side=OrderSide.BUY, order_type=OrderType.MARKET, quantity=100,
        )
        result = order_mgr.submit_and_wait(order)
        order_mgr.broker.cancel_order.assert_called_once_with("ord-1")
        assert result.status == final

    @pytest.mark.parametrize("during_poll", [True, False])
    def test_interrupted_submission_survives_restart(self, order_mgr, temp_cache, during_poll):
        order = Order("AAPL", OrderSide.BUY, OrderType.MARKET, 10)
        submitted = replace(order, order_id="accepted", status=OrderStatus.SUBMITTED)
        if during_poll:
            order_mgr.broker.submit_order.return_value = submitted
        else:
            order_mgr.broker.submit_order.side_effect = KeyboardInterrupt
        with patch("time.sleep", side_effect=KeyboardInterrupt), pytest.raises(KeyboardInterrupt):
            order_mgr.submit_and_wait(order)
        temp_cache.close()
        restarted = OrderManager(order_mgr.broker, temp_cache, order_mgr.execution_model,
                                 order_mgr.notifier, order_mgr.gate, order_mgr.risk_ctrl)
        restarted.broker.get_order.return_value = submitted
        assert not restarted.reconcile()
        with pytest.raises(RuntimeError):
            restarted.submit_and_wait(order)
        assert restarted.broker.submit_order.call_count == 1
        pending = temp_cache.load_risk_state("pending_order:test")
        assert pending
        if not during_poll:
            restarted.broker.get_order.assert_not_called()
            return
        assert pending == "accepted"
        restarted.broker.get_order.assert_called_once_with("accepted")
        restarted.broker.get_order.return_value = replace(
            submitted, status=OrderStatus.FILLED, filled_qty=10, avg_fill_price=101)
        assert restarted.reconcile() and restarted.reconcile()
        restarted.risk_ctrl.on_trade_filled.assert_called_once()
        assert temp_cache.conn.execute("SELECT order_id, status, qty FROM order_log").fetchall() == [
            ("accepted", "FILLED", 10)]

    @pytest.mark.parametrize("already_filled", [False, True])
    def test_reconcile_across_midnight(self, order_mgr, temp_cache, account, already_filled):
        today = date.today().isoformat()
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        order_mgr.broker.get_account.return_value = account
        ctrl = RiskController(RiskLimits(), temp_cache, order_mgr.broker, order_mgr.notifier)
        order_mgr.risk_ctrl = ctrl
        ctrl.risk._date = yesterday
        ctrl.risk._daily_trade_count = 7
        pending = Order("AAPL", OrderSide.BUY, OrderType.MARKET, 10, order_id="day",
                        status=OrderStatus.SUBMITTED, created_at=yesterday+"T10:00:00")
        order_mgr.log_order(pending)
        day = yesterday if already_filled else today
        order_mgr.broker.get_order.return_value = replace(
            pending, status=OrderStatus.FILLED, filled_qty=10, avg_fill_price=101,
            updated_at=day+"T12:00:00")
        assert order_mgr.reconcile()
        ctrl.init_risk(account)
        assert ctrl.risk._daily_trade_count == (0 if already_filled else 1)
        assert temp_cache.load_all_entry_prices()["AAPL"] == (101, day)
        assert temp_cache.load_risk_state("daily_trade_count") == str(ctrl.risk._daily_trade_count)

    def test_reconciliation_rollback_then_retry(self, order_mgr, temp_cache, account):
        ctrl = RiskController(RiskLimits(), temp_cache, order_mgr.broker, order_mgr.notifier)
        order_mgr.risk_ctrl = ctrl
        order_mgr.broker.get_account.return_value = account
        order = Order("AAPL", OrderSide.BUY, OrderType.MARKET, 10, order_id="retry",
                      status=OrderStatus.SUBMITTED)
        order_mgr.log_order(order)
        order_mgr.broker.get_order.return_value = replace(
            order, status=OrderStatus.FILLED, filled_qty=10, avg_fill_price=101)
        with patch.object(temp_cache, "save_risk_state", side_effect=RuntimeError("disk full")):
            with pytest.raises(RuntimeError, match="disk full"):
                order_mgr.reconcile()
        assert not ctrl.entry_prices and ctrl.risk._daily_trade_count == 0
        assert temp_cache.load_risk_state("pending_order:test") == "retry"
        assert temp_cache.conn.execute("SELECT status FROM order_log").fetchone()[0] == "SUBMITTED"
        assert order_mgr.reconcile() and order_mgr.reconcile()
        assert ctrl.risk._daily_trade_count == 1 and ctrl.entry_prices["AAPL"] == 101
        assert not temp_cache.load_risk_state("pending_order:test")

    def test_prior_day_partial_sell_uses_fill_not_cancellation(self, order_mgr, temp_cache, account):
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        temp_cache.save_entry_price("AAPL", 100, yesterday)
        ctrl = RiskController(RiskLimits(), temp_cache, order_mgr.broker, order_mgr.notifier)
        order_mgr.risk_ctrl = ctrl
        order_mgr.broker.get_account.return_value = account
        order = Order("AAPL", OrderSide.SELL, OrderType.MARKET, 10, order_id="partial",
                      status=OrderStatus.PARTIAL, filled_qty=3, avg_fill_price=101)
        order_mgr.log_order(order)
        order_mgr.broker.get_order.return_value = replace(
            order, status=OrderStatus.CANCELLED, filled_at=yesterday+"T23:59:00",
            updated_at=date.today().isoformat()+"T00:01:00")
        assert order_mgr.reconcile()
        assert temp_cache.query_trade_pnl()[0]["exit_date"] == yesterday
        assert ctrl.risk._daily_trade_count == 0 and ctrl.entry_prices["AAPL"] == 100

    def test_pending_survives_until_terminal_partial_fill(self, order_mgr, temp_cache):
        order = Order("AAPL", OrderSide.SELL, OrderType.MARKET, 10, order_id="pending",
                      status=OrderStatus.PARTIAL, filled_qty=3, avg_fill_price=100)
        order_mgr.log_order(order)
        order_mgr.broker.get_order.return_value = None
        assert not order_mgr.reconcile()
        order.status = OrderStatus.CANCELLED
        order_mgr.broker.get_order.return_value = order
        assert order_mgr.reconcile() and order_mgr.reconcile()
        order_mgr.risk_ctrl.on_trade_filled.assert_called_once_with(order)
        row = temp_cache.conn.execute("SELECT status, qty FROM order_log WHERE order_id='pending'").fetchone()
        assert tuple(row) == ("CANCELLED", 3)

    def test_eventual_fill_before_timeout(self, order_mgr):
        submitted = Order(
            symbol="AAPL", side=OrderSide.BUY, order_type=OrderType.MARKET,
            quantity=100, status=OrderStatus.SUBMITTED, order_id="ord-1",
        )
        order_mgr.broker.submit_order.return_value = submitted
        filled = Order(
            symbol="AAPL", side=OrderSide.BUY, order_type=OrderType.MARKET,
            quantity=100, status=OrderStatus.FILLED, order_id="ord-1", avg_fill_price=195.0,
        )
        order_mgr.broker.get_order.return_value = filled
        order = Order(
            symbol="AAPL", side=OrderSide.BUY, order_type=OrderType.MARKET, quantity=100,
        )
        result = order_mgr.submit_and_wait(order)
        assert result.status == OrderStatus.FILLED


# ---------------------------------------------------------------------------
# record_slippage / log_order
# ---------------------------------------------------------------------------


class TestRecordSlippage:
    def test_records_slippage(self, order_mgr):
        order = Order(
            symbol="AAPL", side=OrderSide.BUY, order_type=OrderType.MARKET,
            quantity=100, avg_fill_price=196.0, order_id="ord-1",
        )
        order_mgr.record_slippage(order, 195.0)
        order_mgr.cache.log_ops.assert_called()

    def test_skips_when_signal_price_zero(self, order_mgr):
        order = Order(
            symbol="AAPL", side=OrderSide.BUY, order_type=OrderType.MARKET,
            quantity=100, avg_fill_price=196.0, order_id="ord-1",
        )
        order_mgr.record_slippage(order, 0)
        order_mgr.cache.log_ops.assert_not_called()

    def test_skips_when_fill_price_zero(self, order_mgr):
        order = Order(
            symbol="AAPL", side=OrderSide.BUY, order_type=OrderType.MARKET,
            quantity=100, avg_fill_price=0, order_id="ord-1",
        )
        order_mgr.record_slippage(order, 195.0)
        order_mgr.cache.log_ops.assert_not_called()
