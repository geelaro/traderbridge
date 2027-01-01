# TraderBridge 架构

> [目录索引](../README.md#项目结构) · [启动及接口](local_api.md) · [多空信号](directional_signals.md)

## 全项目架构图

[![工作台、批处理、离线实验、时点档案和交易守护进程的输入、处理与输出](architecture.png)](architecture.svg)

[放大查看 SVG](architecture.svg) · [下载 PNG](architecture.png) · [开发与验收进度](pios/pios-progress.md#当前进度)

[性能基准与 Rust 迁移优先级](performance-baseline.md)覆盖这五条路径的代表性工作负载，包含耗时、内存、复跑命令和测量边界。

从左向右读每一行。工作台与交易守护进程可以分别运行。中间三行均为独立脚本，分别用于日常研究、冻结实验和行情取证。底部列出可复用模块，具体依赖见第二节。

## 项目定位

TraderBridge 在一套代码库内提供三个相互隔离的入口：本机投资工作台、研究与批处理工具、交易守护进程。它们共用行情和分析模块，但使用不同的记账与执行路径。网页中的真实持仓来自用户登记的流水，策略持仓来自回放，模拟成交不会写入交易守护进程的订单表。

---

## 一、应用入口

| 入口 | 职责 |
|---|---|
| `api.main:app` | 注册 HTTP 接口；如果已有前端构建，提供静态资源和页面深链接 |
| `frontend/src/main.tsx` | 挂载 React、切换路由和恢复滚动位置；`/wealth` 单独挂载，其余入口由 `App.tsx` 分发 |
| `scripts/daily_scan.py` | 扫描、归档、历史查询及动作通知 |
| `scripts/daily_report.py` | 收盘简报预览及可选飞书发送 |
| `scripts/optimize.py` | 滚动优化预览及显式更新配置 |
| [scripts/pios_r18.py](../scripts/pios_r18.py) | A–D 冻结实验、离线验证、结果与重放证据 |
| [scripts/vix_history.py](../scripts/vix_history.py) | 显式回填 Cboe 历史价格，保留实际批次采集时间 |
| [scripts/pit_archive.py](../scripts/pit_archive.py) | 手动采集、历史证据抢救、截点查询、回执校验和独立备份 |
| `live_trader.py` | 交易桥梁，独立运行 |
| `scripts/` | 周报、诊断、研究及本地手动控制 |

## 二、分层架构

以下箭头表示调用或依赖，不代表启动顺序。

```text
frontend/src/{today,holdings,wealth,research,performance,risk,settings}
  -> HTTP /api/v1
     -> api/routes/ -> api/schemas/ + api/dependencies.py
                    -> api/services/ -> analysis/ -> engine/ -> strategy/
                                      -> data/ -> utils/
                                      -> pios_core (PyO3) -> native/crates/
engine/daily_grid.py -> native/daily_grid/ (TBG1)

scripts/daily_report.py -> api/services/ + utils/notify.py
scripts/optimize.py -> engine/optimize.py
scripts/pios_r18.py -> data/pios_validation_* + analysis/pios_validation.py -> pios_core
scripts/pit_archive.py -> data/pit_archive.py + data/pit_rescue.py -> pios_core
scripts/daily_scan.py -> strategy/signal_scanner.py + analysis/ + data/ + utils/
live_trader.py -> strategy/signal_scanner.py + strategy/signal_gate.py
               -> live/ -> broker/ + analysis/ + data/ + utils/
```

- 页面负责交互与展示。跨页面组件在 `frontend/src/components/`，请求、格式和共享类型在 `api.ts`、`format.ts`、`types.ts`。
- HTTP 层负责参数验证、错误映射和响应模型。新增功能时，优先在同名页面、路由、模型中扩展，在 `tests/web/` 验证契约。
- `api/main.py` 用 `create_app()` 组装权限中间件、接口和静态资源。`book_path()` 返回路径时才注册 `/api/v1/accounts`；演练模式不挂载该路由组。
- `api/routes/accounts.py` 组合财富、决策和模拟子路由。固定路径要先于 `/{account}/...` 注册；除首次设置外，分户接口必须依赖 `owner_book`，写操作还需 `local_write`。
- `api/routes/research.py` 组合回测、研究记录与复盘卡。私人研究记录通过路由依赖统一禁止缓存，公开示例独立提供。
- 网页不依赖交易执行层或券商实现。手工账本、研究记录和模拟计划与交易状态隔离；报告推送和分析快照需要预览确认，Kill Switch 网页只读。
- [原生计算](../native/README.md)不写账本。Python 负责数据接入和事务，已有收益率分析共用 `analysis/returns.py` 清洗输入。
- `analysis/` 不依赖 `live/` 或 `broker/`。交易状态由交易层写入，分析快照单独存放。
- 边界测试见 [核心分层](../tests/test_layer_boundaries.py) 和 [网页接口](../tests/web/test_boundaries.py)。

### 组件之间如何协作

下图按调用方向连接主要模块。前端只通过 HTTP 访问工作台。共享计算模块可以同时接受多个入口的调用，各入口各自负责权限与持久化。

```mermaid
flowchart TD
    UI["React / TypeScript"] -->|HTTP| API["FastAPI · 本机访问控制"]
    API --> Routes["routes · schemas · dependencies"] --> Services["api/services"]
    Batch["扫描、日报、优化脚本"] --> Services
    Batch --> Engine["engine · 回测与优化"]
    Services --> Analysis["analysis · 风险与绩效"]
    Analysis --> Engine --> Strategy["strategy · 策略信号"]
    Engine -->|可选子进程| Grid["native/daily_grid"]
    Services --> Data["data · 行情与持久化"]
    Engine --> Data
    Batch --> Data
    Data --> Utils["utils · 公共工具"]
    Services --> Py["pios_core · PyO3"]
    R18["R18 实验编排"] --> Analysis
    R18 --> Data
    Analysis --> Py
    PIT["PIT 采集与抢救"] --> Data
    Data --> Py
    Py --> Risk["pios-risk · 风险、研究与时点"]
    Py --> Sim["pios-execution · 模拟执行"]
    Risk --> Types["pios-types · 共享类型"]
    Sim --> Types
    Daemon["live_trader.py"] --> Strategy
    Daemon --> Analysis
    Daemon --> Live["live · 风控与订单管理"]
    Live --> Data
    Live --> Broker["broker · 交易适配器"]
```

### 依赖边界与架构取舍

继续采用模块化单体。工作台、批处理和交易进程需要复用同一套行情、策略和账本规则。进程按权限、执行周期和故障影响隔离，模块按职责划分。当前本机部署依赖 SQLite 事务和进程内预览令牌，拆成独立网络服务会引入跨进程确认、重试和数据一致性问题。

| 边界 | 实现与约束 | 验证方式 |
|---|---|---|
| 行情与策略 | [扫描器](../strategy/signal_scanner.py)接收外部注入的行情提供器和可选缓存。单次扫描共用行情，成功或异常退出均释放本轮数据。[信号门控](../strategy/signal_gate.py)判断信号能否通过，不提交委托 | 中断组合扫描后换日重试，检查 SPY 重新读取。策略收益和交易次数用黄金样本核对 |
| 市场状态与指标 | [共享指标](../utils/indicators.py)实现 ATR、ADX 和布林带。市场分类不再加载策略注册表，原有 `strategy.base` 导入继续可用 | [市场分类](../tests/test_market_state.py)与[策略测试](../tests/test_strategy.py) |
| 账本与原生内核 | [金额适配](../api/services/native_amounts.py)负责六位小数十进制字符串。估值使用 ROUND_HALF_UP，已批准的资金和损失上限使用 ROUND_DOWN。要求保留完整报价精度的接口单独处理。计算与限额判定留在 Rust | [舍入边界](../tests/web/test_native_amounts.py)、原生接口契约与分户集成测试 |
| 存储与分析 | [简报内容摘要](../data/briefing_content.py)统一正文规范化。数据层与分析层共享该定义，读取和验证简报无需导入分析包 | 简报导入、投递、恢复及内容校验测试 |
| 工具与交易 | 仅请求通知类时加载通知模块。订单值类型可单独导入，模拟和富途券商按需加载。交易状态写入仍由交易层控制 | [独立解释器导入测试](../tests/test_package_exports.py)和下单调用点检查 |

历史路径 `utils.signal_scanner` 和 `utils.signal_gate` 仅保留兼容导出。项目内新代码使用 `strategy` 下的实现。依赖方向和显式模块循环由[分层测试](../tests/test_layer_boundaries.py)检查，覆盖八个 Python 核心包、函数内导入和相对导入，跳过纯类型引用。动态加载、运行时插件和间接的包初始化副作用仍需独立进程测试。

### API 服务之间的调用

路由负责鉴权、请求校验和响应。服务之间使用公开函数，在调用方的事务中读取相关数据。下列对象只在单次请求内使用。确认操作消费一次性令牌后，必须在写事务内重新核对当前依据。

| 业务 | 服务入口 | 需要保持的行为 |
|---|---|---|
| 账户估值 | [wealth.read_book](../api/services/wealth.py) | 当前账本与最近确认的估值一起读取。拆股后从当前报价中移除过期价格，保留已确认价格和历史估值 |
| 风险预算 | [budget.read_snapshot](../api/services/budget.py) | 使用当前账本重算预算。VIX、风险贡献和连续仓位复核从同一快照读取已确认估值。预算接口和预算版本仅使用 `state`，不写入额外账户明细 |
| 研究记录 | [research_records](../api/services/research_records.py) | 公司研究、证据、策略研究和连续复核共用新加坡时区的微秒时间戳及数据库异常处理 |
| 决策对比 | [decisions.evaluate_opportunities](../api/services/decisions.py) | 每个标的与期限只取最新决策。尚未过期的批准占用对应预算，即使审批标的未出现在本次列表中。复核自身时排除本条审批 |
| 模拟执行 | [simulation_budget.commitments](../api/services/simulation_budget.py) 和 [simulation_reads](../data/simulation_reads.py) | 按预算跨决策汇总最新回执，同时检查全部历史证伪事件。排除本计划的数量时仍检查其证伪记录 |

[原生扩展入口](../api/services/native_core.py)按需加载 `pios_core`，检查整数接口版本、调用所需的函数及报告需要的版本标识。缺少必需能力时停止计算。可选研究指标沿用各自的缺失提示。扩展加载失败、业务输入错误和计算结果校验由不同环节处理，离线简报也可使用相同的扩展检查。

批量读取的回归检查见[模拟账本测试](../tests/web/test_simulation_reads.py)和[决策测试](../tests/web/test_decisions.py)。对于支持模拟回执的账本，非空决策历史分三次读取计划、检查和订单编号。预算占用按编号检索计划，再按计划编号每 500 个一批读取事件。查询数不含打开账本时的结构检查。

### 分户账本的升级与恢复

- [账本读写](../data/account_ledger.py)管理连接和事务。[版本定义](../data/account_schema.py)按顺序列出 v1 至 v11 的建表操作及列变化。归户表独立启用。确认写入只升级到该操作需要的版本，迁移与业务数据在同一事务内提交或回滚。
- [一致性校验](../data/account_validation.py)供备份、恢复、比对和研究引用核查共用。校验按账户分组读取流水，批量核对决策引用、模拟计划和报价检查。模拟计划的预算编号须与对应审批一致。
- [逻辑恢复](../data/ledger_backup.py)通过备份中的表名和有序列名识别原版本，再按外键顺序插入数据。v9 与 v10 的表名相同，后者的模拟计划表多一列 `batch`。缺少中间表、混用不同版本列或归户表不完整时停止恢复。
- SQLite 支持 `json_extract` 时，使用表达式索引 `pios_sim_reservation` 读取预算编号。v10 重建计划表后重新建立索引。缺少预算编号的记录会阻止占用计算，避免低估已有计划。

[跨平台 CI](../.github/workflows/ci.yml)运行[迁移与恢复检查](../tests/test_account_schema.py)和[查询检查](../tests/web/test_simulation_reads.py)。在 2,002 个计划中读取同一预算下的两条记录时，测试要求使用预算索引、执行两次 SELECT 且 SQLite 虚拟机执行少于 1,000 条指令。另用 1 户和 50 户的样本检查同版本校验的语句数是否保持一致。耗时只用于诊断。

### 仍需关注的边界

- **进程扩展**。当前令牌仅在签发进程中有效。若部署多个 API 工作进程，需要先验证跨进程原子消费、过期清理和并发确认，再切换部署方式。
- **脚本与 HTTP 服务**。日报和工作台共同使用今日分析服务。新增共享计算应接收明确的输入，不依赖 FastAPI 请求或路由。若引入独立执行进程，先核对同日、同配置和同一行情快照下的结果一致性。

## 三、数据流(从市场到决策)

### 页面加载与请求

- [导航](../frontend/src/navigation.ts)仅对接入的同源站内链接使用浏览器历史记录。切页保留已加载模块，重新挂载表单、对话框和请求订阅。外部链接、下载、锚点和新标签仍由浏览器处理。
- [配置作用域](../frontend/src/configuration.tsx)按当前页面的订阅情况请求 `/api/v1/config`，页面与快捷搜索共享结果；切页后不沿用上一页的配置。长列表搜索只渲染可见范围附近的条目。
- 今日页的决策摘要、市场状态、信号、策略持仓由 `App.tsx` 发起，可与页面模块加载并行。资金面板、导入工具、研究子页等按需载入。入口依赖与体积限制见[路由测试](../frontend/tests/route-chunks.test.mjs)。

### 行情与策略

1. [DataProvider](../data/provider.py) 按市场选择行情源，结合 SQLite 缓存、跨源校验与冷却状态返回行情。历史日线与实时 VIX 使用独立会话。
2. 策略生成指标和信号，`engine/` 执行回测，`analysis/` 提供风险和绩效计算。日常扫描、日报和参数优化分别由独立脚本触发，不是启动交易守护进程的前置服务。
3. [今日服务](../api/services/today_load.py)复用计算结果和策略回放。正常实例在启动后异步预热，可用 `TRADERBRIDGE_TODAY_WARMUP=0` 关闭。[TodayStore](../api/services/today_store.py) 在主库旁的 `.today-cache/<主库文件名>/` 保存可重建的检查点，不替代账本、风险快照或每日归档。
4. `live_trader.py` 独立装配交易适配器。正常委托由 `live/order_manager.py` 提交，紧急路径在 `live/kill_switch.py`。本机手动暂停工具使用模拟券商，不提供网页交易入口。

### 研究、行情取证与交易的写入边界

| 路径 | 数据来源 | 允许写入的位置 |
|---|---|---|
| 历史价格回填 | Cboe 历史 CSV | `trading_data.db.vix.db` 中的观察版本 |
| [R18 A–D](pios/r18/README.md) | 指定主库行情列、独立 VIX 观察库、冻结协议或隔离样本 | `output/r18/` 中的研究快照、研究库和验证报告 |
| [前瞻 PIT](pios/r18/pit-archive.md) | Cboe VIX、Yahoo SPY 的实际响应 | `output/pit/` 中的内容对象、回执链及 `output/pit-backups/` 中的可复核副本 |
| [历史抢救](../data/pit_rescue.py) | 只读日线、每日归档的指定 VIX 字段、独立观察版本 | `output/pit-history/` 中的旁证快照 |
| 工作台 | 用户登记的流水、报价、策略回放和研究结果 | 分户账本、自动估值库、主库内手工记录和分析快照等，按各自权限写入 |
| 交易守护进程 | 行情、策略信号和交易风控状态 | 由交易层写订单、成交及风险状态，适配器由独立进程入口选择 |

**收盘归档与前瞻采集独立运行。** 本机所有者启用自动采集后，API 生命周期每 15 分钟检查 PIT 采集窗口及已确认策略观测。设置页的单次预览确认只追加至独立研究库，后台不读取外部观测文件、不代替人工批准。交易日历由 Python 提供，[Rust 选择器](../native/crates/pios-risk/src/pit.rs)按每个交易日的收盘、下一次开盘及查询截点筛选版本。迟到数据不得追溯用于此前决策，缺口中断连续性。历史旁证和前瞻档案均未接入冻结回测。工程进度和数据覆盖情况见[进度书](pios/pios-progress.md#当前进度)。

<a id="order-recovery"></a>

#### 交易风控与委托恢复

[信号门控](../strategy/signal_gate.py)、[风控控制器](../live/risk_controller.py)和监控快照按持仓市值绝对值合计总敞口。生成同一批买单时，已分配的金额占用本批剩余额度。仓位受风险预算、可用现金和单标的上限约束，不足一股时跳过。每次提交开仓单前用当前账户快照复核，异常权益或持仓市值会阻止新开仓，平仓和空头回补保留独立路径。

[富途适配器](../broker/futu.py)查询单市场资金时，美股、港股和 A 股分别请求 USD、HKD 和 CNH。多市场账户汇总时向券商请求 USD，同一账户编号只计一次。返回币种不符、余额字段缺失或数值无效时拒绝整份资金快照。初始资金应与账户快照同币种。

[交易估值](../live/valuation.py)在每轮多市场扫描中读取一份[当日汇率](../README.md#富途多市场资金与汇率)。持仓市值、浮盈、买入价和 ATR 使用同一份直接汇率换算到美元。订单金额同时受总现金、实际出资账户现金与已分配额度约束。成交后刷新账户与持仓，下一笔开仓重新核对余额。汇率输入来自本地配置或按需启用的 Yahoo Finance 当日直接报价，可能与券商对账户资金的折算时点不同。券商回报、成交均价、入场成本、已实现盈亏和滑点保留标的原币。

[本机演练](../live_trader.py)使用 `--dry-run` 时，[缓存管理器](../data/cache.py)在同一读事务中复制风控计数、权益基准、暂停信息和持仓成本，交给独立的内存数据库。每个交易器实例独立累计模拟结果，不恢复正式未决委托。行情缓存仍共享，每次全局风控检查都读取共享手动暂停状态。

[手动暂停](../live/kill_switch.py)先用 SQLite 写事务核对并更新开关状态，提交后再读取持仓、发起平仓。并发触发只有一个调用方能取得执行权。开仓请求在登记委托意图的同一写事务中复查开关。行情扫描期间不持有跨请求的批量写事务。暂停前已登记的委托仍需对账，暂停后保留平仓和空头回补路径。若触发后进程中断，手动核实券商记录后再重置开关。

[账户隔离](../live/account_scope.py)在富途预热后按市场与账户编号的稳定映射生成组合标识。重试包装器与底层券商使用相同标识。组合独立保存风险计数、峰值、暂停原因与持仓成本。手动暂停仍然全局生效，监控页显示最后更新的组合快照。切换市场集合会改变组合标识，不自动搬移历史风控基准。

[订单管理器](../live/order_manager.py)负责核对券商回报，[订单存储](../data/order_store.py)负责 SQLite 日志。每个富途组合维护一笔未决委托，同时标记所有成员账户，防止改变市场集合绕过未决检查。订单日志以组合标识为前缀，查询和撤单使用原始券商编号及日志中的标的市场。未提供账户映射的适配器沿用券商名。SQLite 写事务只覆盖本地核对和持久化，提交、查询、等待、撤单和获取账户快照都在事务外进行。

| 阶段 | 本地状态和恢复方式 |
| --- | --- |
| 提交前 | 在同一事务写入 `order_log`、`pending_order:<组合或券商>` 和 `pending_order_qty:<组合或券商>`。回执丢失时保留 `intent:` 编号，暂停并[人工核实](../README.md#接入券商)。 |
| 已受理 | 核对原委托再登记券商编号。查询结果必须匹配该编号、标的、方向和已知的原始数量。活动日志缺失或重复时保留未决标记。 |
| 部分成交 | 保存累计成交进度，拒绝数量倒退或成交均价无效的回报。旧版记录若只剩部分成交量，仍核对身份和累计成交下限，但无法独立复核原委托数量。 |
| 超时 | 轮询等待使用单调时钟。查询耗时占用等待预算，已开始的券商调用可能超过预算。撤单后再查一次，未确认终态则下轮继续对账。 |
| 终态 | 在同一事务写入最终成交、更新风控并清空未决标记。部分成交后撤单按实际成交量记账。事务失败后恢复内存状态，下次对账可重试。 |

同一 SQLite 账本内，扫描前读取每个成员账户的 `generation:` 版本。提交前在登记意图的写事务中比较版本并更新为新意图编号。即使并发进程已经完成委托、清除未决标记，旧快照也无法再次提交。独立账本之间没有这项保护。

新富途委托保留 `position_before:`，有成交时在终态事务中保存 `position_check:` 并继续占用成员账户。只有券商刷新持仓与预期股数一致才释放账户。此核对限于成交标的，不核销现金、费用或其他外部流水。

守护进程的 `/health` 返回 HTTP 200 表示进程可响应。检查 JSON 的 `status` 和 `incident` 判断交易状态。未决委托、持仓差异、提交受阻或自动取汇失败会记录 `degraded`，运行异常记录 `error`。下一轮正常完成后恢复为 `ok` 或 `paused`。`/metrics` 提供 `daemon_degraded` 与按原因统计的 `trading_incidents_total`。

离线检查覆盖[账户隔离与恢复](../tests/test_account_scope.py)、[跨币种估值](../tests/test_live_valuation.py)、[演练隔离](../tests/test_live.py)、[并发暂停与恢复](../tests/test_kill_switch.py)、[风控边界](../tests/test_risk_controller.py)、[中断恢复](../tests/test_order_manager.py)和[富途模拟回报](../tests/test_futu.py)。

#### 行情缓存与补缺

- 同一 `DataProvider` 实例内，[日线请求协调器](../data/daily_requests.py)按规范化标的、起止日期和刷新模式合并并发请求。每个调用方获得独立的数据副本。同一标的的其他区间等写入完成后重新检查覆盖范围。请求结束时仅唤醒等待该标的的线程。复制同一份 DataFrame 时使用独立锁，不阻塞其他标的。
- [覆盖检查](../data/market_coverage.py)按交易日历识别缺少的历史前缀、中间交易日和尾部。美股与 A 股日线截至最近已收盘的交易日，包含提前收盘的情况。日历不可用时使用日期间隔和星期规则，无法保证识别单日缺口或当天是否已经收盘。
- 首尾缺口分开请求，避免上市前空数据影响最新行情。连续待补的内部缺口合并请求，保留已缓存的有效记录。[日线校验](../data/quality.py)排除非有限值、价格越界和负成交量，同日重复记录保留最后一条有效值。主源不完整时按优先级补齐，每行保存实际来源。所有来源都缺失的日期留空，不插值。
- 空结果按标的和缺口区间在实例内限频 15 分钟，最多记录 1,024 个区间。传输等数据源故障单独记录在 SQLite，冷却状态跨实例生效。`force_refresh=True` 绕过冷却并清除相交的限频记录，失败时仍可读到有效的旧缓存。
- [日线适配器](../data/sources.py)直接通过 Requests 访问新浪、腾讯、Yahoo 和 CBOE 时，连接超时为 5 秒，读取超时为 15 秒。每次请求完成或失败后关闭会话。AKShare 使用其自身的网络设置。Yahoo 的并发请求只共享 Cookie 快照，首次获取 Cookie 的连接和读取超时各 5 秒。如果未取得 Cookie，接下来 60 秒直接尝试图表接口。某个标的的报价缺列或部分行无效时，仅保留字段完整、数值可用且日期对齐的行。网络错误和无效响应格式仍按源记录故障。
- [实时数据](../data/realtime.py)按信息源合并进程内的并发请求，成功后默认缓存 60 秒。重置缓存前已发出的请求不能回填新缓存。VIX 默认分配 5 秒给两个接口，主接口使用一半作为超时，未取得盘中报价时仅用剩余时间尝试备用接口。加入同一请求的调用方最多等待自己指定的时长，超时不取消原请求。仍不可用则返回 `None`，由调用方明确标记日终数据。实时值不写入历史日线。

Requests 的连接和读取超时分别限制连接等待和相邻数据到达的间隔。DNS 解析、重定向、分块传输以及多个来源顺序尝试都可能延长总耗时。

离线回归覆盖[日线网络与故障切换](../tests/test_market_transport.py)、[日线请求与来源](../tests/test_market_requests.py)、[数据源健康状态](../tests/test_source_health.py)和[实时行情](../tests/test_realtime.py)。

#### 今日页并发刷新

[今日页加载器](../api/services/today_load.py)允许同时打开的不同栏目复用同一标的和区间的日线。信号和持仓共用内部校验副本，策略调用者各自取得独立副本。再次请求相同栏目时开启新一轮加载，重新读取依赖区间，历史更正也会触发重算。

同一进程内，每份行情提供器和配置对应的缓存按栏目记录刷新顺序。较早请求可以把自己的结果返回给调用者，但不能用迟到结果替换新一轮的内存缓存或磁盘检查点。顺序控制不跨进程。重启后仍需校验日期、配置、代码版本和行情内容。见[重叠请求测试](../tests/web/test_today_load.py)和[恢复测试](../tests/web/test_today_persistence.py)。

### 策略扫描和动作回放

- [扫描器](../strategy/signal_scanner.py)在同一轮扫描中复用重复标的的日线和周线。观察列表和额外持仓中最后一次使用该标的后就释放对应的日线和周线缓存。集成策略的 SPY 代理按扫描截止日截断，在本轮内单独保留，避免读取以后日期的市场状态。正常或异常退出时清空剩余缓存。
- 新策略默认接收按扫描器配置对齐的周线。只需要日线或自行重采样的策略可以声明 `uses_weekly_bars = False`。MACD/KDJ 依据参数 `freq` 决定是否需要扫描器提供周线。`weekly_macd` 仍按自身的周五规则计算。
- [动作回放](../strategy/actions.py)共用同一个逐根处理过程。单次扫描和假设持仓查询用 `latest_action()` 取最后的动作及持仓状态，省去逐日记录表。需要完整历史时仍使用 `replay_actions()`，今日页的增量回放继续保留可恢复的检查点。
- [集成策略](../strategy/ensemble.py)依次合并成员的权重和方向票数，处理后释放各自的指标表。周线信号只在对应日期参与投票，首个提供 ATR 的成员仍负责给出对齐到日线的 ATR。

### 回测窗口和参数搜索

- [回测窗口](../engine/windows.py)统一单标的、组合和参数搜索的起止日期。原始日线先裁剪再计算指标，策略输出按日期再次裁剪。例如周三截止时，周五标记的未完成周线不能参与成交、估值或评分。日期必须递增且唯一。
- [滚动验证](../engine/optimize.py)只读取一次标的日线，截止于最后一个完整测试窗口。每个训练集和样本外测试集单独预热，测试从训练结束后的下一个工作日起取实际行情。相邻测试窗口按最初的日期计算周年边界，避免闰日重复。跨窗口只结转资金，保持原有平仓规则。
- [MACD/KDJ 网格](../engine/grid_indicators.py)在同一窗口及频率下复用交叉信号和 ATR。SPY 突破策略按均线周期共享预热行情，缺失时暂停该组开仓，下一窗口重试。评分只保留请求的前 N 名，同分按参数声明顺序排列。
- [可选 Rust 日线后端](../native/daily_grid/README.md)按批传递完整历史，沿用 TBG1 协议。默认训练与样本外回测都使用 Python。日期边界和跨后端差分检查见[窗口测试](../tests/test_backtest_windows.py)及[网格测试](../tests/test_daily_grid.py)。

### 组合回测与成交记账

[组合引擎](../engine/portfolio.py)组织交易日、策略、资金分配和信号检查。[撮合模型](../engine/execution.py)决定成交时点、价格和数量。[组合记账](../engine/portfolio_accounting.py)更新现金、持仓和交易记录。加载撮合模型无需启动参数优化或绘图模块。

- 同一回测窗口中，相同标的只读取一次。不同策略使用独立的输入表。组合包含 SPY 时，集成策略的市场代理和 SPY 策略共用一次行情读取。回测按收盘价序列更新持仓市值，仅在处理待成交订单时取出完整行情行。正常结束和异常中断都会解除引擎对本轮各策略指标表的引用。
- 每次 `run()` 独立记录止损冷却和拒单原因，复用引擎不会修改前一次的结果。
- 组合权益计入带方向的持仓市值。检查 `max_gross_exposure` 时，已有多空持仓均按市值绝对值计入，再加本次拟开仓金额。检查发生在产生开仓计划时，未成交委托不计入持仓，成交价变化也可能改变实际敞口。
- 分批卖出或回补时，每笔成交立即影响现金和剩余仓位。最后一次平仓完成后，交易记录保留完整数量、按成交量加权的退出价和所有分批盈亏。期末清仓共用相同路径。[回归测试](../tests/test_portfolio.py)核对多空、成交量限制和期末清仓。

#### 扫描与组合回测的离线复测

运行 `pipenv run python -m tests.benchmark_strategy_work`。脚本使用固定种子生成 600 根日线，先预热，再记录 5 次运行的耗时中位数，最后单独用 `tracemalloc` 统计峰值。组合回测耗时包含结果转成字典。内存只统计 Python 可追踪的分配，不代表整个进程的常驻内存。

Linux 本地以 `a07d8d6` 为基线，分两轮交换新旧版本的运行顺序。表中两组时间按复测轮次列出。扫描速度波动较大，主要收益是减少内存占用。

| 离线场景 | 行情读取次数 | 耗时中位数，毫秒（原版 → 优化后） | 峰值，KiB（原版 → 优化后） |
|---|---|---|---|
| 11 个标的，22 条扫描结果 | 11 → 11 | 605.6 → 602.1，1,171.5 → 573.4 | 1,012–1,013 → 323 |
| 2 个标的各 3 个策略，36 条交易记录 | 6 → 2 | 576.2 → 196.1，644.9 → 275.6 | 664 → 517 |

[扫描测试](../tests/test_signal_scanner.py)覆盖按需重采样、重复标的和 SPY 截止日。[组合回测测试](../tests/test_portfolio.py)覆盖策略输入隔离、缺失行情重试和异常退出后的资源释放。持续集成检查行为和结果，不设置固定的耗时门槛。

### 分户、估值与绩效

[主库、分户账本和自动估值归档](../README.md#本地数据与备份)分别保存。分户查询先在账本事务中取出一致的流水，再在事务外取价；账本快照与行情快照不是同一个跨库事务。服务返回修订号用于识别并发变更。

| 业务路径 | 数据与计算边界 |
|---|---|
| [合并持仓](../api/services/account_valuation.py) | 每户将有效流水转换一次，识别未清仓周期后复用同一批原生输入。按标的归集拆股日期，跨户共用报价，按币种调用 `broker_portfolio` |
| [资金资产](../api/services/funds.py) | 从资金和成交回放得到现金与负债，按账户和币种收集未平仓标的，只读本地报价，调用 `currency_assets` 计算分户与合计 |
| [投资总览](local_api.md#已登记资产自动估值) | 复用已登记持仓和资金，按估值日匹配已保存价格或本地收盘价与直接汇率；每日自动快照由归档任务写入，GET 不写归档 |
| [投资账户绩效](../api/services/portfolio_performance.py) | 逐日验证快照、投资范围、基准币和流水摘要。同一请求中按账户集合与流水变更区间复用摘要，补录和撤销仍纳入校验 |
| [策略绩效](../api/services/performance.py) | 已实现区间取自 `trade_pnl`，未实现部分按策略持仓每股计算。前端分开请求，切换区间不重跑策略 |

[本地收盘价读取](../data/company_prices.py)每批最多 500 个不同代码，同一次读取跨批共享只读快照。合并持仓可对本地未命中的标的请求行情源；资金资产与自动估值不走该回退。不同页面的日期、价格精度和缺价规则见[接口说明](local_api.md#多券商合并估值与流水)。

---

## 四、风险与业绩分析模块

### 风险测量(Ex-ante)

| 能力 | 实现 | 模块 |
|------|------|------|
| Historical VaR | ✅ | `analysis/var.py` |
| Parametric VaR | ✅ | `analysis/var.py` |
| Expected Shortfall (CVaR) | ✅ | `analysis/var.py` |
| EVT 尾部估计(GPD POT) | ✅ | `analysis/evt.py` |
| 历史场景压力测试(5 场景) | ✅ | `analysis/stress.py` |
| Marginal VaR / Component VaR | ✅ | `analysis/risk_decomposition.py` |
| Risk Parity 权重求解 | ✅ | `analysis/risk_decomposition.py` |
| What-If 假设调仓预览 | ✅ | `analysis/what_if.py` |
| Monte Carlo 模拟 | ✅ | `analysis/monte_carlo.py` |
| Greeks(期权) | N/A | 个人量化不涉及期权 |
| 汇率折算 | 分户与财富模块 | 资金资产按原币分列，投资总览按估值方案折算，见[财富总览](local_api.md#财富总览与估值版本) |

### 风险测量(Ex-post)

| 能力 | 实现 | 模块 |
|------|------|------|
| Sharpe / Sortino | ✅ | `analysis/risk_metrics.py` |
| Calmar / MAR / Omega | ✅ | `analysis/risk_metrics.py` |
| Pain Index / Pain Ratio | ✅ | `analysis/risk_metrics.py` |
| Information Ratio | ✅ | `analysis/risk_metrics.py` |
| Underwater Curve | ✅ | `analysis/drawdown.py` |
| Drawdown Episodes | ✅ | `analysis/drawdown.py` |
| Time-to-Recover 分布 | ✅ | `analysis/drawdown.py` |
| MaxDD / Pain Index | ✅ | 共享 |

### 结构与归因分析

| 能力 | 实现 | 模块 |
|------|------|------|
| HHI / Effective N | ✅ | `analysis/concentration.py` |
| Sector Concentration / Sector HHI | ✅ | `analysis/concentration.py` |
| Correlation HHI | ✅ | `analysis/concentration.py` |
| Correlation Clustering | ✅ | `analysis/correlation_analysis.py` |
| Effective Bets(PCA) | ✅ | `analysis/correlation_analysis.py` |
| 6 因子归因(Jensen α + Newey-West HAC) | ✅ | `analysis/factor_attribution.py` |
| Brinson 业绩归因 | ✅ | `analysis/brinson.py` |
| Rolling α / α 衰减 | ✅ | `analysis/rolling_alpha.py` |
| Forward Return 信号有效性 | ✅ | `analysis/forward_return.py` |
| 参数鲁棒性 / 成本敏感性 | ✅ | `analysis/param_robustness.py` `analysis/cost_sensitivity.py` |

### 告警与决策辅助

| 能力 | 实现 | 模块 |
|------|------|------|
| Risk Light(SPY MA200 + ADX + VIX) | ✅ | `analysis/risk_monitor.py` |
| Realtime VIX(Yahoo spark/chart) | ✅ | `data/realtime.py` |
| 风险告警状态机(3 类) | ✅ | `live/risk_alerts.py` |
| Alert History 审计 | ✅ | [StateStore](../data/cache_state.py) |
| Kill Switch(手动 + 双确认) | ✅ | `live/kill_switch.py` |
| 风险报告自动生成(9 section) | ✅ | `analysis/risk_report.py` |
| Realized vs Unrealized PnL 拆分 | ✅ | `analysis/pnl_breakdown.py` |

### 缺口

| 项 | 优先级 | 备注 |
|----|--------|------|
| Days-to-Liquidate | 低 | 需单独定义流动性和成交量假设 |
| Style Drift Detection | 低 | 需有可核验的长期交易记录 |
| 综合风险报告自动生成 PDF | 低 | 现有 Markdown 下载、浏览器打印和确认推送 |
| 税务批次会计（FIFO/LIFO） | 低 | 持仓成本和交易复盘不替代税务计算 |

---

## 五、关键设计决策

### 1. mytrader → traderbridge 改名 + 定位转向

项目由 `mytrader` 更名为 `traderbridge`。策略结果与账户结果分开展示，回测、风险分析和研究证据供人工判断，不自动转成券商委托。

### 2. 拆股调整统一到所有 US 源

**Why**: NVDA 2023-12-26 出现 909% 单日跳变,排查发现 SinaUSSource 没应用
`splits.json`,而 Tencent 应用了。混源后产生 10x 价格 cliff。

**决定**: 抽出 `apply_us_splits()` 共享辅助,三个 US source 末尾统一调用。

**影响**: 一次性运维清掉 11914 行污染 cache。新增数据源**必须**调用
`apply_us_splits()`,否则破坏跨源一致性。

### 3. 实时 VIX 使用独立 session

**Why**: `_yahoo_session()` 预热时调 `fc.yahoo.com` 设置 cookie,这个 cookie
让 Yahoo 把后续所有请求识别为同一 client,数秒内触发 spark/chart 严格限流。
不带 cookie 的 fresh session 调用同样 endpoint 能稳定拿数据。

**决定**: realtime 用独立的 `_realtime_session()`(仅 UA + trust_env,无
fc.yahoo.com),historical 继续用 `_yahoo_session()`。

**影响**: 多了 50 行代码,但绕开了 Yahoo 限流。任何新的 Yahoo 实时调用
**必须**复用 `_realtime_session()`,不能用 `_yahoo_session()`。

### 4. VIX > 50 不自动触发 Kill Switch

VIX 和回撤用于观测与告警，不触发自动清仓。Kill Switch 由人工控制，网页只读；本机命令使用模拟券商，写入暂停状态前须确认并说明原因。见[操作边界](local_api.md#kill-switch)。

### 5. 操作与预览绑定

报告推送与风险快照保存只接受服务端生成的短期单次令牌，不接收客户端拼接的报告或风险数据。

### 6. NotifyLogHandler 不自动安装

`install_notify_log_handler` 不随模块导入自动安装。操作台的 `print` 与结构化审计日志承担不同职责。可恢复且已反馈给用户的异常使用 `logger.warning`，避免将预期失败转成额外通知。

---

## 六、持久化与进程边界

- [依赖提供器](../api/dependencies.py)在进程内复用 `DataProvider` 和 `CacheManager`。提供器首次创建用锁保护；不同进程不共享内存。服务器每次调用 `get_config()` 从 `watchlist.toml` 读取配置。
- 正常 API 启动时运行[每日归档](../README.md#每日收盘归档)，可设 `TRADERBRIDGE_DAILY_ARCHIVE=0` 关闭。该开关与今日预热相互独立。
- 预览令牌保存在服务进程中，本机使用单进程 API。分户接口仅供所有者访问，权限、备份和恢复详见[本机操作说明](local_api.md#本机权限与演练环境)。

### 主库缓存与事务

[CacheManager](../data/cache.py)保留原有导入和调用方式，组合各存储类与运维日志、元数据访问。同一实例共用一个 SQLite 连接和一把可重入锁。需要一起提交的操作应使用同一实例。

| 模块 | 职责 |
|---|---|
| [cache_base.py](../data/cache_base.py) | 连接、锁、建表、版本迁移和事务。每次打开连接只在首次使用时初始化，失败后允许重试 |
| [cache_market.py](../data/cache_market.py) | 行情查询、缺口检测和分批写入。首末日期通过同一条 SQL 在标的与日期联合索引上分别定位。每批最多 100 条日线，只新增缺失记录或更新行情、来源有变化的行 |
| [cache_state.py](../data/cache_state.py) | 风控状态、行情源健康度、告警、决策历史和已实现盈亏 |
| [cache_archive.py](../data/cache_archive.py) | 分析快照、信号历史及每日归档。查询上次快照时按日期倒序读到首个有效结果即停止 |

`write_transaction()` 在成功退出时提交，异常时回滚。`enable_batch()` 仅延后提交，调用方用 `commit_batch()` 提交。批次中的行情写入、单条信号替换和多项风控状态更新各有保存点，失败时保留该操作之前的批内写入。每日归档需要独立事务，若已有未提交写入则拒绝归档并保留原事务。见[缓存测试](../tests/test_cache.py)和[迁移测试](../tests/test_cache_migrations.py)。

保存日线时，`save()` 仍返回接收的记录数，包括内容未变化的记录。一次输入中同一标的的日期若重复，整次写入失败。归档时先清理当日旧信号，再按每批最多 100 条写入。每条信号都要通过数据库约束检查。同一日、标的和策略有多个有效结果时，保留最后写入的一条。信号、策略持仓、手工持仓和市场状态一起提交。

在临时库运行 `pipenv run python -m tests.benchmark_cache_work` 可复测以下操作。Linux 本地以 `d9eef3e` 为基线，SQLite 执行步骤数随版本而异。回归测试见[缓存读写](../tests/test_cache_work.py)和[历史查询](../tests/web/test_audit_reads.py)。

| 操作 | 计量 | 优化前 | 优化后 |
|---|---|---:|---:|
| 查询同一标的 10,000 条日线的首末日期 | SQLite 虚拟机执行步骤 | 80,015 | 39 |
| 再次保存这批未变化的日线 | 数据行变更次数 | 20,000 | 0 |
| 归档 500 条不同标的与策略组合的信号 | 信号表写入语句数 | 1,001 | 6 |
| 从 500 条信号中筛选一种策略，匹配 50 条，显示前 10 条 | 指标 JSON 解析次数 | 550 | 50 |

### 仪表盘查询与一致性

- 主缓存 schema v7 只新增两个索引。`idx_source_failure` 索引非空的故障时间，`idx_alert_type_ts` 支持按类型和时间读取告警。首次初始化时 SQLite 需要为已有数据建索引。分户账本版本不变。
- 观察列表的收盘价趋势在同一份 SQLite 快照中读取，每个标的最多返回 30 条有效收盘价。
- [信号历史](../api/services/audit.py)先在数据库中按起始日期、标的和策略过滤，每条记录的指标最多解析一次。合并同一事件的多次确认后再选取当前页，汇总覆盖全部匹配事件。命令行查看历史时，起止日期都包含在 SQL 查询范围内。
- [行情源健康报告](../data/source_health.py)用一条 SQL 查询周期内的计数和各源最近一次真实故障。判断冷却时复用该时间，即使故障早于统计窗口也保留详情。
- [决策摘要](../api/services/decision_summary.py)一次读取实盘风控快照和所需的旧版状态字段。查询历史日期时不套用今天的手动暂停。
- [告警列表与紧急开关](../api/services/audit.py)通过两个查询分别读取汇总或状态、限定条数的明细。告警汇总覆盖整个筛选区间，明细按时间和记录号倒序，只解析返回页的 JSON。紧急开关只读最近 365 天内最后 20 条触发和重置记录。运行日志的 24 小时统计独立于最新 50 条明细。
- 同一响应中的上述成对查询共用 SQLite 读快照。若外层已有事务则沿用，查询结束时不提交也不撤销外层写入。快照只覆盖相关数据库查询，行情抓取与 JSON 解码在事务之外执行。

运行 `pipenv run python -m tests.benchmark_audit_reads` 可复测服务层及 FastAPI 路由，使用临时库、20,000 条告警和 12 个数据源各一年的记录。Linux 本机以 `9cc40f0` 为基线，预热后各运行 9 次。告警列表前 20 条的请求中位耗时从 257.3 降至 38.2 毫秒，紧急开关状态从 209.3 降至 7.0 毫秒。测量包含路由、响应校验和序列化，不含网络、外层鉴权或后台任务。[回归检查](../tests/web/test_audit_reads.py)验证查询次数、处理行数、并发写入与查询工作量，不依赖机器速度。

### 分析快照持久化

[今日路由](../api/routes/today.py)仅在用户确认后通过 `CacheManager` 将组合风险派生快照写入
`portfolio_risk_snapshots`,与 daemon/Kill Switch 使用的 `risk_state` 隔离。
变化量按最近一条更早的快照计算,因此周末或中间未打开仪表盘时仍可比较。
这张表仅供分析界面读取,不作为交易状态或下单条件。

`data/source_health.py` 将拆股文件指纹保存在 `app_metadata`,与交易风控键
`risk_state` 分开;schema v6 会迁移已有的 `splits_hash` 值。

---

## 七、验证与发布边界

[CI](../.github/workflows/ci.yml) 对面向 `master` 的推送和拉取请求执行三类检查：

| 检查 | 运行范围 |
|---|---|
| Python | Ubuntu、Python 3.10，执行 `tests/` 并收集覆盖率；依赖未安装时部分用例会跳过 |
| 原生 | Linux 和 Windows，Rust 工作区测试、日线网格二进制、构建并安装 wheel、接口检查及指定契约与集成用例 |
| 前端 | Ubuntu、Node.js 24，TypeScript 和 Vite 构建、按需加载与八个入口的 JS 体积检查 |

本地命令见[开发验证](../README.md#开发验证)。[Chromium 冒烟检查](local_api.md#前端按需加载检查)使用合成数据，独立于前端 CI。测试通过不代表真实账户、外部数据授权、飞书投递或券商执行链路已验收。

## 八、相关文档

- [README.md](../README.md) · 本机安装、升级和数据目录
- [本地 API](local_api.md) · 权限、操作步骤及恢复演练
- [原生模块](../native/README.md) · 构建、接口和回退
- [项目路线图](ROADMAP.md) · [PIOS 进度与验收证据](pios/pios-progress.md#当前进度)
- [AGENTS.md](../AGENTS.md) — 模块速查 + 设计原则
- [strategy/STRATEGY_GUIDE.md](../strategy/STRATEGY_GUIDE.md) — 策略库使用指南
