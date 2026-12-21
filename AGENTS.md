# AGENTS.md — traderbridge

## Prerequisites

- **Python 3.10+** (enforced by Pipfile)
- Package manager: **Pipenv** (not pip/poetry/uv)
- Install: `pipenv install --dev`

## Verify

```bash
pipenv run pytest -q                            # full suite; use pytest output for current count
pipenv run pytest tests/test_golden.py -v        # CI gate only
pipenv run pytest tests/test_strategy.py -v      # single file
pipenv run pytest tests/test_strategy.py::TestWeeklyMACDKDJ -v  # single class

# Coverage (matches CI)
pipenv run pytest --cov=. --cov-report=term --cov-config=.coveragerc
```

CI runs on push/PR via `.github/workflows/ci.yml`, uploads coverage to
Codecov (`.codecov.yml`, badge in README).  Coverage threshold:
project 60% (current ~76%), patch 70%, drop tolerance 2pp.

No lint, formatter, or typechecker is configured. Tests + coverage are the verification steps.

## Project architecture

Flat single-package layout — everything is at the top level. No `src/` layout, no namespace packages.
**Strict single-direction dependencies, no cycles.** See `docs/architecture.md` for the full layer diagram.

See [project map](README.md#项目结构). Keep dashboard features aligned across
`frontend/src/<section>/`, `api/routes/<section>.py` and `api/schemas/<section>.py`
(today, research, performance, risk, settings). Shared React components live in
`frontend/src/components/`. Keep request handlers thin, orchestration in
`api/services/`, and dependency providers in `api/dependencies.py`.
Run `pipenv run pytest tests/web -q` and `npm --prefix frontend run build` for dashboard changes.

Entry points: `live_trader.py`, `scripts/daily_scan.py`, `scripts/daily_report.py`, `scripts/optimize.py`, `api/main.py`, `scripts/weekly_risk_report.py`. The API is imported as `api.main:app`.

## Runtime bootstrap

Entry points must call `setup_runtime()` from `utils.bootstrap` before any
Matplotlib or business-module import. It sets the `Agg` backend, configures
UTF-8 stdout on Windows, and loads the project-root `.env`. Importing `utils`
alone does not run this setup. Root entry points and `scripts/` tools call it
explicitly; standalone `analysis/` and `engine/` commands call it only when
run as scripts, keeping ordinary library imports free of bootstrap effects.

## Config system

`watchlist.toml` is the canonical runtime configuration for the watchlist,
strategy parameters, scanner, market state, risk, alerts, and execution.
Entry points load it with `utils.env.load_toml`; there is no `config.py`
singleton or `config.yaml` merge layer in the current codebase. `.env` is
loaded by `setup_runtime()` and supplies process environment variables where
the code explicitly reads them.

## Strategy conventions

- All strategies extend `BaseStrategy` from `strategy/base.py`
- Must implement `calculate_indicators(df, df_weekly=None) → df` — single-timeframe strategies may ignore `df_weekly`; adds a **`Signal` column** with int values: `1` = buy, `-1` = sell, `0` = hold
- Must define `min_bars` property (minimum data needed before first signal)
- `check_exit` accepts `lowest_since_entry=None` and `position=None`; exit logic lives in the strategy, not in the engine
- `StrategyParams` is a dataclass for parameter defaults

### Adding a new strategy requires 3 changes in 3 files:
1. **`strategy/__init__.py`** — add to `STRATEGY_MAP` dict and imports
2. **`engine/optimize.py`** — add params import and `PARAM_GRIDS` entry
3. **`watchlist.toml`** — add `[strategy.xxx]` section with default params

## Golden tests — CI blocking

`tests/test_golden.py` contains exact numeric assertions (seed=42, 300 bars, $10k capital). If you change any strategy calculation logic, these WILL fail. The values are hardcoded for 3 strategies in both `fixed_capital` and `risk_budget` modes. Tolerance is ±0.01 absolute.

## Sizing modes

- **`fixed_capital`** (default) — strategy sets position size (~95% of cash). High returns, high drawdowns. For research.
- **`risk_budget`** — engine computes `qty = capital × risk_per_trade / (ATR × risk_atr_mult)`. Lower returns, controlled drawdowns (<10%). For live trading.

## Database

- SQLite, WAL mode. Production DB: `trading_data.db` (gitignored).
- Test DB: `conftest.py` sets `TRADERBRIDGE_DB` env var to a temp file before any import to isolate from production.
- `data/cache.py` — `CacheManager` reads `TRADERBRIDGE_DB` env var first, falls back to legacy `MYTRADER_DB`, then `trading_data.db`.
- DB tables include `ohlcv_daily`, `signal_history`, `order_log`, `slippage_log`, `ops_log`, `entry_prices`, `trade_pnl`, `risk_state`, `portfolio_risk_snapshots`, and `app_metadata`.

## Undo / rollback workflow

When reverting changes made in earlier work, **prefer git operations over manual file editing**:

```bash
# 1. Undo the last commit but keep changes staged
git reset --soft HEAD~1

# 2. Unstage the specific parts you want to remove
git reset HEAD -- file_to_keep.py

# 3. Checkout the files you want to revert
git checkout -- file_to_revert.py

# 4. Commit the corrected set
git add -A && git commit -m "..."
```

This avoids error-prone manual edits across many files. Use `git stash` for
work-in-progress you want to temporarily set aside.

## Logging conventions — print vs logger

Two channels coexist by design — don't try to "deduplicate" them:

- **`print()`** — operator console UX. Progress bars, position tables, summary
  cards, trade ticker. Format is human-oriented (emojis, columns, separators).
  Always goes to stdout. Lost when piped to log aggregators — that's OK,
  it's not the audit trail.
- **`logger.<level>(...)`** — structured audit / alerting channel. JSON
  format (`utils/logging.JsonFormatter`), goes to file + Loki / ELK. Use
  for: orders, risk events (pause/resume/circuit breaker), rejections,
  data-source failures, fills. Include structured fields, not pre-formatted
  strings, when possible.

Some events are written to both intentionally (e.g. order fills — operator
needs to see them, audit pipeline needs them too). Both writes are fine
**as long as the logger call carries useful structured fields beyond the
human-readable string**. If a `logger.info(msg)` literally repeats a
`print(msg)` with no extra structure, drop it to `logger.debug`.

## Known traps

- **`kdj_d=1`** — causes zero trades. Documented in README, don't set it.
- **`bollinger_mean_reversion`** and **`bollinger_squeeze`** — rated 0 stars, known to produce zero trades. Don't use for live.
- **`enhanced_macd`** — rated 0 stars, documented as overfitted. Don't use for live.

## Critical design rules

### 1. New US data source MUST call `apply_us_splits()`

`data/sources.py:apply_us_splits()` is a shared helper.  All US-equity
sources (Tencent, SinaUS, YahooChart) call it at the end of `fetch()`.
**Skipping it = cross-source price cliffs in cache** (the NVDA 2023-12-26
909% jump bug).  Same applies when adding a new US source — call
`apply_us_splits(df, sym)` before returning.

### 2. Updating `splits.json` requires force-refresh

`apply_us_splits` is applied **at fetch time** and the result is cached.
If `splits.json` is updated AFTER data is already cached, the old data
stays in the old (unadjusted) scale.  After adding entries:

```python
provider.get_daily(sym, ..., force_refresh=True)
# or just delete the rows: DELETE FROM ohlcv_daily WHERE symbol IN (...)
```

### 3. Realtime VIX uses an isolated session

`data/realtime.py:_realtime_session()` is **separate** from
`data/sources.py:_yahoo_session()`.  Why: `_yahoo_session` warms with
a `fc.yahoo.com` cookie call required by Yahoo's historical chart
endpoint.  That cookie marks the session for **strict rate limiting** —
spark/chart 429 within seconds.  Without the cookie, spark/chart work
fine.

**Any new Yahoo realtime endpoint must use `_realtime_session`**, NOT
`_yahoo_session`.

### 4. Never auto-trigger Kill Switch on VIX / drawdown

Empirical study (CBOE 1990+, see `live/kill_switch.py` docstring):
VIX > 50 has happened 5 times historically; SPY's 250-day forward
return after those events averaged **+44.6%** (vs baseline +11.4%).
**VIX > 50 is a bottom signal, not a panic-sell signal.**

Same logic applies to any "X% drawdown → auto liquidate" trigger.
Manual control only.  This is a `live/kill_switch.py` invariant.

### 5. Bind report sends and snapshot writes to single-use server previews

GET requests must not send notifications or persist risk snapshots.

### 6. `NotifyLogHandler` is NOT auto-installed

`utils/notify.install_notify_log_handler()` is only called in tests.
In production code, do **not** use `logger.error(...)` or
`logger.exception(...)` for expected failures — those would be picked
up if/when the handler is installed and spam Feishu.

Use `logger.warning(...)` for recoverable / try-except'd errors that
the caller already surfaces to the user.  Use `logger.error(...)`
only for genuine unexpected errors that warrant Feishu attention
(when the handler is installed in `live_trader.py`).

### 7. Dashboard boundaries

React uses the local API. No broker imports or trading actions in the web layer.

## Module boundaries (layer contract)

Single repo, but strict layering — the project deliberately stays in one
codebase (no split between "risk system" and "trading system") because
the shared substrate (data/cache, broker abstraction, strategy library,
engine) is large and splitting would force duplication or a shared lib
with hidden coupling.  Instead, layer discipline carries the same
benefits at much lower maintenance cost.

### Layers (low → high)

```
utils       ← cross-cutting; no internal deps
data        ← market data + SQLite cache; deps: utils
broker      ← broker abstraction (MockBroker, FutuBroker, RetryingBroker); deps: utils
strategy    ← strategies; deps: data, utils
engine      ← backtest engines; deps: strategy, data, utils
analysis    ← pure-compute risk/perf modules; deps: engine, strategy, data, utils
                  ★ MUST NOT import live/ or broker/
live        ← live trading bridge (risk_controller, order_manager,
              kill_switch, decision_logger, risk_alerts); deps: broker,
              strategy, data, utils, analysis (read-only)
api         ← FastAPI; deps: analysis, engine, data, strategy, utils
scripts     ← cron entry; deps: most modules
```

No cycles.  `tests/test_layer_boundaries.py` enforces key import and order-submission boundaries with AST checks, and CI runs the full `tests/` directory.  It is not a complete import-graph cycle detector.

### `analysis/` is pure compute

No I/O writes (no `cache.save_*`), no broker calls, no network.  Inputs
are `pd.Series` / `pd.DataFrame` / dicts; outputs are dicts / DataFrames.
This lets `analysis/` be unit-tested without DB or broker fixtures
(currently ~5300 LOC; the bulk of the suite).

As of the layer-discipline refactor (`compute_hypothetical_positions`
moved from `live/` to `analysis/hypothetical_positions.py`),
`analysis/` no longer imports from `live/` anywhere.  The grep is green.
`live/position_stops.py` is now a thin re-export shim for backward
compatibility with the 7 other call sites that hadn't been migrated.

### `live/` is the only writer of trading-state tables

| Table | Writers | Readers |
|-------|---------|---------|
| `ohlcv_daily`, `signal_history` | `data/` providers, `scripts/daily_scan.py` | everywhere |
| `trade_pnl`, `order_log`, `slippage_log` | `live/order_manager` (via `live_trader.py`) | dashboard, analysis, reports |
| `decision_history` | `live/decision_logger` (via `live_trader.py` + KillSwitch) | dashboard `decision_review` |
| `alert_history` | `live/risk_alerts`, `live/kill_switch` | dashboard `alert_history` |
| `risk_state` | `live/risk_controller`, `live/kill_switch` | dashboard, daemon next tick |
| `portfolio_risk_snapshots` | `api/main.py` on explicit confirmation via the cache API | dashboard |
| `entry_prices` | `live/risk_controller` | engine, analysis |
| `ops_log` | utility code across `live/`, `broker/` | dashboard `ops` tab |

`api/`, `analysis/` are **read-only** with respect to
the trading-state tables above. The dashboard may persist derived portfolio
risk snapshots in `portfolio_risk_snapshots` through the dedicated cache API;
this table is analytical history and is not read by the trading daemon.

The local dashboard may record manual positions in `manual_entries` and their reviews in `manual_reviews` through
`data/holdings.py`. These bookkeeping tables must remain independent of broker,
strategy and live trading state.

Do not generalise analytical snapshot persistence to trading-state writes.
The web layer never writes request flags or submits orders. `scripts/kill_switch.py`
uses `live/kill_switch.py` locally with a mock broker. It can change shared pause
state after confirmation but cannot liquidate real positions. Keep the emergency
control independent of the web server and daemon.

### Layer-import enforcement

The rule distinguishes **broker value types** (`Order`, `OrderSide`,
`OrderStatus`, `OrderType` — pure dataclasses / enums) from **broker
implementations** (`Broker`, `MockBroker`, `FutuBroker`, `RetryingBroker`
— actual order-submitting code).  Value types are shared vocabulary;
engine and strategy may use them.  Implementations may only be touched
by `live/`, `scripts/`, and tests.

Executable AST checks in `tests/test_layer_boundaries.py` enforce these
boundaries in CI; `.github/workflows/ci.yml` runs the full test suite.  The
greps below remain useful as quick local spot-checks:

```bash
# analysis/ MUST NOT import live/
grep -rn "from live\|^import live\b" analysis/

# strategy/, data/, utils/ MUST NOT import live/ or broker/
grep -rn "from live\|^import live\b" strategy/ data/ utils/      # empty
grep -rn "from broker\|^import broker\b" strategy/ data/ utils/  # empty

# engine/ may import broker VALUE TYPES only — Order/OrderSide/OrderStatus/OrderType
# It must NOT import Broker / MockBroker / FutuBroker / RetryingBroker
grep -rn "Broker\b" engine/ \
  | grep -v "OrderSide\|OrderStatus\|OrderType\|order_type\|order side\|Order\b"
# (manual review — any line matching a *Broker class is a violation)

# Who may IMPORT broker — broader (need types/factory)
# Who may CALL broker.submit_order — narrower (only live_trader daemon + KillSwitch)
grep -rn "from broker\|^import broker\b" \
  | grep -v "^live/\|^scripts/\|^broker/\|^tests/\|^engine/\|^live_trader.py\|^analysis/"
# should be empty

# Critical: broker.submit_order calls — should only appear in:
#   live/order_manager.py  (daemon path)
#   live/kill_switch.py    (emergency path)
#   broker/middleware.py   (RetryingBroker passthrough)
#   tests/                 (test fixtures)
grep -rn "\.submit_order\b" \
  | grep -v "^live/order_manager\|^live/kill_switch\|^broker/middleware\|^tests/\|^broker/base"
# should be empty
```

If you add an import that breaks these rules, you're crossing a layer
boundary — refactor or add a justification comment with a follow-up to
CI.  Don't suppress.

## Windows / Docker quirks

- `utils/env.py` fixes GBK encoding on Windows: `sys.stdout.reconfigure(encoding="utf-8")`
- Dockerfile uses `host.docker.internal` for FutuOpenD connection (Windows/Mac specific; Linux needs `--add-host`)
- Tsinghua PyPI mirror is the primary Pipfile source; CI overrides with `PIP_INDEX_URL=https://pypi.org/simple`

## Live trading workflow

1. Run all tests first: `pipenv run pytest tests/ -v`
2. Check golden tests pass (CI gate)
3. Dry-run with mock broker: `pipenv run python live_trader.py --broker mock`
4. Verify signals with daily scan: `pipenv run python scripts/daily_scan.py`
5. Only then run with futu: `pipenv run python live_trader.py --broker futu --daemon`

## UI/UX Design Rules

所有涉及前端界面设计、开发和优化的任务，默认遵循以下工作流程。

### Codex 项目级调用

- 在仓库根目录使用 `$ui-ux-pro-max`、`$frontend-design`、`$taste-skill` 和 `$impeccable`。按阶段读取 `.agents/skills/<名称>/SKILL.md`，从对应技能目录解析脚本、资源及参考资料。
- 先核对目标页面和现有组件。视觉优化保留业务逻辑、数据含义、交易动作及风险颜色语义。
- 验收时用真实浏览器验证桌面、平板和手机布局，检查键盘焦点、筛选、详情及加载、空白、错误状态。说明实际验证范围和未覆盖项。
- 技能的来源版本、运行依赖和本地校验方法见 [项目技能说明](.agents/skills/README.md)。

### 设计阶段

- 使用 ui-ux-pro-max 确定设计系统。
- 使用 frontend-design 确定视觉创意方向。

### 开发阶段

- 使用 taste-skill 提升视觉品质。
- 保持组件、颜色、字体和间距一致。
- 优先复用项目现有设计系统。

### 验收阶段

- 使用 impeccable 审查和优化界面。
- 检查桌面端和移动端布局。
- 在浏览器中检查实际渲染效果。

### 默认审美偏好

- 简洁、精致、现代、克制。
- 参考 Linear、Stripe、Apple。
- 强调排版、留白和信息层级。
- 避免过度渐变、阴影及装饰性卡片。
- 避免千篇一律的 AI 生成风格。

## Dashboard

```bash
npm --prefix frontend ci
npm --prefix frontend run build
pipenv run uvicorn api.main:app --host 127.0.0.1 --port 8000
```

Access at http://127.0.0.1:8000. For hot reload use `npm --prefix frontend run dev`
in a separate terminal. See [local API](docs/local_api.md) for the page map,
watchlist editor, report delivery, snapshots and local Kill Switch command.

## Weekly risk report (cron)

```bash
# Manual run + Feishu push
pipenv run python scripts/weekly_risk_report.py

# Dry-run (Markdown only)
pipenv run python scripts/weekly_risk_report.py --dry-run

# Cron schedule
# 0 9 * * 1 cd /path/to/traderbridge && pipenv run python scripts/weekly_risk_report.py
```

## Proxy config (China)

Yahoo + GitHub are unreachable from mainland China without a proxy.
Add to `.env` (gitignored):

```
HTTPS_PROXY=http://127.0.0.1:7897
HTTP_PROXY=http://127.0.0.1:7897
NO_PROXY=localhost,127.0.0.1
```

Pipenv loads `.env` automatically.  Git pushes use SSH (`git@github.com`)
to bypass HTTPS proxy issues.

## Rust First Development Rules

- 开工前按 [PIOS 技术分工](docs/pios/pios-v1.md#rust-plan)确定唯一的生产实现。新增金额、仓位、组合穿透、风险、模拟订单状态机和批量计算核心直接用 Rust。已有 Python 算法按实测需求迁移，勿为新能力先做一套 Python 生产版本。
- Rust 纯计算放在 native/crates，Python 通过 native/bindings/python 的 PyO3 扩展 pios_core 调用，maturin 构建。已有 daily_grid 保留独立子进程。Python 负责 API、权限、研究、AI、数据接入及持久化，TypeScript 负责交互。
- 金额使用明确精度的十进制字符串或定标整数，禁止二进制浮点跨越账务边界。校验币种、范围、舍入和溢出。核心不得调用券商或直接写账本。
- 缺少扩展、版本不符或计算异常时明确报错，禁止放行依赖它的计划。已有路径按原后端回退，新增纯 Rust 功能回退到已验证的 wheel，无可用版本时停用。禁止默默替换计算结果。
- 运行 Rust 单测、Python 契约与集成测试、黄金样本和相关性能检查，CI 覆盖 Linux 和 Windows。测试可使用独立参考算式。每完成一个可验证的任务单独 commit，保留无关工作区改动。
