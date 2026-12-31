"""Recovery must never cross trading accounts or shared-account portfolios."""
from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from broker import Account, Order, OrderSide, OrderStatus, OrderType
from broker.middleware import RetryingBroker
from live.order_manager import OrderManager
from live.risk_controller import RiskController
from utils.risk import RiskLimits


def manager(cache, accounts, retry=False):
    broker = MagicMock()
    broker.name = "futu"
    broker.trading_accounts = accounts
    broker.get_account.return_value = Account(10000, 10000, 0, 0)
    broker.matches_order_symbol.side_effect = lambda sym, o: sym == o.symbol
    adapter = RetryingBroker(broker) if retry else broker
    controller = RiskController(RiskLimits(), cache, adapter, MagicMock())
    mgr = OrderManager(adapter, cache, MagicMock(), MagicMock(), MagicMock(), controller)
    return mgr, broker


def submitted():
    return Order("AAPL", OrderSide.BUY, OrderType.MARKET, 10,
                 order_id="same-id", status=OrderStatus.SUBMITTED)


def test_same_id_in_two_accounts_only_books_its_own_fill(temp_cache):
    a, first = manager(temp_cache, {"US": 101})
    b, second = manager(temp_cache, {"US": 202})
    order = submitted()
    a.log_order(order)
    b.log_order(order)
    first.get_order.return_value = replace(order, status=OrderStatus.FILLED, filled_qty=10, avg_fill_price=101)
    assert a.reconcile()
    first.get_order.assert_called_once_with("same-id", symbol="AAPL")
    assert not a.store.pending() and b.store.pending() == "same-id"
    assert not b.risk_ctrl.entry_prices
    second.get_order.return_value = replace(first.get_order.return_value, avg_fill_price=202)
    assert b.reconcile()
    temp_cache.close()
    for account in (101, 202):
        restored, _ = manager(temp_cache, {"US": account}, retry=True)
        assert restored.risk_ctrl.entry_prices == {"AAPL": account}
        assert restored.risk_ctrl.risk._daily_trade_count == 1
        assert restored.reconcile()
    assert not temp_cache.load_all_entry_prices()
    assert not temp_cache.load_risk_state("daily_trade_count")
    preview = temp_cache.trading_preview()
    copy, _ = manager(preview, {"US": 101})
    assert copy.risk_ctrl.entry_prices == {"AAPL": 101}
    assert copy.risk_ctrl.risk._daily_trade_count == 1
    preview.close()


def test_changed_market_set_cannot_bypass_pending_account(temp_cache):
    both, _ = manager(temp_cache, {"US": 101, "HK": 202})
    both.log_order(submitted())
    overlap, other = manager(temp_cache, {"US": 101})
    assert not overlap.reconcile()
    with pytest.raises(RuntimeError, match="其他组合"):
        overlap.submit_and_wait(submitted())
    other.submit_order.assert_not_called()
    other.get_order.assert_not_called()
    restarted, broker = manager(temp_cache, {"HK": 202, "US": 101}, retry=True)
    broker.get_order.return_value = replace(submitted(), status=OrderStatus.CANCELLED)
    assert restarted.reconcile() and overlap.reconcile()
    broker.get_order.assert_called_once_with("same-id", symbol="AAPL")


@pytest.mark.parametrize("key", ["pending_order:futu", "pending_order:retrying:futu"])
def test_legacy_pending_requires_review_before_account_binding(temp_cache, key):
    temp_cache.save_risk_state(key, "unknown-owner")
    mgr, broker = manager(temp_cache, {"US": 301})
    assert not mgr.reconcile()
    with pytest.raises(RuntimeError, match="旧版"):
        mgr.submit_and_wait(submitted())
    broker.get_order.assert_not_called()
    broker.submit_order.assert_not_called()
    assert temp_cache.load_risk_state(key) == "unknown-owner"


def test_account_binding_after_warmup_and_rollback(temp_cache, monkeypatch):
    temp_cache.save_risk_state("consecutive_losses", "2")
    mgr, broker = manager(temp_cache, {})
    assert mgr.risk_ctrl.risk._consecutive_losses == 2
    with pytest.raises(RuntimeError, match="尚未初始化"):
        mgr.submit_and_wait(submitted())
    broker.submit_order.assert_not_called()
    broker.trading_accounts = {"US": 101}
    mgr.risk_ctrl.bind_accounts()
    assert mgr.risk_ctrl.risk._consecutive_losses == 0
    mgr.log_order(submitted())
    broker.get_order.return_value = replace(submitted(), status=OrderStatus.FILLED,
                                            filled_qty=10, avg_fill_price=105)
    with monkeypatch.context() as patch:
        patch.setattr(temp_cache, "save_risk_state", MagicMock(side_effect=RuntimeError("disk full")))
        with pytest.raises(RuntimeError, match="disk full"):
            mgr.reconcile()
    assert mgr.store.pending() == "same-id"
    assert not mgr.risk_ctrl.entry_prices and mgr.risk_ctrl.risk._daily_trade_count == 0
    assert mgr.reconcile() and mgr.reconcile()
    assert mgr.risk_ctrl.risk._daily_trade_count == 1


def test_stale_snapshot_cannot_replay_completed_order(temp_cache):
    pytest.importorskip("pios_core")
    from data.cache import CacheManager
    from live.order_manager import EntryPaused

    other = CacheManager(temp_cache.db_path)
    first, broker = manager(temp_cache, {"US": 101})
    stale, duplicate = manager(other, {"US": 101})
    first.begin_snapshot()
    stale.begin_snapshot()
    order = submitted()
    broker.submit_order.return_value = replace(order, status=OrderStatus.FILLED,
                                                filled_qty=10, avg_fill_price=105)
    first.submit_and_wait(order)
    assert not first.verify_positions({"AAPL": MagicMock(quantity=10)})
    with pytest.raises(EntryPaused, match="旧持仓"):
        stale.submit_and_wait(order)
    duplicate.submit_order.assert_not_called()
    other.close()


@pytest.mark.parametrize("before,side,expected", [(0, OrderSide.BUY, 4), (-10, OrderSide.BUY, -6),
                                                  (10, OrderSide.SELL, 6)])
def test_partial_fill_must_match_positions_after_restart(temp_cache, before, side, expected):
    pytest.importorskip("pios_core")
    from live.order_manager import EntryPaused

    first, broker = manager(temp_cache, {"US": 101})
    order = replace(submitted(), side=side)
    broker.submit_order.return_value = replace(order, status=OrderStatus.CANCELLED,
                                               filled_qty=4, avg_fill_price=105)
    first.begin_snapshot()
    first.risk_ctrl.init_risk(broker.get_account())
    first.submit_and_wait(order, position_qty=before)
    temp_cache.close()
    recovered, other = manager(temp_cache, {"US": 101}, retry=True)
    assert recovered.reconcile()
    recovered.begin_snapshot()
    assert recovered.verify_positions({"AAPL": MagicMock(quantity=before)})
    with pytest.raises(EntryPaused, match="尚未核实"):
        recovered.submit_and_wait(order)
    other.submit_order.assert_not_called()
    assert not recovered.verify_positions({"AAPL": MagicMock(quantity=expected)})
    assert not temp_cache.load_risk_state(recovered.store.check_key)
    assert not recovered.store.pending()
    assert recovered.risk_ctrl.risk._daily_trade_count == 1
