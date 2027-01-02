"""Read-only replay of cached market data. No provider refresh or trading writes."""
from collections import Counter
from contextlib import closing
from pathlib import Path
import sqlite3

if __name__ == "__main__":
    from utils.bootstrap import setup_runtime
    setup_runtime()

import pandas as pd

from data.protocol import CN_SYMBOLS
from data.quality import usable_daily
from strategy.actions import frame_digest
from strategy.signal_scanner import SignalScanner
from tests.benchmark_project import digest
from utils.env import load_toml


class MarketSnapshot:
    def __init__(self, db, config, day):
        self.day = day
        years = config.get("scanner", {}).get("lookback_years", 3)
        self.start = (pd.Timestamp(day) - pd.DateOffset(years=years)).date().isoformat()
        spy_period = config.get("strategy", {}).get("spy_ma_breakout", {}).get("ma_period", 200)
        warm = (pd.Timestamp(self.start) - pd.Timedelta(days=2 * spy_period)).date().isoformat()
        names = {w["symbol"] for w in config["watchlist"]} | {"SPY"}
        self.frames = {}
        with closing(sqlite3.connect(Path(db).resolve().as_uri() + "?mode=ro", uri=True)) as con:
            con.execute("BEGIN")
            for symbol in sorted(names):
                key = CN_SYMBOLS.get(symbol, symbol).upper()
                frame = pd.read_sql_query(
                    "SELECT date,open AS Open,high AS High,low AS Low,close AS Close,volume AS Volume "
                    "FROM ohlcv_daily WHERE symbol=? AND date BETWEEN ? AND ? ORDER BY date",
                    con, params=(key, warm if key == "SPY" else self.start, day),
                    index_col="date", parse_dates=["date"])
                frame = usable_daily(frame)
                if frame.empty or frame.index[-1] != pd.Timestamp(day):
                    raise ValueError(f"Missing {day} market close for {symbol}")
                self.frames[symbol] = frame

    def get_daily(self, symbol, start, end):
        return self.frames[symbol].loc[start:end].copy()


def workload(case, backend, day, db):
    config = load_toml("watchlist.toml")
    if case == "market-daily":
        config["watchlist"] = [dict(symbol=w["symbol"], active="daily_macd_kdj",
                                    monitor=["turtle_trading"]) for w in config["watchlist"]]
    monitors = case != "market-active"
    expected = [(w["symbol"], name) for w in config["watchlist"]
                for name in (w["active"], *(w.get("monitor", []) if monitors else []))]
    supported = sum(name in ("daily_macd_kdj", "turtle_trading", "weekly_macd_kdj")
                    for _, name in expected)
    source = MarketSnapshot(db, config, day)
    fingerprint = digest([config["watchlist"], config.get("strategy"),
                          {s: frame_digest(df) for s, df in source.frames.items()}])
    years = config["scanner"]["lookback_years"]
    options = {} if backend == "auto" else dict(replay_backend="python")

    def run():
        scanner = SignalScanner(source, lookback_years=years, **options)
        rows = scanner.scan(config, target_date=day, monitors=monitors)
        if scanner.fallback_reason or scanner.native_rows != (supported if backend == "auto" else 0):
            raise AssertionError("Unexpected backend or fallback during market scan")
        return rows

    def check(rows):
        if [(r["symbol"], r["strategy"]) for r in rows] != expected:
            raise AssertionError("Missing or reordered scan rows")
        return dict(inputs=fingerprint, output=digest(rows), day=day,
                    symbols=len(config["watchlist"]), rows=len(rows),
                    bars=sum(len(v.loc[source.start:]) for v in source.frames.values()),
                    strategies=Counter(name for _, name in expected))

    return run, check


def verify(day, db):
    """Check unrounded indicators and every replay row before authorizing a rollout."""
    from strategy import STRATEGY_MAP
    from strategy.actions import replay_actions, latest_action
    from strategy.daily_batch import scan_daily, scan_weekly

    config = load_toml("watchlist.toml")
    source = MarketSnapshot(db, config, day)
    reference = SignalScanner(source, replay_backend="python")
    counts = Counter()
    for item in config["watchlist"]:
        symbol = item["symbol"]
        frame = source.get_daily(symbol, source.start, day)
        weekly = reference._fetch_weekly(symbol, source.start, day)
        rules = []
        for name in ("daily_macd_kdj", "turtle_trading", "weekly_macd_kdj"):
            params = config["strategy"].get(name, {}).copy()
            if name == item["active"]:
                params.update(item.get("params", {}))
            rules.append(STRATEGY_MAP[name](**params))
        outputs = scan_daily(frame, rules[:2], full=True)
        outputs.append(scan_weekly(frame, weekly, rules[-1], full=True))
        for strategy, result in zip(rules, outputs, strict=True):
            expected = strategy.calculate_indicators(frame, weekly)
            pd.testing.assert_frame_equal(result.frame(frame), expected, check_exact=True)
            actions = replay_actions(strategy, expected)
            actual = pd.DataFrame(result.actions, columns=actions.columns, index=frame.index)
            pd.testing.assert_frame_equal(actual, actions, check_exact=True)
            if result.latest() != latest_action(strategy, expected):
                raise AssertionError(f"latest action mismatch for {symbol}")
            counts[strategy._strategy_name] += len(frame)
    return dict(counts)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--market-date", required=True)
    parser.add_argument("--market-db", default="trading_data.db")
    args = parser.parse_args()
    print(verify(args.market_date, args.market_db))
