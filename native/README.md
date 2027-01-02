# TraderBridge 原生模块

从仓库根目录运行，先用 Python 3.10 和 Pipenv 执行 `pipenv install --dev`。原生模块有两个不同入口：

| 入口 | 用途 | 安装与检查 |
|---|---|---|
| [pios_core](bindings/python/Cargo.toml) | 由 Python 加载的 PyO3 扩展，支持持仓、资金、估值、组合风险、研究和模拟执行 | 当前构建 0.31.0，`API_VERSION=1`；运行 `pipenv run check-core` |
| [daily_grid](daily_grid/README.md) | 独立的日线 MACD/KDJ 网格训练进程，显式选择 `backend="rust"` | 另行构建 release 二进制；安装 wheel 不会安装这个程序 |

### 默认扫描与独立收盘回放

普通 `SignalScanner` 优先用 Rust 扫描日线 MACD/KDJ、海龟和周线 MACD/KDJ。缺少兼容扩展或计算失败会记录警告，当前标的与本轮余下任务改用 Python。要强制回退，可在 watchlist.toml 的已有 `[scanner]` 下设置 `backend = "python"`。参见[真实行情灰度验证](../docs/scan-rollout.md)。

0.31.0 新增 `scan_daily`，把同一标的的日线 MACD/KDJ、海龟指标和收盘回放放在一次 PyO3 调用中。用法和三组对照结果见[第四阶段 P1](../docs/performance-indicators.md)。

0.30.0 新增 `close_replay`，用于日线 MACD/KDJ 和海龟策略。[回放内核](crates/pios-replay/src/lib.rs)接收一整段行情，仅计算假设动作，不接触账本和订单。默认使用优化后的 Python。显式启用、回退、输入要求及实测见[第四阶段报告](../docs/performance-replay.md)。

### 更新手工持仓与复盘内核

先停止旧 API。在项目根目录运行以下命令。需要 Rust stable（含 cargo）与系统链接器，Windows 可安装 Visual Studio Build Tools 的 C++ 桌面开发组件。pip 使用本仓库的 PyO3 项目构建，首次构建需能下载构建依赖。

```sh
pipenv run install-core
pipenv run check-core
pipenv run uvicorn api.main:app --host 127.0.0.1 --port 8000
```

仅拉取代码或运行 `pipenv install --dev` 不会更新已安装的扩展。[check-core](../scripts/check_core.py) 与 Linux、Windows CI 共用，显示解释器、模块路径和版本，并核对 API 版本和各功能所需的可调用接口。退出码 0 表示接口齐全，1 表示加载失败或不兼容。它不打开账本，也不验证计算结果。若检查通过但页面仍报错，核对 Uvicorn 所用解释器并重启 API。

| 持仓相关接口 | 引入版本 | 用途 |
|---|---|---|
| `current_holdings` | 0.18.0 | 手工账本当前周期；复盘还需 `holding_summary` |
| `broker_portfolio(books, closes)` | 0.20.0 | [合并估值](../docs/local_api.md#多券商合并估值与流水)，各账户独立回放，按原币汇总 |
| `account_assets(entries, closes, balance)` | 0.21.0 | 单账户单币种资产，余额传现金和未偿本金的十进制字符串，未登记时传 `None` |
| `currency_assets(books)` | 0.22.0 | [资金资产](../docs/local_api.md#资金与负债)，每次传入同一币种的分户流水、报价和余额，按原精度汇总后返回分户及合计 |

表中是接口引入版本，不是建议安装的不同版本。升级工作台应使用当前源码构建或经过验证的兼容 wheel。

### 独立构建及离线安装

单独构建 wheel 时，构建机需准备 Rust stable、系统链接器和 maturin 1.16.0（与 CI 一致）。运行机只需在项目环境安装匹配平台的 wheel，执行下方安装和检查步骤。Windows 可使用 MSVC C++ 工具链或已经验证的 GNU 工具链。

Windows 如果使用项目本地 rustup 和独立构建环境，先在 PowerShell 设置当前会话。以下路径位于忽略目录，新克隆需自行准备对应工具。构建时将下文的 `-i python` 换成 `-i $env:PYO3_PYTHON`，确保绑定项目解释器。

```powershell
$env:CARGO_HOME = "$PWD\reports\rust-tools\cargo"
$env:RUSTUP_HOME = "$PWD\reports\rust-tools\rustup"
$env:PATH = "$env:CARGO_HOME\bin;$PWD\reports\rust-tools\build\Scripts;$env:PATH"
$env:PYO3_PYTHON = (pipenv --py | Select-Object -Last 1)
rustc -Vv
maturin -V
```

```sh
cargo test --locked --release --workspace --manifest-path native/Cargo.toml
cargo build --locked --release --manifest-path native/daily_grid/Cargo.toml
maturin build --release --locked -i python --manifest-path native/bindings/python/Cargo.toml --out native/target/wheels
pipenv run python -m pip install --no-index --find-links native/target/wheels --force-reinstall pios-core==0.31.0
pipenv run check-core
pipenv run pytest tests/test_check_core.py tests/test_company_prices.py tests/web/test_account_valuation.py tests/web/test_auto_wealth.py tests/web/test_portfolio_performance.py -q
```

可选日线网格后端在构建二进制的机器上另行检查：

```sh
pipenv run python -c "from engine.daily_grid import require_binary; require_binary()"
pipenv run pytest tests/test_daily_grid.py -q
```

- `daily_grid` 是默认构建目标。它沿用独立进程和 TBG1，默认回测仍走 Python。
- `crates/pios-types`、`crates/pios-risk` 和 `crates/pios-execution` 只做纯计算。`bindings/python` 提供 `pios_core`。新增计算先定义输入、精度、错误、独立样本和验收条件，再写 Rust 实现。禁止在绑定或 API 中复制算法。
- 安装后重启 API，使用[仓位试算](../docs/local_api.md#已批准决策的仓位试算)核对。交易日测试应让账本本地日期与新加坡日期一致。CI 先检查实际导入，避免未安装导致原生测试跳过。
- 发布时保存 wheel、平台、提交号、散列与测试结果。包版本跟踪构建，破坏性契约变更需同步升级 API_VERSION 和调用端。回退时停止 API，在项目环境用 `pipenv run python -m pip install --no-index --force-reinstall <已验证的兼容wheel路径>` 恢复，重跑导入检查和测试后重启。无兼容版本时停用依赖该扩展的功能，不用替代计算结果放行。参见[原生扩展回退演练](../docs/local_api.md#原生扩展回退演练)。

## 模拟委托回放

0.3.0 增加 `replay_long_order`，契约版本仍为 1。输入单笔多头委托及按登记顺序排列的回执。金额为美元十进制字符串。cost 是计划每股往返费用，fill 的最后一项为该笔成交的费用总额。

```python
from pios_core import replay_long_order

result = replay_long_order(
    quantity=5, lower="19.5", entry="20", cost="0.10",
    receipts=[("f1", "fill", 2, "19.5", "0.12"), ("c1", "cancel", None, None, None)],
)
assert result["spent"] == "39.120000" and result["released"] == "60.300000"
```

回执编号在同一委托内去重，重复内容忽略，冲突、超量和终态后新增事件须人工核对。outside_band 记录区间外成交编号，over_budget 表示已成交部分总支出高于对应股数的计划金额。reserved 和 released 分别表示尚未成交与已取消部分按计划上限计的金额。所有结果仅用于模拟核对，不操作任何账本。

## ETF 穿透契约

0.24.0 支持为 look_through 指定可选的 drop_pct。单位是百分数，范围 (0, 100]，最多四位小数。每个已知分类返回独立的 loss（向下取整至百万分之一）和 loss_pct（占传入净值的百分比）。未知分类不计算损失。不传该参数时保留原返回结构。R15 将可投资净资产作为分母，并通过 0.23.0 新增的 risk_contribution 计算已披露底层的波动率、风险贡献及相关矩阵。

0.4.0 新增 look_through。输入已保存估值版本的正净值（未知或非正时为空）、按账户列出的证券市值、按基金分组的底层权重和按股票提供的分类。仅对已折算的长仓证券做一层替换，现金、负债及其他资产保留在原净值中。金额使用基准币种，精确到百万分之一，超精度拒绝。权重以百分数表示，最多四位小数。按基金先合并市值再按代码顺序对累计权重向下取整，差额归入待穿透，禁止超配或重复成分。多因子可重叠。分类缺失单列未知。净值占比为百分数，保留四位小数，向下取整。

独立样例为 NVDA 1000、ETF 5000（NVDA 8%）、现金 4000。净值 10000，证券合计 6000，NVDA 1400（14%），剩余 4600 未披露。缺失权重时仅确认 1000，待穿透 5000。

## 单股再平衡与压力契约

0.5.0 增加 stress_balance。输入正净值、扣除预留后的可用现金、可卖直持金额、目标净值占比、可选人工调整后的可卖账户持仓金额，以及五组独立的（冲击基数、跌幅百分数、是否受该股票调整影响）。基数来自同一穿透报告。按单一股票、全市场、利率敏感因子、科技估值因子、全体证券流动性折价分别计算。利率情景的输入是敏感资产假设跌幅，不能直接传入基点。金额沿用六位小数，比例四位，向下取整。以现金等额调整可投资直持金额，不改变净值或 ETF，禁止透支。未知敞口不推算因子和单股损失。

样例净值 10000、现金 4000、直持 1000、间接 400，目标 10%。单股跌幅 30% 下，当前损失 420，建议直持降至 600、现金 4400、损失 300。若手工改为直持 800，则现金 4200、损失 360。

## 财报研究计算契约

0.6.0 增加三个只读函数。earnings_gap 以同一财期、同一口径的美元每股收益实际值减共识值，支持负数。pe_rank 对正市盈率快照计算不高于当前值的样本比例，含当前样本，至少两条。event_returns 接收个股和基准各自的起止收盘价，返回两组价格收益率及差值（百分点）。使用最多六位小数的十进制字符串。收益率及分位四舍五入至四位小数，差值在舍入前计算。零价、溢出、精度越界拒绝。测试样例为 100 到 110 对 200 到 210，超额 5 个百分点。

0.7.0 增加 reward_risk，按悲观价、现价、乐观价传入同币种非负定点字符串。收益风险比为乐观上涨空间除以悲观下跌空间，四舍五入至小数点后四位。两侧空间须为正，不含股息与费用。

## 多计划分配与执行偏差

0.8.0 新增 allocate_long 和 execution_delta。金额沿用六位小数美元。按决策累计已分配的现金及预计损失，不得超过批准的投入、可投资资本和风险上限。已成交部分按计划成本和实际支出中的较高值计占用，撤销仅释放未成交部分，减仓不循环授信。100 美元、10 美元损失、20 美元入场、18 美元止损，先分配 2 股后最多再分 3 股。偏差按入场上限计算，费用单列，减仓不能超过已买数量。

0.9.0 增加 `portfolio_returns`。按升序输入日序号、日终净值、当日净外部流入、同日基准收盘价。金额为六位小数十进制字符串，流入为正，流出为负。期初已包含当日现金流。缺外部流量日估值保留盈亏和可解的年化资金加权收益。比率以小数表示。内部收益率按实际天数和 365 日年基准求解，仅接受期间资金余额非负、对数年增长因子在 [-25,25] 内且终值核对通过的解。

0.9.1 增加 `scenario_calibration`。三种情景依次为悲观、基准、乐观。逐例传入合计 100 的百分数字符串和实际分类下标，返回每类平均预测概率、观察频率、95% Wilson 区间下限和上限。无样本返回空列表。

0.10.0 增加 `reconcile_fills`，仅在隔离核对中使用。调用方限定同一来源、账户、币种和标的命名空间。输入期初与期末数量、已存和新增成交、起止时点（UTC 秒，左开右闭）。成交按来源编号及连续修订版本去重，价格、费用或数量同版冲突时报错。仅最新版本参与数量核对，输出新增行下标、重复数和差异，不生成流水。暂不支持空头、公司行动、成交撤销或跨币种对账。

0.13.0 增加 `sim_notice_runs`，输入为单个模拟计划的检查编号、状态、拦截码和原因。编号必须严格递增，允许其他计划占用中间编号。返回连续提醒的首行、末行和结束行下标，结束行不属于该段。未结束时第三项为空。该函数只归并已记录的状态，不重新判断行情或审批。降级至 0.12.0 后提醒查询返回 503，原始模拟检查历史仍可读取。

0.12.0 增加 `evidence_notices`，输入为证据编号、研究对象、来源、修订号、资料状态、可信度六元组列表。输出为最新行下标及各活跃问题首次出现的行下标，按证据编号和问题代码排序。按编号整理连续版本，完全相同的输入重放取首次下标，同版本字段冲突、版本缺口和对象改变会报错。来源改变时重新开始记录。降级至 0.11.0 后可继续使用基础人工预览，证据提醒停用。

0.11.0 增加 `compare_positions` 与 `compare_fills`。前者返回标的、来源数量、账本数量。后者接收同一账户及币种下的来源版本与账本有效成交，时间字段统一换为当地日期序号。按原始编号选取最新连续修订，输出两侧行下标及差异字段。缺行的下标为空。比较价格、费用和数量沿用六位定点值。

0.14.0 增加 `holding_totals`。同一币种按标的传入收盘价与全部有效手工流水，数量、价格、费用使用最多六位小数，乘积保留十二位，输出按分四舍五入。累计净投入等于期初及买入支出减卖出收入再加全部费用，除以剩余数量得到摊薄成本价。累计总盈亏等于市值减累计净投入。清仓后保留盈亏，重新开仓继续累计。缺价不汇总，撤销流水不参与。仅含已录入交易，不含未录入股息、税费及预估退出费用。

0.15.0 手工账本使用 `holding_breakdown`。期初、买入、卖出单价均不含单列费用。摊薄成本价为（期初金额 + 买入成交额 − 卖出成交额）÷ 剩余数量。累计总盈亏为浮动盈亏加已实现毛盈亏再扣全部有效流水的费用，费用按标的和币种分别汇总。缺价时保留费用和摊薄成本。已含在旧期初单价中的费用无法推断，保留原值。历史复盘快照不重写。旧接口 `holding_totals` 保持 0.14 的含费口径。

0.16.0 增加 `intraday_report`。每次只处理一个币种，每组为同标的、同交易日的有效买卖，按流水编号递增。每笔输入编号、是否买入、数量、单价、费用，后三项为最多六位小数的十进制字符串。金额乘积保留十二位，按累计配对量比例将费用四舍五入到百万分之一，前后累计值相减得到本次分摊。全部配完时恰好等于原费用。净收益率按含费买入金额计算，四舍五入到 0.01 个百分点。每组按顺序输出买卖编号、数量、买卖费用、毛收益、净收益和净收益率，并列出未配数量。错误组单独报告，不计入汇总。该函数不改变任何持仓成本。

## 手工持仓周期

0.17.0 增加 `holding_cycles(entries, closes)`。一次只处理一个手工账本。调用方排除撤销和分析日之后的记录，按流水编号递增传入七元组（编号、标准标的、交易日序数、类型、数量、单价、单列费用）。交易日序数对应 Python 的 `date.toordinal()`。收盘价按标的传入，缺价省略该键。金额、价格、数量均传十进制字符串，最多六位小数。

数量使用六位定点，成交金额保留十二位。部分卖出按比例结转到十二位，末笔清仓结转全部余值。展示金额按分四舍五入，负数半分远离零。累计盈亏直接用未舍入的市值、净投入和单列费用计算。退回 0.16.0 后周期接口返回 503，原持仓和做 T 接口仍可独立使用。

0.18.0 增加 `current_holdings(entries, closes)`。每次只传入同一币种的完整有效流水。返回未清仓的 `cycles` 和按未舍入金额合计的 `totals`。升级持仓页前先安装新版扩展并重启 API。回退到 0.17.0 后仍能查询全部周期，当前周期汇总接口会返回 503，不会自动用历史累计替代当前持仓。

0.19.0 增加 `holding_summary(entries, closes)`，每次仅允许同一账本的单个标的。结果包含 `cycles`、历史 `historical`、当前 `current` 及全部 `combined`。先累加未舍入数值，最后舍入至分，因此明细显示值之和可能与合计相差一分。缺少报价不影响已清仓结果。退回 0.18.0 后手工持仓页仍可使用，周期复盘不可用。旧版备份工具不包含新增的复盘快照，回退前务必用新版完成备份及试恢复。

0.25.0 新增 `candidate_risk(capital, values, prices, window, candidate, limit)`。金额和收盘价使用六位小数精度的十进制字符串。窗口取 20 或 60，价格列数为窗口加一。候选索引从零开始，未持有时传 None。上限传百分数文本，例如 "10" 表示 10%，关闭时传 None。返回年化波动率、上限减波动率、候选标的风险贡献占比（均为比例）以及是否超限。比较使用未舍入的波动率。

0.26.0 新增 `vix_market` 与 `vix_simulation`。前者以同日历的可空收盘序列计算跨档、变化率、百分位和 SPY 背景，PyO3 的阶段字节序列在接口层转为整数列表。后者以同币种定标金额比较原仓、优先偿债、保留现金，压力损失减少额向下取至百万分之一。现金比例使用同一净资产分母。两者均无交易或账本副作用。

0.27.0 新增 `continuous_review`。四项证据强度使用 30/25/25/20 的实验权重，目标仓位为许可上限乘以信号强度。增持复用既有预算分配计算，减仓受分户持股数量限制。缓冲门槛为净资产缓冲金额加预计费用与滑点，等于门槛时保持原仓。返回候选复核结果，不写账本或提交订单。

0.28.0 新增 `usd_value(currency, amount, rate)`。接受 HKD 或 CNH、最多 16 位小数的有符号原币金额和最多 10 位小数的正向美元汇率。按定标整数检查乘法溢出，返回 26 位小数的美元金额字符串。Python 负责检查汇率日期并衔接已有风控接口。回退到旧版扩展时，依赖换算的新开仓会停用。校验见 [跨币种回归](../tests/test_live_valuation.py)。

0.28.1 新增 R18 离线研究接口。r18_replay 接收交易日序号、月、开收盘、VIX、整数拆股倍数、每股股息和支付日。金额和点位均为百万分之一定标整数。initial 只供合成会计契约使用。r18_buffer 使用严格大于，r18_metrics 和 r18_bootstrap 只处理收益率，不写数据库。

0.28.2 增加 [pit_select](crates/pios-risk/src/pit.rs)。输入为按交易日排序的收盘与下次开盘窗口、观察事件和查询截点，时间使用 UTC 微秒。返回两条序列各自的合格事件索引、相邻交易日完整性和时点状态。Python 负责交易日历、采集与文件校验。详见[项目架构](../docs/architecture.md)与[时点档案](../docs/pios/r18/pit-archive.md)。

0.29.0 新增 `position_after_fill(before, side, filled)`。以有符号整数表示股数，按 BUY 或 SELL 计算成交后应有持仓，拒绝无效方向、非正成交量和整数溢出。富途组合提交前检查此接口，缺失时停止提交。校验见[账户恢复测试](../tests/test_account_scope.py)。
