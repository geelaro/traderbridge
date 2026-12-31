"""FutuBroker — 富途 OpenAPI 券商适配器.

Supports simulated trading (模拟盘) via FutuOpenD gateway.

Setup
-----
1. Install FutuOpenD (https://www.futunn.com/download/openAPI)
2. Launch FutuOpenD, log in with your Futu account
3. In FutuOpenD settings, enable "模拟盘" trading
4. Default simulated trading port: 11111

Usage
-----
    from broker.futu import FutuBroker
    from live_trader import LiveTrader

    broker = FutuBroker(host='127.0.0.1', port=11111, initial_cash=10000)
    trader = LiveTrader(broker=broker)
    trader.run()
"""

from datetime import datetime
from math import isfinite
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo
import logging

from futu import (
    Currency,
    OpenSecTradeContext,
    OpenQuoteContext,
    SimAccType,
    TrdEnv,
    TrdMarket,
    TrdSide,
    OrderType as FutuOrderType,
    OrderStatus as FutuOrderStatus,
    ModifyOrderOp,
)

from .base import (
    Account,
    Broker,
    Order,
    OrderSide,
    OrderStatus,
    OrderType,
    Position,
)


# ---------------------------------------------------------------------------
# Symbol mapping: traderbridge format ↔ Futu format
# ---------------------------------------------------------------------------

logger = logging.getLogger(__name__)
_MARKET_CURRENCY = {TrdMarket.US: Currency.USD, TrdMarket.HK: Currency.HKD, TrdMarket.CN: Currency.CNH}


def _to_futu_symbol(symbol: str) -> str:
    """Convert traderbridge symbol to Futu format (US.AAPL, HK.00700, SH.510300)."""
    s = symbol.upper().strip()
    if s.startswith(("US.", "HK.", "SH.", "SZ.")):
        return s
    # Prefixes alone are ambiguous (e.g. US.SHOP).
    if s[:2] in ("SH", "SZ") and len(s) == 8 and s[2:].isdigit():
        return f"{s[:2]}.{s[2:]}"
    if s.isdigit() and len(s) == 6:
        # A-share code
        prefix = "SH" if s[0] in ("5", "6", "9") else "SZ"
        return f"{prefix}.{s}"
    # Default: US stock
    return f"US.{s}"


def _from_futu_symbol(code: str) -> str:
    market, _, symbol = code.partition(".")
    # HK.00700 must remain qualified from quote through position and close.
    # Dropping the prefix would route the next request to US.00700.
    return symbol if market in {"US", "USO", "USN", "SH", "SZ"} else code


def _to_market(symbol: str) -> int:
    """Map Futu symbol to TrdMarket enum."""
    s = _to_futu_symbol(symbol)
    prefix = s.split(".")[0].upper()
    if prefix in ("US", "USO", "USN"):
        return TrdMarket.US
    if prefix == "HK":
        return TrdMarket.HK
    if prefix in ("SH", "SZ"):
        return TrdMarket.CN
    return TrdMarket.US  # default


def _from_futu_side(futu_side) -> OrderSide:
    return OrderSide.BUY if futu_side == TrdSide.BUY else OrderSide.SELL


def _to_futu_side(side: OrderSide):
    return TrdSide.BUY if side == OrderSide.BUY else TrdSide.SELL


def _to_futu_order_type(ot: OrderType):
    return FutuOrderType.MARKET if ot == OrderType.MARKET else FutuOrderType.NORMAL


def _from_futu_status(futu_status) -> OrderStatus:
    """Map Futu order status to our OrderStatus enum."""
    mapping = {
        FutuOrderStatus.WAITING_SUBMIT: OrderStatus.PENDING,
        FutuOrderStatus.SUBMITTING: OrderStatus.SUBMITTED,
        FutuOrderStatus.SUBMITTED: OrderStatus.SUBMITTED,
        FutuOrderStatus.FILLED_PART: OrderStatus.PARTIAL,
        FutuOrderStatus.FILLED_ALL: OrderStatus.FILLED,
        FutuOrderStatus.CANCELLED_PART: OrderStatus.CANCELLED,
        FutuOrderStatus.CANCELLED_ALL: OrderStatus.CANCELLED,
        FutuOrderStatus.FAILED: OrderStatus.REJECTED,
        FutuOrderStatus.DISABLED: OrderStatus.REJECTED,
        FutuOrderStatus.DELETED: OrderStatus.CANCELLED,
    }
    # Transitional states (including cancellation in progress) are not rejections.
    return mapping.get(futu_status, OrderStatus.SUBMITTED)


# ---------------------------------------------------------------------------
# FutuBroker
# ---------------------------------------------------------------------------


class FutuBroker(Broker):
    """Futu OpenAPI broker adapter — simulated trading.

    Parameters
    ----------
    host : str
        FutuOpenD host (default 127.0.0.1).
    port : int
        FutuOpenD port (default 11111 for simulated trading).
    initial_cash : float
        Reference initial cash for P&L tracking (account ground truth from Futu).
    """

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 11111,
        initial_cash: float = 10000.0,
        sim_acc_type: SimAccType = SimAccType.STOCK_AND_OPTION,
    ):
        super().__init__()
        self._host = host
        self._port = port
        self._initial_cash = initial_cash
        self._sim_acc_type = sim_acc_type
        self._acc_ids: Dict[int, int] = {}  # resolved lazily per market
        self._quote_ctx: Optional[OpenQuoteContext] = None
        self._trade_ctxs: Dict[int, OpenSecTradeContext] = {}
        self.last_prices: Dict[str, float] = {}

    # ------------------------------------------------------------------
    # Connection
    # ------------------------------------------------------------------

    def connect(self):
        """Establish connections to FutuOpenD.

        Raises ConnectionError if FutuOpenD is not reachable.
        """
        try:
            self._quote_ctx = OpenQuoteContext(host=self._host, port=self._port)
            self._quote_ctx.start()
        except Exception as e:
            raise ConnectionError(
                f"无法连接 FutuOpenD ({self._host}:{self._port}): {e}"
            ) from e

    def disconnect(self):
        """Close all connections."""
        if self._quote_ctx is not None:
            self._quote_ctx.stop()
            self._quote_ctx = None
        for ctx in self._trade_ctxs.values():
            ctx.close()
        self._trade_ctxs.clear()
        self._acc_ids.clear()

    def __del__(self):
        try:
            self.disconnect()
        except Exception:
            pass

    def _get_trade_ctx(self, symbol: str):
        """Get or create a trade context for the symbol's market.

        Returns None if connection fails (FutuOpenD not running).
        """
        market = _to_market(symbol)
        if market not in self._trade_ctxs:
            try:
                ctx = OpenSecTradeContext(
                    host=self._host,
                    port=self._port,
                    filter_trdmarket=market,
                )
                self._resolve_acc_id(ctx, market)
                self._trade_ctxs[market] = ctx
            except Exception as e:
                logger.warning("_get_trade_ctx 失败 [%s] market=%s: %s", symbol, market, e)
                return None
        return self._trade_ctxs[market]

    def _resolve_acc_id(self, ctx, market: int) -> None:
        """Resolve acc_id for the configured sim_acc_type.

        Calls get_acc_list(), filters for SIMULATE + sim_acc_type match,
        and stores the result for this market.
        Raises RuntimeError if no matching SIMULATE account found —
        we NEVER fall back to a real account.
        """
        if market in self._acc_ids:
            return
        try:
            ret, data = ctx.get_acc_list()
            if ret == 0 and not data.empty:
                mask = (data["trd_env"] == TrdEnv.SIMULATE) & (data["sim_acc_type"] == self._sim_acc_type)
                if mask.any():
                    self._acc_ids[market] = int(data[mask]["acc_id"].values[0])
                    return
                logger.warning("账户列表: %d 个账户, 无匹配 SIMULATE+%s", len(data), self._sim_acc_type)
        except Exception as e:
            logger.error("get_acc_list 失败: %s", e)
            raise RuntimeError(
                f"无法获取模拟账户列表 (FutuOpenD 是否已启动？): {e}"
            ) from e
        raise RuntimeError(
            f"未找到模拟账户 (sim_acc_type={self._sim_acc_type})，"
            f"请确认 FutuOpenD 已启动模拟盘功能"
        )

    def _acc_id_for(self, market: int) -> int:
        """Return the simulated account ID resolved for a trade market."""
        try:
            return self._acc_ids[market]
        except KeyError as exc:
            raise ConnectionError(
                f"Futu simulated account ID unavailable for market {market}"
            ) from exc

    # ------------------------------------------------------------------
    # Broker identity
    # ------------------------------------------------------------------

    @property
    def name(self) -> str:
        return "futu"

    # ------------------------------------------------------------------
    # Account
    # ------------------------------------------------------------------

    @property
    def trading_accounts(self):
        return {str(m): self._acc_id_for(m) for m in self._trade_ctxs}

    def warmup(self, symbols: List[str]) -> bool:
        """Pre-create trade contexts for the markets of given symbols.

        Call before get_account()/get_positions() to ensure trade contexts exist.
        Returns True only when every requested market context is available.
        """
        market_symbols = {}
        for symbol in symbols:
            market_symbols.setdefault(_to_market(symbol), symbol)
        if not market_symbols:
            return False

        failed_markets = [
            market for market, symbol in market_symbols.items()
            if self._get_trade_ctx(symbol) is None
        ]
        if failed_markets:
            logger.error("Futu warmup failed for markets: %s", failed_markets)
            return False
        return True

    @staticmethod
    def quote_currency(symbol: str) -> str:
        return _MARKET_CURRENCY[_to_market(symbol)]

    def get_account(self) -> Account:
        """Query account info from Futu — aggregates across all markets."""
        if not self._trade_ctxs:
            raise ConnectionError("FutuBroker has no trade contexts; warmup failed or was skipped")

        contexts = list(self._trade_ctxs.items())
        # The SDK defaults to HKD, including for a US account. Single-market
        # sessions use the quote currency. For a consolidated account snapshot
        # ask the broker for USD and verify every response before aggregation.
        currency = _MARKET_CURRENCY[contexts[0][0]] if len(contexts) == 1 else Currency.USD
        equity_parts = []
        cash_parts = []
        frozen = 0.0
        cash_by_id = {}

        for market, ctx in contexts:
            if ctx is None:
                raise ConnectionError(f"Futu trade context missing for market {market}")
            account_id = self._acc_id_for(market)
            if account_id in cash_by_id:
                continue
            try:
                ret, data = ctx.accinfo_query(
                    trd_env=TrdEnv.SIMULATE, acc_id=account_id, currency=currency,
                )
            except Exception as exc:
                logger.warning("Futu account query failed for market %s: %s", market, exc)
                raise ConnectionError(
                    f"Futu account query failed for market {market}"
                ) from exc
            if ret != 0 or data is None or data.empty:
                raise ConnectionError(
                    f"Futu account snapshot unavailable for market {market}: {data}"
                )
            if len(data) != 1 or str(data.iloc[0].get("currency")) != currency:
                raise ConnectionError(f"Futu account snapshot requires one {currency} row for market {market}")
            row = data.iloc[0]
            try:
                equity, cash, margin = (float(row[key]) for key in ("total_assets", "cash", "frozen_cash"))
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                raise ConnectionError(f"Incomplete Futu account balances for market {market}") from exc
            if not all(map(isfinite, (equity, cash, margin))):
                raise ConnectionError(f"Invalid Futu account balances for market {market}")
            equity_parts.append(equity)
            cash_by_id[account_id] = cash
            cash_parts.append(cash)
            frozen += margin

        total_equity = sum(equity_parts)
        available_cash = sum(cash_parts)
        total_pnl = total_equity - self._initial_cash

        return Account(
            total_equity=total_equity,
            available_cash=available_cash,
            frozen_margin=frozen,
            total_pnl=total_pnl,
            currency=currency,
            funding={_MARKET_CURRENCY[m]: (self._acc_id_for(m), cash_by_id[self._acc_id_for(m)])
                     for m, _ in contexts},
        )

    # ------------------------------------------------------------------
    # Positions
    # ------------------------------------------------------------------

    def get_positions(self) -> List[Position]:
        """Query current positions from Futu."""
        if not self._trade_ctxs:
            raise ConnectionError("FutuBroker has no trade contexts; warmup failed or was skipped")

        results = []
        for market, ctx in list(self._trade_ctxs.items()):
            if ctx is None:
                raise ConnectionError(f"Futu trade context missing for market {market}")
            try:
                ret, data = ctx.position_list_query(
                    refresh_cache=True,
                    currency=_MARKET_CURRENCY[market],
                    trd_env=TrdEnv.SIMULATE,
                    acc_id=self._acc_id_for(market),
                )
            except Exception as exc:
                logger.warning("Futu positions query failed for market %s: %s", market, exc)
                raise ConnectionError(
                    f"Futu positions query failed for market {market}"
                ) from exc
            if ret != 0 or data is None:
                raise ConnectionError(
                    f"Futu positions snapshot unavailable for market {market}: {data}"
                )
            for _, row in data.iterrows():
                futu_sym = row.get("code", "")
                sym = _from_futu_symbol(futu_sym)
                raw_qty = row.get("qty")
                try:
                    qty = int(raw_qty)
                    if isinstance(raw_qty, bool) or qty != raw_qty:
                        raise ValueError
                except (TypeError, ValueError, OverflowError) as exc:
                    raise ConnectionError(f"Invalid position quantity for {futu_sym}") from exc
                if qty == 0:
                    continue
                avg_price = float(row.get("cost_price", 0))
                last = self.last_prices.get(sym, avg_price)
                mv = qty * last
                upnl = (last - avg_price) * qty
                results.append(Position(
                    symbol=sym,
                    quantity=qty,
                    avg_price=avg_price,
                    market_value=mv,
                    currency=str(row.get("currency", _MARKET_CURRENCY[market])),
                    unrealized_pnl=upnl,
                ))
        return results

    # ------------------------------------------------------------------
    # Orders
    # ------------------------------------------------------------------

    @staticmethod
    def matches_order_symbol(symbol: str, order: Order) -> bool:
        # Some display symbols omit market prefixes. Use the original code
        # when matching a query against the submitted symbol after restart.
        code = order.broker_data.get("code")
        return _to_futu_symbol(symbol) == code if code else symbol == order.symbol

    def _fill_time(self, ctx, market, row, order):
        if not order.filled_qty:
            return ""
        stamp = order.updated_at
        # A terminal cancellation can be much later than the last partial fill.
        if order.status == OrderStatus.CANCELLED:
            try:
                ret, deals = ctx.history_deal_list_query(
                    code=row["code"], trd_env=TrdEnv.SIMULATE, acc_id=self._acc_id_for(market),
                )
                if ret == 0:
                    matches = deals[deals["order_id"].astype(str) == order.order_id]
                    if not matches.empty:
                        stamp = str(matches["create_time"].max())
            except Exception:
                logger.warning("成交时间查询失败，使用委托更新时间: %s", order.order_id)
        if not stamp:
            return ""
        try:
            when = datetime.fromisoformat(stamp)
        except ValueError:
            return ""
        if not when.tzinfo:
            zone = "America/New_York" if market == TrdMarket.US else "Asia/Shanghai"
            when = when.replace(tzinfo=ZoneInfo(zone))
        return when.isoformat()

    def submit_order(self, order: Order) -> Order:
        """Submit an order to Futu. Returns updated Order."""
        futu_sym = _to_futu_symbol(order.symbol)
        ctx = self._get_trade_ctx(order.symbol)
        if ctx is None:
            order.status = OrderStatus.REJECTED
            order.broker_data = {"error": "FutuOpenD not connected"}
            return order

        try:
            ret, data = ctx.place_order(
                price=order.price or 0.0,
                qty=order.quantity,
                code=futu_sym,
                trd_side=_to_futu_side(order.side),
                order_type=_to_futu_order_type(order.order_type),
                trd_env=TrdEnv.SIMULATE,
                acc_id=self._acc_id_for(_to_market(order.symbol)),
            )
            if ret == 0 and len(data) == 1:
                row = data.iloc[0]
                if (row.get("code") != futu_sym or row.get("qty") != order.quantity
                        or row.get("trd_side") != _to_futu_side(order.side)
                        or data["order_id"].isna().any() or not str(row["order_id"]).strip()):
                    raise ValueError("委托回执与提交内容不符")
                order.order_id = str(row["order_id"])
                order.status = _from_futu_status(row.get("order_status", FutuOrderStatus.SUBMITTED))
                order.filled_qty = int(row.get("dealt_qty", 0))
                order.avg_fill_price = float(row.get("dealt_avg_price", 0))
                order.updated_at = str(row.get("updated_time") or "")
                order.broker_data = row.to_dict()
                order.filled_at = self._fill_time(ctx, _to_market(order.symbol), row, order)
            else:
                # A gateway timeout can also arrive as an SDK error return.
                order.status = OrderStatus.PENDING
                order.broker_data = {"error": str(data)}
        except Exception as e:
            # The gateway may have accepted the order before losing the reply.
            order.status = OrderStatus.PENDING
            order.broker_data = {"error": str(e)}

        return order

    def _order_contexts(self, symbol):
        if symbol is None:
            return list(self._trade_ctxs.items())
        market = _to_market(symbol)
        return [(market, self._trade_ctxs.get(market))]

    def cancel_order(self, order_id: str, *, symbol=None) -> bool:
        """Cancel a pending order."""
        for market, ctx in self._order_contexts(symbol):
            if ctx is None:
                continue
            try:
                ret, data = ctx.modify_order(
                    modify_order_op=ModifyOrderOp.CANCEL, qty=0, price=0,
                    order_id=order_id,
                    trd_env=TrdEnv.SIMULATE,
                    acc_id=self._acc_id_for(market),
                )
                if ret == 0:
                    return True
            except Exception:
                continue
        return False

    def get_order(self, order_id: str, *, symbol=None) -> Optional[Order]:
        """Query order status from Futu."""
        for market, ctx in self._order_contexts(symbol):
            if ctx is None:
                continue
            try:
                ret, data = ctx.order_list_query(
                    order_id=order_id,
                    refresh_cache=True,
                    trd_env=TrdEnv.SIMULATE,
                    acc_id=self._acc_id_for(market),
                )
                if ret == 0 and data.empty:
                    ret, data = ctx.history_order_list_query(
                        trd_env=TrdEnv.SIMULATE, acc_id=self._acc_id_for(market),
                    )
                if ret == 0 and not data.empty:
                    matches = data[data["order_id"].astype(str) == order_id]
                    if len(matches) != 1:
                        continue
                    row = matches.iloc[0]
                    if row.get("trd_side") not in (TrdSide.BUY, TrdSide.SELL):
                        continue
                    futu_sym = row.get("code", "")
                    sym = _from_futu_symbol(futu_sym)
                    order = Order(
                        symbol=sym,
                        side=_from_futu_side(row["trd_side"]),
                        order_type=OrderType.MARKET,
                        quantity=int(row.get("qty", 0)),
                        order_id=order_id,
                        status=_from_futu_status(row.get("order_status", FutuOrderStatus.SUBMITTED)),
                        filled_qty=int(row.get("dealt_qty", 0)),
                        avg_fill_price=float(row.get("dealt_avg_price", 0)),
                        updated_at=str(row.get("updated_time") or ""),
                        broker_data=row.to_dict(),
                    )
                    order.filled_at = self._fill_time(ctx, market, row, order)
                    return order
            except Exception:
                continue
        return None

    # ------------------------------------------------------------------
    # Market data
    # ------------------------------------------------------------------

    def refresh_prices(self, symbols: List[str]) -> Dict[str, float]:
        """Refresh requested quotes without exposing stale values on failure."""
        requested = {}
        stale_keys = set()
        for symbol in symbols:
            futu_symbol = _to_futu_symbol(symbol)
            requested.setdefault(futu_symbol, symbol.strip().upper())
            stale_keys.add(symbol.strip().upper())
            stale_keys.add(_from_futu_symbol(futu_symbol))
        for key in stale_keys:
            self.last_prices.pop(key, None)
        if not requested:
            return self.last_prices

        if self._quote_ctx is None:
            self.connect()
        if self._quote_ctx is None:
            return self.last_prices

        futu_symbols = list(requested)
        try:
            ret, data = self._quote_ctx.get_market_snapshot(futu_symbols)
            if ret != 0 or data is None or data.empty:
                logger.warning("Futu quote snapshot unavailable (ret=%s): %s", ret, data)
                return self.last_prices
            for _, row in data.iterrows():
                futu_sym = row.get("code", "")
                sym = _from_futu_symbol(futu_sym)
                price = float(row.get("last_price", 0))
                if price > 0:
                    self.last_prices[sym] = price
        except Exception as exc:
            logger.warning("Futu quote snapshot failed: %s", exc)
        return self.last_prices

    def get_historical_kline(self, symbol: str, start: str, end: str):
        """Fetch daily OHLCV kline from FutuOpenD. Returns empty DataFrame on failure."""
        import pandas as pd
        from futu import KLType, AuType

        if self._quote_ctx is None:
            self.connect()
        if self._quote_ctx is None:
            logger.warning("FutuOpenD not connected — cannot fetch kline")
            return pd.DataFrame()

        code = _to_futu_symbol(symbol)
        try:
            ret, data, _ = self._quote_ctx.request_history_kline(
                code, start=start, end=end,
                ktype=KLType.K_DAY, autype=AuType.QFQ, max_count=2000,
            )
            if ret == 0 and not data.empty:
                df = pd.DataFrame({
                    "date": pd.to_datetime(data["time_key"]),
                    "Open": data["open"], "High": data["high"],
                    "Low": data["low"], "Close": data["close"],
                    "Volume": data["volume"],
                }).set_index("date").sort_index()
                return df
        except Exception:
            logger.warning("Futu kline fetch failed for %s", symbol)
        return pd.DataFrame()
