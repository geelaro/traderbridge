# TraderBridge

[ChatGPT 每日简报单向同步](docs/pios/briefing-sync.md)支持本地目录及私有 GitHub，默认只预检。[待核原文归档](docs/pios/briefing-archive.md)与严格研究导入分别授权，待核原文只能阅读。[PIOS 后端内置同步](deploy/briefing-sync/README.md)默认关闭。启用后随工作台启动补录，按新加坡时间 09:00、15:00 拉取，无需另装系统计划任务。Linux 隔离合成样例已验证，真实远端和 Windows 尚未验收。

TraderBridge 是运行在本机的个人投资工作台。它把多券商记账、组合估值、研究、模拟执行与复盘放在一起，也提供策略回测、风险分析和报告。**网页不连接券商下单。** 交易守护进程是独立入口，不需要随工作台启动。

[![CI](https://github.com/geelaro/traderbridge/actions/workflows/ci.yml/badge.svg)](https://github.com/geelaro/traderbridge/actions/workflows/ci.yml)
[![codecov](https://codecov.io/gh/geelaro/traderbridge/branch/master/graph/badge.svg)](https://codecov.io/gh/geelaro/traderbridge)

[快速开始](#快速开始) · [页面导航](#dashboard) · [本机权限与接口](docs/local_api.md) · [项目结构](#项目结构) · [项目架构图](docs/architecture.svg) · [架构说明](docs/architecture.md) · [验收进度](docs/pios/pios-progress.md#当前进度)

## 快速开始

从仓库根目录执行。按 [CI 配置](.github/workflows/ci.yml)使用 Python 3.10、Pipenv 和 Node.js 24（含 npm）。从源码构建原生扩展还需要 Rust stable 和本机链接器；已有对应平台 wheel 可按[离线安装说明](native/README.md#独立构建及离线安装)操作。

```bash
pipenv install --dev
pipenv run install-core
pipenv run check-core
npm --prefix frontend ci
npm --prefix frontend run build
pipenv run uvicorn api.main:app --host 127.0.0.1 --port 8000
```

打开[今日概览](http://127.0.0.1:8000/)或[接口文档](http://127.0.0.1:8000/docs)。请只绑定本机回环地址。首次构建前若已启动 API，构建后需重启才能挂载页面。开发时可另开终端运行 `npm --prefix frontend run dev`，见[开发模式](docs/local_api.md#启动)。

**升级已有工作台**：先备份账本并停止旧 API，再执行上述步骤。当前仓库构建 `pios_core 0.31.0`。只更新 Python 依赖不会更新扩展。检查命令核对接口可用性，不验证账本或计算结果。正常启动默认启用今日预热和[每日收盘归档](#每日收盘归档)。

## Dashboard

| 页面 | 路径 | 主要用途 |
|---|---|---|
| 今日概览 | `/` | 市场状态、策略信号、策略持仓、预警和风险快照 |
| 投资总览 | `/wealth` | 分户资产自动估值、收益与基准、风险预算、ETF 穿透与压力测试 |
| 真实持仓 | `/holdings` | 手工账本、多券商合并、导入、资金与负债、持仓周期 |
| 研究 | `/research/catalog` | 研究目录、每日简报和证据。高级研究保留单标回测 `/research`、组合回测及样本外验证 |
| 决策 | `/research/opportunities` | 机会池、审批与模拟执行 |
| 复盘 | `/research/cards` | 真实持仓复盘、机会复盘、个人知识库和归因 |
| 复盘 · 绩效分析 | `/performance` | 已实现交易盈亏、策略持仓每股浮盈亏、决策复盘与运行记录 |
| 风控 | `/risk` | 风险量化、What-If、告警历史、暂停状态、综合报告 |
| 设置 | `/settings` | 编辑观察列表，查看策略参数和运行配置 |

**先选对账本。** 未启用分户时，在「设置」维护观察列表，再到「真实持仓」[录入期初与成交](docs/local_api.md#手工持仓)。费用单列，已含费用的期初均价不要重复记费。清仓当日买回沿用原周期，跨日买回另起周期；已清仓记录到[持仓复盘](docs/local_api.md#真实持仓复盘卡)查看。

**使用多券商账户**：从本机 API 的[真实持仓](http://127.0.0.1:8000/holdings)选择「启用多券商账户」，设置口令后用 `owner` 登录。已配置所有者可直接登录。首次登记账户时[自动建库](docs/local_api.md#持久化分户账本)。旧流水先做[原持仓归户](docs/local_api.md#原持仓归户)，不要重复录入期初。再按账户和币种登记[资金与负债](docs/local_api.md#资金与负债)，余额为零也要明确登记。

**看账户收益用投资总览**。它复用已登记的持仓和资金，不需要重录。缺价时先核对[估值来源](docs/local_api.md#已登记资产自动估值)。[投资账户绩效](docs/local_api.md#投资账户绩效)基于可核对的估值快照；「绩效」页的交易记录和策略回放不能代替账户净值。

研究工作流：[每日简报](docs/local_api.md#每日投资简报) → [研究证据](docs/local_api.md#研究证据) → [机会池](docs/local_api.md#机会池与三情景分析) → [六关决策](docs/local_api.md#六关决策与人工批准) → [模拟计划](docs/local_api.md#手工模拟计划) → [模拟成交](docs/local_api.md#模拟订单与成交) → [机会复盘](docs/local_api.md#机会复盘与周报)。

## 核心功能

### 数据 + 策略 + 回测(基础设施)

| 模块 | 说明 |
|------|------|
| 数据管线 | 多源行情、SQLite 增量缓存、跨源校验、美股拆股统一处理（`apply_us_splits`） |
| 策略库 | [10 个注册策略](strategy/STRATEGY_GUIDE.md#快速对照表)，另有组合投票工具 `StrategyEnsemble` |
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
| 日志 | JSON 结构化日志、`ops_log` 与 `alert_history` 审计 |
| Dashboard | React + FastAPI，健康检查 `GET /api/v1/health` |
| CI | Python 全量测试及覆盖率、Linux/Windows 原生契约、前端构建与路由体积检查 |
| Docker | [交易守护进程配置](#docker-部署)，不用于启动本地 Dashboard |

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
| `rsi2_mean_reversion` | ETF 均值回归 | 纯多 | 未评级 | RSI(2) 超卖、连续三天下跌且站上长期均线 |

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

[![TraderBridge 项目总览，五条运行路径与共享模块](docs/architecture.png)](docs/architecture.svg)

点击图片查看矢量原图。网页和交易守护进程独立启动。R18 离线实验读取冻结快照，VIX/SPY 前瞻档案支持[设置页自动采集与策略观测确认](docs/pios/r18/README.md#每日策略观测与长期跟踪)，也可使用独立 CLI。

[架构说明](docs/architecture.md) · [PIOS 长期开发计划](docs/pios/pios-v1.md) · [开发计划进度书](docs/pios/pios-progress.md) · [项目路线图](docs/ROADMAP.md)

从仓库根目录运行命令。Python 业务包保持平级，网页通过 API 调用业务模块。

| 任务 | 从哪里开始 |
|---|---|
| 修改页面 | `frontend/src/main.tsx` 负责导航和投资总览入口，`App.tsx` 管理其他页面和分析日期；共享组件在 `frontend/src/components/` |
| 新增或修改接口 | `api/main.py` 注册路由和前端资源，`api/dependencies.py` 提供行情、配置、缓存和分户访问校验 |
| 金融计算内核 | [native/](native/README.md) 下的 `crates/` 实现新增计算，`bindings/python/` 提供 `pios_core`；日线网格保留独立进程 |
| 调整数据处理 | `api/services/` 组合数据，`analysis/` 做纯计算，`data/` 负责行情与 SQLite |
| 开发策略与回测 | `strategy/` 策略，`engine/` 回测与优化，`utils/` 共享工具 |
| 日常扫描和交易 | `scripts/daily_scan.py` 和 `live_trader.py` 共用 [扫描器](strategy/signal_scanner.py)，支持的三种策略[优先 Rust，异常回退 Python](docs/scan-rollout.md)。[信号门控](strategy/signal_gate.py)与 `live/`、`broker/` 中的委托执行分开 |
| 离线实验 | [R18 A–D](docs/pios/r18/README.md) 按冻结协议运行基准、成本与样本外检验 |
| 时点档案 | [PIT 操作与恢复](docs/pios/r18/pit-archive.md) 记录收件时间、版本与备份，历史旁证独立保存 |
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

### 本地数据与备份

`watchlist.toml` 是运行配置，`.env` 存放本机环境变量。以下是默认文件，实际路径以[账本配置](docs/local_api.md#持久化分户账本)为准：

| 文件 | 内容与恢复范围 |
|---|---|
| `trading_data.db` | 行情、策略记录、手工持仓和研究数据。[手工账本备份](docs/local_api.md#手工账本加密备份)不等于整库备份 |
| `trading_data.db.pios.db` | [多券商分户账本](docs/local_api.md#分户账本加密备份与恢复)，与主库分开备份 |
| `trading_data.db.pios.db.wealth-auto.db` | [每日估值归档](docs/local_api.md#每日估值归档备份与恢复)，不在分户账本备份内 |
| `trading_data.db.vix.db` | Cboe 历史观察库，批次回填时间仅证明当时取得数据 |
| `output/r18/` | 冻结研究快照、独立研究库和复核证据 |
| `output/pit/`、`output/pit-backups/` | 原始响应、验证事件、回执链及独立副本，另行保留可信链头摘要 |
| `output/pit-history/` | 只读抢救的历史证据，按内容摘要分目录 |
| `.trading_data.db.pios.db.owner` | 网页首次设置产生的口令校验文件，需单独保管 |

不要将数据库、WAL/SHM 或口令文件当作构建产物清理。`frontend/dist/` 为前端构建目录，`charts/`、`reports/`、`logs/` 分别存放图表、报告和日志。

### 开发验证

```bash
pipenv run pytest tests/test_golden.py tests/test_layer_boundaries.py -q
pipenv run pytest tests/web -q
pipenv run pytest -q
cargo test --locked --release --workspace --manifest-path native/Cargo.toml
npm --prefix frontend run build -- --manifest
node --test frontend/tests/route-chunks.test.mjs
```

通过数与跳过项取决于当前环境。参见[前端检查与浏览器演练](docs/local_api.md#前端按需加载检查)、[原生计算](native/README.md)及[可选日线网格后端](native/daily_grid/README.md)。

### 可选代理

若当前网络需要代理，在根目录 `.env` 中配置实际地址，例如：

```
HTTPS_PROXY=http://127.0.0.1:7897
HTTP_PROXY=http://127.0.0.1:7897
NO_PROXY=localhost,127.0.0.1
```

Pipenv 与项目入口会加载 `.env`。本机 API 地址应保留在 `NO_PROXY` 中。

## 核心流程（30 分钟上手）

### 1. 数据获取 + 回测（5 min）

```bash
pipenv run python -c "
from utils.bootstrap import setup_runtime
setup_runtime()
from engine.trader import run_backtest, print_result
from strategy import WeeklyMACD_KDJ
r, _ = run_backtest('AAPL', '2020-01-01', strategy_cls=WeeklyMACD_KDJ)
print_result(r)
"
```

### 2. Dashboard（5 min）

按[快速开始](#快速开始)启动后，打开 http://127.0.0.1:8000 。设置页可编辑观察列表，今日页可确认保存风险快照，风控页可下载报告或确认推送飞书。Kill Switch 在网页中只读。

### 3. 组合回测（5 min）

```bash
pipenv run python engine/portfolio.py
```

### 4. 策略分析（10 min）

```bash
# 成本敏感性：策略在不同费率下的表现
pipenv run python analysis/cost_sensitivity.py --strategy weekly_macd_kdj --symbol AAPL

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

归档或分户收盘估值抛出异常时，调度器最多再试 3 次，每次分别在上次失败后等待 1、5、15 分钟。重试不会覆盖已有归档。若信号已归档，重试时仍会检查分户估值。有行情缺口但已保存的归档不会自动重做。等待期间继续核对已配置的简报回执，到下一个北京时间 06:30 后只处理新任务。重试次数仅保存在内存中，重启或切换调度进程后会重新检查最近一期。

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

`trigger` 和 `reset` 需要原因与交互确认，会修改共享暂停状态。暂停生效后守护进程拒绝新的开仓请求。**暂停不会撤销此前已登记或发出的委托**，恢复前请核对未决委托、成交和持仓。详情见[操作说明](docs/local_api.md)。

VIX 和回撤只用于风险分析，不自动触发 Kill Switch。

## 策略参数示例

以下收益和评级为历史样本，不是当前版本的复测结果。独立运行 Python 片段时，先调用 `utils.bootstrap.setup_runtime()`，再导入业务模块。

### 长线：spy_ma_breakout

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
from engine.trader import run_backtest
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

通过 `sizing_mode` 切换。风险预算模式共用 `utils/sizing.py` 的计算函数，执行时点、行情和风控约束仍需分别验证。

### fixed_capital（默认）

策略自行决定仓位大小（通常为可用资金的 95%）：

```python
result, _ = run_backtest("AAPL", "2020-01-01", strategy_cls=WeeklyMACD_KDJ)
```

### risk_budget（风险预算）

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

风险预算控制单笔计划风险，不保证最大回撤。以上数字仅为参数示例。

## 风控

组合回测在生成开仓计划时检查风控条件，拒单原因记录在 `rejections`。总敞口按已有多空持仓的绝对市值与本次拟开仓金额计算。分批退出按完整交易周期统计盈亏，详见[组合回测与成交记账](docs/architecture.md#组合回测与成交记账)。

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

- [ ] 运行 `pipenv run pytest tests/ -q`，确认没有失败并检查跳过原因
- [ ] 运行 `pipenv run pytest tests/test_golden.py -q`，确认黄金样本无漂移
- [ ] `param_robustness` 评级 ROBUST 或 STABLE，非 OVERFIT
- [ ] `cost_sensitivity` 评级 A 或 B（10bp/3bp 佣金下仍盈利）
- [ ] `risk_budget` 模式 MaxDD < 15%（扛得住）
- [ ] `scripts/daily_scan.py` 能正常输出今日信号，无数据缺失告警
- [ ] FutuOpenD 已启动（如用富途）— `ps aux | grep FutuOpenD`
- [ ] 如需通知，运行 `pipenv run feishu-test --check` 离线核对配置，不输出密钥
- [ ] MockBroker dry-run 先跑一周，确认无异常
- [ ] 初始资金 ≤ 可承受全部亏损的金额
- [ ] 核对启用策略的信号时点与未收盘行情影响（见下方 Known Issues）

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
    legs=[Leg("AAPL", "weekly_macd_kdj"), Leg("NVDA", "weekly_macd_kdj")],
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

`live_trader.py --daemon` 默认每 5 分钟轮询，可用 `--interval` 调整。盘中最新价与最终收盘价可能不同，依据当日价格计算的突破、均线或振荡指标可能在收盘前变化。周线策略也不能据此视为已验证。回测、收盘归档与实时执行的信号时点需要分别核对。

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

**不要用 Compose 启动工作台。** [Dockerfile](Dockerfile) 默认执行 `live_trader.py --broker futu --daemon`，并启用 `--notify`、`--all-day`，没有 `--dry-run`。[Compose 配置](docker-compose.yml) 还引用 `futu-opend:latest`，映射 8080 和 11111 端口。请先审查镜像、挂载、网络、账户及执行权限。仅使用网页时按[快速开始](#快速开始)运行 Uvicorn。

### 市场状态配置

`watchlist.toml`:

```toml
[market_state]
enabled = true
proxy_symbol = "SPY"
```

## 添加新策略

以 [weekly_macd.py](strategy/weekly_macd.py) 为例：

1. 在 `strategy/` 新建模块。参数用冻结的 `StrategyParams` 数据类，网格写在参数类的 `grid` 上。策略继承 `BaseStrategy`，用 `@register("名称")` 注册，实现 `min_bars` 和 `calculate_indicators(df, df_weekly=None)`，返回包含整数 `Signal` 的数据。
2. 在 [strategy/__init__.py](strategy/__init__.py) 导入模块以触发注册。[优化器](engine/optimize.py)从策略实例的参数类读取网格，无需手工维护两份映射。
3. 在 `watchlist.toml` 添加对应的 `[strategy.名称]`，补充策略和回测回归，核对[多空信号约定](docs/directional_signals.md)。

## 接入券商

### 富途多市场资金与汇率

单市场按当地币种计价。多市场交易按美元检查风险，守护进程每轮从启动时指定的 TOML 文件读取一次 `[execution.fx]`。填写本机当天日期和经核实的直接汇率，数值为一单位外币可兑换的美元数量，使用带引号的正十进制字符串，最多十位小数。以下为格式示例，日期和数值只用于测试。

```toml
[execution.fx]
auto = false
as_of = "2000-01-01"
HKDUSD = "0.125"
CNHUSD = "0.14"
```

默认手动配置。开启 `auto = true` 后，每轮优先采用当天填写的汇率，缺少的币种从 Yahoo Finance 查询 `HKDUSD=X` 或 `CNHUSD=X`。只接受本机当天且不晚于当前时间的直接报价，不沿用昨日数据，不改写配置文件。当天显式填写的无效值需要手动修正。自动报价及失败原因可在运行日志中核查。

缺少有效汇率或[原生扩展](native/README.md)时，跳过依赖换算的新开仓。已有持仓无法折算时，总敞口未知，暂停整组新开仓，保留平仓和空头回补。成交回报和滑点仍按原币核对。请核对券商账户快照采用的汇率与本机配置的差异。

### 未决委托与升级核对

富途模拟盘提交新订单前需[重建原生扩展](native/README.md)并运行 `pipenv run check-core`。新版记录下单前股数，成交后核对该标的的券商持仓。若出现 `position_mismatch`，系统暂停该组合后续委托，下一轮重新查询，重启后继续核对。若差异持续，请停守护进程，核实账户、成交明细、人工交易及公司行动，保留对账标记。升级前未记录期初股数的委托仍需人工核对持仓。

首次使用新版富途适配器前，请核对旧版未决委托、交易计数、历史权益峰值和持仓成本。旧版共享状态缺少账户归属，新版保留原记录，不会自动归入某个富途账户组合。出现旧版未决标记时，新提交会暂停。恢复带账户标识的未决委托时，请使用原市场和账户组合。

守护进程在提交前记录委托意图，收到编号后按券商编号恢复对账。若日志提示「委托回执未知」，说明本地只有 `intent:` 编号，无法判断券商是否受理。此时会暂停该券商的后续提交，重启也不会重发。请先停守护进程，按 `order_log` 中的时间、标的、方向和数量核对券商委托、成交及持仓。未确认前不要清除 `risk_state` 的 `pending_order:<账户组合或券商名>` 标记或手工重发。

收到「未决委托回报异常」时，先核对券商订单号、标的、方向、原始委托数量与累计成交数量。部分成交后，`order_log.qty` 保存累计成交数量，`risk_state` 的 `pending_order_qty:<账户组合或券商名>` 保存原始委托数量。撤单请求被接受后，守护进程仍会等券商确认最终状态。收到一致的终态回报后，系统自动对账并清除未决标记。详见[交易风控与委托恢复](docs/architecture.md#order-recovery)。

本机演练可用 `pipenv run python live_trader.py --broker mock --dry-run`。请保留 `--dry-run`，单独使用 `--broker mock` 仍会写入持久化交易状态。演练从当前风控计数和持仓成本开始，模拟成交、盈亏和决策记录只保留在本次会话的内存中。演练仍会读写行情缓存、检查共享手动暂停状态并记录日志。启用 `--notify` 仍可能发送通知。

富途港股请使用带市场前缀的代码，如 `HK.00700`。行情、持仓、平仓和回报使用相同标识。已有的无前缀记录请按券商原始回报核实市场。新增券商适配器需实现 `broker/base.py` 中的 `Broker` 接口，不要从网页路由调用。
