# R18 A–D 离线复核

原复核使用项目 Pipenv 和 pios_core 0.28.1。0.28.2、0.29.0、0.30.0 和当前构建 0.31.0 同样支持 A–D，运行元数据记录实际扩展版本。[独立 PIT 档案](pit-archive.md) 要求 0.28.2、0.29.0、0.30.0 或 0.31.0，采集结果未接入冻结回测。开发环境和原生构建见 [native](../../../native/README.md)。审批范围仅限研究。按字节保存的 [原文](PIOS-R18-AD-Codex.md) 摘要为 937160191f67dce490b9f3182209d297cb2ad7037e79c6fb6ae845d29345ee23。[协议](protocol.v1.json) 规范摘要为 8be3d65e026c4312ed9e27e9cdf0d56af53d5af48976a1e7e6fed33ca871de6e。source_spec_sha256 是原 JSON 元数据，和交付指令文件摘要分别保留。

## 复现

在仓库根目录执行。使用空的独立子目录，保留旧输出。仅允许项目根目录指定行情库和独立 Cboe 档案。测试模式使用 output/r18 下同一目录的 fixture.db 和 fixture.vix.db，SPY 来源为 test，显式添加 --synthetic。缺历史行情时不下载。

```powershell
$env:PIPENV_DONT_LOAD_ENV='1'
$env:PYTHON_DOTENV_DISABLED='1'
pipenv run check-core
pipenv run python -m scripts.pios_r18 audit --cache-db trading_data.db --vix-db trading_data.db.vix.db --as-of 2026-12-28 --output-dir output/r18/input
pipenv run python -m scripts.pios_r18 run --snapshot output/r18/input/manifest.json --protocol docs/pios/r18/protocol.v1.json --output-dir output/r18/study
# 将上一行输出的第一个摘要赋给 $runId
pipenv run python -m scripts.pios_r18 status --research-db output/r18/study/r18.db --run-id $runId
pipenv run python -m scripts.pios_r18 replay --research-db output/r18/study/r18.db --run-id $runId --output-dir output/r18/recheck
pipenv run pytest tests/test_pios_r18_data.py tests/test_pios_r18_protocol.py tests/test_native_r18.py tests/test_pios_r18_report.py tests/test_pios_r18_isolation.py -q -ra --junitxml=output/r18/review/acceptance.xml
pipenv run python -m scripts.pios_r18_matrix --evidence output/r18/review/acceptance.xml
```

原始快照、合成数据、日志及研究库只保存在忽略目录。run 绑定源码提交、差异和文件指纹，跨提交需切换到对应源码及构建；status 可独立读旧库。失败尝试保留在 attempt 表，持锁进程退出后下次写入会把未结束尝试标为 INTERRUPTED。经济摘要按规范 JSON 生成，剔除绝对路径和运行时钟。相同构建严格核对，跨平台统计绝对容差 1e-10，金额及离散状态精确比较。固定金额以微美元表示，成本分项向上取整，单项误差小于 1 微美元。开仓按各组目标建仓，转换成本差为相对 B0 的开仓费差，未多扣一次。B2hold 不再平衡。指标表内回撤位置从窗口前置 NAV 的 0 开始，持仓周期包含开仓标记的信号，完整周期要求起点也在评估窗口。有效性和工程状态分别读取 gate_report.json 和专项证据。缺分红一律 PRICE_ONLY。F4 与 F5 锁定的是实验流程，历史已经可见。

## 前瞻采集与持续监控

### 系统设置中的采集服务

本机所有者在 [设置](http://127.0.0.1:8000/settings) →「R18 前瞻采集」管理开关、查看运行状态或手动补采。自动采集默认关闭。启用后，FastAPI 首次检查并每隔约 15 分钟核对采集窗口。重启后沿用该工作台的开关，关闭后端即停止，已发出的请求可能完成。无需另行运行采集命令。切换研究运行编号后，关闭旧开关并重新开启才能自动采集。

「手动补采」在自动关闭时也可用。可在最近一个交易日收盘后提前检查缺失来源，距该来源上次请求不足一分钟时跳过。已按时收到或已到下一次开盘的行情不再请求。手动操作不改变自动开关和下一次检查时间。切换至「样本外验证 → 前瞻监控」查看覆盖缺口与策略结果。

配置和后台检查结果保存在工作台数据库旁的 `*.r18.db`，并发互斥使用 `*.r18-worker.db`。研究库和公开行情证据仍在各自的独立目录内。`GET /api/v1/config/r18` 只读，`POST` 仅允许本机所有者使用有效版本号执行 `enable`、`disable` 或 `collect`。后台任务不读取已批准的策略观测文件，不会写入交易账本、发送通知或运行回测。

### 每日策略观测与长期跟踪

1. 使用「设置 → R18 前瞻采集 → 策略观测」。自动采集打开且后端运行时，每 15 分钟以同一运行编号核对双源行情、已确认观测和原始回执。关闭浏览器不影响后台，后端停机期间不会运行。无需同时启动命令行工具。
2. 从 2027-01-04 起按 XNYS 交易日逐日录入。先保存可独立核实的信号、批准及来源证据。上一收盘后至本次开盘前的信号时刻、当日收盘后的观测时刻都要带时区，且当时已收到各自的 VIX 与 SPY 回执。不得事后编造信号时间。缺时点证据时保留缺口。
3. 输入策略、原组合 B0、固定现金 20% 的 B2、无风险日收益与换手率（小数）。总敞口填基点，净资产、成交绝对额、新增负债、单边费用填微美元整数，未知费用留空。首次确认锁定 U 或 L。回执校验无法替代对价格、分红、公司行动、收益与费用的独立核对。
4. 本机所有者通过 `POST /api/v1/config/r18/preview` 预览单日及四个回执。预览仅在当前服务进程保留 15 分钟。勾选核实后 `POST /api/v1/config/r18/confirm` 消费一次性令牌，核对版本、前缀及回执后追加到研究库，记录确认时间并立即评估。重复或失效的令牌返回 409。重启后请重新预览。确认中断先刷新检查日期，避免重复提交。
5. 后台不会批准新观测或从行情推算策略表现。无观测时为 WAITING_INPUT，落后为 INPUT_BEHIND，时点核验失败为 INPUT_BLOCKED。已有数据在「研究 → 样本外验证 → 前瞻监控」查看 63、126、252 日滚动结果。暂停或失效后不自动恢复，不触发真实交易控制。请分别备份研究库与 PIT 档案。独立工具与页面共用历史前缀，建议同一运行只选一种录入方式。

### 独立工具

在工作台「研究 → 样本外验证 → 前瞻监控」查看最近检查时间、双源齐全天数、相邻完整对数、最近 10 个缺口、观测处理与滚动结果。刷新页面只读最近一次检查。检查时间不代表进程仍在运行。

<a id="receipt-gaps"></a>

**排查回执缺口**　在「设置 → R18 前瞻采集」或上述前瞻监控中展开「未齐交易日」。总数覆盖整个检查区间，明细按日期倒序列出最近 10 个未齐交易日。日期按美股交易日历，时刻按新加坡时间。旧版检查记录只显示日期，下次正常检查后可查看明细。

逐日核对 VIX、SPY 中未按时收到的来源。回执状态反映是否按时收到，最近尝试显示该来源最后一次采集的结果。窗口状态以检查时刻为准，截止时间为下一交易日开盘。最近已收盘日仍在窗口内时，可按上方规则手动补采。过期补录不能计为按时回执，展开明细不会触发采集。

**回执链异常时**，自动采集和手动补采都会在请求行情前核对上次 `watch.json` 记录的回执。允许其后有新记录。若上次回执丢失，系统保留原检查记录并停止本轮采集。先停采并保留现场，按 [PIT 档案恢复说明](pit-archive.md)核对备份和独立留存的最新摘要。不要删除检查记录来绕过校验。该保护依赖已有检查记录，仅覆盖通过 R18 前瞻服务或 `r18_watch` 发起的采集。

在项目根目录使用同一 Pipenv 与 `TRADERBRIDGE_R18_RUN`。默认目录为 `output/r18/review/final`，必须已有同一协议的 L1 研究库。以下命令分别用于单次离线核对、单次采集并处理观测、持续前台运行。

```powershell
pipenv run python -m scripts.r18_watch
pipenv run python -m scripts.r18_watch --collect --monitor
pipenv run python -m scripts.r18_watch --collect --monitor --watch
```

持续模式每 15 分钟检查一次，Ctrl+C 停止，不注册系统任务。未传 `--collect` 不发出网络请求，未传 `--monitor` 不追加评估。结果原子替换研究目录下的 `watch.json`。需要独立备份研究库及 [PIT 档案](pit-archive.md)。采集受阻时检查退出状态、最新检查时间和档案链，不能用旧记录证明今天采集成功。

1. 以 XNYS 交易日历为准。默认在收盘后 30、120 分钟和下一交易日开盘前 60 分钟进入新窗口，窗口内每个缺失来源最多尝试一次。跨假期沿用最近已收盘日，截止后不追填。已有按时回执即跳过，手工采集和持续采集共用锁。2026-12-31 只作首日信号基线，不计入前瞻收益。
2. 只在获得独立确认的研究观测后，将下节的完整 JSON 前缀原子发布到同目录 `observations.approved.json`。顶层必须有本次报告的 `run_id`、`synthetic: false`、固定 `side` 和 `rows`，可选布尔值 `risk`、`falsified`。不得填入合成观测、修订指令或真实账户口令。每个运行编号只跟踪一个情景，勿与旧手工监控混写。
3. 每行从 2027 年首个交易日顺序追加，`approval` 与 `price_valid` 必须确认为真，`signal` 为布尔值，`trade`、`nav`、`new_debt`、已知 `cost` 为微美元整数，`gross_bp` 为整数基点。日收益与换手为小数。信号须在上一收盘后、本日开盘前形成，`observed` 必须在本日收盘后。分别按这两个时间选择上日和当日已经收到的双源版本，保存四个回执编号。回执只证明本机能看到行情，无法替代对收益、费用、分红、公司行动和批准信息的独立核对。
4. 缺文件时等待，缺日期、迟到、来源未确认或历史被改写时拒绝追加。重复输入不增加监控记录。覆盖落后时仍显示已完成窗口的结果。63、126、252 日窗口和人工复核、失效规则沿用冻结协议，暂停后不会自动恢复。无券商、通知或自动下单操作。

## 手工监控

仅在具有专门冻结后观测时使用 monitor --research-db ... --run-id ... --observations output/r18/observations.json --output-dir output/r18/check。输入包含 synthetic 布尔值和按日期递增的 rows，每次提交完整不可改写前缀。每行提供 day、p、b0、b2、rf 日收益率、trade 成交绝对额、cost 单边费用、turnover、signal。缺费用明确用 null。真实来源顶层还需固定 side（U 或 L），每行还需 nav、gross_bp、new_debt、source、signal_at、observed 的真实时区时间、approval 和 price_valid，按 XNYS 顺序校验。risk、falsified 为显式研究阻断标记。合成窗口仅 L0。修订演练使用 revision 的 version、repair、confirmed、replay（独立重算 verification.json 的研究目录内路径，需保留同级 recomputed/r18.db）以及全新窗口，不覆盖原结果。无定时调度、通知或下单功能。真实新版本需另行冻结并复核。

audit 可附加 --strict 检查 VIX 截至次日开盘前的可用版本。SPY 无真实采集时刻，不能据此声称 L2。详见 [四提交复核](review.md)。

[验收映射](acceptance_matrix.csv) 由 A–D 的 JUnit 生成，保留当时的 P04-CLI 与 Web 延后记录。后续页面验证单独记入[进度表](../pios-progress.md#r18-results)，不改写原始矩阵。

## R18-E 只读结果页

从「研究 → 样本外验证」打开 [R18 结果页](http://127.0.0.1:8000/research/r18)。默认读取本机 `output/r18/review/final/r18.db`。复现时如按上文生成了 `output/r18/study/r18.db`，可在启动 API 的环境中设置 `TRADERBRIDGE_R18_RUN=study`。只接受相对于 `output/r18` 的子目录。不要指向账本、行情库或正在恢复的目录。未配置其他目录时，不会自动搜索最新报告或用合成数据替代缺失的报告。

- 用「无融资」和「初始融资 20%」切换 U、L。默认对照 P0、B0、B2 的 C1 路径，可切换净资产与风险敞口，选择图例隐藏曲线。表格可展开 B1、B3、B4、B5p 和 B6，B5p 只代表代理规则。
- 选择全部 630 个样本外交易日、锁定期 252 日或单折 126 日。按所选区间读取已存指标。曲线保持连续的模拟账户净资产，窗口收益按原报告的期初基数计算。费用从微美元无损转换为十进制美元字符串。
- 「成本压力」按同一窗口对照 C0–C4。「验证条件」始终针对整个实验，默认展示未通过的条件。「前瞻监控」显示研究库最近一次监控记录和原记录所属情景，未启动时不会借用历史行情填充。

`GET /api/v1/research/r18?side=U` 使用工作台现有访问控制，允许 U 或 L。无研究库返回 JSON null，运行阻断或失败只显示状态，库标识、实验协议、样本窗口或对照不完整时拒绝展示。此接口只读取已保存结果，不执行回测、确认、暂停、恢复、同步或下单。报告来源列出实际运行版本和快照。工程计算通过与历史有效性分开，L0、L1 均不证明策略有效。
