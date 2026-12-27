"""Risk alerter — push Feishu notifications on threshold crossings.

Stateful alerter: only fires on transitions, not every tick.  State persisted
to :class:`StateStore` so daemon restarts do not re-fire stale alerts.

Three alert types
-----------------
1. Risk light → RED (from analysis.risk_monitor.RiskState)
   Fires on transition into RED.  Recovery to YELLOW/GREEN re-arms the next
   RED.  Persistent RED ticks do NOT re-fire.

2. VIX spike with a lower recovery threshold.
3. Position approaching stop with per-symbol recovery.

Design
------
``RiskAlerter.check_risk_light(state)`` is idempotent given the same input
state: calling twice in a row with the same RED state fires once.  This makes
the daemon-tick integration trivial — just call on every tick.

Usage
-----
    from live.risk_alerts import RiskAlerter, AlertConfig
    alerter = RiskAlerter(notifier, state_store, AlertConfig.from_dict(cfg))
    alerter.check_risk_light(risk_state)
"""

from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Optional

from analysis.hypothetical_positions import stop_distance_pct
from analysis.risk_monitor import RiskState, is_valid_quote

if TYPE_CHECKING:
    from data.cache import AlertUpdate, StateStore
    from utils.notify import Notifier

logger = logging.getLogger(__name__)


def _incr_alert(alert_type: str) -> None:
    """Best-effort metrics increment — never raises."""
    try:
        from utils import metrics_server
        metrics_server.incr("risk_alert_fired_total", {"type": alert_type})
    except Exception:
        pass


# State-store key prefix; keep separate from existing risk_state keys.
_KEY_RISK_LIGHT = "alert:last_risk_level"
_KEY_VIX_ALERTED = "alert:vix_alerted"
_KEY_POS_ALERTED_FMT = "alert:pos_alerted:{symbol}"


def _position_update(
    previous: Optional[str], payload: dict, near: bool, recovered: bool,
) -> Optional["AlertUpdate"]:
    """Deduplicate a strategy holding across scans, including missed flat days."""
    entry = payload["entry_date"]
    observed = payload["price_as_of"]
    direction = payload["direction"]
    legacy = "1" if direction == "LONG" else "short"
    active = previous == legacy
    if previous not in (None, "0", "1", "short"):
        saved = json.loads(previous)
        # Never let an older bar or undated replay reopen a completed cycle.
        if not entry or observed < saved["price_as_of"]:
            return None
        same_strategy = saved["strategy"] == payload["strategy"]
        if same_strategy and entry < saved["entry_date"]:
            return None
        active = (
            same_strategy and entry == saved["entry_date"]
            and direction == saved["direction"] and saved["active"]
        )

    event = ("position_stop", payload) if near and not active else None
    if not entry:
        # Callers without cycle metadata retain the original per-symbol latch.
        if not near and not recovered:
            return None
        return (legacy if near else "0"), event

    state = {
        "strategy": payload["strategy"], "direction": direction,
        "entry_date": entry, "price_as_of": observed,
        "active": near or (active and not recovered),
    }
    return json.dumps(state, separators=(",", ":")), event


@dataclass
class AlertConfig:
    """Alert toggles and thresholds, loaded from ``config.yaml [alerts]``."""

    enabled: bool = True
    risk_light_enabled: bool = True
    vix_spike_enabled: bool = True
    vix_alert_threshold: float = 30.0
    vix_clear_threshold: float = 27.0
    position_alert_enabled: bool = True
    position_distance_alert_pct: float = 5.0
    position_distance_clear_pct: float = 7.0

    @classmethod
    def from_dict(cls, data: Optional[dict]) -> "AlertConfig":
        """Build from a config-section dict.  Unknown keys are ignored."""
        if not data:
            return cls()
        valid = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in valid})


class RiskAlerter:
    """Count committed alert events. Notification delivery is best effort."""

    def __init__(
        self,
        notifier: "Notifier",
        state_store: "StateStore",
        config: Optional[AlertConfig] = None,
    ):
        self.notifier = notifier
        self.store = state_store
        self.config = config or AlertConfig()

    # ------------------------------------------------------------------
    # Risk light
    # ------------------------------------------------------------------

    def check_risk_light(self, state: "RiskState") -> bool:
        """Fire if risk-light level transitioned into RED.

        Returns True only for a newly recorded RED alert.
        """
        if not (self.config.enabled and self.config.risk_light_enabled):
            return False

        if state.is_fallback:
            # A data gap is not evidence that the preceding RED has cleared.
            return False
        current = state.level.value
        if current != "red":
            self._transition(_KEY_RISK_LIGHT, current)
            return False
        payload = {
            "level": current,
            "reasons": list(state.reasons),
            "indicators": dict(state.indicators or {}),
        }
        if not self._transition(_KEY_RISK_LIGHT, current, ("risk_light", payload)):
            return False
        self._notify_risk_light(state)
        _incr_alert("risk_light")
        return True

    # ------------------------------------------------------------------
    # VIX spike
    # ------------------------------------------------------------------

    def check_vix(self, vix_value: float) -> bool:
        """Fire if VIX crossed ``vix_alert_threshold`` from below.

        Uses hysteresis: once alerted, only re-arms when VIX falls below
        ``vix_clear_threshold`` to avoid flicker around the boundary.
        Returns True iff a new alert was recorded this call.
        """
        if not (self.config.enabled and self.config.vix_spike_enabled):
            return False
        if not is_valid_quote(vix_value):
            return False

        if vix_value >= self.config.vix_alert_threshold:
            payload = {
                "value": float(vix_value),
                "threshold": float(self.config.vix_alert_threshold),
            }
            if not self._transition(_KEY_VIX_ALERTED, "1", ("vix_spike", payload)):
                return False
            self._notify_vix(vix_value)
            _incr_alert("vix_spike")
            return True
        if vix_value < self.config.vix_clear_threshold:
            self._transition(_KEY_VIX_ALERTED, "0")
        return False

    # ------------------------------------------------------------------
    # Positions approaching stop
    # ------------------------------------------------------------------

    def check_positions(self, positions: list) -> int:
        """For each position, fire if distance-to-stop crossed below alert pct.

        Each ``positions`` item is a dict with at least::

            {"symbol": str, "current_price": float, "stop_price": float}

        Direction defaults to LONG for legacy rows. SHORT stops are above
        the market. Optional keys like ``shares`` / ``strategy`` are passed to
        the notification card if present.

        Re-arm on recovery or a new strategy holding. Dated observations
        use the actual last bar, never the wall clock. Missing symbols do
        not imply a confirmed exit. Returns the count of fresh alerts.
        """
        if not (self.config.enabled and self.config.position_alert_enabled):
            return 0
        if not positions:
            return 0

        fired = 0
        alert = self.config.position_distance_alert_pct
        clear = self.config.position_distance_clear_pct
        for pos in positions:
            symbol = pos.get("symbol")
            direction = pos.get("direction", "LONG")
            current = pos.get("current_price")
            stop = pos.get("stop_price")
            if not symbol or direction not in ("LONG", "SHORT"):
                continue
            if not is_valid_quote(current) or not is_valid_quote(stop):
                continue

            distance_pct = stop_distance_pct(float(current), float(stop), direction)
            if not math.isfinite(distance_pct):
                continue
            key = _KEY_POS_ALERTED_FMT.format(symbol=symbol)
            # A nominal 7% can evaluate to 7.000000000000001%. Equality
            # belongs inside the hysteresis band at both ends.
            near = distance_pct < alert and not math.isclose(
                distance_pct, alert, rel_tol=0, abs_tol=1e-12,
            )
            recovered = distance_pct > clear and not math.isclose(
                distance_pct, clear, rel_tol=0, abs_tol=1e-12,
            )
            entry = pos.get("entry_date")
            observed = pos.get("price_as_of", entry)
            if entry is not None or observed is not None:
                try:
                    entry = date.fromisoformat(entry).isoformat()
                    observed = date.fromisoformat(observed).isoformat()
                except (TypeError, ValueError):
                    continue
                if observed < entry:
                    continue
            payload = {
                "symbol": symbol, "direction": direction,
                "entry_date": entry, "price_as_of": observed,
                "current_price": float(current), "stop_price": float(stop),
                "distance_pct": distance_pct, "strategy": pos.get("strategy"),
                "shares": pos.get("shares"),
            }
            try:
                _, recorded = self.store.update_alert(
                    key, lambda previous: _position_update(previous, payload, near, recovered),
                )
            except Exception:
                logger.exception("RiskAlerter: failed to persist transition for %s", key)
                continue
            if recorded:
                self._notify_position(pos, distance_pct)
                _incr_alert("position_stop")
                fired += 1
        return fired

    # ------------------------------------------------------------------
    # Combined daemon hook
    # ------------------------------------------------------------------

    def tick(
        self,
        risk_state: Optional["RiskState"] = None,
        vix_value: Optional[float] = None,
        positions: Optional[list] = None,
    ) -> dict:
        """Run all enabled checks in one call — intended for daemon ticks.

        Each input is optional: pass ``None`` (or empty list) to skip that
        check.  Returns a dict summarising what fired::

            {"risk_light": bool, "vix": bool, "positions": int}
        """
        summary = {"risk_light": False, "vix": False, "positions": 0}
        if risk_state is not None:
            summary["risk_light"] = self.check_risk_light(risk_state)
        if vix_value is not None:
            summary["vix"] = self.check_vix(vix_value)
        if positions:
            summary["positions"] = self.check_positions(positions)
        return summary

    # ------------------------------------------------------------------
    # Notification renderers
    # ------------------------------------------------------------------

    def _transition(
        self, key: str, value: str, event: Optional[tuple[str, dict]] = None,
    ) -> bool:
        """On storage failure leave the transition eligible for the next tick."""
        try:
            return self.store.transition_alert(key, value, event=event)
        except Exception:
            logger.exception("RiskAlerter: failed to persist transition for %s", key)
            return False

    def _notify_risk_light(self, state: "RiskState"):
        if not self.notifier.available:
            logger.warning("RiskAlerter: notifier unavailable, RED alert dropped")
            return
        try:
            self.notifier.risk_alert_card(state)
        except Exception:
            logger.exception("RiskAlerter: failed to send RED alert")

    def _notify_vix(self, value: float):
        if not self.notifier.available:
            logger.warning("RiskAlerter: notifier unavailable, VIX alert dropped")
            return
        try:
            self.notifier.vix_alert_card(value, self.config.vix_alert_threshold)
        except Exception:
            logger.exception("RiskAlerter: failed to send VIX alert")

    def _notify_position(self, position: dict, distance_pct: float):
        if not self.notifier.available:
            logger.warning(
                "RiskAlerter: notifier unavailable, position alert dropped for %s",
                position.get("symbol"),
            )
            return
        try:
            self.notifier.position_alert_card(position, distance_pct)
        except Exception:
            logger.exception(
                "RiskAlerter: failed to send position alert for %s",
                position.get("symbol"),
            )
