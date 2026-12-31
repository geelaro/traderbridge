"""OrderManager — order generation, submission, logging, slippage tracking."""

import json
import time
from dataclasses import replace
from math import isfinite
from typing import Dict, List
from uuid import uuid4

from broker import Order, OrderSide, OrderStatus, OrderType
from data.asset_catalog import indicator_only
from live.account_scope import PendingOrders, broker_scope
from live.kill_switch import KillSwitch
from utils import get_logger

logger = get_logger("live")
TERMINAL = (OrderStatus.FILLED, OrderStatus.REJECTED, OrderStatus.CANCELLED)


class EntryPaused(RuntimeError):
    """A manual stop was committed before this entry was reserved."""


class _InvalidReport(RuntimeError):
    """An unverified report must never release the pending slot."""


def _validated_report(order: Order, symbol: str, previous: int) -> Order:
    qty = order.filled_qty
    try:
        if (not isinstance(order.status, OrderStatus) or not previous <= qty <= order.quantity
                or qty != int(qty) or (qty and not (isfinite(order.avg_fill_price) and order.avg_fill_price > 0))
                or (order.status == OrderStatus.FILLED) != (qty == order.quantity)
                or (order.status == OrderStatus.PARTIAL and not qty)
                or (order.status == OrderStatus.REJECTED and qty)):
            raise _InvalidReport("委托成交状态、累计数量或均价异常")
    except (TypeError, ValueError, OverflowError) as exc:
        raise _InvalidReport("委托成交数据无效") from exc
    # Some brokers expose cancellation-in-progress as SUBMITTED with fills.
    status = OrderStatus.PARTIAL if qty and order.status not in TERMINAL else order.status
    return replace(order, symbol=symbol, status=status)


class OrderManager:
    """Encapsulates all order-related logic previously embedded in LiveTrader.

    Parameters
    ----------
    broker : Broker
        Broker adapter for order submission and querying.
    cache : CacheManager
        SQLite cache manager for audit trail.
    execution_model : ExecutionModel
        Order execution config (timing, style, timeouts).
    notifier : Notifier
        Alert/notification sender.
    gate : SignalGate
        Signal gating for regime/risk filtering.
    risk_ctrl : RiskController
        Risk controller for position sizing and risk checks.
    dry_run : bool
        If True, orders are simulated rather than submitted.
    """

    def __init__(self, broker, cache, execution_model, notifier, gate, risk_ctrl, dry_run=False):
        self.broker = broker
        self.cache = cache
        self.execution_model = execution_model
        self.notifier = notifier
        self.gate = gate
        self.risk_ctrl = risk_ctrl
        self.dry_run = dry_run
        self._generation = None

    def generate_orders(
        self, signals: List[dict], positions: Dict[str, any], account
    ) -> List[Order]:
        """Generate long entries and position closes; short entries are research-only.

        Four-way signal/position matrix:

        ======= ============ ==========================
        Signal   Position      Action
        ======= ============ ==========================
         1       flat          BUY → open long
         1       short (<0)    BUY → cover short
        -1       flat          blocked (short research only)
        -1       long (>0)     SELL → close long
        ======= ============ ==========================

        Close orders (SELL for long exit / BUY for short cover) are
        generated first. Long openings are then allocated from cash.
        """
        orders = []

        symbol_signals: Dict[str, dict] = {}
        for s in signals:
            sym = s["symbol"]
            if indicator_only(sym):
                continue
            if sym not in symbol_signals:
                symbol_signals[sym] = s
            if s["signal"] != 0 and symbol_signals[sym]["signal"] == 0:
                symbol_signals[sym] = s

        # ---- Phase 1: close orders (do these first) -------------------------
        for sym, sig in symbol_signals.items():
            pos = positions.get(sym)
            if pos is None:
                continue
            qty = abs(pos.quantity) if hasattr(pos, 'quantity') else 0
            if qty <= 0:
                continue

            is_long = getattr(pos, 'quantity', 0) > 0
            is_short = getattr(pos, 'quantity', 0) < 0

            # Signal=-1 and long position → SELL to close
            if sig["signal"] == -1 and is_long:
                ok, reason = self.gate.allow_sell(sig)
                if not ok:
                    print(f"  ! {sym} {reason}，跳过")
                    self.cache.log_ops("gate_reject", symbol=sym, detail=reason, level="WARN")
                    continue
                plan = self.execution_model.make_plan(
                    symbol=sym, side=OrderSide.SELL,
                    quantity=qty, created_index=0,
                    reason=sig.get("strategy", "signal"),
                )
                orders.append(self.execution_model.to_broker_order(plan))

            # Signal=1 and short position → BUY to cover
            elif sig["signal"] == 1 and is_short:
                plan = self.execution_model.make_plan(
                    symbol=sym, side=OrderSide.BUY,
                    quantity=qty, created_index=0,
                    reason=sig.get("strategy", "cover"),
                )
                orders.append(self.execution_model.to_broker_order(plan))

        # ---- Phase 2: collect long entry candidates ----------------------------
        candidates_long = []
        for sym, sig in symbol_signals.items():
            if sig.get("orphan"):
                continue
            pos = positions.get(sym)
            has_position = pos is not None and abs(getattr(pos, 'quantity', 0)) > 0

            if sig["signal"] == 1 and not has_position:
                ok, reason = self.gate.allow_buy(sig, positions, None)
                if not ok:
                    print(f"  ! {sym} {reason}，跳过")
                    self.cache.log_ops("gate_reject", symbol=sym, detail=reason, level="WARN")
                    continue
                candidates_long.append((sym, sig))

            elif sig["signal"] == -1 and not has_position:
                # Short research signals must never open a broker position.
                # In particular, a long-only exit signal is not a short entry.
                self.cache.log_ops(
                    "gate_reject", symbol=sym,
                    detail="SHORT_ENTRY_RESEARCH_ONLY", level="INFO",
                )
                continue

        # ---- Phase 3: batch equal-risk allocation for all open orders --------
        total_candidates = len(candidates_long)
        if total_candidates > 0:
            avail = getattr(account, "available_cash", account.total_equity)
            capital_per = avail / total_candidates
            reserved = 0.0
            reserved_by_id = {}

            for sym, sig in candidates_long:
                capital = capital_per
                funding = getattr(account, "funding", {})
                if funding:
                    source = funding.get(sig.get("_currency"))
                    if source is None:
                        self.cache.log_ops("gate_reject", symbol=sym, detail="UNKNOWN_FUNDING", level="WARN")
                        continue
                    account_id, cash = source
                    capital = min(capital, cash - reserved_by_id.get(account_id, 0))
                raw_qty = self.risk_ctrl.calc_position_size(
                    capital=capital, price=sig.get("price", 0),
                    atr=sig.get("atr", 0), last_price=sig.get("price", 0),
                    total_equity=account.total_equity,
                )
                if raw_qty <= 0:
                    print(f"  ! {sym} 买入信号仓位为0，跳过")
                    continue
                qty = self.gate.vol_scaled_qty(raw_qty)
                ok, reason = self.gate.allow_buy(dict(sig, _qty=qty), positions, account,
                                                 reserved_value=reserved)
                if not ok:
                    self.cache.log_ops("gate_reject", symbol=sym, detail=reason, level="WARN")
                    continue
                if self.risk_ctrl.passes_risk(sig, qty, account):
                    plan = self.execution_model.make_plan(
                        symbol=sym, side=OrderSide.BUY,
                        quantity=qty, created_index=0,
                    )
                    orders.append(self.execution_model.to_broker_order(plan))
                    reserved += qty * sig["price"]
                    if funding:
                        reserved_by_id[account_id] = reserved_by_id.get(account_id, 0) + qty * sig["price"]
                else:
                    print(f"  ! {sym} 风控未通过，跳过")

        return orders

    @property
    def store(self):
        scope = broker_scope(self.broker)
        if scope is None:
            if isinstance(getattr(self.broker, "trading_accounts", None), dict):
                raise RuntimeError("券商账户尚未初始化，禁止提交与对账")
            return PendingOrders(self.cache, self.broker.name)
        if scope != self.risk_ctrl.scope:
            raise RuntimeError("券商账户发生变化，请重新初始化风控")
        return PendingOrders(self.cache, self.broker.name, portfolio=scope.name, members=scope.members)

    def begin_snapshot(self):
        """Capture the decision version before querying broker positions."""
        store = self.store
        with self.cache.write_transaction():
            if store.pending():
                raise EntryPaused("已有未决委托，等待下一轮对账")
            self._generation = store.generation()
            if store.member_keys:
                self.risk_ctrl.restore_state()

    def verify_positions(self, positions):
        store = self.store
        with self.cache.write_transaction():
            if store.generation() != self._generation or store.pending():
                return "委托已变化，需重新读取券商持仓"
            raw = self.cache.load_risk_state(store.check_key)
            if raw:
                symbol, expected = json.loads(raw)
                actual = getattr(positions.get(symbol), "quantity", 0)
                if expected != actual:
                    return f"{symbol} 成交后应持有 {expected} 股，券商返回 {actual} 股"
                store.confirm()
        return ""

    def _reserve(self, order, pending, qty, price, status, *, opening=False, before=None):
        with self.cache.write_transaction():
            # Serialize entry admission with KillSwitch._set_active. A report
            # for an existing order must still be recorded while paused.
            if opening and KillSwitch.read_state(self.cache)["active"]:
                raise EntryPaused("手动暂停已生效，停止开仓")
            store = self.store
            if store.pending():
                raise RuntimeError("未决委托尚未核实，禁止重复提交")
            if self.cache.load_risk_state(store.check_key):
                raise EntryPaused("成交后持仓尚未核实")
            generation = store.generation()
            if self._generation is not None and generation != self._generation:
                raise EntryPaused("已有更新的委托，放弃旧持仓生成的订单")
            updated = dict.fromkeys(generation, pending)
            self.cache.save_risk_state_many(updated)
            if before is not None:
                self._position_after_fill()  # Require reconciliation capability before broker I/O.
                self.cache.save_risk_state(store.before_key, str(before))
            store.insert(pending, order.symbol, order.side.value, qty, price, status.value, order.created_at)
            store.reserve(pending, order.quantity)
        if self._generation is not None:
            self._generation = updated

    def submit_and_wait(self, order: Order, *, position_qty: int = 0) -> Order:
        if indicator_only(order.symbol):
            raise ValueError("仅用作市场指标，禁止提交订单")
        # Brokers may mutate the input. Persist the request before network I/O.
        intent = "intent:" + uuid4().hex
        opening = order.side == OrderSide.BUY and order.quantity > -position_qty
        before = None
        if self.store.member_keys:
            before = int(position_qty)
            if before != position_qty:
                raise ValueError("持仓股数必须为整数")
        self._reserve(order, intent, order.quantity, order.price, OrderStatus.PENDING,
                      opening=opening, before=before)
        result = self.broker.submit_order(order)
        pending = result.order_id or intent
        if result.order_id:
            # Retain a verified broker ID even if booking the fill later fails.
            with self.cache.write_transaction():
                rowid, symbol, previous = self._match(intent, result)
                if (not result.order_id.strip() or result.order_id.startswith("intent:")
                        or self.store.active_rows(result.order_id)):
                    raise _InvalidReport("券商委托编号无效或重复")
                status, qty, price = OrderStatus.SUBMITTED, result.quantity, result.price
                if result.status not in TERMINAL:
                    result = _validated_report(result, symbol, previous)
                    if result.status == OrderStatus.PARTIAL:
                        status, qty, price = result.status, result.filled_qty, result.avg_fill_price
                store = self.store
                store.acknowledge(rowid, result.order_id, status.value, qty, price)
                self.cache.save_risk_state(store.pending_key, result.order_id)
        elif result.status not in TERMINAL:
            logger.warning("未收到委托编号，暂停提交，请人工核对: %s %s", order.symbol, intent)
            return result

        if result.status in TERMINAL:
            return self._record_result(pending, result)
        return self._wait(pending, order, result)

    def _wait(self, pending, order, result):
        deadline = time.monotonic() + self.execution_model.timeout_seconds(order)
        while (remaining := deadline - time.monotonic()) > 0:
            time.sleep(min(3, remaining))
            updated = self._query(pending)
            if updated is not None:
                result = self._record_result(pending, updated)
                if result.status in TERMINAL:
                    return result
            if remaining <= 3:
                break

        # A cancellation acknowledgement is not a final execution report.
        if self.store.pending() != pending:
            raise _InvalidReport("未决委托已变化，停止撤单")
        try:
            accepted = self.broker.cancel_order(pending, **self._route(pending))
        except Exception:
            logger.warning("撤单请求异常: %s", pending, exc_info=True)
            accepted = False
        final = self._query(pending)
        if final is not None:
            result = self._record_result(pending, final)
            if result.status in TERMINAL:
                return result
        logger.warning("撤单终态待核实: %s %s accepted=%s", order.symbol, pending, accepted)
        return result

    def _route(self, order_id):
        store = self.store
        if not store.member_keys:
            return {}
        rows = store.active_rows(order_id)
        if len(rows) != 1:
            raise _InvalidReport("无法确定未决委托的账户和市场")
        return {"symbol": rows[0][1]}

    def _query(self, order_id):
        try:
            return self.broker.get_order(order_id, **self._route(order_id))
        except Exception:
            logger.warning("委托状态查询失败: %s", order_id, exc_info=True)
            return None

    def _match(self, pending, order):
        """Validate against the original request inside the writer transaction."""
        store = self.store
        if store.pending() != pending:
            raise _InvalidReport("未决委托已变化，请重新核对")
        rows = store.active_rows(pending)
        if len(rows) != 1:
            raise _InvalidReport("未决委托日志缺失或重复")
        rowid, symbol, side, status, qty = rows[0]
        requested = self.cache.load_risk_state(store.quantity_key)
        # Older installations only retained the request size before partial fills.
        previous = qty if status == OrderStatus.PARTIAL else 0
        expected = int(requested) if requested else (qty if status != OrderStatus.PARTIAL else 0)
        match = getattr(self.broker, "matches_order_symbol", None)
        same_symbol = match(symbol, order) if match else symbol == order.symbol
        if (same_symbol is not True or side != order.side or not isinstance(order.quantity, int)
                or order.quantity <= 0 or (expected and order.quantity != expected)):
            raise _InvalidReport("委托标的、方向或数量不符")
        return rowid, symbol, previous

    @staticmethod
    def _position_after_fill():
        try:
            import pios_core
            if pios_core.API_VERSION == 1 and callable(pios_core.position_after_fill):
                return pios_core.position_after_fill
        except (ImportError, AttributeError, OSError):
            pass
        raise RuntimeError("成交对账需要 pios_core 0.29.0 或更新版本")

    def _record_result(self, pending, order, *, account=None):
        if order.order_id != pending and not (pending.startswith("intent:") and not order.order_id):
            raise _InvalidReport("委托编号不符")
        try:
            with self.cache.write_transaction():
                rowid, symbol, previous = self._match(pending, order)
                order = _validated_report(order, symbol, previous)
                if order.status not in TERMINAL and order.filled_qty == previous:
                    return order
                self.store.update(rowid, order.status.value, order.filled_qty, order.avg_fill_price)
                if order.status in TERMINAL:
                    if order.filled_qty:
                        if account is not None:
                            self.risk_ctrl.init_risk(account)
                        self.risk_ctrl.on_trade_filled(order)
                    store = self.store
                    before = self.cache.load_risk_state(store.before_key)
                    check = None
                    if before and order.filled_qty:
                        expected = self._position_after_fill()(int(before), order.side.value, order.filled_qty)
                        check = (order.symbol, expected)
                    store.clear(check)
                return order
        except _InvalidReport:
            raise
        except Exception:
            # Match in-memory risk counters and entry prices to the rollback.
            self.risk_ctrl.restore_state()
            raise

    def reconcile(self) -> bool:
        """Do not duplicate an unresolved order on the next tick or restart."""
        try:
            order_id = self.store.pending()
        except RuntimeError as exc:
            logger.warning("暂停委托恢复: %s", exc)
            return False
        if not order_id:
            return True
        if order_id.startswith("intent:"):
            logger.warning("委托回执未知，请人工核对券商记录: %s", order_id)
            return False
        order = self._query(order_id)
        if order is not None:
            account = self.broker.get_account() if order.status in TERMINAL and order.filled_qty else None
            try:
                self._record_result(order_id, order, account=account)
            except _InvalidReport as exc:
                logger.warning("未决委托回报异常: %s %s", order_id, exc)
                return False
            if order.status in TERMINAL:
                return True
        logger.warning("等待券商确认未决订单: %s", order_id)
        return False

    def record_slippage(self, order: Order, signal_price: float):
        if signal_price <= 0 or order.avg_fill_price <= 0:
            return
        slippage = (order.avg_fill_price - signal_price) / signal_price
        self.cache.log_ops("slippage", symbol=order.symbol,
                           detail=f"{slippage*100:+.2f}%", value=slippage*100)
        with self.cache.write_transaction():
            self.store.slippage(order.order_id, order.symbol, order.side.value, signal_price,
                                order.avg_fill_price, round(slippage * 100, 4), order.created_at)

    def log_order(self, order: Order):
        if order.status not in TERMINAL:
            if not order.order_id:
                raise ValueError("未决委托缺少编号")
            self._reserve(order, order.order_id, order.filled_qty, order.avg_fill_price, order.status)
            return
        with self.cache.write_transaction():
            self.store.insert(order.order_id, order.symbol, order.side.value, order.filled_qty,
                              order.avg_fill_price, order.status.value, order.created_at)

    @staticmethod
    def print_order(order: Order):
        print(f"  [DRY-RUN] {order.side.value} {order.symbol} "
              f"{order.quantity}股 "
              f"{'MARKET' if order.order_type == OrderType.MARKET else f'@ ${order.price:.2f}'}")
