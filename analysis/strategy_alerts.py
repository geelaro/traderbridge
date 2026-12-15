"""Read-only previews of eligible actions at the latest replay bar."""

from math import isfinite

from strategy import (
    ATRBreakout, DonchianBreakout, MACDKDJStrategy, RSI2MeanReversion,
    SPYMABreakout, TrendFollower, TurtleTrading, WeeklyMACD,
)
from utils.trade_actions import TradeAction


LEVELS = ("alert", "warn", "info")


def _level(distance, thresholds=(1, 2, 5)):
    return next((level for level, limit in zip(LEVELS, thresholds)
                 if distance < limit), None)


def _price_level(price, target):
    if not isfinite(target) or target <= 0:
        return None
    return _level(abs(price - target) * 100 / target)


def _cross(row, *, kdj, opening):
    left, right = ("K", "D") if kdj else ("MACD", "MACD_signal")
    a, b = row[left], row[right]
    if not (isfinite(a) and isfinite(b)):
        return None
    # The current bar must be on the pre-cross side for the next bar.
    gap = b - a if opening else a - b
    if gap < 0:
        return None
    if kdj:
        level = _level(gap, (1, 3, 5))
        message = f"KDJ 金叉：K {a:.2f} 需上穿 D {b:.2f}"
    else:
        level = _level(gap / max(abs(a), abs(b), 0.10), (.05, .15, .25))
        cross = "金叉" if opening else "死叉"
        direction = "上穿" if opening else "下穿"
        message = f"MACD {cross}：DIF {a:.4f} 需{direction} DEA {b:.4f}"
    return (level, message) if level else None


def _spy_gate(strategy, df):
    # Match each strategy's own alignment and missing-history policy.
    if isinstance(strategy, SPYMABreakout):
        if not df["SPY_available"].iloc[-1]:
            return [(False, "SPY 当日行情或均线样本不足，暂停开仓")]
        return [(bool(df["SPY_pass"].iloc[-1]), f"SPY 收盘价高于 MA{strategy.params.ma_period}")]
    if strategy._spy_filter is None:
        return []
    aligned = strategy._spy_filter.reindex(df.index, method="ffill")
    rsi = isinstance(strategy, RSI2MeanReversion)
    period = strategy.params.ma_trend if rsi else strategy.params.ma_period
    return [(bool(aligned.fillna(rsi).iloc[-1]), f"SPY 收盘价高于 MA{period}")]


def _entry_paths(strategy, df, short):
    row, p = df.iloc[-1], strategy.params
    price = row.Close
    if isinstance(strategy, (WeeklyMACD, MACDKDJStrategy)):
        kdj = isinstance(strategy, MACDKDJStrategy)
        cross = _cross(row, kdj=kdj, opening=True)
        if cross:
            level, message = cross
            if kdj:
                message += "，且同一根 K 线不能出现 MACD 死叉"
            yield level, [(False, message)]
    elif isinstance(strategy, (DonchianBreakout, TurtleTrading)):
        turtle = isinstance(strategy, TurtleTrading)
        channel = df.iloc[-2] if turtle else row
        band = channel.Donchian_lower if short else channel.Donchian_upper
        distance = _price_level(price, band)
        if not isfinite(band) or band <= 0:
            return
        delta = band - price if short else price - band
        reached = delta >= 0 if turtle else delta > 0
        op = ("≤" if short else "≥") if turtle else ("<" if short else ">")
        side = "下" if short else "上"
        checks = [(reached, f"收盘价 {price:.2f} {op} {p.channel_period} 日通道{side}轨 {band:.2f}")]
        if turtle:
            fast, slow = row.SMA_short, row.SMA_long
            if not (isfinite(fast) and isfinite(slow)):
                return
            checks.append((fast < slow if short else fast > slow,
                           f"短均线 {fast:.2f} {'<' if short else '>'} 长均线 {slow:.2f}"))
            if p.trend_filter and len(df) > p.trend_filter_bars:
                prev = df.SMA_long.iloc[-1 - p.trend_filter_bars]
                if isfinite(prev):
                    checks.append((slow <= prev if short else slow >= prev,
                                   f"长均线较 {p.trend_filter_bars} 根前{'不升' if short else '不降'}"))
        elif p.volume_confirm:
            if not (isfinite(row.Volume) and isfinite(row.Volume_MA)):
                return
            checks.append((row.Volume > row.Volume_MA,
                           f"成交量 {row.Volume:,.0f} > 20 日均量 {row.Volume_MA:,.0f}"))
        yield "info" if reached else distance, checks
    elif isinstance(strategy, SPYMABreakout):
        ma, high = row.MA, row.N_day_high
        if not (isfinite(ma) and isfinite(high)):
            return
        checks = [
            (price > ma, f"收盘价 {price:.2f} > MA{p.ma_period} {ma:.2f}"),
            (price == high, f"收盘价 {price:.2f} 达到 {p.high_period} 日收盘新高 {high:.2f}"),
            *_spy_gate(strategy, df),
        ]
        yield "info" if price == high else _price_level(price, high), checks
    elif isinstance(strategy, ATRBreakout) and price <= row.Upper_band:
        yield _price_level(price, row.Upper_band), [
            (False, f"收盘价 {price:.2f} 需上穿 ATR 上轨 {row.Upper_band:.2f}")]
    elif isinstance(strategy, TrendFollower):
        fast, slow, adx, plus, minus = row.SMA_short, row.SMA_long, row.ADX, row["+DI"], row["-DI"]
        if not all(map(isfinite, (fast, slow, adx, plus, minus))):
            return
        checks = [(fast > slow, f"短均线 {fast:.2f} > 长均线 {slow:.2f}"),
                  (adx > p.adx_threshold, f"ADX {adx:.2f} > {p.adx_threshold}"),
                  (plus > minus, f"+DI {plus:.2f} > -DI {minus:.2f}")]
        if sum(ok for ok, _ in checks) == 2:
            if fast <= slow:
                level = _price_level(fast, slow)
            elif adx <= p.adx_threshold:
                level = _level(p.adx_threshold - adx, (1, 3, 5))
            else:
                level = _level(minus - plus, (1, 3, 5))
            yield level, checks
    elif isinstance(strategy, RSI2MeanReversion):
        if not (isfinite(row.RSI) and isfinite(row.MA200)):
            return
        down = df.Close.diff().tail(3).lt(0).all()
        checks = [(row.RSI < p.rsi_entry, f"RSI {row.RSI:.2f} < {p.rsi_entry}"),
                  (down, "连续三个交易日收跌"),
                  (price > row.MA200, f"收盘价 {price:.2f} > MA{p.ma_trend} {row.MA200:.2f}"),
                  *_spy_gate(strategy, df)]
        yield "info" if row.RSI < p.rsi_entry else _level(row.RSI - p.rsi_entry, (1, 3, 5)), checks


def _exit_paths(strategy, df, entry, short):
    row, p = df.iloc[-1], strategy.params
    price = row.Close
    if isinstance(strategy, (WeeklyMACD, MACDKDJStrategy)):
        cross = _cross(row, kdj=False, opening=False)
        if cross:
            yield cross
    if isinstance(strategy, SPYMABreakout):
        target = df.Close.iloc[entry] + p.take_profit_atr_mult * row.ATR
        yield _price_level(price, target), f"止盈：收盘价 {price:.2f} ≥ {target:.2f}"
        yield _price_level(price, row.MA), f"止损：收盘价 {price:.2f} < MA{p.ma_period} {row.MA:.2f}"
    if isinstance(strategy, RSI2MeanReversion):
        remaining = p.max_hold_days - (len(df) - 1 - entry)
        yield _level(remaining, (2, 3, 6)), f"超时退出：还差 {remaining} 根日线"
        yield _level(p.rsi_exit - row.RSI, (1, 3, 5)), f"RSI {row.RSI:.2f} > {p.rsi_exit}"
        yield _price_level(price, row.MA5), f"收盘价 {price:.2f} > MA{p.ma_exit} {row.MA5:.2f}"
    op = "≥" if short else "≤"
    if isinstance(strategy, DonchianBreakout):
        mid = row.Donchian_mid
        yield _price_level(price, mid), f"收盘价 {price:.2f} {op} 通道中线 {mid:.2f}"
    held = df.iloc[entry:]
    if isinstance(strategy, TurtleTrading):
        # Turtle freezes ATR one bar before entry and tracks intrabar extremes.
        atr = df.ATR.iloc[max(entry - 1, 0)]
        extreme = held.Low.min() if short else held.High.max()
    elif isinstance(strategy, (DonchianBreakout, ATRBreakout, TrendFollower)) or (
            isinstance(strategy, MACDKDJStrategy) and p.use_atr_stop):
        atr = row.ATR
        extreme = held.Close.min() if short else held.Close.max()
    else:
        return
    stop = extreme + (1 if short else -1) * p.trail_atr_mult * atr
    yield _price_level(price, stop), f"移动止损：收盘价 {price:.2f} {op} {stop:.2f}"


def strategy_alerts(strategy, df, state):
    """One record per eligible action. Conditions within a path are AND, paths are OR."""
    if not isinstance(strategy, (WeeklyMACD, MACDKDJStrategy, SPYMABreakout,
                                 DonchianBreakout, TurtleTrading, TrendFollower,
                                 ATRBreakout, RSI2MeanReversion)):
        return None
    if state["action"] != TradeAction.HOLD or len(df) <= strategy.min_bars:
        return []
    position = state["position_after"]
    alerts = []
    if position:
        short = position < 0
        action = TradeAction.CLOSE_SHORT if short else TradeAction.CLOSE_LONG
        paths = [{"level": level, "missing": [message], "met": []}
                 for level, message in _exit_paths(strategy, df, int(state["entry_index"]), short)
                 if level]
        if paths:
            alerts.append((action, paths))
    else:
        for short in ([False] if strategy.long_only else [False, True]):
            for level, checks in _entry_paths(strategy, df, short):
                missing = [msg for ok, msg in checks if not ok]
                if not level or not missing:
                    continue
                # Unconfirmed filters must not look like an imminent price-only trigger.
                if len(missing) > 1:
                    level = "info"
                action = TradeAction.OPEN_SHORT if short else TradeAction.OPEN_LONG
                alerts.append((action, [{"level": level, "missing": missing,
                                         "met": [msg for ok, msg in checks if ok]}]))
    result = []
    for action, paths in alerts:
        paths.sort(key=lambda path: LEVELS.index(path["level"]))
        result.append({"action": action.value, "level": paths[0]["level"], "paths": paths})
    return result
