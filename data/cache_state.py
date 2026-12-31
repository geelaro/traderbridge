"""Operational state, alerts, decisions, source health and realized trades."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Callable, Optional

from .cache_base import _CacheBase


AlertUpdate = tuple[str, Optional[tuple[str, dict]]]


class StateStore(_CacheBase):
    """Risk state, entry prices, and trade PnL persistence."""

    # -- risk state ---------------------------------------------------------

    def save_risk_state(self, key: str, value: str):
        with self._lock:
            self._save_risk_state(key, value)

    def save_risk_state_many(self, values: dict[str, str]):
        """Persist related risk-state keys as one atomic write."""
        if not values:
            return
        with self._atomic_write() as db:
            db.executemany(
                "INSERT OR REPLACE INTO risk_state (key, value) VALUES (?, ?)",
                list(values.items()),
            )

    def _save_risk_state(self, key: str, value: str):
        self.init_schema()
        self.conn.execute(
            "INSERT OR REPLACE INTO risk_state (key, value) VALUES (?, ?)",
            [key, value],
        )
        self._commit()

    def load_risk_state(self, key: str) -> Optional[str]:
        with self._lock:
            self.init_schema()
            row = self.conn.execute(
                "SELECT value FROM risk_state WHERE key = ?", [key]
            ).fetchone()
        return row[0] if row else None

    def load_risk_state_many(self, keys: tuple[str, ...]) -> dict[str, str]:
        """Read related current and legacy state keys in a single statement."""
        if not keys:
            return {}
        slots = ",".join("?" for _ in keys)
        with self._lock:
            self.init_schema()
            return dict(self.conn.execute(f"SELECT key, value FROM risk_state WHERE key IN ({slots})", keys))

    # -- source health --------------------------------------------------------

    def record_source_health(self, source: str, success: bool, detail: str = "",
                             *, cooldown: bool = True) -> None:
        """Upsert today's (source, date) row — accumulate success/failure
        counts. Empty ranges count as misses but must not start a global
        cooldown or overwrite an earlier service error."""
        with self._lock:
            self.init_schema()
            today = datetime.now().strftime("%Y-%m-%d")
            fail_ts = None if success or not cooldown else datetime.now().isoformat()
            self.conn.execute(
                """INSERT INTO source_health
                       (source, date, success_count, failure_count, last_failure_ts, last_failure_detail)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(source, date) DO UPDATE SET
                       success_count = success_count + excluded.success_count,
                       failure_count = failure_count + excluded.failure_count,
                       last_failure_ts = COALESCE(excluded.last_failure_ts, last_failure_ts),
                       last_failure_detail = COALESCE(excluded.last_failure_detail, last_failure_detail)
                """,
                [
                    source, today,
                    1 if success else 0,
                    0 if success else 1,
                    fail_ts,
                    detail if fail_ts else None,
                ],
            )
            self._commit()

    def get_last_source_failure(self, source: str) -> Optional[str]:
        """Most recent failure timestamp (ISO string) for *source*, across
        all history — or None if it has never failed / has no record."""
        with self._lock:
            self.init_schema()
            row = self.conn.execute(
                """SELECT MAX(last_failure_ts) FROM source_health
                   WHERE source = ? AND last_failure_ts IS NOT NULL""",
                [source],
            ).fetchone()
        return row[0] if row and row[0] else None

    def get_source_health(self, days: int = 7) -> list:
        """Per-source success/failure counts over the last *days* days, plus
        each source's most recent failure (unbounded by the window — a
        cooldown-relevant failure from outside the window still matters)."""
        with self._lock:
            self.init_schema()
            since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
            rows = self.conn.execute(
                """WITH totals AS (
                       SELECT source, SUM(success_count) AS successes, SUM(failure_count) AS failures
                       FROM source_health WHERE date >= ? GROUP BY source
                   )
                   SELECT t.source, t.successes, t.failures, last.last_failure_ts, last.last_failure_detail
                   FROM totals t
                   LEFT JOIN source_health last ON last.rowid = (
                       SELECT rowid FROM source_health
                       WHERE source = t.source AND last_failure_ts IS NOT NULL
                       ORDER BY last_failure_ts DESC, rowid DESC LIMIT 1
                   )
                   ORDER BY t.source""",
                [since],
            ).fetchall()
        return [
            {
                "source": r[0], "success_count": r[1] or 0, "failure_count": r[2] or 0,
                "last_failure_ts": r[3], "last_failure_detail": r[4],
            }
            for r in rows
        ]

    # -- alert history ------------------------------------------------------

    def transition_alert(
        self, key: str, value: str, *, event: Optional[tuple[str, dict]] = None,
    ) -> bool:
        """Persist a simple change, returning whether the state changed."""
        changed, _ = self.update_alert(key, lambda _: (value, event))
        return changed

    def update_alert(
        self, key: str,
        decide: Callable[[Optional[str]], Optional[AlertUpdate]],
    ) -> tuple[bool, bool]:
        """Atomically update one alert. Return (state changed, event recorded).

        The pure decision can be repeated under the SQLite writer lock if a
        competing connection changed the state after the optimistic read.
        """
        previous = self.load_risk_state(key)
        update = decide(previous)
        if update is None or update[0] == previous:
            return False, False
        with self.write_transaction():
            row = self.conn.execute("SELECT value FROM risk_state WHERE key = ?", (key,)).fetchone()
            current = row[0] if row else None
            if current != previous:
                update = decide(current)
                if update is None or update[0] == current:
                    return False, False
            value, event = update
            self.conn.execute(
                "INSERT INTO risk_state (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            if event is not None:
                self.record_alert(*event)
        return True, event is not None

    def record_alert(self, alert_type: str, payload: dict,
                     ts: Optional[str] = None) -> None:
        """Append one alert event to the history log.

        Parameters
        ----------
        alert_type : str
            Caller-defined category ("risk_light" / "vix_spike" / "position_stop").
        payload : dict
            Structured detail (reasons, indicators, symbol …); JSON-encoded.
        ts : str, optional
            ISO timestamp.  Defaults to ``datetime.now().isoformat()``.
        """
        import json as _json
        if ts is None:
            ts = datetime.now().isoformat(timespec="seconds")
        with self._lock:
            self.init_schema()
            self.conn.execute(
                "INSERT INTO alert_history (ts, alert_type, payload) VALUES (?, ?, ?)",
                [ts, alert_type, _json.dumps(payload, ensure_ascii=False)],
            )
            self._commit()

    def load_alert_history(
        self,
        days: int = 30,
        alert_type: Optional[str] = None,
    ) -> list:
        """Return alerts within the last ``days`` (newest first).

        Each row is a dict ``{"ts": str, "alert_type": str, "payload": dict}``.
        Pass ``alert_type`` to restrict to one category.
        """
        where, args = self._alert_filter(days, alert_type)
        with self._lock:
            self.init_schema()
            rows = self.conn.execute(
                f"SELECT ts, alert_type, payload FROM alert_history WHERE {where} ORDER BY ts DESC, id DESC",
                args,
            ).fetchall()
        return self._decode_alerts(rows)

    @staticmethod
    def _alert_filter(days, alert_type):
        cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
        if alert_type:
            return "ts >= ? AND alert_type = ?", (cutoff, alert_type)
        return "ts >= ?", (cutoff,)

    def alert_page(self, days: int, alert_type: Optional[str], limit: int):
        """Return all day/type counts and only the requested payloads."""
        where, args = self._alert_filter(days, alert_type)
        with self._read_snapshot() as db:
            counts = db.execute(
                f"""SELECT substr(ts, 1, 10), alert_type, COUNT(*) FROM alert_history
                    WHERE {where} GROUP BY 1, 2 ORDER BY 1, 2""", args,
            ).fetchall()
            rows = db.execute(
                f"""SELECT ts, alert_type, payload FROM alert_history
                    WHERE {where} ORDER BY ts DESC, id DESC LIMIT ?""", (*args, limit),
            ).fetchall()
        return counts, self._decode_alerts(rows)

    def risk_state_with_alerts(self, keys: tuple[str, ...], types: tuple[str, ...], days: int, limit: int):
        """Read state and recent events together, with one ordered index scan per type."""
        cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
        # UNION ALL lets SQLite merge the per-type index streams and stop at LIMIT.
        branch = "SELECT ts, alert_type, payload, id FROM alert_history WHERE alert_type = ? AND ts >= ?"
        sql = " UNION ALL ".join(branch for _ in types) + " ORDER BY ts DESC, id DESC LIMIT ?"
        args = [value for kind in types for value in (kind, cutoff)]
        with self._read_snapshot() as db:
            state = self.load_risk_state_many(keys)
            rows = db.execute(sql, (*args, limit)).fetchall() if types else []
        return state, self._decode_alerts(row[:3] for row in rows)

    @staticmethod
    def _decode_alerts(rows):
        import json as _json
        out = []
        for ts, atype, payload_str in rows:
            try:
                payload = _json.loads(payload_str)
            except (ValueError, TypeError):
                payload = {"_raw": payload_str}
            out.append({"ts": ts, "alert_type": atype, "payload": payload})
        return out

    # -- decision history ---------------------------------------------------

    def record_decision(
        self,
        decision_type: str,
        symbol: Optional[str] = None,
        reason: Optional[str] = None,
        context: Optional[dict] = None,
        payload: Optional[dict] = None,
        ts: Optional[str] = None,
    ) -> int:
        """Persist one decision moment with current risk snapshot.

        Parameters
        ----------
        decision_type : str
            Caller category. Suggested: 'trade_buy' / 'trade_sell' /
            'kill_switch' / 'rebalance' / 'manual_override' /
            'signal_ignored'.
        symbol : str, optional
            Affected symbol. None for portfolio-wide events.
        reason : str, optional
            Free-text explanation persisted alongside the row.
        context : dict, optional
            Risk snapshot — known keys are columns; unknown keys go into
            payload. Recognised: ``risk_light, vix, portfolio_value,
            num_positions, concentration_hhi, effective_bets, var_95,
            drawdown_pct``.
        payload : dict, optional
            Action-specific structured data (order details, what-if
            params, etc.) — JSON-encoded into the payload column.
        ts : str, optional
            ISO timestamp. Defaults to now.

        Returns
        -------
        int : the rowid of the inserted record (lets caller link a later
        outcome update back to this decision).
        """
        import json as _json
        if ts is None:
            ts = datetime.now().isoformat(timespec="seconds")
        ctx = dict(context or {})
        # Pull recognised fields out of ctx; any leftovers merge into payload.
        cols = {
            "risk_light":        ctx.pop("risk_light", None),
            "vix":               ctx.pop("vix", None),
            "portfolio_value":   ctx.pop("portfolio_value", None),
            "num_positions":     ctx.pop("num_positions", None),
            "concentration_hhi": ctx.pop("concentration_hhi", None),
            "effective_bets":    ctx.pop("effective_bets", None),
            "var_95":            ctx.pop("var_95", None),
            "drawdown_pct":      ctx.pop("drawdown_pct", None),
        }
        merged_payload = dict(payload or {})
        if ctx:  # leftovers from context go into the payload JSON
            merged_payload["_extra_context"] = ctx

        with self._lock:
            self.init_schema()
            cur = self.conn.execute(
                """INSERT INTO decision_history (
                    ts, decision_type, symbol, reason,
                    risk_light, vix, portfolio_value, num_positions,
                    concentration_hhi, effective_bets, var_95, drawdown_pct,
                    payload
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    ts, decision_type, symbol, reason,
                    cols["risk_light"], cols["vix"],
                    cols["portfolio_value"], cols["num_positions"],
                    cols["concentration_hhi"], cols["effective_bets"],
                    cols["var_95"], cols["drawdown_pct"],
                    _json.dumps(merged_payload, ensure_ascii=False)
                    if merged_payload else None,
                ],
            )
            row_id = cur.lastrowid
            self._commit()
        return int(row_id) if row_id else 0

    def query_decisions(
        self,
        days: int = 90,
        decision_type: Optional[str] = None,
        symbol: Optional[str] = None,
        risk_light: Optional[str] = None,
        limit: int = 1000,
    ) -> list:
        """Return decisions within the last ``days`` (newest first).

        Each row is a dict with all columns + parsed ``payload``.
        Filters compose with AND; pass None to skip a filter.
        """
        import json as _json
        cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
        sql = """SELECT id, ts, decision_type, symbol, reason,
                        risk_light, vix, portfolio_value, num_positions,
                        concentration_hhi, effective_bets, var_95, drawdown_pct,
                        payload
                 FROM decision_history WHERE ts >= ?"""
        args = [cutoff]
        if decision_type:
            sql += " AND decision_type = ?"
            args.append(decision_type)
        if symbol:
            sql += " AND symbol = ?"
            args.append(symbol.upper())
        if risk_light:
            sql += " AND risk_light = ?"
            args.append(risk_light)
        sql += " ORDER BY ts DESC LIMIT ?"
        args.append(int(limit))

        with self._lock:
            self.init_schema()
            rows = self.conn.execute(sql, args).fetchall()

        cols = ("id", "ts", "decision_type", "symbol", "reason",
                "risk_light", "vix", "portfolio_value", "num_positions",
                "concentration_hhi", "effective_bets", "var_95", "drawdown_pct",
                "payload")
        out = []
        for row in rows:
            d = dict(zip(cols, row))
            if d.get("payload"):
                try:
                    d["payload"] = _json.loads(d["payload"])
                except (ValueError, TypeError):
                    d["payload"] = {"_raw": d["payload"]}
            else:
                d["payload"] = {}
            out.append(d)
        return out

    # -- entry prices -------------------------------------------------------

    def save_entry_price(self, symbol: str, price: float, entry_date: str):
        with self._lock:
            self._save_entry_price(symbol, price, entry_date)

    def _save_entry_price(self, symbol: str, price: float, entry_date: str):
        self.init_schema()
        self.conn.execute(
            "INSERT OR REPLACE INTO entry_prices (symbol, price, entry_date) VALUES (?, ?, ?)",
            [symbol.upper(), price, entry_date],
        )
        self._commit()

    def load_entry_price(self, symbol: str) -> Optional[tuple]:
        with self._lock:
            self.init_schema()
            row = self.conn.execute(
                "SELECT price, entry_date FROM entry_prices WHERE symbol = ?",
                [symbol.upper()],
            ).fetchone()
        return (row[0], row[1]) if row else None

    def load_all_entry_prices(self) -> dict:
        with self._lock:
            self.init_schema()
            rows = self.conn.execute(
                "SELECT symbol, price, entry_date FROM entry_prices"
            ).fetchall()
        return {row[0]: (row[1], row[2]) for row in rows}

    def delete_entry_price(self, symbol: str):
        with self._lock:
            self._delete_entry_price(symbol)

    def _delete_entry_price(self, symbol: str):
        self.init_schema()
        self.conn.execute(
            "DELETE FROM entry_prices WHERE symbol = ?", [symbol.upper()]
        )
        self._commit()

    # -- trade PnL ----------------------------------------------------------

    def save_trade_pnl(self, symbol: str, side: str, qty: int,
                       entry_price: float, exit_price: float,
                       exit_date: str, order_id: str):
        """Record a completed round-trip trade PnL."""
        with self._lock:
            self._save_trade_pnl(symbol, side, qty, entry_price, exit_price, exit_date, order_id)

    def _save_trade_pnl(self, symbol: str, side: str, qty: int,
                        entry_price: float, exit_price: float,
                        exit_date: str, order_id: str):
        pnl = (exit_price - entry_price) * qty
        pnl_pct = (exit_price / entry_price - 1) * 100
        self.init_schema()
        self.conn.execute(
            "INSERT OR REPLACE INTO trade_pnl VALUES (?,?,?,?,?,?,?,?,?)",
            [symbol.upper(), side, qty, entry_price, exit_price,
             round(pnl, 2), round(pnl_pct, 2), exit_date, order_id],
        )
        self._commit()

    def query_trade_pnl(
        self, symbol: str = None, limit: int = 50, *,
        since: Optional[str] = None, until: Optional[str] = None,
    ) -> list[dict]:
        """Apply the inclusive calendar window before limiting recent trades."""
        query = "SELECT * FROM trade_pnl"
        conditions = []
        params = []
        if symbol:
            conditions.append("symbol = ?")
            params.append(symbol.upper())
        if since:
            conditions.append("exit_date >= ?")
            params.append(since)
        if until:
            # exit_date may include a time. Keep the indexed column unmodified.
            end = date.fromisoformat(until)
            if end < date.max:
                conditions.append("exit_date < ?")
                params.append((end + timedelta(days=1)).isoformat())
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY exit_date DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            self.init_schema()
            rows = self.conn.execute(query, params).fetchall()
        return [dict(zip(["symbol","side","qty","entry_price","exit_price",
                         "pnl","pnl_pct","exit_date","order_id"], row)) for row in rows]


class AccountEntries:
    """Account-specific entry prices and trade records."""

    def __init__(self, cache, scope):
        self.cache = cache
        self.scope = scope

    def load_all_entry_prices(self):
        with self.cache._read_snapshot() as db:
            rows = db.execute(
                "SELECT symbol, price, entry_date FROM account_entry_prices WHERE scope=?", (self.scope,),
            )
            return {symbol: (price, day) for symbol, price, day in rows}

    def save_entry_price(self, symbol, price, day):
        with self.cache._atomic_write() as db:
            db.execute(
                "INSERT OR REPLACE INTO account_entry_prices (scope,symbol,price,entry_date) VALUES (?,?,?,?)",
                (self.scope, symbol.upper(), price, day),
            )

    def delete_entry_price(self, symbol):
        with self.cache._atomic_write() as db:
            db.execute("DELETE FROM account_entry_prices WHERE scope=? AND symbol=?",
                       (self.scope, symbol.upper()))

    def save_trade_pnl(self, symbol, side, qty, entry, price, day, order_id):
        self.cache.save_trade_pnl(symbol, side, qty, entry, price, day, self.scope + ":" + order_id)
