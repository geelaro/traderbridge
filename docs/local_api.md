# 本地 Dashboard API

旧 Dashboard 所需的只读数据与分析已迁入本地 API。新版 UI 已接入“今日”
工作台，以及研究页的单标回测、组合回测和策略对照。
研究页还包括 `/research/signals`（历史信号）、`/research/brinson`（行业归因）、
`/research/factors`（因子回归及滚动 Alpha）、`/research/monte-carlo`（交易顺序重排的最大回撤分布）。
`/research/cards` 仅复盘手工账本中的真实持仓。分析日期决定有效流水与复盘版本范围。持有中和已清仓分开查看，空账本不会使用策略持仓或观察列表填充。
绩效页包括 `/performance`（盈亏分析）、`/performance/decisions`（决策复盘）和
`/performance/operations`（运行记录）。在绩效页，分析日期仅影响盈亏和行情质量，决策、
运行日志、近期成交与数据源统计均为当前滚动窗口。
研究页另有 `/research/forward`（信号有效性，按交易日计算）和
`/research/analog`（历史相似行情）。`/risk/analytics` 展示风险量化，
`/risk/what-if` 比较等权基准与模拟方案。两者均不代表真实账户。
`/risk` 展示紧急停止状态和风险告警，`/risk/report` 展示当前综合风险报告，支持浏览器打印。
`/settings` 展示当前观察列表、策略参数和运行配置。
设置页可保存观察列表；今日页可保存风险快照；报告可下载 Markdown 或推送到飞书。

## 启动

在项目根目录运行：

```bash
pipenv install --dev
pipenv run uvicorn api.main:app --host 127.0.0.1 --port 8000
```

接口文档：`http://127.0.0.1:8000/docs`。只绑定本机回环地址，不要将
Uvicorn 改为 `--host 0.0.0.0`。口令保护需主动配置。

另开终端启动前端开发服务：

```bash
cd frontend
npm ci
npm run dev
```

访问 `http://127.0.0.1:5173`，单标研究页在 `/research`，组合研究页在
`/research/portfolio`。开发服务将 `/api` 请求代理到本机的
`127.0.0.1:8000`；需保持上述两个服务同时运行。

也可先运行 `npm --prefix frontend ci` 和 `npm --prefix frontend run build`，再启动 API，直接访问 http://127.0.0.1:8000 。

## 本机权限与演练环境

**默认兼容原有本机模式。** 两个口令变量均未设置时不要求登录。使用真实数据前，建议在受保护的本机环境或根目录的 `.env` 文件中设置独立随机口令，重启 API，再通过 API 端口打开工作台。不要把口令写进命令行、URL 或版本库。

| 环境变量 | 浏览器用户名 | 权限 |
| --- | --- | --- |
| `TRADERBRIDGE_OWNER_PASSWORD` | `owner` | 读取和提交，写入仍要通过本机来源、确认头和业务校验 |
| `TRADERBRIDGE_READER_PASSWORD` | `reader` | 可查看包括真实持仓及复盘在内的工作台数据，不能提交、撤销、改配置或发送消息 |

设置任一变量后，只有配置的角色能登录。每个口令至少 12 个字符，两角色不可共用，未使用的变量请删除。浏览器通过 HTTP Basic 弹出登录框，可能缓存登录信息，切换角色可使用新的隐私窗口。只放行匿名健康检查 `GET /api/v1/health`。只读权限限制 HTTP 操作，正常实例的系统归档和行情缓存仍可运行。该模式不提供传输加密、用户级账本隔离或远程访问能力。

### 演练启动

```bash
npm --prefix frontend run build
pipenv run python scripts/sandbox_api.py
```

访问 `http://127.0.0.1:8010`，可用 `--port` 修改端口。请直接访问这个端口，默认 Vite 代理仍指向 8000。演练进程使用独立临时目录中的空账本、样本观察列表、缓存和应用日志，忽略继承的数据库路径，沿用登录口令。禁用定时归档和飞书发送，仍可能按页面请求读取公开行情。正常退出后临时目录被清理，强制终止时可能残留。仅供合成数据演练，不要录入真实账户信息。仅设置环境变量不能替代演练启动命令。

应用控制台和 JSON 日志遮蔽常见口令、令牌、账号字段和飞书 Webhook，Uvicorn 访问日志移除查询字符串。不要把账号、凭据或完整请求正文放入自由文本日志，第三方日志、历史文件和数据库记录不在本次清理范围内。

### 分户导入演练

启动演练服务后，打开 [真实持仓](http://127.0.0.1:8010/holdings) 的「分户导入演练」。账户 A、B 各用一个独立的临时账本，均不影响页面下方的手工账本。两个账户共享演练观察列表，登录角色对两户的权限相同。正常工作台没有导入入口和导入接口。

1. 选择账户，点击「下载样本」。文件使用 UTF-8 CSV，表头和顺序固定，界面限制 128 KB，每次最多 500 条。
2. 选择文件预览，核对流水、数量、总成本及已实现盈亏。存在错误时按 CSV 行号修正后重选，任何错误都会阻止整批入账。
3. 确认导入。预览凭证仅限原账户使用一次，15 分钟后过期。账本或观察列表变化后需重新预览。
4. 要回退时，点击「撤销最近一批」并确认。按导入的逆序逐批撤销，保留原始行和撤销时间。撤销的编号允许重新导入。

```csv
external_id,symbol,day,kind,quantity,price,fee
demo-1,GOOGL,2025-02-03,opening,10,50,0
demo-2,GOOGL,2025-02-04,sell,2,60,1
```

`external_id` 是账户内唯一的来源流水编号，区分大小写，允许 1 至 64 个英文字母、数字、点、下划线或连字符。请使用稳定的脱敏编号。编号不同的相同交易会分别记账。每个标的按日期顺序排列，`opening` 表示已含费期初，费用填 0。`buy` 和 `sell` 分别表示买入和卖出。金额按标的原币录入。

演练接口前缀为 `/api/v1/sandbox/accounts/{account}`，账户只能取 `A` 或 `B`。GET 查询余额和批次。POST 依次使用 `/preview`（text）、`/confirm`（token）、`/undo`（batch 与 revision），均需本机确认。演练账本的加密备份包含批次、原始行号、流水编号及撤销信息，恢复后仍可核对。

### 双账户持仓对账

启动演练服务并分别导入 A、B 两户合成流水后，打开[双户汇总](http://127.0.0.1:8010/api/v1/sandbox/reconciliation)或[查看 GOOGL 来源行](http://127.0.0.1:8010/api/v1/sandbox/reconciliation?symbol=GOOGL)。仅演练服务提供这两个只读查询，正式工作台不挂载该接口。

- `accounts` 列出各户版本、余额和状态。缺少样本库为 `missing`，没有有效记录为 `empty`，有有效记录为 `ready`。只要有一户缺失或为空，`all_accounts_populated` 就为假，此时合计仅覆盖已录入部分。
- `balances` 按标的合并数量、剩余成本和累计已实现盈亏。先分户计算含费移动平均成本，再相加。同一来源编号可出现在不同账户中。金额以原币十进制字符串返回，不跨标的合计，不代表组合净值。
- `?symbol=GOOGL` 保留完整汇总，另在每户的 `entries` 列出该标的流水、批次、外部编号和 CSV 行号。已撤销行保留供核对，不参与余额计算。来源缺失或撤销状态冲突时返回 409。
- 两个样本库分别读取，非跨库原子快照。核对期间如发生并发导入或撤销，请重新查询并核对各户版本。

### 持久化分户账本

R02A 本机试验接口默认关闭。仅用合成样本验证。先按上文设置 `TRADERBRIDGE_OWNER_PASSWORD`，再将 `TRADERBRIDGE_ACCOUNTS_DB` 设为当前用户私有目录下独立的绝对路径，例如 PowerShell 中执行 `$env:TRADERBRIDGE_ACCOUNTS_DB = Join-Path $env:LOCALAPPDATA 'sample.pios.db'`。启动单进程工作台，绑定 127.0.0.1。演练服务不挂载此接口。首次登记创建文件，查询不会建库。

在「真实持仓 → 券商合并」中操作。只有启用了分户库并以 owner 登录才显示这些入口。

1. **登记账户**。选择券商并填写唯一的脱敏别名。此操作只创建本机账本记录，不会登录券商。多账户且未筛选时，录入前需明确选择目标账户。
2. **录入持仓**。从观察列表选择标的。无持仓时可记期初或买入，持有时可记买入或卖出。期初均价包含费用。手工流水默认生成新编号，若同一笔记录也会出现在 CSV 中，请改用相同的稳定来源编号。编号不同会被视作不同流水。
3. **导入 CSV**。下载空白模板，按上文列顺序填写 UTF-8 文件。单批上限 500 条、128000 字符。重复编号或任一错行会阻止整批写入。按行号修正后重新选取文件。
4. **预览流水**。核对券商、别名、流水明细和该户变动后的数量、成本与已实现盈亏。可返回修改，确认入账后自动刷新持仓。网络中断时请先刷新并核对来源编号。
5. **撤销最近一批**。选择账户，核对标的、条数和入账时间（UTC）后确认。手工录入的一条流水也算一批。只撤销所选账户最近一批有效记录，不影响其他账户。

所有接口限已登录的 owner。POST 使用 JSON，并设置 `Origin: http://127.0.0.1:8000` 和 `X-TraderBridge-Action: confirm`。以下路径相对 `/api/v1/accounts`。

| 请求 | 用法 |
| --- | --- |
| POST 根路径 | 传 `{"broker":"IBKR","alias":"样本甲"}`，返回随机编号 `id` 供后续路径使用。别名唯一，请勿填写账号或凭据 |
| POST /{id}/preview | 手工示例 `{"external_id":"demo-1","symbol":"GOOGL","day":"2025-02-03","kind":"opening","quantity":"10","price":"50","fee":"0"}`。文件导入传 `{"text":"完整 CSV 文本"}`，沿用上文表头和编号规则，最多 128000 字符、500 条。任一行出错时返回行号和原因，整批不发令牌 |
| POST /{id}/confirm | 核对预览后提交 `{"token":"预览令牌"}`。令牌绑定文件路径、账户、原文、该户版本与观察列表，单次有效，最长 15 分钟，服务重启后失效。写入失败整批回滚 |
| GET 根路径 | 返回各户余额、版本 `revision`、最近有效批次 `last_batch`、对应的 `last_import`（条数、标的和 UTC 时间）与汇总。加 `?symbol=GOOGL` 追溯来源行和已撤销记录。各户在同一读取事务中独立计算成本，再按标的汇总 |
| POST /{id}/undo | 提交该户的 `batch` 和当前 `revision`，只能撤销最近有效批次。保留原始流水与撤销时间，允许更正后复用编号 |

候选来源为盈透（IBKR）、长桥（LONGPORT）、富途（FUTU）、嘉信（SCHWAB）和其他（OTHER）。均仅支持本地手工或通用 CSV 记账，未授权同步任何账户。启用时设置页会检查分户未清仓标的，阻止删除或换码。启用后，owner 打开「真实持仓」默认查看「券商合并」。按代码或名称搜索，选择账户可只看该户。展开标的查看各户数量、平均成本、持仓成本和已实现盈亏。点击「查看流水」可核对来源编号、行号和撤销状态。勾选「含已清仓」显示余额为零的历史标的。合并平均成本按剩余成本合计除以持仓数量合计计算。合并结果按原币展示，不含旧手工账本。切换「手工账本」可继续原有录入与估值。新库为明文 SQLite，可[单独加密备份](#分户账本加密备份与恢复)，未迁移任何实账。

### 资金与负债

启用分户账本并以 owner 登录后，打开「真实持仓 → 资金与负债」。页面只做本机登记，不会向券商发出划款、换汇或交易请求。当前仅支持单笔资金录入。证券 CSV 仍在「券商合并」导入。

1. **先填期初**。为每个账户的每个币种登记一次当天开始前的现金和未偿本金，零余额也需明确填 0。缺期初、币种无法识别及早于期初的成交单列，未纳入资金余额。已登记部分按原币汇总，不折算组合净值。
2. **登记流水**。按实际发生日选择入金、出金、借款、偿还本金、现金分红或费用。借款同时增加现金和负债，还本同时减少两者，利息可单列费用。含费成交按成交日自动扣款或收款，请勿再记同笔费用。仅入金减出金计入外部净流入。
3. **转账和换汇**。内部转账限已登记期初的两个不同账户，同币种一出一入。换汇限同一账户两个币种，填实际付出和到账金额，比例按到账额除以付出额计算。两端共用一条来源记录，确认和撤销同时生效。
4. **核对账单**。选「对账快照」，填当日结束时现金和负债。差额为账单数减账本数，不会覆盖余额。按日期先处理期初，再处理当日证券成交和资金流水，最后核对快照。同类按录入顺序处理。补录或撤销会重算受影响的余额和历史差额。可按账户筛选、按来源编号与证券行号追溯。
5. **确认或撤销**。预览后核对账户、金额与预计余额再确认。资金编号在关联账户内去重，推荐使用稳定脱敏编号。所有账户共用最近一笔有效资金记录的撤销入口，按入账顺序回退。撤销保留原记录。证券成交请从「券商合并」撤销。现金出现负值时，核对期初和资金来源，系统不自动推定借款。

**拆股和合股**在「券商合并 → 录入持仓」中登记。数量字段填新股数除以原股数，1 拆 2 填 2，2 合 1 填 0.5。CSV 类型为 `split`，单价和费用均为 0。仅调整已有股数和均价，保留总成本，不改变现金。超过六位小数的零股处理需先核实，工具不会自动补现金。

资金 API 前缀为 `/api/v1/accounts/funds`。GET 返回组合与分户余额、有效流水、未纳入成交、撤销历史和版本。POST 使用与分户导入相同的本机请求头。

| 路径 | 请求 |
| --- | --- |
| /preview | account_id、external_id、day、kind、currency、amount。opening 和 check 加 debt，transfer 加 peer，fx 加 target_currency 与 received。其余类型为 deposit、withdrawal、borrow、repay、dividend、fee |
| /confirm | 仅传一次性 token。账户、证券或资金记录变化后须重新预览 |
| /undo | 传最新资金记录 id 与 GET 返回的 revision |

首次确认资金或拆股时在事务中将分户库升至版本 2，读取和预览不升级。旧程序无法打开版本 2，升级前可先[加密备份](#分户账本加密备份与恢复)。新版可恢复旧备份，版本 2 的备份还包括资金、对账快照及撤销记录。

### 财富总览与估值版本

每个持仓币种都需在对应账户登记现金与负债期初，零余额也要登记。补录出金等扣款时会检查该账户、该币种的后续流水，不能使后续扣款透支。拆股、合股或撤销后，相关标的需重新填写原币单价；已保存的历史快照不变。

启用分户账本后，所有者从「真实持仓 → 财富总览 → 财富战略 → 管理资产与目标」进入。页面路径为 `/wealth`。只读取独立分户库，旧手工持仓、策略模拟与真实交易状态不参与汇总。

- `GET /api/v1/accounts/wealth` 按当前账本和最近方案计算。加 `?version=1` 读取第 1 次确认时的冻结结果。日期仅为估值日，不能回放早于最新流水的持仓。
- `POST /api/v1/accounts/wealth/preview` 提交当前 revision 和 plan。逐户选择可投资或个人自用，输入基准币种、估值日及生活预留。手工输入原币单价和每单位外币折合的基准币金额，注明日期和来源。账外资产、负债和目标均用基准币。仅当已核对全部账户与账外项目后勾选完整性声明。
- `POST /api/v1/accounts/wealth/confirm` 使用一次性 token。账本或方案变动需重做预览。首次确认在事务内升级分户库至 v3，追加保存方案和快照，加密备份同时包含历史版本。旧版程序无法读取 v3，升级前请保留原备份。
- 净资产等于登记资产减全部负债。可投资资产等于可投资账户的证券和现金加账外可用现金与其他投资，减全部负债和生活预留。流动性为可用现金扣预留。机会储备仍属可投资范围。三条线分别按可投资资产与流动性计算缺口，预计追加投入仅供对照。
- 价格或汇率缺失、日期不符、账户未覆盖、负现金或对账差额会阻止展示完整总额、权重和目标进度。仍可保存待补方案。当前版本没有自动行情、持仓之外的资产发现或收益曲线推算。

### 组合风险预算

财富版本绑定确认时的账本。账户、资金或证券流水变动后，或升级前的旧估值没有绑定信息时，请先重新确认财富估值，再保存预算规则或新增占用。仍可释放已有计划；此时不使用旧估值计算可投资额度。

入口为「真实持仓 → 财富总览 → 财富战略 → 组合风险预算」。沿用分户账本 owner 权限和本机写入保护。先确认财富估值，再点「配置预算与计划」。首次确认预算会将独立分户库升级至 v4，建议先按下文备份。旧版工具不支持读取 v4。

1. 核心仓、主动仓、机会储备目标合计 100%。每个持仓标的跨户合并后选择一个用途，账外其他投资单列。机会储备为可投资资产扣除核心及主动投资，即可用现金减生活预留和全部负债。目标偏离按百分点提示，不发起再平衡。
2. 填写占可投资资产的单笔与组合损失上限、单标的、单行业、单因子市值上限和净现金下限。持仓合并市值乘以本人估计的压力损失率，再加所有在途与拟新增计划的预计损失，得到计划后组合风险。个人自用账户证券也计入集中度与压力损失，但不计入可投资仓位。每个因子独立累计完整市值，同一持仓的同名因子只计一次。
3. 选择仅保存规则、新增计划占用或释放计划。金额与风险均用基准币种填写。新标的必须可持仓并提供当天原币报价及来源。已持标的沿用估值日数据。只登记资金需求，不自动换汇、下单或匹配成交。成交或取消后按编号手动释放，核对账本后再做下一次预算。
4. 预览分别列出当前、在途、拟新增、剩余。未核对、估值非本机当日、持仓分类缺失、标签冲突、现金不足、任一超限或在途币种不一致都会阻止新增。可保留超限规则或释放旧占用。跨币种切换前先处理原币在途计划，系统不会重新解释其金额。

| 接口 | 用途 |
| --- | --- |
| `GET /api/v1/accounts/budget` | 按最新账本重算，返回预算版本、财富版本、规则、在途记录及检查结论。加 `?version=1` 回查当时的预览和确认后在途清单。历史结论仅供追溯 |
| `POST /api/v1/accounts/budget/preview` | 提交 revision、rules、checked，可选 proposal 或 release。无持久化写入。返回报告及一次性 token |
| `POST /api/v1/accounts/budget/confirm` | 只提交 token，在写事务内复算。跨日、旧版本或账本变化需重新预览。每次确认追加版本，新增计划以该版本号为编号 |

各版本随分户加密备份一并导出。后续决策与计划可引用预算版本号和财富版本号。读取历史时，报告中的拟新增项已在该版本的在途清单内，不应再加一次。预算检查不替代人工投资决策。

### 研究对象目录

从「研究 → 研究目录」或 PIOS「投资研究」进入 `/research/catalog`。只读接口 `GET /api/v1/research/catalog?date=2026-12-17` 返回分析日及 12 个研究对象。省略日期使用本机当天。按代码、英文名称、交易所、内部标识或 CUSIP 搜索，可筛选分组、ETF、待处理项及观察列表未覆盖项。

- [研究目录](../data/research_catalog.py)按 R01 内部资产标识与标准代码核对。观察列表列仅表示当前配置中存在同名代码，历史日期不会还原过去的策略配置。股票使用本地名称，SPCX 指 [Nasdaq 所列 Space Exploration Technologies Corp. Class A](https://www.nasdaq.com/market-activity/stocks/spcx)。
- ETF 资料由人工查阅发行方记录。核验窗口从查阅日开始，共 90 个自然日，包含首尾两日。这是本地复核约定，不推定基金的上市或退市日期。更新时保留旧记录并追加不重叠的核验窗口。展开已核验行查看发行方链接、交易所、CUSIP 与有效期。
- 核验日前或资料不全为待核验，窗口已结束为待复核，多重匹配、资产键不符或重复 CUSIP 为身份冲突。上述状态仅保留研究简称和内部标识，不返回可用基金身份。接口不提供交易代码映射，不写入 Watchlist、持仓、预算或交易状态。分户的资产角色与研究资料核验各自独立。

### 每日投资简报

从 PIOS 总览的「每日投资简报」或「研究 → 每日简报」进入 `/research/briefings`，在顶部选择归档日。按新加坡时间（UTC+8）分为 08:00 晨报和 14:00 午间更新。两个时段共用一份本机历史，各自从 V1 编号。时段标识仅用于归档，不代表已发送或已调度。

1. 选择时段，填写来源、事件时间、获取时间。界面输入按新加坡时间解释。允许事后补录，事件时间不能晚于获取时间，获取时间不能在未来，归档日期不得晚于新加坡获取日。
2. 粘贴有权使用的内容，或选择一个 UTF-8 的 TXT、MD、Markdown 文件。文件在浏览器读取，最多 800,000 字节，简报上限 200,000 个字符。仅传原文和手填字段，不传本机路径。按纯文本展示，不执行原文中的 HTML，也不抓取链接。
3. 核对预览后确认。对同日同一时段的全部版本去重，计算 SHA-256 前忽略开头的 BOM、换行格式和首尾空白。命中任一旧版只定位原记录，不覆盖正文和元数据。仅修改来源或时间不会产生新版本。不同正文按确认顺序追加版本，不提供原地编辑或删除。
4. 切换版本查看原文及实际导入时间。午间更新固定引用确认前已入库且获取时间不晚于该更新的同日晨报，取获取时间最近者，同一获取时间取最高版本。无适用晨报时标记比较基线缺失，后补晨报不回填。对照视图展示两份原文，尚未自动分析变化。

| 路径（相对 `/api/v1/research/briefings`） | 用途 |
| --- | --- |
| `GET ?day=2026-01-05` | 当日版本元数据、原文指纹、晨报基线和导入权限，不返回正文 |
| `GET /edition?day=2026-01-05&slot=08%3A00&version=1` | 精确查阅一个版本的原文 |
| `POST /preview` | JSON 包含 day、slot、source、event_at、acquired_at、content。时间须带时区。重复时无 token，预览不落库 |
| `POST /confirm` | 仅接收一次性 token。写事务复核去重、版本和基线。已重复时不写，版本或基线发生变化时返回 409，需重新预览 |

沿用工作台访问策略。reader 可读不能写，写操作要求本机 Origin 和确认头。未设置口令时本机工作台不要求登录。首次确认在工作台 SQLite 数据库创建独立表 `research_briefings`，以明文保存，不包含在分户账本的加密备份中。没有修改交易状态、定时任务或消息投递配置。

## 查询接口

| 路径 | 内容 |
| --- | --- |
| `GET /api/v1/health` | 服务状态 |
| `GET /api/v1/context` | Watchlist 的标的、名称和主策略 |
| `GET /api/v1/config` | Watchlist、可选策略、策略参数及非敏感配置（只读） |
| `GET /api/v1/market-state?date=YYYY-MM-DD` | SPY/QQQ/中国大盘压力与情绪、VIX、近 90 根相对走势 |
| `GET /api/v1/decision-summary?date=YYYY-MM-DD` | 今日风险、信号门禁、暂停状态和与上次持久化快照的风险差异；不保存新快照 |
| `GET /api/v1/signals?date=YYYY-MM-DD` | 当日研究信号、实际 K 线日期、个股情绪、策略观察、接近触发提示和参考止损/止盈 |
| `GET /api/v1/position-watch?date=YYYY-MM-DD` | 收盘价策略持仓、止损距离和个股情绪 |
| `GET /api/v1/holdings/assets?day=YYYY-MM-DD` | 只读资产目录，日期可省略，默认今天。返回本地标识、市场、别名、角色、有效期、核验状态和录入资格 |
| `GET /api/v1/holdings` | 观察列表可选标的、持仓余额、流水和版本号 |
| `GET /api/v1/holdings/quotes` | 当前持仓最近 30 天内的有效收盘价及日期 |
| `GET /api/v1/backtest/single?symbol=AAPL&strategy=turtle_trading&years=4&date=YYYY-MM-DD` | 单标的回测、买入持有对照、交易与回撤 |
| `GET /api/v1/research/strategy-comparison?symbol=AAPL&strategy=turtle_trading&strategy=weekly_macd_kdj&years=4` | 多策略 Sharpe、收益、回撤、胜率对照 |
| `GET /api/v1/backtest/portfolio?strategy=turtle_trading&allocation=dynamic_equal&years=4&date=YYYY-MM-DD` | Watchlist 组合回测、风险、盈亏与回撤归因 |
| `GET /api/v1/pnl?period=30d&date=YYYY-MM-DD` | 已实现交易盈亏和每股策略持仓浮盈亏 |
| `GET /api/v1/risk-report` | 当前日期的结构化风险报告（不推送） |
| `GET /api/v1/research/forward-returns?symbol=AAPL&strategy=turtle_trading&direction=1&horizon=30&horizon=90&years=4&date=YYYY-MM-DD` | 信号前瞻收益分布、各窗口统计和原始样本 |
| `GET /api/v1/research/brinson?source=hypothetical&period=180d&date=YYYY-MM-DD` | 行业配置、选股和交互效应的 Brinson 分解 |
| `GET /api/v1/research/factor-attribution?strategy=turtle_trading&allocation=equal&mode=ff3&years=4&rolling_window=252&date=YYYY-MM-DD` | ETF 代理因子回归、年度收益贡献和滚动 alpha |
| `GET /api/v1/research/historical-analog?symbol=AAPL&years=20&threshold_pct=-3&top_n=10&date=YYYY-MM-DD` | 历史回撤类比与后续表现；目标日不计入历史样本 |
| `GET /api/v1/research/monte-carlo?symbol=AAPL&strategy=turtle_trading&years=4&simulations=1000&date=YYYY-MM-DD` | 交易顺序重排的蒙特卡洛回撤分布；固定随机种子 |
| `GET /api/v1/risk/analytics?source=hypothetical&years=5&coverage_confidence=0.95&date=YYYY-MM-DD` | 集中度、相关性、VaR/EVT/GARCH、覆盖率、压力场景与风险贡献 |
| `GET /api/v1/risk/what-if?source=hypothetical&preset=risk_parity&years=5&date=YYYY-MM-DD` | 当前、等权、风险平价、移除/减半最大风险贡献标的的纯分析比较 |
| `GET /api/v1/history/signals?days=90&symbol=AAPL&only_active=true` | 已保存信号事件去重、确认天数与指标快照；不重新扫描 |
| `GET /api/v1/history/decisions?days=90&risk_light=red` | 决策明细、风险灯分布与已实现盈亏匹配 |
| `GET /api/v1/history/alerts?days=30&alert_type=risk_light` | 告警时间线、类型及每日计数 |
| `GET /api/v1/operations?date=YYYY-MM-DD&source_health_days=7` | Watchlist 行业、交易记录、运行事件、数据源健康和近 90 天数据质量 |
| `GET /api/v1/kill-switch/status` | 当前停机状态及触发/重置历史，不连接券商 |
| `GET /api/v1/decision-cards?date=YYYY-MM-DD` | 截至分析日期的真实持仓、清仓记录、有效流水及复盘版本 |
| `GET /api/v1/decision-cards/valuations?date=YYYY-MM-DD` | 仅查询当日仍持有的标的。收盘价不早于最近有效流水，财务快照缺失时估值指标为空 |
| `GET /api/v1/examples/decision-cards`、`GET /api/v1/examples/decision-cards/{html,pdf,zip}` | 旧的策略持仓示例文件，已移出线上复盘接口 |

`date` 可省略，默认为运行机器的当前日期。历史日期只使用当时的日线 VIX，
不会混入今天的实时 VIX。市场和个股情绪分数为 0–100，响应只返回数字，
显示层不需附加 `/100`。市场基准、信号和策略持仓价格附有实际数据日期，
VIX 另给出日线日期及当前值来源。接口不会把
“无信号”与“某标的数据缺失”混为一谈。

这些 GET 接口不会提交订单、修改 watchlist、推送飞书、写入信号历史或持久化
新的组合风险快照。`config` 仅返回 `watchlist.toml` 中的界面配置，
不读取 `.env` 或代理/券商凭据。`kill-switch/status` 不读取真实券商持仓。
`position-watch` 仅表示策略回放后的策略持仓，不是券商实盘持仓。
行情源如需更新，`DataProvider` 仍可能写入原有 OHLCV 缓存和数据源健康记录。

回测年数范围为 1–10 年；策略名必须存在于 `STRATEGY_MAP`；组合分配模式
仅支持 `equal` 和 `dynamic_equal`。缺数据、数据不足或非法参数返回 422。
回测的 `profit_factor` 等无穷值在 JSON 中表示为 `null`。回测只模拟交易，
不会触发任何券商接口；结果包含行情截止日 `data_as_of`，便于识别陈旧数据。
组合回测会裁剪超出请求日期的原始 K 线和未完成周线标签，返回的权益和交易
日期不会晚于请求日期。

`pnl` 的已实现部分来自 `trade_pnl`，历史查询不会包含目标日期之后的成交；
未实现部分来自策略持仓，统一按 **1 股**计算，不代表真实账户规模。
响应中的 `mixed_total` 仅为两部分的机械相加，不能当作真实组合总盈亏。
风险报告返回结构化章节，不生成飞书消息或交易操作；目前只支持当前日期。

`forward-returns` 的 `direction=1` 为买入信号，`-1` 为卖出/做空信号；
空头前瞻收益已取反，因此价格下跌对应正收益。可重复传入 `horizon`，
最多 6 个不同窗口，每个 1–504 个交易日；未传时为 30/90/180。
样本收益和统计收益均是小数（`0.05` 表示 5%），未到期的样本值为
`null`，不会用于对应窗口的统计。`data_as_of` 是实际最新 K 线日期。

`brinson` 的 `source` 可为 `hypothetical` 或 `watchlist`；策略持仓为空时
回退到等权 watchlist，假设空头则排除在这项仅支持多头的归因之外。
`period` 支持 `30d`、`90d`、`180d`、`1y`、`ytd`。响应包含参与计算的
标的、行情日期和缺失的 ETF；基准为有数据的 SPDR 行业 ETF 等权组合，
所有收益与效应也使用小数单位。三效应之和应等于 `active_return`。

`factor-attribution` 用同一组合回测的权益曲线做回归；`mode=full` 为
MKT/SMB/HML/MOM/QMJ/BAB 六因子，`mode=ff3` 为前三个因子，均使用
SHV 作为无风险利率代理。`rolling_window` 为 60–750 个交易日（默认 252）。
缺少任何请求的因子或重叠观测不足时返回 422；只有滚动窗口样本不足时，
主回归仍返回，`rolling` 为空并附 `rolling_warning`。响应分别列出组合和
因子数据的截止日。组合收益字段以百分数表示，alpha、年度贡献和回归载荷
以小数表示（`0.05` 表示 5%）；非有限数值为 `null`。

`risk/analytics` 与 `risk/what-if` 目前只分析多头；策略持仓为空时回退到
等权 watchlist，空头和缺少行情的标的会在响应中单独列出。风险分析的
`errors` 列出无法计算的局部模块，其他模块仍会返回。压力场景额外读取
最长 18 年行情。`history/signals` 的重复周线确认按标的、策略、K 线日期、
动作分组，`confirmations` 为不同扫描日的数量。历史查询默认只看近 90 天，
最多 365 天；响应条数有上限。`operations.splits_changed` 只比较已保存哈希，
不会像旧页面那样自动确认变更。

页面与接口对应：今日使用 `decision-summary`、`market-state`、
`signals`、`position-watch`；研究页使用 `backtest/*`、`research/*`、
`history/signals`、`decision-cards/*`；绩效页使用 `pnl`、
`history/decisions`、`operations`；风控页使用 `risk/*`、`risk-report`、
`history/alerts`、`kill-switch/status`；设置页使用 `config`。
## 本地写操作

仅限本机回环地址使用。即使配置了口令，也不可将服务转发到公网或局域网。
POST 需要本地 Origin、JSON 和 `X-TraderBridge-Action: confirm`。这些检查不替代鉴权。

- `/api/v1/config/watchlist`：使用配置查询的 revision 新增、修改、删除标的，冲突时刷新；组合策略请手动编辑 TOML。
- `/api/v1/decision-summary/snapshot`：保存当前预览到分析快照表，不改变交易状态。
- `/api/v1/risk-report/send`：向已配置的飞书发送预览报告。

后两项使用单次预览令牌，15 分钟有效，最多保留最近 64 个。过期、提交失败或进程重启后重新加载预览。

## Kill Switch

网页仅查询状态。独立命令沿用模拟券商，无法查询或平掉真实持仓，不发送真实通知。
trigger 和 reset 都需要原因及交互输入 CONFIRM，会写入共享暂停状态，解除后可能恢复交易。

```bash
pipenv run python scripts/kill_switch.py status
pipenv run python scripts/kill_switch.py preview --reason "本地演练"
```

仅在明确需要时使用 `trigger --reason "原因"` 或 `reset --reason "原因"` 替换上述 preview 参数。

运行接口契约测试：

```bash
pipenv run pytest tests/web -q
```

## 手工持仓

`/holdings` 展示单账户多头账本。先在设置中添加标的，再从具备录入资格的代码中选择。仅 `eligible=true` 的标的允许新增期初和买入，提交时重新检查当日与流水日的资格及标识。仅 510300、510500 及其别名按指标限制新增。其他观察标的可用标准代码录入，包括行业指数、大盘指数、基准和待核 ETF。待核状态保留，代码有歧义或失效时仍不可录入，别名不另开账。历史余额仍保留，未匹配的报价和估值留空。仍在观察列表中的受限旧仓可在持仓行点「记卖出」，也可在流水中撤销最后一笔有效记录。已移出观察列表的代码须先重新添加。详见[目录规则](pios/r01-validation.md)。持仓数量大于零时，设置页禁止删除或改代码。若直接修改 TOML 移除了持仓标的，请先重新添加该代码。

`POST /api/v1/holdings` 遵循本地写操作要求。用最新 GET 返回的 `revision` 提交，每次成功保存或撤销后都须重新读取。示例仅在 KO 已加入观察列表且账本为空时适用。

```json
{"revision":0,"kind":"opening","symbol":"KO","day":"2025-02-03","quantity":"10","price":"50"}
```

- `opening` 记录已有数量及含费成本均价。后续 `buy`、`sell` 记录成交数量、单价及可选总费用 `fee`。数量、单价和费用至多六位小数。每个标的按日期顺序录入，同日按提交顺序记账。
- 买入含费计入移动平均成本。卖出按比例转出成本并扣除费用，清仓保留已实现盈亏。未计入现金、分红、拆股或汇兑损益。
- 撤销提交 `kind=undo`、`symbol`、`entry_id` 与 `revision`，只允许撤销该标的最后一笔有效记录，原流水标记为已撤销。
- 美元、人民币分别估值。收盘价早于最近一笔记录或缺失时，该标的及对应币种合计市值和浮动盈亏留空。策略参考来自当天的 `position-watch`，止损价只对应策略回放。
- 账本保存在本地数据库的 `manual_entries` 表中。不会同步券商、提交订单或改变既有策略回放、绩效、风险报告与飞书日报。请勿公开数据库或对外暴露无鉴权服务。

## 手工账本加密备份

在项目根目录用本地交互终端运行。示例使用默认数据库，若设置了 `TRADERBRIDGE_DB`，请传入实际数据库路径。输出目录须已存在，目标文件必须是新文件。请把备份保存在仓库外的受保护位置。

Windows 使用系统自带的 `whoami.exe` 和 `icacls.exe` 给新建临时目录设置当前用户独享权限，写入完成后在同一卷上重命名，目标已存在时拒绝覆盖。请使用支持访问控制列表的本机目录。其他平台使用文件权限 `0600`，目标文件系统需支持硬链接。权限设置或文件同步失败时停止，不发布不完整文件。

```bash
pipenv run python scripts/ledger_backup.py backup trading_data.db ../ledger-2026-12-15.tbvault
pipenv run python scripts/ledger_backup.py restore ../ledger-2026-12-15.tbvault ../ledger-check.db
```

- 手动执行。终端隐藏输入口令，备份时输入两次，最少 12 个字符。请用密码管理器保存独立随机长口令，丢失后无法找回。
- 同一只读事务导出 `manual_entries` 与 `manual_reviews`，保留原流水、撤销状态、关联编号与复盘版本。需源库已创建这两张表。观察列表、每日快照、行情、交易状态及环境配置均不包含在内。
- 恢复前验证口令和文件完整性，再校验表结构、原始行、外键及余额重放。恢复结果是独立的**明文 SQLite** 文件，请保存在受保护的磁盘上。核对完成前保持原库和 API 配置不变。工具不会切换 API 的数据库。
- 不会自动备份或启动额外定时任务。生产切换前还需独立核对观察列表、配置及未包含的数据。

## 分户账本加密备份与恢复

单人使用只需一个 owner。只使用原手工持仓页时，沿用上节命令即可。已启用独立分户库时，用一次命令备份该库中全部券商账户，包括空账户。若两种账本都在使用，请分别备份。

下例使用 PowerShell 和已登记样本账户的 `sample.pios.db`。文件名可自行替换，输出目录须已存在且受保护。交互输入独立口令，沿用上节的口令、文件权限与禁止覆盖规则。

```powershell
$book = Join-Path $env:LOCALAPPDATA 'sample.pios.db'
$vault = Join-Path $env:LOCALAPPDATA 'sample-20261216.tbvault'
$check = Join-Path $env:LOCALAPPDATA 'sample-check.pios.db'
pipenv run python scripts/ledger_backup.py backup --accounts $book $vault
pipenv run python scripts/ledger_backup.py restore --accounts $vault $check
```

- 分户模式在同一个只读事务中导出账户、别名、券商、流水、来源编号、原始行号、批次和撤销时间。不含登录口令、旧手工账本、观察列表或交易状态。工具使用 scrypt 派生密钥和 AES-256-GCM 加密，分户格式与旧账本格式分开验证。
- 恢复时先验证口令与密文完整性，再建临时库，核对原始行、外键、批次完整性并逐户重算。已有目标或同名 SQLite 辅助文件会阻止恢复。使用新文件名重试，保留原文件。
- **恢复结果是明文 SQLite**。工具不会改动原库或切换工作台。用独立测试实例打开恢复副本，按备份时点核对账户顺序、余额、版本和最近批次，再用 `GET /api/v1/accounts?symbol=GOOGL` 等查询抽查来源和撤销记录。演练仅使用合成样本。

## 真实持仓复盘卡

在“真实持仓”点击“复盘”，或进入“研究 → 真实持仓复盘卡”。每个标的按截至所选日期的有效流水重算，清仓后仍可复盘，重新买入后按同一标的累计。撤销后不再有效的流水不参与计算。复盘日可补录，保存时间另按 UTC 记录。这里按业务日期查询，不能据此证明当时已掌握补录内容。

`POST /api/v1/decision-cards` 遵循本地写操作要求。提交 `symbol`、复盘日 `day`、账本版本 `revision`、截至该日上一版编号 `previous_id`（首次为 0）和 `fields`，其中 `reason` 必填。服务端验证真实流水并保存数量、成本、累计已实现盈亏及判断到 `manual_reviews`。每次新增一版，冲突返回 409。复盘不修改交易流水，不进入飞书日报或策略计算。

收盘估值取分析日及此前 14 天内最近有效日线。仅对有对应财务资料且收盘日不早于 2026-12-11 的真实标的，用 2026 年第三季度财务快照计算调整后市盈率和隐含利润增速。旧示例的仓位、策略成本和投资判断不会带入复盘卡。
