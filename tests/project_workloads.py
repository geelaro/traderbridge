"""Deterministic workloads for tests.benchmark_project, with no external services."""

CASES = {f"{backend}-{n}": 1 for n in (300, 750, 2000) for backend in ("rust", "python")}


CASES.update({f"scan-{n}": 3 for n in (20, 100, 500)})
CASES.update({f"portfolio-{n}": 5 for n in (5, 20, 50)})
CASES.update({f"backtest-{n}": 30 for n in (300, 750, 2000, 5000)})
CASES.update({f"{kind}-2000": 30 for kind in ("indicators", "replay", "engine")})
CASES.update(dict(garch=30, coverage=5, var=30, covariance=30, drawdown=30,
                  wealth=30, budget=30, cache=30, cold=3, warm=5, revision=5))
CASES.update(dict(exposure=30, stress=30, orders=30, reconcile=30,
                  pit=30, research=30, performance=30, guard=30, audit=30))


class Prices:
    """Independent, prebuilt market series. No network or SQLite in the scan."""
    def __init__(self, size):
        from tests.conftest import make_ohlcv
        self.frames = {f"S{i}": make_ohlcv(600, 42 + i) for i in range(size)}
        self.start, self.end = self.frames["S0"].index[[0, -1]].strftime("%Y-%m-%d")

    def get_daily(self, symbol, start, end):
        return self.frames[symbol].loc[start:end].copy()


def strategy_work(name, size):
    from tests.conftest import make_ohlcv
    from strategy.macd_kdj import DailyMACD_KDJ
    from strategy.actions import replay_actions
    from engine.trader import BacktestEngine

    bars = make_ohlcv(size)
    prepared = DailyMACD_KDJ().calculate_indicators(bars.copy())

    def run():
        strategy = DailyMACD_KDJ()
        frame = (prepared if name in ("engine", "replay")
                 else strategy.calculate_indicators(bars.copy()))
        if name == "indicators":
            return [len(frame), int(frame.Signal.abs().sum())]
        if name == "replay":
            actions = replay_actions(strategy, frame)
            return [len(actions), int((actions.action != "hold").sum())]
        engine = BacktestEngine()
        result = engine.get_result(engine.run(strategy, frame))
        return [len(result.equity_curve), result.total_trades, result.total_return_pct]
    return run


def batch_work(name, size, resources):
    from time import perf_counter
    from unittest.mock import patch
    from strategy import signal_scanner, STRATEGY_MAP
    from strategy.signal_scanner import SignalScanner
    from engine.portfolio import PortfolioBacktest, Leg

    parts = {}

    def instrument(owner, method, label):
        original = getattr(owner, method)

        def timed(*args, **kwargs):
            start = perf_counter()
            value = original(*args, **kwargs)
            parts[label] = parts.get(label, 0.) + 1000 * (perf_counter() - start)
            return value

        resources.enter_context(patch.object(owner, method, timed))

    prices = Prices(size)
    if name == "scan":
        instrument(signal_scanner, "latest_action", "replay")
        for strategy in ("daily_macd_kdj", "turtle_trading"):
            instrument(STRATEGY_MAP[strategy], "calculate_indicators", "indicators")
        config = dict(watchlist=[dict(symbol=s, active="daily_macd_kdj",
                                      monitor=["turtle_trading"]) for s in prices.frames])

        def scan():
            rows = SignalScanner(prices).scan(config, target_date=prices.end)
            assert len(rows) == size * 2
            return [len(rows), sum(r["signal"] != 0 for r in rows)]
        scan.parts = parts
        return scan

    instrument(PortfolioBacktest, "_prepare_legs", "prepare")
    instrument(PortfolioBacktest, "_replay", "replay")
    legs = [Leg(s, ("daily_macd_kdj", "turtle_trading", "weekly_macd")[i % 3])
            for i, s in enumerate(prices.frames)]

    def portfolio():
        engine = PortfolioBacktest(legs, max_participation_rate=0.01)
        result = engine.run(prices.start, prices.end, prices)
        assert len(result.legs) == size and result.equity_history
        return [len(result.trades), len(result.rejections), result.final_equity]
    portfolio.parts = parts
    return portfolio


def workload(name, size, root, resources):
    if name in ("scan", "portfolio"):
        return batch_work(name, size, resources)
    if name in ("indicators", "engine", "backtest", "replay"):
        return strategy_work(name, size)
    if name in ("wealth", "budget"):
        return account_work(name)
    if name in ("guard", "audit"):
        return operational_work(name, root, resources)
    if name in ("cache", "cold", "warm", "revision", "fixture"):
        return dashboard_work(name, root, resources)
    if name in ("garch", "coverage", "var", "covariance", "drawdown"):
        return risk_work(name)
    return native_work(name)


def operational_work(name, root, resources):
    from datetime import date
    from types import SimpleNamespace
    from data.cache import CacheManager

    cache = CacheManager(root / "operations.db")
    resources.callback(cache.close)
    if name == "audit":
        from api.services.audit import build_alert_history
        from tests.benchmark_audit_reads import seed
        seed(cache, date.today())

        def read():
            page = build_alert_history(cache, 30, None, 20)
            assert page["total"] == 20000
            return len(page["items"])
        return read

    from live.risk_controller import RiskController
    from utils.risk import RiskLimits

    account = SimpleNamespace(total_equity=100000., available_cash=50000.)
    positions = {f"S{i}": SimpleNamespace(market_value=500.) for i in range(100)}
    control = RiskController(RiskLimits(), cache, SimpleNamespace(), SimpleNamespace())
    control.init_risk(account)

    def guard():
        passed = control.check_global(account, positions)
        assert passed
        return passed
    return guard


def risk_work(name):
    import numpy as np
    import pandas as pd
    from analysis import drawdown_paths, garch, risk_decomposition, var, var_coverage

    returns = np.random.default_rng(42).normal(.0002, .015, (750, 30))
    prices = pd.DataFrame(100 * (1 + returns).cumprod(axis=0))
    weights = dict.fromkeys(prices.columns, 1.)
    series = pd.Series(returns[:, 0])

    def run():
        if name == "covariance":
            return risk_decomposition.parametric_portfolio_var(prices, weights)
        if name == "var":
            return var.var_summary(var.portfolio_returns(prices, weights))["std"]
        if name == "garch":
            model = garch.fit_gjr_garch(series)
            assert model["fitted"]
            return model["persistence"]
        if name == "coverage":
            report = var_coverage.coverage_backtest(series, method="gjr", window=250, refit_every=20)
            return [report["n_oos"], report["n_violations"]]
        drops, _ = drawdown_paths.shuffled_drawdowns(
            returns[:100, 0] * 100, 2000, 42, compound_from_capital=False)
        return float(drops.mean())
    return run


def account_work(name):
    from analysis import budget, wealth

    day = "2025-01-02"
    symbols = [f"S{i}" for i in range(200)]
    items = [dict(account_id=i, kind="security", name=s, currency="USD", quantity="10")
             for i in range(1, 11) for s in symbols]
    book = dict(accounts=[dict(id=i) for i in range(1, 11)], issues=[], items=items, last_day=day)
    plan = dict(day=day, base="USD", complete=True, scope=dict.fromkeys(range(1, 11), "invest"),
                prices={s: dict(day=day, value="10.25") for s in symbols})
    valuation = wealth.calculate(book, plan)
    rules = dict(positions={s: dict(bucket="core", industry=f"I{i%20}", factors=["A"], stress="5")
                            for i, s in enumerate(symbols)},
                 limits=dict(portfolio=10, symbol=5, industry=10, factor=100, liquidity=0),
                 targets=dict(core=100, active=0, reserve=0))

    def run():
        if name == "wealth":
            result = wealth.calculate(book, plan)
            assert result["investable"] == 205000 and not result["issues"]
            return str(result["net"])
        result = budget.evaluate(valuation, rules, [], None, day, True)
        assert result["allowed"], result["issues"]
        return len(result["limits"])
    return run


def native_work(name):
    import pios_core as core

    if name == "pit":
        windows = [(i * 10 + 1, i * 10 + 9) for i in range(1260)]
        events = [(i, s, t+1, t+2, t+3, t+4) for i, (t, _) in enumerate(windows) for s in (0, 1)]
        return lambda: core.pit_select(windows, events, 12600)[-1][:3]
    if name == "research":
        unit = 10**6
        bars = [(i, 1, 100*unit, 100*unit, (14 + i % 15)*unit, 1, 0, 0) for i in range(1510)]
        return lambda: len(core.r18_replay(bars, 250, "P0", False, [0]*5,
                                           [20, 16, 80, 5, 5, 100, 200, 30, 0], None, False))
    if name == "performance":
        curve = [(i, str(10000 + i), "0", "100") for i in range(750)]
        return lambda: core.portfolio_returns(curve)["profit"]
    if name == "exposure":
        funds = {"ETF": [(f"S{i}", "0.02") for i in range(5000)]}
        return lambda: core.look_through(net="10000", positions=[("ETF", "10000")],
                                         funds=funds, tags={})["coverage_pct"]
    if name == "stress":
        shocks = [("1400", "30", True), ("6000", "10", True), ("0", "5", False),
                  ("1400", "20", True), ("6000", "2", True)]
        return lambda: core.stress_balance(net="10000", cash="4000", adjustable=["700", "300"],
                                           target="10", manual="800", shocks=shocks)[0]["losses"]["stock"]["loss"]
    if name == "orders":
        events = [(f"f{i}", "fill", 1, "19.5", "0.01") for i in range(100)]
        return lambda: core.replay_long_order(quantity=100, lower="19.5", entry="20",
                                              cost="0.1", receipts=events)["spent"]
    if name == "reconcile":
        rows = [(f"F{i}", 1, "AAA", 101+i, "buy", "1", "100", "0") for i in range(1000)]
        return lambda: core.reconcile_fills(opening=[], snapshot=[("AAA", "1000")],
                                            history=[], batch=rows, since=100, as_of=1100)[2]
    raise ValueError(name)


def dashboard_work(name, root, resources):
    from concurrent.futures import ThreadPoolExecutor
    from datetime import date
    from tests.conftest import make_ohlcv
    from data.cache import CacheManager
    from api.routes import today
    from api.services.today_load import discard_history

    cache = CacheManager(root / "prices.db")
    resources.callback(cache.close)
    symbols = [f"S{i}" for i in range(20)]
    for i, symbol in enumerate(symbols + ["SPY", "QQQ", "^VIX", "510300", "510500"]):
        bars = make_ohlcv(600, seed=42+i)
        cache.save(symbol, bars, "synthetic")
    day = bars.index[-1].date()
    assert day != date.today()  # historical dates skip realtime quotes and sentiment
    if name == "cache":
        return lambda: sum(len(cache.load(symbol)) for symbol in symbols)

    class Offline:
        def get_daily(self, symbol, start, end):
            return cache.load(symbol, start, end)

    config = dict(watchlist=[dict(symbol=s, active="daily_macd_kdj", monitor=["turtle_trading"])
                             for s in symbols])
    source = Offline()
    original = cache.load("S0").tail(1)
    updated = original.copy()
    updated["Close"] += 0.01
    tick = 0

    def prepare():
        nonlocal tick
        if name == "cold":
            discard_history(source)
        if name == "revision":
            cache.save("S0", updated if tick % 2 == 0 else original, "synthetic")
            tick += 1

    def run():
        with ThreadPoolExecutor(4) as pool:
            jobs = [pool.submit(handler, day, config, source, *extra)
                    for handler, extra in [(today.decision_summary, [cache]), (today.market_state, []),
                                           (today.signals, []), (today.position_watch, [])]]
            summary, market, signals, positions = [job.result() for job in jobs]
        assert summary["signals"] == signals["items"] and summary["risk_level"] == market["level"]
        assert signals["scan_count"] == 40 and len(positions["items"]) == 20
        assert not any(r["errors"] for r in (market, signals, positions))
        assert summary["risk_snapshot"]
        if name == "fixture":
            summary.pop("snapshot_token", None)
            return {"decision-summary": summary, "market-state": market,
                    "signals": signals, "position-watch": positions}
        return [signals["scan_count"], len(positions["items"])]
    if name in ("warm", "revision"):
        run()
    run.prepare = prepare
    return run
