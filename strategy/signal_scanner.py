"""Shared signal-scanning engine — used by scripts/daily_scan.py and live_trader.py.

Extracted from the ~70% duplicated logic that both entry points previously
reimplemented: fetch bar data per symbol, run each strategy on it, and
collect the last-bar signal/price/ATR/indicators snapshot.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import date
from typing import TYPE_CHECKING, Callable, Dict, List, Optional

import pandas as pd

from strategy import STRATEGY_MAP
from strategy.actions import ReplayError, latest_action, require_replay
from strategy.daily_batch import DAILY_RULES, python_frame, require_scan, scan_daily, scan_weekly
from utils import get_logger

if TYPE_CHECKING:
    from data import DataProvider
    from data.cache import CacheManager

logger = get_logger("scanner")


class SignalScanner:
    """Run configured strategies across watchlist symbols for a target date.

    Parameters
    ----------
    provider : DataProvider
    cache : CacheManager, optional
        If provided, signals are persisted to the signal_history table.
    lookback_years : int
        How many years of bar data to fetch before scanning.
    replay_backend : str
        Omit both options to prefer Rust with a logged Python fallback.
        "python" forces Python. "rust" alone selects strict replay only.
    indicator_backend : str
        Use "rust" with replay_backend="rust" for strict read-only comparisons.
    """

    def __init__(
        self,
        provider: DataProvider,
        cache: Optional[CacheManager] = None,
        lookback_years: int = 3,
        weekly_anchor: str = "W-FRI",
        *,
        preview: Optional[Callable] = None,
        replay_backend: str | None = None,
        indicator_backend: str | None = None,
    ):
        self._auto = replay_backend is None and indicator_backend is None
        if replay_backend is None:
            replay_backend = "python"
        if indicator_backend is None:
            indicator_backend = "python"
        if indicator_backend == "rust":
            if replay_backend != "rust":
                raise ValueError("Rust indicators require replay_backend='rust'")
            require_scan()
        elif indicator_backend != "python":
            raise ValueError(f"Unknown indicator backend: {indicator_backend}")
        self.indicator_backend = "auto" if self._auto else indicator_backend
        if replay_backend == "rust":
            require_replay()
        elif replay_backend != "python":
            raise ValueError(f"Unknown replay backend: {replay_backend}")
        self.replay_backend = "auto" if self._auto else replay_backend
        self._use_native = False
        self.native_rows = 0
        self.fallback_reason = None
        self.provider = provider
        self.cache = cache
        self.lookback_years = lookback_years
        self.weekly_anchor = weekly_anchor
        self.preview = preview
        self.replay_cache = None
        self._data_cache: Dict[str, Optional[pd.DataFrame]] = {}  # symbol → daily df
        self._weekly_cache: Dict[str, pd.DataFrame] = {}  # symbol → weekly df
        self._spy_history: Dict[str, pd.DataFrame] = {}
        self._proxy_cache: Optional[pd.DataFrame] = None  # shared proxy for ensemble

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def scan(
        self,
        config: dict,
        target_date: Optional[str] = None,
        orphan_positions: Optional[List[dict]] = None,
        monitors: bool = True,
    ) -> List[dict]:
        """Run strategies on every watchlist (and optional orphan) symbol.

        Returns
        -------
        list[dict]
            Each dict: symbol, name, strategy, signal, price, atr,
            bar_date, indicators, orphan (bool).
        """
        if self.replay_backend == "rust" and self.replay_cache is not None:
            raise ReplayError("Incremental replay requires the Python backend")
        if self.replay_backend == "rust" and self.cache is not None:
            raise ReplayError("Rust replay is read-only. Signal persistence requires Python")
        self.native_rows = 0
        self.fallback_reason = None
        self._use_native = self.indicator_backend == "rust"
        if self._auto:
            backend = config.get("scanner", {}).get("backend", "auto")
            if backend not in ("auto", "python"):
                raise ValueError(f"Unknown scanner backend: {backend}")
            # ReplayCache owns incremental state and persisted checkpoints.
            self._use_native = backend == "auto" and self.replay_cache is None
        if target_date is None:
            target_date = date.today().isoformat()

        start = (
            pd.Timestamp(target_date) - pd.DateOffset(years=self.lookback_years)
        ).strftime("%Y-%m-%d")

        try:
            return self._scan_pass(config, start, target_date, orphan_positions, monitors)
        finally:
            # An interrupted scan must never supply proxy bars to the next date.
            self._data_cache.clear()
            self._weekly_cache.clear()
            self._spy_history.clear()
            self._proxy_cache = None

    def _scan_pass(self, config, start, target_date, orphan_positions, monitors):
        results: List[dict] = []
        watchlist = tuple(config.get("watchlist", ()))
        orphans = tuple(orphan_positions or ())
        remaining = Counter(item["symbol"] for item in watchlist)
        remaining.update(item["symbol"] for item in orphans)

        def release(symbol):
            remaining[symbol] -= 1
            if not remaining[symbol]:
                self._data_cache.pop(symbol, None)
                self._weekly_cache.pop(symbol, None)

        for item in watchlist:
            results.extend(
                self._scan_symbol(
                    {**item, "_strategy_params": config.get("strategy", {})},
                    start, target_date, active_first=monitors,
                )
            )
            release(item["symbol"])

        if orphans:
            scanned = {r["symbol"] for r in results}
            for op in orphans:
                if op["symbol"] in scanned:
                    release(op["symbol"])
                    continue  # already scanned via watchlist
                item = {
                    "symbol": op["symbol"],
                    "name": op.get("name", op["symbol"]),
                    "active": op["strategy"],
                    "_orphan": True,
                }
                rows = self._scan_symbol(item, start, target_date, active_first=False)
                results.extend(rows)
                release(op["symbol"])
                scanned.update(r["symbol"] for r in rows)

        return results

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _scan_symbol(
        self,
        item: dict,
        start: str,
        target_date: str,
        active_first: bool = True,
    ) -> List[dict]:
        """Scan one symbol across its active + monitor strategies."""
        symbol = item["symbol"]
        name = item.get("name", symbol)
        is_orphan = item.get("_orphan", False)
        active_strat = item.get("active", "")
        monitor_list = item.get("monitor", []) if active_first else []

        # ── ensemble mode: active is a list of strategy names ─────────
        if isinstance(active_strat, list) and active_strat:
            return self._scan_ensemble(
                symbol, name, active_strat, item, start, target_date, is_orphan,
            )

        strategy_names = [active_strat] + monitor_list if active_strat else monitor_list
        if not strategy_names:
            logger.info("[%s] 未配置可扫描策略，跳过行情读取", symbol)
            return []

        df = self._fetch_data(symbol, start, target_date)
        if df is None or df.empty:
            return []

        cutoff = pd.Timestamp(target_date)
        if cutoff not in df.index:
            logger.warning("[%s] %s 无 K 线数据, 使用最新 bar %s",
                           symbol, target_date, df.index[-1].strftime("%Y-%m-%d"))

        def parameters(key):
            params = item.get("_strategy_params", {}).get(key, {})
            return {**params, **item.get("params", {})} if key == active_strat else params

        # _read_daily has already enforced the target date. Only the supported
        # daily rules share a batch. Keep original order, including duplicates.
        def native_results():
            native = {}
            group = {i: STRATEGY_MAP[key](**parameters(key))
                     for i, key in enumerate(strategy_names) if key in DAILY_RULES}
            if group:
                outputs = scan_daily(df, list(group.values()), full=self.preview is not None)
                native = {i: (group[i], result) for i, result in zip(group, outputs, strict=True)}
            for i, key in enumerate(strategy_names):
                if key == "weekly_macd_kdj":
                    rule = STRATEGY_MAP[key](**parameters(key))
                    weekly = self._fetch_weekly(symbol, start, target_date)
                    native[i] = (rule, scan_weekly(df, weekly, rule, full=self.preview is not None))
            return native

        native = {}
        if self._use_native:
            try:
                native = native_results()
            except Exception as exc:
                if not self._auto:
                    raise
                # No preview or save has run for this symbol. Retry its inputs
                # in Python once, without replaying earlier symbols' writes.
                self._use_native = False
                self.fallback_reason = str(exc) or type(exc).__name__
                logger.warning("[%s] Rust 扫描不可用，本轮从该标的起回退 Python：%s",
                               symbol, self.fallback_reason,
                               extra={"symbol": symbol, "scan_backend": "python",
                                      "fallback": type(exc).__name__})
            self.native_rows += len(native)

        atrs = {}
        results: List[dict] = []
        for i, strat_name in enumerate(strategy_names):
            if strat_name not in STRATEGY_MAP:
                # Common pitfall: user wrote `active = "ensemble"` instead of
                # `active = ["turtle_trading", "rsi2_mean_reversion"]`.
                # STRATEGY_MAP has no ensemble entry by design, so this would
                # silently produce zero signals. Warn loudly.
                if "ensemble" in str(strat_name).lower():
                    logger.warning(
                        "[%s] active=%r is not in STRATEGY_MAP — to use the "
                        "ensemble strategy set `active = [\"member_a\", \"member_b\"]` "
                        "(list of member strategy names) in watchlist.toml",
                        symbol, strat_name,
                    )
                continue
            strat_params = parameters(strat_name)
            if strat_name == "spy_ma_breakout" and "spy_df" not in strat_params:
                # Share one SPY history per scan, including a failed lookup. Retry next scan.
                period = int(strat_params.get("ma_period", 200))
                since = (pd.Timestamp(start) - pd.Timedelta(days=2 * period)).date().isoformat()
                if since not in self._spy_history:
                    try:
                        history = self.provider.get_daily("SPY", start=since, end=target_date)
                    except Exception as exc:
                        logger.warning("SPY 行情不可用，暂停突破开仓：%s", exc)
                        history = None
                    self._spy_history[since] = history if history is not None else pd.DataFrame()
                strat_params = {**strat_params, "spy_df": self._spy_history[since]}
            if i in native:
                strategy, batch = native[i]
            else:
                strategy, batch = STRATEGY_MAP[strat_name](**strat_params), None
            try:
                if batch is not None:
                    df_sig = df if self.preview is None else batch.frame(df)
                    action_state = batch.latest()
                else:
                    weekly = (self._fetch_weekly(symbol, start, target_date)
                              if getattr(strategy, "uses_weekly_bars", True) else None)
                    df_sig = python_frame(strategy, df, weekly, atrs)
                    if not df_sig.index.equals(df.index):
                        df_sig = df_sig.loc[df_sig.index <= cutoff]
                    if df_sig.empty:
                        continue
                    if self.replay_backend == "rust" and strat_name in DAILY_RULES:
                        action_state = latest_action(strategy, df_sig, backend="rust")
                    elif self.replay_cache is None:
                        action_state = latest_action(strategy, df_sig)
                    else:
                        action_state = self.replay_cache.latest(("signals", symbol, strat_name), strategy, df_sig)
            except ReplayError:
                raise
            except Exception:
                logger.exception("策略计算失败: %s %s", symbol, strat_name)
                continue

            last_idx = -1
            signal = batch.signals[-1] if batch else int(df_sig["Signal"].iloc[last_idx])
            price = float(df_sig["Close"].iloc[last_idx])
            if batch:
                atr = batch.columns["ATR"][-1]
            else:
                atr = float(df_sig["ATR"].iloc[last_idx]) if "ATR" in df_sig.columns else 0

            indicators: Dict[str, float] = {}
            extra = batch.columns if batch else {}
            for col in dict.fromkeys([*df_sig.columns, *extra]):
                if col not in ("Open", "High", "Low", "Close", "Volume", "Signal"):
                    val = extra[col][-1] if col in extra else df_sig[col].iloc[last_idx]
                    if isinstance(val, (float, int)) and not pd.isna(val):
                        indicators[col] = round(float(val), 4)

            if "SPY_available" in df_sig:
                indicators["SPY_available"] = float(df_sig["SPY_available"].iloc[-1])
                indicators["SPY_pass"] = float(df_sig["SPY_pass"].iloc[-1])

            # Persist to cache if available
            if self.cache is not None:
                self.cache.save_signal(
                    scan_date=target_date,
                    symbol=symbol,
                    strategy=strat_name,
                    bar_date=df_sig.index[-1].date().isoformat(),
                    signal=signal,
                    price=price,
                    atr=atr,
                    indicators=json.dumps({**indicators, "_action": action_state["action"],
                                           "_action_reason": action_state["action_reason"]}, ensure_ascii=False),
                )

            results.append({
                "symbol": symbol,
                "name": name,
                "strategy": strat_name,
                "signal": signal,
                **{k: action_state[k] for k in ("action", "action_reason", "position_before", "position_after")},
                "long_only": strategy.long_only,
                "position_source": "hypothetical_close",
                "price": price,
                "atr": atr,
                "bar_date": df_sig.index[-1].date().isoformat(),
                "indicators": indicators,
                "orphan": is_orphan,
            })
            # Optional research enrichment stays out of persisted signals and live scans.
            if self.preview is not None:
                try:
                    results[-1]["strategy_alerts"] = self.preview(strategy, df_sig, action_state)
                except Exception as exc:
                    logger.warning("策略预警不可用: %s %s: %s", symbol, strat_name, exc)

        return results

    def _scan_ensemble(
        self, symbol: str, name: str, members: list, item: dict,
        start: str, target_date: str, is_orphan: bool,
    ) -> List[dict]:
        """Build a StrategyEnsemble from *members* and return one signal dict."""
        df = self._fetch_data(symbol, start, target_date)
        if df is None or df.empty:
            return []

        proxy = self._read_daily("SPY", start, target_date)
        if proxy is None:
            logger.warning("[%s] SPY 代理行情不可用，跳过集成策略", symbol)
            return []

        from strategy.ensemble import StrategyEnsemble
        from strategy import STRATEGY_MAP as _SMAP

        tags = item.get("regime_tags") or ["trend"] * len(members)
        if len(tags) != len(members):
            logger.warning("regime_tags 长度与 members 不匹配: %s", symbol)
            return []

        member_params = {**item.get("_strategy_params", {}),
                         **item.get("params", {}).get("members", {})}
        pairs = []
        for strat_name, tag in zip(members, tags):
            cls = _SMAP.get(strat_name)
            if cls is None:
                logger.warning("未知策略: %s", strat_name)
                return []
            mp = member_params.get(strat_name, {})
            pairs.append((cls(**mp), tag))

        ep = item.get("ensemble_params") or {}
        ensemble = StrategyEnsemble(
            members=pairs, proxy_df=proxy, **ep,
        )
        df_sig = ensemble.calculate_indicators(df)
        df_sig = df_sig.loc[df_sig.index <= pd.Timestamp(target_date)]
        if df_sig.empty:
            return []

        idx = -1
        signal = int(df_sig["Signal"].iloc[idx])
        action_state = latest_action(ensemble, df_sig)
        price = float(df_sig["Close"].iloc[idx])
        atr = float(df_sig["ATR"].iloc[idx]) if "ATR" in df_sig.columns else 0

        bar_date = df_sig.index[-1].date().isoformat()

        indicators: Dict[str, float] = {}
        for col in df_sig.columns:
            if col not in ("Open", "High", "Low", "Close", "Volume", "Signal"):
                val = df_sig[col].iloc[idx]
                if isinstance(val, (float, int)) and not pd.isna(val):
                    indicators[col] = round(float(val), 4)

        if self.cache is not None:
            self.cache.save_signal(
                scan_date=target_date, symbol=symbol, strategy="ensemble",
                bar_date=bar_date, signal=signal, price=price, atr=atr,
                indicators=json.dumps({**indicators, "_action": action_state["action"],
                                       "_action_reason": action_state["action_reason"]}, ensure_ascii=False),
            )

        return [{
            "symbol": symbol, "name": name, "strategy": "ensemble",
            "signal": signal, "price": price, "atr": atr,
            **{k: action_state[k] for k in ("action", "action_reason", "position_before", "position_after")},
            "long_only": ensemble.long_only,
            "position_source": "hypothetical_close",
            "bar_date": bar_date, "indicators": indicators, "orphan": is_orphan,
        }]

    def _read_daily(self, symbol: str, start: str, end: str) -> Optional[pd.DataFrame]:
        # The ensemble classifier consumes the last proxy bar. Enforce the
        # same cutoff even if a provider returns its entire cached series.
        if symbol == "SPY" and self._proxy_cache is not None:
            return self._proxy_cache
        frame = self.provider.get_daily(symbol, start=start, end=end)
        if frame is not None and not frame.empty:
            frame = frame.loc[frame.index <= pd.Timestamp(end)]
        if symbol == "SPY":
            self._proxy_cache = frame
        return frame

    def _fetch_data(
        self, symbol: str, start: str, end: str
    ) -> Optional[pd.DataFrame]:
        """Fetch daily OHLCV for *symbol*, caching per-symbol within a scan pass."""
        if symbol not in self._data_cache:
            logger.info("[%s] 请求日线 %s 至 %s", symbol, start, end)
            try:
                frame = self._read_daily(symbol, start, end)
            except Exception:
                logger.exception("[%s] 读取日线失败，跳过该标的", symbol)
                frame = None
            else:
                if frame is None or frame.empty:
                    logger.warning("[%s] %s 至 %s 行情为空，跳过该标的", symbol, start, end)
                    frame = None
                else:
                    if symbol == "SPY":
                        frame = frame.copy()  # Keep the proxy private from strategy callbacks.
                    logger.info("[%s] 读取 %d 根日线，最新交易日 %s",
                                symbol, len(frame), frame.index[-1].date())
            self._data_cache[symbol] = frame
        return self._data_cache[symbol]

    def _fetch_weekly(
        self, symbol: str, start: str, end: str
    ) -> Optional[pd.DataFrame]:
        """Fetch weekly OHLCV for *symbol* (resampled from daily, cached in-scan).

        Uses ``self.weekly_anchor`` for the resample weekday (default ``W-FRI``
        for US markets; pass ``W-WED`` or ``W-THU`` for Asian markets).
        """
        if symbol not in self._weekly_cache:
            daily = self._fetch_data(symbol, start, end)
            if daily is not None and not daily.empty:
                self._weekly_cache[symbol] = (
                    daily.resample(self.weekly_anchor)
                    .agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"})
                    .dropna()
                )
            else:
                self._weekly_cache[symbol] = pd.DataFrame()
        df = self._weekly_cache[symbol]
        if df is None or df.empty:
            return None
        return df


# ---------------------------------------------------------------------------
# Helper: merge strategy params from watchlist.toml into scan item
# ---------------------------------------------------------------------------

def enrich_scan_items(config: dict) -> List[dict]:
    """Return watchlist items with strategy params baked in."""
    items: List[dict] = []
    for item in config.get("watchlist", []):
        active = item.get("active", "")
        merged = dict(item)
        if isinstance(active, list):
            # Ensemble mode — collect per-member params
            merged["params"] = {"members": {}}
            for name in active:
                merged["params"]["members"][name] = config.get("strategy", {}).get(name, {})
        else:
            merged["params"] = config.get("strategy", {}).get(active, {})
        items.append(merged)
    return items
