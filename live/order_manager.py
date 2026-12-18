"""OrderManager — order generation, submission, logging, slippage tracking."""

import time
from typing import Dict, List
from uuid import uuid4

from broker import Order, OrderSide, OrderStatus, OrderType
from data.asset_catalog import indicator_only
from utils import get_logger

logger = get_logger("live")
TERMINAL = (OrderStatus.FILLED, OrderStatus.REJECTED, OrderStatus.CANCELLED)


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

            for sym, sig in candidates_long:
                raw_qty = self.risk_ctrl.calc_position_size(
                    capital=capital_per, price=sig.get("price", 0),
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
                else:
                    print(f"  ! {sym} 风控未通过，跳过")

        return orders

    def submit_and_wait(self, order: Order) -> Order:
        if indicator_only(order.symbol):
            raise ValueError("仅用作市场指标，禁止提交订单")
        # A lost acknowledgement is not proof of rejection. Reserve the slot
        # before network I/O and never hold SQLite's writer lock while polling.
        intent = "intent:" + uuid4().hex
        with self.cache.write_transaction():
            if self.cache.load_risk_state(self._pending_key):
                raise RuntimeError("未决委托尚未核实，禁止重复提交")
            self.cache.conn.execute(
                "INSERT INTO order_log VALUES (?,?,?,?,?,?,?)",
                (intent, order.symbol, order.side.value, order.quantity, order.price,
                 OrderStatus.PENDING.value, order.created_at),
            )
            self.cache.save_risk_state(self._pending_key, intent)

        result = self.broker.submit_order(order)
        if result.order_id:
            with self.cache.write_transaction():
                self.cache.conn.execute(
                    "UPDATE order_log SET order_id=?, status=? WHERE order_id=?",
                    (result.order_id, OrderStatus.SUBMITTED.value, intent),
                )
                self.cache.save_risk_state(self._pending_key, result.order_id)
        elif result.status not in TERMINAL:
            logger.warning("未收到委托编号，暂停提交，请人工核对: %s %s", order.symbol, intent)
            return result

        pending = result.order_id or intent
        if result.status not in TERMINAL:
            result = self._wait(order, result)
        self._record_result(pending, result)
        return result

    def _wait(self, order, result):
        timeout_s = self.execution_model.timeout_seconds(order)
        poll_interval = 3
        elapsed = 0

        while elapsed < timeout_s:
            time.sleep(poll_interval)
            elapsed += poll_interval
            updated = self._query(result.order_id)
            if updated is None:
                continue
            result = updated
            if result.status in TERMINAL:
                return result

        # A cancellation acknowledgement is not a final execution report.
        try:
            accepted = self.broker.cancel_order(result.order_id)
        except Exception:
            logger.warning("撤单请求异常: %s", result.order_id, exc_info=True)
            accepted = False
        final = self._query(result.order_id)
        if final is not None and final.status in TERMINAL:
            return final
        logger.warning("撤单终态待核实: %s %s accepted=%s", order.symbol, result.order_id, accepted)
        return final or result

    def _query(self, order_id):
        try:
            return self.broker.get_order(order_id)
        except Exception:
            logger.warning("委托状态查询失败: %s", order_id, exc_info=True)
            return None

    @property
    def _pending_key(self):
        return "pending_order:" + self.broker.name

    def _record_result(self, pending, order):
        try:
            with self.cache.write_transaction():
                if self.cache.load_risk_state(self._pending_key) != pending:
                    raise RuntimeError("未决委托已变化，请重新核对")
                self.cache.conn.execute(
                    "UPDATE order_log SET status=?, qty=?, price=? WHERE order_id=? AND status IN (?,?,?)",
                    (order.status.value, order.filled_qty, order.avg_fill_price, pending,
                     OrderStatus.PENDING.value, OrderStatus.SUBMITTED.value, OrderStatus.PARTIAL.value),
                )
                if order.status in TERMINAL:
                    if order.filled_qty:
                        self.risk_ctrl.on_trade_filled(order)
                    self.cache.save_risk_state(self._pending_key, "")
        except Exception:
            # Match in-memory risk counters and entry prices to the rollback.
            self.risk_ctrl.restore_state()
            raise

    def reconcile(self) -> bool:
        """Do not duplicate an unresolved order on the next tick or restart."""
        order_id = self.cache.load_risk_state(self._pending_key)
        if not order_id:
            return True
        if order_id.startswith("intent:"):
            logger.warning("委托回执未知，请人工核对券商记录: %s", order_id)
            return False
        order = self._query(order_id)
        if order is None or order.status not in TERMINAL:
            logger.warning("等待券商确认未决订单: %s", order_id)
            return False
        if order.filled_qty:
            self.risk_ctrl.init_risk(self.broker.get_account())
        self._record_result(order_id, order)
        return True

    def record_slippage(self, order: Order, signal_price: float):
        if signal_price <= 0 or order.avg_fill_price <= 0:
            return
        slippage = (order.avg_fill_price - signal_price) / signal_price
        self.cache.log_ops("slippage", symbol=order.symbol,
                           detail=f"{slippage*100:+.2f}%", value=slippage*100)
        self.cache.init_schema()
        self.cache.conn.execute(
            "INSERT INTO slippage_log VALUES (?,?,?,?,?,?,?)",
            [order.order_id, order.symbol, order.side.value,
             signal_price, order.avg_fill_price, round(slippage * 100, 4),
             order.created_at],
        )
        self.cache._commit()

    def log_order(self, order: Order):
        self.cache.init_schema()
        self.cache.conn.execute(
            "INSERT INTO order_log VALUES (?,?,?,?,?,?,?)",
            [order.order_id, order.symbol, order.side.value,
             order.filled_qty, order.avg_fill_price,
             order.status.value, order.created_at],
        )
        if order.status not in TERMINAL:
            self.cache.save_risk_state(self._pending_key, order.order_id)
        self.cache._commit()

    @staticmethod
    def print_order(order: Order):
        print(f"  [DRY-RUN] {order.side.value} {order.symbol} "
              f"{order.quantity}股 "
              f"{'MARKET' if order.order_type == OrderType.MARKET else f'@ ${order.price:.2f}'}")
