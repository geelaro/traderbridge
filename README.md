# TraderBridge

> 原名 `mytrader` — 2026-05-31 改名

个人量化**风险管理 + 决策辅助**平台 — 数据管线 → 13 策略库 → 回测 + 实盘桥梁 → **22 个风险/业绩分析模块** → 风险告警 + Kill Switch + 周报。**不替你下单，给你海图。**

[![CI](https://github.com/geelaro/traderbridge/actions/workflows/ci.yml/badge.svg)](https://github.com/geelaro/traderbridge/actions/workflows/ci.yml)
[![codecov](https://codecov.io/gh/geelaro/traderbridge/branch/master/graph/badge.svg)](https://codecov.io/gh/geelaro/traderbridge)

📐 **[完整架构与设计决策 → `docs/architecture.md`](docs/architecture.md)**

[本地启动与接口](docs/local_api.md) · [项目结构](#项目结构) · [多空信号](docs/directional_signals.md)

## 核心功能

### 数据 + 策略 + 回测(基础设施)

| 模块 | 说明 |
|------|------|
| 数据管线 | 6 数据源 + SQLite 增量缓存 + 跨源校验 + 拆股统一(`apply_us_splits`) |
| 策略库 | 13 策略,BaseStrategy + ChandelierTrailingExit Mixin + Ensemble 投票 |
| MTF 框架 | 多时间框架接口 `calculate_indicators(df, df_weekly)` |
| 策略门控 | SignalGate:市场状态感知 + 风控暂停 + 敞口检查 |
| 回测引擎 | 含滑点佣金,有符号持仓(多空),单标 + 组合回测,Walk-forward 优化 |
| 仓位管理 | `fixed_capital` / `risk_budget` 双模式,回测实盘共用 `utils/sizing.py` |

### 风险管理 + 业绩分析(平台核心)

| 模块 | 说明 |
|------|------|
| **VaR / 期望损失** | Historical / Parametric / Expected Shortfall,95% 99% 双置信度 |
| **EVT 尾部估计** | GPD POT 拟合,99.5% / 99.9% 高分位 VaR 外推 |
| **历史压力测试** | 5 场景:2008 雷曼 / 2018 Q4 / 2020 COVID / 2022 加息 / 2015 8.11 |
| **Marginal / Component VaR** | Gaussian 解析分解,Risk Parity 权重求解 |
| **What-If 假设调仓** | 调仓前预演 VaR / HHI / 行业 / 集中度变化 |
| **Brinson 业绩归因** | 行业配置 / 选股 / 交互三效应分解 |
| **6 因子归因** | Jensen α + Newey-West HAC,SPDR ETF 代理 |
| **集中度** | HHI / Effective N / Sector HHI / Top-N 占比 |
| **相关性结构** | 层次聚类 + Effective Bets(PCA),最大对相关性 |
| **回撤分析** | Underwater Curve + Drawdown Episodes + Time-to-Recover |
| **风险调整收益** | Sortino / Calmar / Omega / Pain Index / Information Ratio |
| **盈亏分析** | Realized(trade_pnl 表) + Unrealized(持仓浮动)拆分 |

### 实时告警 + 决策辅助

| 模块 | 说明 |
|------|------|
| **风险灯** | SPY MA200 + ADX + VIX **(实时,Yahoo spark)** → 🟢/🟡/🔴 |
| **风险告警状态机** | 风险灯转 RED / VIX 突破 / 持仓临近止损,飞书推送 + 历史落盘 |
| **Kill Switch** | 网页只读，本机命令手动控制暂停状态（模拟券商） |
| **风险报告** | `scripts/weekly_risk_report.py`,9 section 综合周报 → Markdown + 飞书 |
| **CBOE VIX** | 官方 CSV 全量日线 + Yahoo 实时旁路覆盖 |

### 实盘桥梁

| 模块 | 说明 |
|------|------|
| Broker 抽象 | MockBroker(dry-run)+ FutuBroker(富途 OpenD) |
| 风控 | 连续亏损熔断、波动率自适应仓位、单日上限、总敞口、行业权重、止损冷却期 |
| 风控持久化 | risk_state + entry_prices 表,守护进程重启后恢复 |
| 订单管理 | 部分成交轮询、限价单超时撤单、滑点统计、批量等风险分配 |

### 运维 + 可观测

| 模块 | 说明 |
|------|------|
| 日志 | 结构化 JSON 日志,/health HTTP 端点,ops_log + alert_history 审计 |
| Dashboard | React + FastAPI，今日、研究、绩效、风控、设置 |
| CI | GitHub Actions + Codecov + badge,push/PR 自动跑完整测试套件 |
| Docker | docker-compose.yml 一键部署 traderbridge + futu-opend + HEALTHCHECK |

## Dashboard

| 页面 | 功能 |
|-----|------|
| 今日 | 决策摘要、风险快照、市场状态、策略信号、触发预警和策略持仓 |
| 真实持仓 | 从观察列表手工录入真实持仓，按币种查看成本、市值、盈亏、策略参考与流水 |
| 研究 | 回测、归因、信号有效性、历史信号、相似行情、真实持仓复盘卡 |
| 绩效 | 盈亏分析、决策复盘和运行记录 |
| 风控 | 风险量化、What-If、告警历史、Kill Switch 状态、报告下载与推送 |
| 设置 | 观察列表编辑、策略参数与运行配置查看 |

多券商账本由 API 自动配置。[真实持仓](http://127.0.0.1:8000/holdings) →「启用多券商账户」，首次设置工作台密码后使用 `owner` 登录。已有所有者配置时直接登录。首次登记券商时[自动建库](docs/local_api.md#持久化分户账本)。

[多券商合并估值](docs/local_api.md#多券商合并估值与流水)需要 pios_core 0.20.0 或兼容版本。启用分户账本后，先按[原持仓归户](docs/local_api.md#原持仓归户)把旧流水登记到券商账户，避免重复录入期初。未启用时，在「设置」将标的加入观察列表，在「真实持仓」录入期初数量与均价，后续按成交顺序记买卖。佣金和费用单列，已含费的期初均价勿重复记费。账本保存在本地 SQLite，备份时请包含该数据库。此页仅记账，不向券商下单，今日策略、绩效、风控与日报仍沿用各自的数据源。详见[持仓接口](docs/local_api.md#手工持仓)。

**手工持仓周期**　[安装 pios_core 0.20.0](native/README.md) 后，手工持仓页仅展示当前周期。清仓当日买回沿用原周期，跨日买回另起周期。历史流水在「研究 → 真实持仓复盘卡 → 管理流水与更正记录」中查看。在「历史周期」查看每次清仓结果，在「标的汇总」对照当前、历史及合计盈亏。详见[专项进度](docs/pios/pios-progress.md#holding-cycles)。

在「真实持仓」或「研究 → 真实持仓复盘卡」按日期查看持有和已清仓标的。每次复盘单独保存判断和持仓快照。空账本不生成示例卡。今日、绩效及风控中的策略持仓来自策略回放，飞书日报不读取真实持仓或复盘笔记。详见[复盘说明](docs/local_api.md#真实持仓复盘卡)。

## 策略

| 策略 | 类型 | 方向 | 推荐度 | 描述 |
|------|------|:---:|:---:|------|
| `spy_ma_breakout` | 宏观 + 突破 | 纯多 | ★★★ | SPY MA200 宏观过滤 + MA200 趋势 + 20日新高突破 + ATR 动态止盈 + MA 止损（长线） |
| `weekly_macd_kdj` | 周线趋势 | 纯多 | ★★★ | KDJ 金叉买入 + MACD 死叉卖出（主力）|
| `trend_follower` | 短线趋势 | 纯多 | ★★★ | SMA5/20 + ADX + Chandelier 尾随止损（短线优化版）|
| `turtle_trading` | 趋势 | 多空 | ★★☆ | 大哥2.2 递归 SMA + 唐奇安通道 + ATR 固定止损 + 趋势过滤 |
| `donchian_breakout` | 动量突破 | 多空 | ★★ | 唐奇安通道突破 + 移动止损 |
| `daily_macd_kdj` | 日线 KDJ | 纯多 | ★★ | 日线 KDJ 金叉 + MACD 死叉 + ATR 止损 |
| `atr_breakout` | 波动率突破 | 纯多 | ★★ | MA + N×ATR 突破 + 移动止损 |
| `weekly_macd` | 周线趋势 | 纯多 | ★ | MACD 金叉死叉 |
| `macd_kdj` | 日/周 KDJ | 纯多 | ★ | 统一 MACDKDJStrategy，freq="W"/"D" + use_atr_stop |

> 推荐度基于 2026-05 全策略鲁棒性扫描 + 多标的 6 年回测
>
> ~~`enhanced_macd` `bollinger_mean_reversion` `bollinger_squeeze`~~ — 已从活跃策略移除（过拟合/零交易），源文件保留于 `strategy/` 供测试兼容

### 策略参数速查

| 策略 | 关键参数 | 入场条件 | 出场条件 |
|------|---------|---------|---------|
| `spy_ma_breakout` | ma=200, high=20, tp_ATR=4.0 | SPY>MA200 + Close>MA200 + 20日新高 | 止盈: entry+ATR×4 / 止损: Close<MA |
| `trend_follower` | short=5, long=20, ADX_th=15, trail=2.5 | SMA5>SMA20 + ADX>15 + +DI>-DI | 尾随止损: Close<=最高价-ATR×2.5 |
| `turtle_trading` | short=20, long=50, channel=20, trail=3.0 | 递归SMA交叉 + 通道突破(前根) + 趋势过滤 | 入场ATR固定: Close<=最高High-ATR_entry×3.0 |
| `weekly_macd_kdj` | n=9, k=3, d=3 | KDJ金叉(周线) | MACD死叉(周线) |
| `daily_macd_kdj` | n=9, k=3, d=3, trail=3.0 | KDJ金叉(日线) | MACD死叉 + ATR尾随止损 |

## 项目结构

[架构说明](docs/architecture.md) · [PIOS 长期开发计划](docs/pios/pios-v1.md) · [开发计划进度书](docs/pios/pios-progress.md) · [项目路线图](docs/ROADMAP.md)

从仓库根目录运行命令。Python 业务包保持平级，网页通过 API 调用业务模块。

| 任务 | 从哪里开始 |
|---|---|
| 修改页面 | `frontend/src/App.tsx` 管理导航和日期；业务页面按下表分目录，通用组件在 `components/` |
| 新增或修改接口 | `api/main.py` 注册路由和前端资源，`api/dependencies.py` 提供行情、配置、缓存和分户访问校验 |
| 金融计算内核 | [native/](native/README.md) 下的 `crates/` 实现新增计算，`bindings/python/` 提供 `pios_core`；日线网格保留独立进程 |
| 调整数据处理 | `api/services/` 组合数据，`analysis/` 做纯计算，`data/` 负责行情与 SQLite |
| 开发策略与回测 | `strategy/` 策略，`engine/` 回测与优化，`utils/` 共享工具 |
| 日常扫描和交易 | `scripts/daily_scan.py` 扫描；`live_trader.py`、`live/`、`broker/` 独立于网页运行 |
| 本地工具 | `scripts/` 日报、周报、优化、手动暂停、诊断和研究脚本 |
| 回归检查 | `pipenv run pytest tests/web -q` 检查看板，`pipenv run pytest -q` 跑全量 |

| 功能 | 前端（frontend/src） | 接口（api/routes） | 响应模型（api/schemas） |
|---|---|---|---|
| 今日 | [today/](frontend/src/today/) | [today.py](api/routes/today.py) | [today.py](api/schemas/today.py) |
| 真实持仓 | [holdings/](frontend/src/holdings/) | [holdings.py](api/routes/holdings.py) | [holdings.py](api/schemas/holdings.py) |
| 分户与流水 | [holdings/](frontend/src/holdings/) | [accounts.py](api/routes/accounts.py) | [accounts.py](api/schemas/accounts.py) |
| 财富、资金与预算 | [wealth/](frontend/src/wealth/) | [wealth.py](api/routes/wealth.py) | [wealth.py](api/schemas/wealth.py)、[budget.py](api/schemas/budget.py) |
| 研究与回测 | [research/](frontend/src/research/) | [research.py](api/routes/research.py) | [research.py](api/schemas/research.py) |
| 简报、证据与机会 | [research/](frontend/src/research/) | [research_records.py](api/routes/research_records.py) | [briefings.py](api/schemas/briefings.py)、[evidence.py](api/schemas/evidence.py) |
| 持仓复盘 | [research/](frontend/src/research/) | [decision_cards.py](api/routes/decision_cards.py) | [holdings.py](api/schemas/holdings.py) |
| 决策、复盘与日志 | [research/](frontend/src/research/) | [decisions.py](api/routes/decisions.py) | [decisions.py](api/schemas/decisions.py)、[journal.py](api/schemas/journal.py) |
| 模拟计划与成交 | [research/](frontend/src/research/) | [simulation.py](api/routes/simulation.py) | [sim_plans.py](api/schemas/sim_plans.py)、[sim_orders.py](api/schemas/sim_orders.py) |
| 绩效 | [performance/](frontend/src/performance/) | [performance.py](api/routes/performance.py) | [performance.py](api/schemas/performance.py) |
| 风控 | [risk/](frontend/src/risk/) | [risk.py](api/routes/risk.py) | [risk.py](api/schemas/risk.py) |
| 设置 | [settings/](frontend/src/settings/) | [settings.py](api/routes/settings.py) | [settings.py](api/schemas/settings.py) |

本机工作台支持[可选口令和独立演练环境](docs/local_api.md#本机权限与演练环境)。使用合成数据演练时运行 `pipenv run python scripts/sandbox_api.py`。

根目录的 `watchlist.toml` 和 `.env` 是运行配置。`trading_data.db` 与同名 WAL/SHM 文件是本机数据库，不属于构建产物。
`frontend/dist/`、`charts/`、`reports/`、`logs/` 分别存放前端构建、图表、报告和日志。

## 快速开始

```bash
# Python 3.10+
pip install pipenv
pipenv install --dev
# 手工持仓及周期复盘需要 Rust stable 和本机编译工具链
pipenv run install-core
pipenv run check-core
pipenv run pytest -q   # 1411 passed / 2 skipped
```

**国内必须配置代理**(Yahoo / GitHub 直连不通)。在 `.env` 写:

```
HTTPS_PROXY=http://127.0.0.1:7897
HTTP_PROXY=http://127.0.0.1:7897
NO_PROXY=localhost,127.0.0.1
```

Pipenv 会自动加载 `.env`,所有 Python 进程都会用上代理。

## 核心流程（30 分钟上手）

### 1. 数据获取 + 回测（5 min）

```bash
pipenv run python -c "
from engine.trader import run_backtest, print_result
from strategy import WeeklyMACD_KDJ
r, _ = run_backtest('AAPL', '2020-01-01', strategy_cls=WeeklyMACD_KDJ)
print_result(r)
"
```

### 2. Dashboard（5 min）

在仓库根目录运行：
```bash
npm --prefix frontend ci
npm --prefix frontend run build
pipenv run uvicorn api.main:app --host 127.0.0.1 --port 8000
```

打开 http://127.0.0.1:8000 。开发时可另开终端运行 `npm --prefix frontend run dev`，访问 http://127.0.0.1:5173 。
单机使用，不要对外暴露。设置页可编辑观察列表，今日页可保存风险快照，风险报告可下载或确认推送飞书。
Kill Switch 网页只读；[本机命令和接口说明](docs/local_api.md)。

### 3. 组合回测（5 min）

```bash
pipenv run python engine/portfolio.py
```

### 4. 策略分析（10 min）

```bash
# 成本敏感性：策略在不同费率下的表现
pipenv run python analysis/cost_sensitivity.py -s weekly_macd_kdj --symbol AAPL

# 参数鲁棒性：参数是否稳定（核心诊断工具）
pipenv run python analysis/param_robustness.py -s weekly_macd_kdj --symbol AAPL
pipenv run python analysis/param_robustness.py -s weekly_macd_kdj --symbol AAPL --sizing-mode risk_budget
```

### 5. 日常扫描、简报与参数优化

```bash
pipenv run python scripts/daily_scan.py              # 今日信号
pipenv run python scripts/daily_scan.py --history    # 近 7 天历史
pipenv run python scripts/daily_scan.py --notify     # 归档，仅有动作时通知飞书
pipenv run python scripts/daily_report.py            # 预览最近已收盘美股交易日的简报
pipenv run python scripts/daily_report.py --notify   # 即使没有动作也发送简报
pipenv run python scripts/optimize.py                # 预览滚动优化结果
pipenv run python scripts/optimize.py --apply        # 写回符合条件且无冲突的参数
```

原根目录的 `daily.py` 已拆分。旧定时任务请改用上述入口，原来的 `--optimize` 流程需要分别运行扫描和优化。
三个命令都支持 `--config` 和 `--date YYYY-MM-DD`。扫描默认使用系统日期，历史查询包含截止日在内的七个自然日。
日报基于纽约证券交易所日历，支持节假日和提前收盘，只读取策略持仓和分析结果，不归档信号，不连接实盘账户。重复使用 `--notify` 会重复发送。
飞书发送需配置 `FEISHU_WEBHOOK`，或同时设置 `FEISHU_APP_ID`、`FEISHU_APP_SECRET`、`FEISHU_CHAT_ID`。

运行 `pipenv run feishu-test --check` 在本机离线检查渠道。确认配置指向测试群后，运行 `pipenv run feishu-test --send` 发送两条固定测试消息。详见[飞书同一窗口双报测试](docs/local_api.md#飞书同一窗口双报测试)。已归档的正式晨报和午报请使用[手动发送命令](docs/local_api.md#手动发送已归档简报)，默认只预检。
优化默认在最近一期样本外 Sharpe 较正均值下降超过 30% 时提出更新，阈值可用 `--opt-threshold` 调整。

#### 每日收盘归档

启动 Dashboard API 时自动开启每日归档，无需另起脚本。关闭 API 时停止计时，若正在扫描则等待本次归档结束。多个 API worker 共用同一数据库时，只有一个负责调度，其余可在它退出后接管。数据库旁的 `*.archive.db` 仅用于进程互斥。需要关闭自动归档时，在启动 API 前设置 `TRADERBRIDGE_DAILY_ARCHIVE=0`。

每天北京时间 06:30 按纽约证券交易所日历选取最近已收盘的交易日，扫描观察列表的主策略和监控策略。周末、休市或重启遇到已归档的日期会跳过。启动时只检查最近一次到期的任务，API 停止期间无法定时运行。任务不发送飞书消息，也不下单。

信号保存在 `signal_history`。策略持仓、截至该交易日的手工持仓和收盘市场环境分别保存在 `strategy_position_history`、`portfolio_daily_snapshot` 和 `market_state_history`，三张表按 `scan_date` 保存 JSON 格式的 `payload` 和 UTC 写入时间 `recorded_at`。可在市场环境的 `archive_gaps` 查看缺口。完全没有信号时不写入归档。

```bash
pipenv run python scripts/daily_archive.py                    # 单次检查最近到期的交易日
pipenv run python scripts/daily_archive.py --date 2026-06-01  # 补录指定交易日
```

首次归档会替换当天已有的临时扫描信号。此后普通扫描仍返回计算结果，但不会修改该日归档。补录使用当前观察列表、策略配置和手工账本。只有明确要覆盖当天全部历史信号和快照时，才在指定日期后加 `--replace`。

### 6. 周报推送

```bash
# 手动生成 + 推飞书
pipenv run python scripts/weekly_risk_report.py

# Dry-run（只生成 Markdown，不推飞书）
pipenv run python scripts/weekly_risk_report.py --dry-run

# 挂 cron（每周一上午 9 点推送）
# 0 9 * * 1 cd /path/to/traderbridge && pipenv run python scripts/weekly_risk_report.py
```

报告涵盖 9 个 section:风险灯 / VaR + ES + EVT / 5 场景压力测试 / 集中度 /
相关性 / Marginal VaR / Brinson 业绩归因 / Realized+Unrealized PnL / 回撤分析。

### 7. 本机手动暂停

网页只读。命令行使用模拟券商，**不会平掉真实持仓**，不发送真实通知。

```bash
pipenv run python scripts/kill_switch.py status
pipenv run python scripts/kill_switch.py preview --reason "本地演练"
```

`trigger` 和 `reset` 需要原因与交互确认，会修改共享暂停状态。详情见[操作说明](docs/local_api.md)。

**完全手动触发**,无任何自动阈值绑定。基于实证:CBOE VIX 36 年史中 VIX > 50
共 5 次,之后 SPY 250 日平均涨 **+44.6%**(是抄底信号而非清仓信号)。
任何基于 VIX/回撤的自动平仓都会反向伤害。

## 推荐参数模板

### 主力：spy_ma_breakout（长线）

策略计算时才加载 SPY 行情。若对应日期缺少 SPY 收盘价或均线样本不足，当日禁止新开仓，持仓仍按原止盈止损规则检查。今日页的“部分数据不可用”会列出受影响的标的。

默认观察列表中的 510300、510500 用于观察 A 股大盘。两者保留周线主策略，未启用 `spy_ma_breakout` 监控，避免 A 股收盘时依赖尚未产生的同日美股收盘价。

```python
from engine.trader import run_backtest
from strategy.spy_ma_breakout import SPYMABreakout

result, df = run_backtest(
    "QQQ", "2020-01-01",
    strategy_cls=SPYMABreakout,
    sizing_mode="risk_budget",
    risk_per_trade=0.02,
    ma_period=200, high_period=20, take_profit_atr_mult=4.0,
)
```
| 标的 | MA | OOS 收益 | Sharpe | 评级 |
|------|-----|--------:|------:|:---:|
| NVDA | 200 | +66% | 1.37 | STABLE |
| QQQ | 200 | +37% | 0.74 | STABLE |
| SPY | 200 | +25% | 0.60 | STABLE |

### 短线：trend_follower

```python
from strategy import TrendFollower

result, df = run_backtest(
    "QQQ", "2020-01-01",
    strategy_cls=TrendFollower,
    sizing_mode="risk_budget",
    risk_per_trade=0.02,
    short_ma=5, long_ma=20,
    adx_threshold=15.0, trail_atr_mult=2.5,
)
```
| 标的 | OOS 收益 | Sharpe | 交易 |
|------|--------:|------:|:---:|
| NVDA | +53% | 1.26 | 32 |
| TSLA | +33% | 1.01 | 30 |
| QQQ | +27% | 1.08 | 27 |

### 备选策略

| 策略 | 适用场景 | 推荐标的 |
|------|------|------|
| `turtle_trading` | 多空双向，趋势+震荡 | SPY / QQQ / PFE |
| `weekly_macd_kdj` | 周线低频，低回撤 | AAPL / NVDA |
| `daily_macd_kdj` | 日线高频，分散风险 | AAPL / TSLA |
| `donchian_breakout` | 多空双向，波动率敏感 | QQQ |

## 仓位管理

两种仓位模式，通过 `sizing_mode` 切换。**回测与实盘共用同一仓位计算函数**（`utils/sizing.py`），确保参数优化结果可直接迁移到实盘。

### fixed_capital（默认）

策略自行决定仓位大小（通常为可用资金的 95%）：

```python
result, _ = run_backtest("AAPL", "2020-01-01", strategy_cls=WeeklyMACD_KDJ)
```

### risk_budget（风险预算，推荐实盘使用）

引擎统一按 `风险金额 / 止损距离` 计算仓位。公式与 `RiskController` 共用 `calc_risk_budget_qty()`：

```
qty = capital × risk_pct / (ATR × stop_atr_mult) × vol_scalar
```

其中 `vol_scalar` 实盘启用（根据 `vol_sensitivity` 自适应缩放），回测默认关闭。

```python
result, _ = run_backtest(
    "TSLA", "2020-01-01", strategy_cls=WeeklyMACD_KDJ,
    sizing_mode="risk_budget",
    risk_per_trade=0.02,   # 单笔风险 2%
    risk_atr_mult=2.0,     # 止损 = 2×ATR
)
```

| 模式 | 收益特征 | 回撤特征 | 适用场景 |
|------|:---:|:---:|------|
| fixed_capital | 高（满仓复利） | 高 | 回测研究，了解策略上限 |
| risk_budget 2% | 中 | 可控（<10%） | 实盘稳健执行 |

## 风控

组合回测支持完整的风控层级，所有被拦截信号记录 `rejections`：

```python
from engine.portfolio import PortfolioBacktest, Leg
from utils.sectors import DEFAULT_SECTORS

bt = PortfolioBacktest(
    legs=[Leg("AAPL", "weekly_macd_kdj"), Leg("NVDA", "weekly_macd_kdj"),
          Leg("TSLA", "weekly_macd_kdj"), Leg("SPY", "turtle_trading")],
    initial_capital=100000,
    allocation="dynamic_equal",
    # --- 仓位 ---
    sizing_mode="risk_budget", risk_per_trade=0.02,
    # --- 组合风控 ---
    max_symbol_weight=0.25,           # 单标的上限 25%
    max_sector_weight=0.30,           # 单行业上限 30%
    max_gross_exposure=0.80,          # 总敞口 ≤ 80%
    max_daily_new_positions=3,        # 单日最大新开仓
    cooldown_after_stop_days=10,      # 止损后 10 天内禁止重入
    sector_map=DEFAULT_SECTORS,
)
result = bt.run(start="2020-01-01")
result.summary()
```

## 实盘前检查清单

在启动 `live_trader.py` 实盘前，逐项确认：

- [ ] **637 测试全部通过** `pytest tests/ -q`
- [ ] **黄金样本无漂移** — CI 绿标
- [ ] `param_robustness` 评级 ROBUST 或 STABLE，非 OVERFIT
- [ ] `cost_sensitivity` 评级 A 或 B（10bp/3bp 佣金下仍盈利）
- [ ] `risk_budget` 模式 MaxDD < 15%（扛得住）
- [ ] `scripts/daily_scan.py` 能正常输出今日信号，无数据缺失告警
- [ ] FutuOpenD 已启动（如用富途）— `ps aux | grep FutuOpenD`
- [ ] 飞书 Webhook 已配置（如用通知）— `echo $FEISHU_WEBHOOK`
- [ ] MockBroker dry-run 先跑一周，确认无异常
- [ ] 初始资金 ≤ 可承受全部亏损的金额
- [ ] **active 策略对 P2-1 不敏感**（见下方 Known Issues）

## 因子归因（解构组合收益）

回测出的 Sharpe / CAGR 不直接说明策略好坏——可能只是市场 Beta + 因子暴露的杠杆叠加。
`analysis/factor_attribution.py` 用 ETF 代理因子做 OLS 回归（Newey-West HAC 修正），
告诉你"组合收益里 α 占多少、各因子占多少、α 是否统计显著"。

### 因子集

| 因子 | 代理 ETF | 含义 | 起始 |
|---|---|---|---|
| MKT | SPY − SHV | 市场超额 | 2007 |
| SMB | IWM − SPY | 小盘溢价 | 2000 |
| HML | IVE − IVW | 价值 vs 成长 | 2000 |
| MOM | MTUM − SPY | 动量溢价 | **2013-08** |
| QMJ | QUAL − SPY | 质量溢价 | 2013-07 |
| BAB | USMV − SPY | 低波动溢价 | 2011-10 |

`mode="full"` 用 6 因子（数据需 ≥ 2013-08）；`mode="ff3"` 用 MKT/SMB/HML 三因子（可回溯到 2000）。

### 用法

```python
from engine.portfolio import Leg, PortfolioBacktest
from analysis.factor_returns import FactorReturns
from analysis.factor_attribution import FactorAttribution

bt = PortfolioBacktest(
    legs=[Leg("AAPL", "weekly_macd_kdj"), Leg("NVDA", "weekly_macd_kdj"), ...],
    initial_capital=100000,
)
result = bt.run(start="2018-01-01", end="2024-12-31")

factors = FactorReturns(mode="full").load("2018-01-01", "2024-12-31")
attr = FactorAttribution(result.equity_curve, factors)
print(attr.regress().summary())
```

或者直接在 dashboard 里点 "因子归因" tab。

### 判读规则

| α t-stat | R² | 结论 |
|---|---|---|
| > 2.0 | < 0.7 | **真 alpha** — 值得放大 / 加杠杆 |
| > 2.0 | > 0.85 | **可疑** — alpha 显著但 R² 极高，可能是因子组合 |
| < 1.5 | > 0.85 | **基本无 alpha** — 收益基本被因子暴露解释，简化为 ETF 组合 |
| < 1.5 | < 0.7 | **信号弱** — alpha 不显著且 R² 偏低，样本不足或策略不稳 |

### 滚动 α — 检查 alpha 是否退化

```python
rolling = attr.rolling_alpha(window_days=252)  # 1 年滚动窗口
# rolling['alpha_tstat'] 持续 > 2 → α 稳定
# 趋势下行 → α 退化中, 策略需要重新拟合或退役
```

或运行 `pipenv run python analysis/rolling_alpha.py` 输出到 `reports/rolling_alpha.png`。

## 信号有效性（Forward Return）

回答跟回测**不同的**问题：不是"策略整体能否赚钱"，而是"信号本身有没有预测力"。

策略整体不赚钱有 N 种原因（出场太早、止损太紧、sizing 不当），但**信号本身**可能是真有效的。`analysis/forward_return.py` 把这两件事解耦：对每个 `Signal == 1` 的 bar，计算后 30/90/180 个交易日的实际收益分布。

### 用法

```python
from analysis.forward_return import compute_forward_returns, summarise

# df 是策略 calculate_indicators 之后的 DataFrame, 含 Signal 列
fr = compute_forward_returns(df, horizons=[30, 90, 180], direction=1)
stats = summarise(fr, direction=1)
print(stats.summary())
```

或 dashboard 的"信号有效性" tab，选标的 + 策略 + 方向 + horizons → 直接看分布直方图。

### 判读

| Sharpe | win_rate | 含义 |
|---|---|---|
| > 0.5 | > 55% | **信号有效** — 入场时机有预测力，若策略不赚钱大概率是出场逻辑问题 |
| < 0.5 | > 55% | 边际有效 — win_rate 还行但收益分布平 |
| < 0.5 | < 55% | **信号无预测力** — 改入场逻辑或换标的 |
| n < 10 | — | 样本不足，结论不可靠 |

### 示例发现

跑 `weekly_macd_kdj` 买入信号在当前 watchlist (2018-2026) 上：

```
horizon    n   median    win%   sharpe
  30d    370  +11.05%   70%    +0.43
  90d    299  +37.44%   77%    +0.41
 180d    208  +52.59%   84%    +0.51   ← 信号有效
```

**Forward return 看上去高（+52.6% median）远超策略整体 CAGR (+19%)**，第一直觉会想"出场逻辑太严苛，吞掉了 alpha"。但用 `scripts/exit_experiment.py` 实验对比四种出场规则（默认 MACD 死叉 / 加 ATR 止损 / 慢 MACD / 完全不出场 / B&H）后真相相反：

| 策略 | CAGR | Sharpe | MaxDD |
|---|---|---|---|
| 默认 (MACD 死叉) | +19.0% | **1.49** | -43% |
| 不主动出场（alpha 上限）| +32.5% | 1.26 | -72% |
| 等权 B&H | +54.5% | 0.98 | -47% |

**MACD 死叉出场少赚 13.5%/年但救回 29% 回撤，Sharpe 反而是四个里最高的**。Forward return 信号确实有效，**出场逻辑是把"好信号"转成"好策略"的关键机制，不是 alpha 杀手**。结论：默认参数已是风险调整最优。Forward return 在这里的价值是**验证现状是对的**，不是发现要改什么。

## Known Issues

### P2-1：实盘 daemon 用未完成 bar 算信号

**现状**：`live_trader.py --daemon` 每 5 分钟轮询，扫描时用的是"当日未收盘 bar"
（Close = 当前 last_price，盘后会被真实收盘价覆盖）。

**影响因策略而异**：

| 策略 | 实盘安全等级 | 原因 |
|---|---|---|
| `weekly_macd_kdj` | ✓ 安全 | 周线信号本就稀疏（≤1 次/周），日内闪烁概率极低 |
| `turtle_trading` | ⚠ 中 | 突破点附近徘徊时偶有日内闪烁 |
| `daily_macd_kdj` | ⚠ 高 | 日内 close 波动直接驱动 K/D，假入场风险大 |
| `rsi2_mean_reversion` | ⚠ 高 | 依赖"3 连阴"+当日 close 方向，反复触发 |
| `spy_ma_breakout` | ⚠ 极高 | `Close == N_day_high` 盘中创新高就触发 |

**当前主力 `weekly_macd_kdj` 实盘行为是安全的**，因此 P2-1 暂时未修。

**触发修复的场景**（任一即应先做 P2-1）：
- 把任何 ⚠ 标记的策略设为 watchlist 的 `active`
- 启动多因子模型 / Ensemble 实盘下单
- 接入日内策略
- 想让回测优化的参数可严格迁移到实盘

**修复方向**（已立项，不在当前 ROADMAP）：
- 入场延次日开盘提交（次日 MARKET 单，与回测 `next_open` 对齐）
- 出场保持即时响应（紧急止损 / 跳空保护）
- 新增 `pending_orders` 表 + post-close / pre-market 双时点

## 运维特性

### 日志

三类日志隔离 + 文件 JSON 格式输出：

| 日志文件 | 写入者 | 格式 |
|---------|--------|------|
| `logs/live.log` | live_trader.py | JSON 行（Loki/ELK 可解析） |
| `logs/daily.log` | scripts/daily_scan.py | JSON 行 |
| `logs/traderbridge.log` | `scanner` 日线请求与结果、`data.provider` 缓存命中、数据源请求与冷却等 | JSON 行 |

Windows 下，日志每次写完即关闭文件。轮转遇到共享冲突时，当前进程会提示一次并继续追加，60 秒后在下一次写入时重试。占用期间文件可能超出配置大小。请检查仍在运行的旧服务。测试进程通过 TRADERBRIDGE_LOG_DIR 使用独立临时目录。

排查新增标的时，可在项目根目录运行 `grep -F SPCX logs/traderbridge.log | tail -20`。将 SPCX 替换为目标代码。`scanner` 记录请求和实际读到的日线，`data.provider` 记录缓存、下载和冷却。缓存完整时无需再次下载。美股盘前按上一个已收盘交易日核对数据日期。

### Docker 部署

```bash
docker compose up -d
```

### 市场状态配置

`watchlist.toml`:

```toml
[market_state]
enabled = true
proxy_symbol = "SPY"
```

## 添加新策略

```python
from strategy.base import BaseStrategy, StrategyParams

class MyParams(StrategyParams):
    ma_period: int = 20

class MyStrategy(BaseStrategy):
    params: MyParams

    def calculate_indicators(self, df):
        df["Signal"] = 0
        df.loc[..., "Signal"] = 1
        return df

    @property
    def min_bars(self) -> int:
        return 20
```

需要同步修改 3 处：
1. `strategy/__init__.py` — 添加到 `STRATEGY_MAP`
2. 策略类定义 `grid` 属性（优化器自动发现）
3. `watchlist.toml` — 添加 `[strategy.xxx]` 参数段

## 接入券商

守护进程在提交前记录委托意图，收到编号后按券商编号恢复对账。若日志提示「委托回执未知」，说明本地只有 `intent:` 编号，无法判断券商是否受理。此时会暂停该券商的后续提交，重启也不会重发。请先停守护进程，按 `order_log` 中的时间、标的、方向和数量核对券商委托、成交及持仓。未确认前不要清除 `risk_state` 的 `pending_order:<券商名>` 标记或手工重发。

```python
from broker.futu import FutuBroker
trader = LiveTrader(broker=FutuBroker(host="127.0.0.1", port=11111))
trader.run()
```

实现 `Broker` 抽象接口即可接入任意券商。
