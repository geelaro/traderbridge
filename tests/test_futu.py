"""Tests for broker/futu.py — symbol mapping, broker interface contract."""

from unittest.mock import patch, MagicMock

import pytest
from broker.futu import (
    FutuBroker,
    _to_futu_symbol,
    _from_futu_symbol,
    _to_market,
    _from_futu_side,
    _to_futu_side,
    _from_futu_status,
    _to_futu_order_type,
)
from broker.base import (
    Order, OrderSide, OrderStatus, OrderType, Account, Position,
)
from futu import TrdSide, OrderType as FutuOrderType, OrderStatus as FutuOrderStatus, TrdEnv, TrdMarket


# ===================================================================
# Symbol mapping
# ===================================================================


class TestSymbolMapping:
    def test_us_stock(self):
        assert _to_futu_symbol("AAPL") == "US.AAPL"
        assert _to_futu_symbol("NVDA") == "US.NVDA"

    def test_hk_stock(self):
        assert _to_futu_symbol("HK.00700") == "HK.00700"

    @pytest.mark.parametrize("code", [
        "HK.00700", "HK.09988", "US.SHOP", "US.BRK.B", "SH.510300", "SZ.159919",
    ])
    def test_market_survives_round_trip(self, code):
        assert _to_futu_symbol(_from_futu_symbol(code)) == code

    def test_cn_etf(self):
        assert _to_futu_symbol("510300") == "SH.510300"
        assert _to_futu_symbol("159919") == "SZ.159919"

    def test_already_prefixed(self):
        assert _to_futu_symbol("US.TSLA") == "US.TSLA"
        assert _to_futu_symbol("SH.510050") == "SH.510050"

    def test_shenzhen_code(self):
        """6-digit codes starting with 0/1/2/3 are SZSE."""
        assert _to_futu_symbol("000001") == "SZ.000001"
        assert _to_futu_symbol("300750") == "SZ.300750"


class TestMarketMapping:
    def test_us_market(self):
        assert _to_market("AAPL") == TrdMarket.US

    def test_hk_market(self):
        assert _to_market("HK.00700") == TrdMarket.HK

    def test_cn_market(self):
        assert _to_market("510300") == TrdMarket.CN


# ===================================================================
# Side / type / status mapping
# ===================================================================


class TestSideMapping:
    def test_buy(self):
        assert _to_futu_side(OrderSide.BUY) == TrdSide.BUY
        assert _from_futu_side(TrdSide.BUY) == OrderSide.BUY

    def test_sell(self):
        assert _to_futu_side(OrderSide.SELL) == TrdSide.SELL
        assert _from_futu_side(TrdSide.SELL) == OrderSide.SELL


class TestOrderTypeMapping:
    def test_market(self):
        assert _to_futu_order_type(OrderType.MARKET) == FutuOrderType.MARKET

    def test_limit(self):
        assert _to_futu_order_type(OrderType.LIMIT) == FutuOrderType.NORMAL


class TestStatusMapping:
    def test_filled_all(self):
        assert _from_futu_status(FutuOrderStatus.FILLED_ALL) == OrderStatus.FILLED

    def test_filled_part(self):
        assert _from_futu_status(FutuOrderStatus.FILLED_PART) == OrderStatus.PARTIAL

    def test_submitted(self):
        assert _from_futu_status(FutuOrderStatus.SUBMITTED) == OrderStatus.SUBMITTED

    def test_cancelled(self):
        assert _from_futu_status(FutuOrderStatus.CANCELLED_ALL) == OrderStatus.CANCELLED

    def test_failed(self):
        assert _from_futu_status(FutuOrderStatus.FAILED) == OrderStatus.REJECTED


# ===================================================================
# FutuBroker interface
# ===================================================================


class TestFutuBrokerInterface:
    def test_class_share_and_cancel_confirmation(self):
        import pandas as pd
        from futu import ModifyOrderOp

        broker = FutuBroker()
        ctx = MagicMock()
        broker._trade_ctxs[TrdMarket.US] = ctx
        broker._acc_ids[TrdMarket.US] = 123
        broker._quote_ctx = MagicMock()
        row = dict(code="US.BRK.B", order_id=123, trd_side=TrdSide.BUY, qty=2, cost_price=400, last_price=450,
                   order_status=FutuOrderStatus.CANCELLED_ALL, updated_time="2026-01-02 18:20:00")
        data = pd.DataFrame([row])
        broker._quote_ctx.get_market_snapshot.return_value = (0, data)
        ctx.position_list_query.return_value = (0, data)
        ctx.order_list_query.return_value = (0, data)
        ctx.modify_order.return_value = (0, data)
        broker.last_prices["B"] = 10
        assert broker.refresh_prices(["BRK.B"]) == {"BRK.B": 450, "B": 10}
        assert broker.get_positions()[0].symbol == "BRK.B"
        assert broker.cancel_order("123")
        assert ctx.modify_order.call_args.kwargs["modify_order_op"] == ModifyOrderOp.CANCEL
        order = broker.get_order("123")
        assert order.symbol == "BRK.B"
        assert order.updated_at == row["updated_time"]

    def test_historical_partial_cancel_uses_matching_deal_time(self):
        import pandas as pd

        broker = FutuBroker()
        ctx = MagicMock()
        broker._trade_ctxs[TrdMarket.US] = ctx
        broker._acc_ids[TrdMarket.US] = 123
        ctx.order_list_query.return_value = (0, pd.DataFrame())
        row = dict(code="US.AAPL", trd_side=TrdSide.SELL, qty=10, dealt_qty=3, dealt_avg_price=100,
                   order_status=FutuOrderStatus.CANCELLED_PART, updated_time="2026-01-03 11:00:00")
        ctx.history_order_list_query.return_value = (0, pd.DataFrame([
            dict(row, order_id="other", code="US.MU"), dict(row, order_id="target"),
        ]))
        ctx.history_deal_list_query.return_value = (0, pd.DataFrame([
            dict(order_id="other", create_time="2026-01-03 09:50:00"),
            dict(order_id="target", create_time="2026-01-02 10:00:00"),
        ]))
        order = broker.get_order("target")
        assert order.symbol == "AAPL" and order.filled_qty == 3
        assert order.filled_at == "2026-01-02T10:00:00-05:00"
        for query in (ctx.history_order_list_query, ctx.history_deal_list_query):
            assert query.call_args.kwargs["trd_env"] == TrdEnv.SIMULATE
            assert query.call_args.kwargs["acc_id"] == 123

    def test_recovery_routes_by_logged_symbol_not_first_matching_id(self):
        import pandas as pd
        from broker.middleware import RetryingBroker

        broker = FutuBroker()
        us, hk = MagicMock(), MagicMock()
        broker._trade_ctxs.update({TrdMarket.US: us, TrdMarket.HK: hk})
        broker._acc_ids.update({TrdMarket.US: 101, TrdMarket.HK: 202})
        hk.order_list_query.return_value = (0, pd.DataFrame([dict(
            code="HK.00700", qty=10, trd_side=TrdSide.BUY, order_id="same-id",
        )]))
        hk.modify_order.return_value = (0, None)
        adapter = RetryingBroker(broker)
        assert adapter.get_order("same-id", symbol="HK.00700").symbol == "HK.00700"
        assert adapter.cancel_order("same-id", symbol="HK.00700")
        us.order_list_query.assert_not_called()
        us.modify_order.assert_not_called()
        assert hk.modify_order.call_args.kwargs["acc_id"] == 202
        broker.disconnect()
        assert not adapter.trading_accounts and not broker._acc_ids

    def test_current_orders_require_one_matching_id_and_known_side(self):
        import pandas as pd
        from broker.middleware import RetryingBroker

        broker = FutuBroker()
        ctx = MagicMock()
        broker._trade_ctxs[TrdMarket.HK] = ctx
        broker._acc_ids[TrdMarket.HK] = 42
        row = dict(code="HK.00700", qty=10, trd_side=TrdSide.BUY, order_id="target")
        other = dict(row, order_id="other", code="HK.09988")
        ctx.order_list_query.return_value = (0, pd.DataFrame([other, row]))
        order = broker.get_order("target")
        assert order.symbol == "HK.00700"
        assert RetryingBroker(broker).matches_order_symbol("HK.00700", order)
        assert not broker.matches_order_symbol("US.00700", order)
        for rows in ([other], [row, row], [dict(row, trd_side=None)]):
            ctx.order_list_query.return_value = (0, pd.DataFrame(rows))
            assert broker.get_order("target") is None

    def test_mismatched_ack_does_not_adopt_order_id(self):
        import pandas as pd

        broker = FutuBroker()
        ctx = MagicMock()
        ctx.place_order.return_value = (0, pd.DataFrame([dict(
            code="US.MU", qty=10, trd_side=TrdSide.BUY, order_id="other",
            order_status=FutuOrderStatus.FILLED_ALL, dealt_qty=10, dealt_avg_price=100,
        )]))
        broker._acc_ids[TrdMarket.US] = 123
        with patch.object(broker, "_get_trade_ctx", return_value=ctx):
            order = broker.submit_order(Order("AAPL", OrderSide.BUY, OrderType.MARKET, 10))
        assert order.status == OrderStatus.PENDING and not order.order_id

    def test_place_order_timeout_is_not_a_rejection(self):
        broker = FutuBroker()
        ctx = MagicMock()
        ctx.place_order.side_effect = TimeoutError("ack lost")
        broker._trade_ctxs[TrdMarket.US] = ctx
        broker._acc_ids[TrdMarket.US] = 123
        result = broker.submit_order(Order("AAPL", OrderSide.BUY, OrderType.MARKET, 10))
        assert result.status == OrderStatus.PENDING
        ctx.place_order.assert_called_once()

    def test_initialization(self):
        broker = FutuBroker(host="127.0.0.1", port=11111, initial_cash=10000)
        assert broker.name == "futu"
        assert broker._initial_cash == 10000
        assert broker._host == "127.0.0.1"
        assert broker._port == 11111

    def test_implements_broker_interface(self):
        from broker.base import Broker
        assert issubclass(FutuBroker, Broker)

    def test_get_account_no_connection(self):
        """Without a connected trade context, account state is unavailable."""
        broker = FutuBroker(initial_cash=10000)
        with pytest.raises(ConnectionError, match="no trade contexts"):
            broker.get_account()

    def test_get_positions_no_connection(self):
        broker = FutuBroker()
        with pytest.raises(ConnectionError, match="no trade contexts"):
            broker.get_positions()

    def test_warmup_fails_if_any_market_context_is_missing(self):
        broker = FutuBroker()
        with patch.object(
                broker, "_get_trade_ctx",
                side_effect=lambda symbol: object() if symbol == "AAPL" else None):
            assert broker.warmup(["AAPL", "HK.00700"]) is False

    def test_resolves_simulated_account_id_per_market(self):
        import pandas as pd

        broker = FutuBroker()
        us_ctx, hk_ctx = MagicMock(), MagicMock()
        us_ctx.get_acc_list.return_value = (0, pd.DataFrame([{
            "trd_env": TrdEnv.SIMULATE, "sim_acc_type": broker._sim_acc_type,
            "acc_id": 101,
        }]))
        hk_ctx.get_acc_list.return_value = (0, pd.DataFrame([{
            "trd_env": TrdEnv.SIMULATE, "sim_acc_type": broker._sim_acc_type,
            "acc_id": 202,
        }]))
        with patch("broker.futu.OpenSecTradeContext", side_effect=[us_ctx, hk_ctx]):
            assert broker._get_trade_ctx("AAPL") is us_ctx
            assert broker._get_trade_ctx("HK.00700") is hk_ctx

        assert broker._acc_ids == {TrdMarket.US: 101, TrdMarket.HK: 202}

    def test_get_account_api_failure_raises(self):
        broker = FutuBroker()
        ctx = MagicMock()
        ctx.accinfo_query.return_value = (-1, "account unavailable")
        broker._trade_ctxs[TrdMarket.US] = ctx
        broker._acc_ids[TrdMarket.US] = 101

        with pytest.raises(ConnectionError, match="account snapshot unavailable"):
            broker.get_account()

    @pytest.mark.parametrize("market,currency", [
        (TrdMarket.US, "USD"), (TrdMarket.HK, "HKD"), (TrdMarket.CN, "CNH"),
    ])
    def test_get_account_returns_valid_snapshot(self, market, currency):
        import pandas as pd

        broker = FutuBroker(initial_cash=10000)
        ctx = MagicMock()
        ctx.accinfo_query.return_value = (0, pd.DataFrame([{
            "total_assets": 12500, "cash": 8000, "frozen_cash": 500, "currency": currency,
        }]))
        broker._trade_ctxs[market] = ctx
        broker._acc_ids[market] = 101

        account = broker.get_account()

        assert isinstance(account, Account)
        assert ctx.accinfo_query.call_args.kwargs["currency"] == currency
        assert account.currency == currency
        assert account.total_equity == 12500
        assert account.available_cash == 8000
        assert account.frozen_margin == 500
        assert account.total_pnl == 2500

    @pytest.mark.parametrize("qty", [None, 0.5, -1.5, float("nan")])
    def test_positions_reject_incomplete_share_counts(self, qty):
        import pandas as pd

        broker = FutuBroker()
        ctx = MagicMock()
        ctx.position_list_query.return_value = (0, pd.DataFrame([{"code": "US.AAPL", "qty": qty}]))
        broker._trade_ctxs[TrdMarket.US] = ctx
        broker._acc_ids[TrdMarket.US] = 101
        with pytest.raises(ConnectionError, match="Invalid position quantity"):
            broker.get_positions()
        assert ctx.position_list_query.call_args.kwargs["refresh_cache"] is True

    def test_get_positions_api_failure_raises(self):
        broker = FutuBroker()
        ctx = MagicMock()
        ctx.position_list_query.return_value = (-1, "positions unavailable")
        broker._trade_ctxs[TrdMarket.US] = ctx
        broker._acc_ids[TrdMarket.US] = 101

        with pytest.raises(ConnectionError, match="positions snapshot unavailable"):
            broker.get_positions()

    def test_get_positions_does_not_return_partial_market_snapshot(self):
        import pandas as pd

        broker = FutuBroker()
        us_ctx = MagicMock()
        us_ctx.position_list_query.return_value = (0, pd.DataFrame([{
            "code": "US.AAPL", "qty": 10, "cost_price": 100,
        }]))
        hk_ctx = MagicMock()
        hk_ctx.position_list_query.return_value = (-1, "market unavailable")
        broker._trade_ctxs[TrdMarket.US] = us_ctx
        broker._trade_ctxs[TrdMarket.HK] = hk_ctx
        broker._acc_ids.update({TrdMarket.US: 101, TrdMarket.HK: 202})

        with pytest.raises(ConnectionError, match="positions snapshot unavailable"):
            broker.get_positions()

    def test_cancel_order_no_connection(self):
        broker = FutuBroker()
        assert broker.cancel_order("nonexistent") is False

    def test_get_order_no_connection(self):
        broker = FutuBroker()
        assert broker.get_order("nonexistent") is None

    def test_submit_order_without_connection(self):
        """Without FutuOpenD, order should be REJECTED gracefully."""
        broker = FutuBroker()
        order = Order(
            symbol="AAPL", side=OrderSide.BUY,
            order_type=OrderType.MARKET, quantity=10,
        )
        # Mock _get_trade_ctx to simulate FutuOpenD not running
        with patch.object(broker, '_get_trade_ctx', return_value=None):
            result = broker.submit_order(order)
        assert result.status == OrderStatus.REJECTED
        assert "error" in result.broker_data

    def test_account_queries_use_market_specific_account_ids(self):
        import pandas as pd

        broker = FutuBroker()
        us_ctx = MagicMock()
        hk_ctx = MagicMock()
        us_ctx.accinfo_query.return_value = (0, pd.DataFrame([{
            "total_assets": 10000, "cash": 7000, "frozen_cash": 0, "currency": "USD",
        }]))
        hk_ctx.accinfo_query.return_value = (0, pd.DataFrame([{
            "total_assets": 5000, "cash": 3000, "frozen_cash": 0, "currency": "USD",
        }]))
        broker._trade_ctxs.update({TrdMarket.US: us_ctx, TrdMarket.HK: hk_ctx})
        broker._acc_ids.update({TrdMarket.US: 101, TrdMarket.HK: 202})

        account = broker.get_account()
        assert account.total_equity == 15000 and account.currency == "USD"
        assert us_ctx.accinfo_query.call_args.kwargs["currency"] == "USD"
        assert hk_ctx.accinfo_query.call_args.kwargs["currency"] == "USD"
        assert us_ctx.accinfo_query.call_args.kwargs["acc_id"] == 101
        assert hk_ctx.accinfo_query.call_args.kwargs["acc_id"] == 202

    @pytest.mark.parametrize("change", [
        {"currency": "HKD"}, {"currency": "N/A"}, {"currency": None},
        {"cash": float("nan")}, {"total_assets": float("inf")}, {"frozen_cash": None},
    ])
    def test_invalid_second_account_never_returns_a_partial_total(self, change):
        import pandas as pd

        broker = FutuBroker()
        for market, account_id in ((TrdMarket.US, 101), (TrdMarket.HK, 202)):
            row = dict(currency="USD", total_assets=10000, cash=7000, frozen_cash=0)
            if market == TrdMarket.HK:
                row.update(change)
            ctx = MagicMock()
            ctx.accinfo_query.return_value = (0, pd.DataFrame([row]))
            broker._trade_ctxs[market] = ctx
            broker._acc_ids[market] = account_id
        with pytest.raises(ConnectionError):
            broker.get_account()

    def test_shared_account_counted_once(self):
        import pandas as pd

        broker = FutuBroker()
        ctx = MagicMock()
        ctx.accinfo_query.return_value = (0, pd.DataFrame([dict(
            currency="USD", total_assets=10000, cash=7000, frozen_cash=0,
        )]))
        broker._trade_ctxs.update({TrdMarket.US: ctx, TrdMarket.HK: ctx})
        broker._acc_ids.update({TrdMarket.US: 101, TrdMarket.HK: 101})
        assert broker.get_account().total_equity == 10000
        ctx.accinfo_query.assert_called_once()

    def test_hk_quote_position_and_close_share_one_symbol(self):
        import pandas as pd

        broker = FutuBroker()
        us, hk = MagicMock(), MagicMock()
        broker._trade_ctxs.update({TrdMarket.US: us, TrdMarket.HK: hk})
        broker._acc_ids.update({TrdMarket.US: 101, TrdMarket.HK: 202})
        broker._quote_ctx = MagicMock()
        row = dict(code="HK.00700", qty=100, last_price=400, cost_price=310)
        data = pd.DataFrame([row])
        broker._quote_ctx.get_market_snapshot.return_value = (0, data)
        us.position_list_query.return_value = (0, pd.DataFrame())
        hk.position_list_query.return_value = (0, data)
        hk.place_order.return_value = (0, pd.DataFrame([dict(
            row, trd_side=TrdSide.SELL, order_id="close-hk",
            order_status=FutuOrderStatus.SUBMITTED,
        )]))
        assert broker.refresh_prices(["HK.00700"]) == {"HK.00700": 400}
        position, = broker.get_positions()
        assert position.symbol == "HK.00700" and position.market_value == 40_000
        result = broker.submit_order(Order(position.symbol, OrderSide.SELL, OrderType.MARKET, position.quantity))
        assert result.order_id == "close-hk"
        us.place_order.assert_not_called()
        assert hk.place_order.call_args.kwargs["code"] == "HK.00700"
        assert hk.place_order.call_args.kwargs["acc_id"] == 202
        assert hk.place_order.call_args.kwargs["trd_env"] == TrdEnv.SIMULATE

    def test_submit_order_uses_market_specific_account_id(self):
        import pandas as pd

        broker = FutuBroker()
        hk_ctx = MagicMock()
        hk_ctx.place_order.return_value = (0, pd.DataFrame([{
            "code": "HK.00700", "qty": 1, "trd_side": TrdSide.BUY,
            "order_id": "hk-order", "order_status": FutuOrderStatus.SUBMITTED,
            "dealt_qty": 0, "dealt_avg_price": 0,
        }]))
        broker._acc_ids[TrdMarket.HK] = 202
        order = Order(
            symbol="HK.00700", side=OrderSide.BUY,
            order_type=OrderType.MARKET, quantity=1,
        )
        with patch.object(broker, "_get_trade_ctx", return_value=hk_ctx):
            broker.submit_order(order)

        assert order.order_id == "hk-order"
        assert hk_ctx.place_order.call_args.kwargs["acc_id"] == 202

    def test_last_prices_dict(self):
        broker = FutuBroker()
        assert broker.last_prices == {}
        broker.last_prices["AAPL"] = 195.0
        assert broker.last_prices["AAPL"] == 195.0

    def test_disconnect_cleanup(self):
        broker = FutuBroker()
        broker.disconnect()  # should not raise


class TestRefreshPrices:
    def test_no_connection_returns_empty(self):
        broker = FutuBroker()
        broker.last_prices["AAPL"] = 195.0
        broker.connect = lambda: None  # prevent real connection
        broker._quote_ctx = None
        result = broker.refresh_prices(["AAPL"])
        assert isinstance(result, dict)
        assert result == {}

    def test_failed_refresh_discards_requested_stale_prices(self):
        broker = FutuBroker()
        broker._quote_ctx = MagicMock()
        broker.last_prices["AAPL"] = 195.0
        broker._quote_ctx.get_market_snapshot.return_value = (-1, "quote unavailable")

        result = broker.refresh_prices(["AAPL"])

        assert "AAPL" not in result

    def test_partial_refresh_does_not_keep_missing_symbols_stale(self):
        import pandas as pd

        broker = FutuBroker()
        broker._quote_ctx = MagicMock()
        broker.last_prices.update({"AAPL": 195.0, "NVDA": 800.0})
        broker._quote_ctx.get_market_snapshot.return_value = (0, pd.DataFrame([{
            "code": "US.AAPL", "last_price": 200.0,
        }]))

        result = broker.refresh_prices(["AAPL", "NVDA"])

        assert result["AAPL"] == 200.0
        assert "NVDA" not in result

    def test_mocked_prices_filled(self):
        """refresh_prices with mocked quote ctx fills last_prices."""
        broker = FutuBroker()
        broker._quote_ctx = MagicMock()
        # Mock get_market_snapshot to return a DataFrame-like response
        import pandas as pd
        data = pd.DataFrame([{"code": "US.AAPL", "last_price": 195.0}])
        broker._quote_ctx.get_market_snapshot.return_value = (0, data)
        result = broker.refresh_prices(["AAPL"])
        assert result.get("AAPL") == 195.0
        # Second disconnect is also safe
        broker.disconnect()
