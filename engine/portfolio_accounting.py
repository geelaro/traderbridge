"""Cash and round-trip bookkeeping for the historical portfolio simulator."""
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import pandas as pd

from engine.execution import ExecutionResult


@dataclass
class PortfolioTrade:
    """A single round-trip trade recorded during portfolio backtest."""

    symbol: str
    entry_time: pd.Timestamp
    exit_time: Optional[pd.Timestamp] = None
    qty: int = 0
    entry_price: float = 0.0
    exit_price: Optional[float] = None
    pnl: Optional[float] = None
    pnl_pct: Optional[float] = None
    reason: str = ""
    hold_days: Optional[int] = None
    direction: str = "LONG"


@dataclass
class _Exits:
    quantity: int = 0
    notional: float = 0.0
    basis: float = 0.0
    pnl: float = 0.0


@dataclass
class PortfolioState:
    """Mutable state threaded through the portfolio backtest loop.

    Replaces the previous pattern where ``cash`` was a local variable in
    ``run()`` that every helper had to return-and-rebind. Helpers mutate
    ``state.cash`` directly, which removes a class of "forgot to update cash"
    bugs and makes the data-flow obvious.
    """

    cash: float
    leg_state: dict = field(default_factory=dict)  # int → LegState
    trades: List["PortfolioTrade"] = field(default_factory=list)
    open_trade_idx: dict = field(default_factory=dict)  # leg_index → trades index
    equity_history: List[Tuple[pd.Timestamp, float]] = field(default_factory=list)
    daily_new_count: int = 0
    prev_date: Optional[pd.Timestamp] = None
    _exits: dict[int, _Exits] = field(default_factory=dict, init=False, repr=False)

    def enter(self, st, fill: ExecutionResult, leg_index: int, *, short: bool,
              commission_rate: float, spendable_cash: float) -> bool:
        """Book an opening fill or add to the same pending entry."""
        qty = fill.filled_qty
        cost = fill.gross_value + fill.commission
        if qty <= 0 or (not short and cost > spendable_cash):
            return False

        self.cash += fill.gross_value * (1 - commission_rate) if short else -cost
        if not short:
            st["capital_allocated"] += cost
        old = abs(st["position"])
        st["position"] += -qty if short else qty
        st["highest"] = max(st.get("highest", 0), fill.fill_price)
        st["lowest"] = min(st.get("lowest", float("inf")), fill.fill_price)
        if old:
            st["entry_price"] = (st["entry_price"] * old + fill.fill_price * qty) / (old + qty)
            if leg_index in self.open_trade_idx:
                trade = self.trades[self.open_trade_idx[leg_index]]
                trade.qty = old + qty
                trade.entry_price = st["entry_price"]
        else:
            st["entry_price"] = fill.fill_price
            st["entry_date"] = fill.date
            self.open_trade_idx[leg_index] = len(self.trades)
            self.trades.append(PortfolioTrade(
                symbol=st["leg"].symbol, entry_time=fill.date, qty=qty,
                entry_price=fill.fill_price, direction="SHORT" if short else "LONG",
            ))
        return True

    def reduce(self, st, leg_index: int, date: pd.Timestamp, price: float, qty: int,
               commission_rate: float, reason: str) -> None:
        """Settle one exit fill. Publish the whole round trip only when flat."""
        held = abs(st["position"])
        qty = min(qty, held)
        if qty <= 0:
            return
        short = st["position"] < 0
        if short:
            basis = st["entry_price"] * qty
            cost = price * qty * (1 + commission_rate)
            self.cash -= cost
            pnl = basis * (1 - commission_rate) - cost
            st["position"] += qty
        else:
            basis = st["capital_allocated"]
            if qty < held:
                basis = basis / held * qty
            proceeds = price * qty * (1 - commission_rate)
            self.cash += proceeds
            pnl = proceeds - basis
            st["position"] -= qty
            st["capital_allocated"] -= basis

        if leg_index in self.open_trade_idx:
            exits = self._exits.setdefault(leg_index, _Exits())
            exits.quantity += qty
            exits.notional += price * qty
            exits.basis += basis
            exits.pnl += pnl
            if not st["position"]:
                trade = self.trades[self.open_trade_idx.pop(leg_index)]
                trade.exit_time = date
                trade.exit_price = price if exits.quantity == qty else exits.notional / exits.quantity
                trade.pnl = exits.pnl
                trade.pnl_pct = exits.pnl / exits.basis * 100 if exits.basis > 0 else 0
                trade.reason = reason
                trade.hold_days = (date - trade.entry_time).days
                del self._exits[leg_index]

        if not st["position"]:
            st["capital_allocated"] = 0
            st["entry_price"] = 0
            st["entry_date"] = None
            st["highest"] = 0
            st["lowest"] = float("inf")
