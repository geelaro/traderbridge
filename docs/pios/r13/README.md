# 离线核对持仓与成交

此工具读取指定的本地 JSON 文件，也可只读对照已有的分户账本。它在独立的 `.recon.db` 文件里保存期初、核对通过的快照和成交修订，以及尝试记录。不读取交易账户、不改手工账本、不发消息，也不参与价格有效性判断。暂存文件是明文 SQLite，请只用脱敏数据，保存在私有目录。

## 复现一笔成交的修订

从项目根目录运行，先按[原生模块说明](../../../native/README.md)安装 pios_core 0.11.0。用新文件名创建期初，已有文件不会被覆盖。以下 315360000 秒仅为复现固定日期的合成样本而设。核对其他文件时，应按来源实际时效设置允许的最大秒数。

```sh
pipenv run python scripts/reconcile.py init sample.recon.db docs/pios/r13/opening.json
pipenv run python scripts/reconcile.py check sample.recon.db docs/pios/r13/batch.json --max-age 315360000
pipenv run python scripts/reconcile.py check sample.recon.db docs/pios/r13/correction.json --max-age 315360000
pipenv run python scripts/reconcile.py status sample.recon.db
pipenv run python scripts/reconcile.py verify sample.recon.db
```

合成账户 sample-A 期初持有 10 股 GOOGL。首批买入 2 股，持仓应为 12 股。第二批重复提供原成交，并将同一编号的数量修订为 3 股，期末应为 13 股。第二次核对返回 `accepted=1`、`duplicates=1`。复核结果为 2 个成功批次、2 条成交版本、当前位置 `batch-2`。

## 中断后按顺序续接

使用上面的合成期初，按同步顺序列出本地文件。若不确定上次运行保存到了哪里，可以重跑同一条命令。

```sh
pipenv run python scripts/reconcile.py resume sample.recon.db docs/pios/r13/batch.json docs/pios/r13/correction.json --max-age 315360000
pipenv run python scripts/reconcile.py status sample.recon.db --history
```

- 从期初运行会保存两批。若首批已成功，命令先核对原件与回执，再跳过首批并保存第二批。两批都已成功时返回 `skipped=2`、`saved=0`，不新增尝试。已保存原件仅核实历史，不刷新数据时点。新批次仍须满足时效。
- 每批独立提交。持仓差异返回退出码 1 和差异明细。缺批、同游标内容冲突、缺少旧回执、文件错误或核对进度变化返回退出码 2。两种情况都停止读取后续文件，已成功批次保留。用 `status --history` 查看成功位置。读取失败只记录异常类型与上次成功位置，审计中不保存异常正文或路径。已保存原件的内容冲突仍为只读核验，保留命令退出码和错误提示。
- 样例有效期仅用于复现。正式演练按数据时效设置，过期时获取新快照。此命令仅操作独立暂存库，不接入券商或交易账本。

## 读取失败后的恢复

`check` 与 `resume` 可加 `--retries 2`。默认 0，最多 3 次额外读取，每一批独立计数，延迟依次为 1、2、4 秒。仅当读取抛出超时或连接异常时重试。该参数不为阻塞中的读取设置超时。每次重读前和读取完成后复查权限，保存前重新检查授权、数据时点及同步位置。等待时不持有 SQLite 事务。

1. 遇到中断，先用 `status --history` 核对最近尝试、成功位置和快照时间。读取失败也可能发生在核验已保存文件时，不能仅凭最后一次失败断定前一批未提交。
2. 若保存结果不明，先执行 `receipt` 核实原文件。已确认的批次用 `resume` 跳过。原件冲突、回执缺失、撤权、批次不完整、过期或持仓差异均停止自动重试。若进度已变化，重新读取状态。
3. 中断期间可在分户账本手工登记，保留稳定流水编号。恢复后用 `compare` 核对手工账本，按 `verify` 返回的批次与修订数确认重跑结果。恢复命令仅写独立核对库。
4. 简报任务重启时先查[投递记录](../../local_api.md#重启后查询简报投递记录)。生成版本不代表已送达。旧回执未知时禁止重发或用新版覆盖，核实未送达后方可重新预约。

[本机验收记录](../pios-progress.md#r13b-local) · [跨进程演练及读取重试测试](../../../tests/test_reconcile_cli.py)

## 文件格式与边界

- [期初](opening.json)和[核对批次](batch.json)均需提供来源、脱敏账户代号、三位大写币种、完整持仓和 UTC 秒时间戳。来源、账户、币种在一个库内固定。标的按原文精确匹配。余额为零的标的可省略。
- 首批 `previous` 为空串，后续等于上次成功批次的 `cursor`。新位置必须唯一，`as_of` 严格递增且不能晚于当前时间。仅提交 `complete=true` 的完整批次。成交时间须晚于期初且不晚于快照，允许重复提供历史成交。
- [修订](correction.json)沿用成交编号，版本从 1 连续增加。同版本内容冲突或缺少中间版本时拒绝整批。每笔成交仅最新版本参与数量回放。价格、费用和数量用十进制字符串表示，最多六位小数。只支持单币种买卖和非负期末持仓，不处理卖空、拆股或撤销。工具检查持仓数量及成交版本一致性，不核算现金余额，也不证明文件来源真实或交易完整。
- `check` 返回码 0 表示匹配，1 表示数量差异，2 表示文件、进度或校验错误。差异项 `gaps` 依次为标的、回放数量、快照数量。失败不推进进度。中断后先用 [receipt 查询文件回执](#确认中断前的保存结果)，避免重复提交成功批次。
- `status` 无需原生扩展。尚未有成功批次时，`as_of` 和 `last_success_utc` 为空。`verify` 逐批检查历史数量、修订重复和成功记录计数，按各批当时时点回放，不重新判断今天的行情时效。两条查询都以只读方式打开暂存库。

## 确认中断前的保存结果

当 `check` 进程退出、终端断开或结果丢失时，保留原始批次文件，执行以下只读命令。即使后续已有其他成功批次，也能按文件中的 `cursor` 确认之前的记录。

```sh
pipenv run python scripts/reconcile.py receipt sample.recon.db docs/pios/r13/correction.json
```

| 返回码 | 结果 | 下一步 |
|---|---|---|
| 0 | `confirmed` | 已保存。样例第二批返回新增 1 条、重复 1 条和本地成功 UTC 时间，无需重交 |
| 1 | `not_found` | 查询时未找到成功批次。确认没有仍在执行的进程，用 `status --history` 核实游标、失败记录和文件时效后决定是否重试 |
| 1 | `conflict` | 同一游标的内容与回执不一致。保留原件，检查修订、重复行和存档，不覆盖历史 |
| 2 | 无法确认 | 核实错误提示。旧批次缺少回执时人工核对，历史复核失败时暂停追加 |

文件回执与批次、成功记录在同一事务中保存。旧库在首次成功追加时增加可空的 `pages.receipt` 字段。原有批次没有保存被去重的原始行，无法补造回执。查询不改库、不新增尝试、不重新判断快照是否过期。

回执用 SHA-256 比较解析后的批次和保存的成交结果。JSON 空白和对象键顺序不影响确认，数组顺序、重复行和十进制字符串的原文必须一致。回执仅确认本地保存，不证明来源真实性、当前行情有效性或外部投递状态。

`check` 在读取新文件前按顺序复核所有成功批次。读取期间若其他连接提交了修改，本次核对会停止，即使游标没有改变。先查询回执及 `status`，再决定是否重试。完整回放耗时随批次数和累计成交版本数增长。

## 对照一个手工分户

`compare` 先复核暂存库每个成功批次，再以只读方式打开指定的分户账本。以下示例假设已有别名为 `test-A` 的测试分户。别名区分大小写，应由本人确认与来源账户对应。命令不会创建、导入或修订分户流水。

```sh
pipenv run python scripts/reconcile.py compare sample.recon.db sample.pios.db --alias test-A --timezone America/New_York
```

[合成账本样例](ledger.csv)包含 10 股期初和 3 股买入。用 `pipenv run pytest tests/test_reconcile_cli.py -k documented_snapshots` 可在临时目录复现，勿将样例导入真实账本。首批与账本相差 1 股，返回码为 1。第二批把买入修订为 3 股，返回码为 0。

| 输出字段 | 含义 |
| --- | --- |
| `cursor`、`since`、`as_of` | 上次成功位置、期初与截止时点，UTC 秒。最近一次失败时另给出警告 |
| `opening_gaps`、`closing_gaps` | 期初和期末的数量差异，依次列出标的、来源值、账本值 |
| `fill_gaps` | 按成交编号与账本 external_id 精确匹配。source 或 ledger 为空表示该侧缺记录，fields 列出两侧不同的字段，source_version 指向来源最新修订 |
| `excluded_currency_rows` | 截止日及以前排除的其他币种有效流水数 |
| `matched` | 上次成功批次按日期比较的三类差异均为空。它不能证明来源完整、账户映射正确或数据仍然有效 |

账本的成交日只精确到日期。用 `--timezone` 指定账本采用的 IANA 时区，按期初后一秒到截止秒对应的自然日比较。第一天以前的有效流水和第一天的期初登记构成期初持仓。买卖覆盖首尾两日，忽略已撤销记录及截止日之后的流水。若来源仅覆盖部分自然日，`warnings` 会提示人工核实边界日，不能据此自动补单。

工具按项目资产目录识别 USD 和 CNY，比较标的、日期、买卖方向、数量、价格和费用。区间内拆股、首日后新增期初、未知币种或来源币种不一致会停止比较。返回码 2 表示未完成核对。差异报告可能含账户别名、交易细节，请在本机妥善保管。

## 追查历史批次差异

先用 `status --history` 查询可用的批次编号。返回的 `checkpoints` 按成功顺序列出编号、快照时点和重复行数，`attempts` 列出已记录的尝试、起始位置和 UTC 时间。失败尝试不会产生新的批次编号。此查询不加载原生扩展，不输出成交与持仓明细。

默认的 `compare` 只展示最近成功批次。加 `--cursor` 可指定一个已成功的批次，加 `--history` 可按保存顺序检查全部成功批次，两项互斥。两种方式都先完整复核暂存库。找不到指定批次或复核失败时返回 2，不改用最新批次。

```sh
pipenv run python scripts/reconcile.py status sample.recon.db --history
pipenv run python scripts/reconcile.py compare sample.recon.db sample.pios.db --alias test-A --timezone America/New_York --cursor batch-1
pipenv run python scripts/reconcile.py compare sample.recon.db sample.pios.db --alias test-A --timezone America/New_York --history
```

每个批次只使用当时已收到的来源成交和修订。对照侧默认使用一次读取的**当前分户账本**，按该批截止日筛选仍有效的流水。历史结果也会受后来补录、撤销以及日内时差影响，不能据此断言当时的账本存在错误。

用上述合成样例完成两批核对后，`--history` 显示以下结果。

- `first_mismatch` 为 `batch-1`。首批来源 12 股，账本 13 股。所有批次都一致时该字段为 null。
- `latest_matched` 为 true。第二批修订后两边一致。全历史的 `matched` 仍为 false，返回码为 1，因为曾有差异。查看当前是否一致可运行不带历史参数的 `compare`。
- `fill_history` 按成交编号列出连续出现差异的区间。样例中 `fill-1` 的 `first`、`last` 均为 `batch-1`，`absent_from` 为 `batch-2`。如果差异持续到最新批次，`absent_from` 为 null。相同编号再次出现差异时另起一段。
- `batches` 包含每一批的完整对比结果。单纯的期初或期末持仓差异也会影响 `first_mismatch`，但不会凭空生成成交编号。

## 按时间还原手工账本

`compare --ledger-at` 决定用哪一版分户流水。可单独使用，也可配合 `--cursor` 或 `--history`。每批报告的 `ledger_at` 标明所选模式，`ledger_cutoff` 为 UTC Unix 秒，默认模式为 null。

| 想核实的问题 | 模式 | 采用的流水 |
|---|---|---|
| 今天修订完账本后还有差异吗？ | `current`（默认） | 当前有效的流水 |
| 来源生成快照时，账本中登记了哪些成交？ | `snapshot` | 在该批 `as_of` 时已录入且未撤销的流水 |
| 本地成功核对该文件时，账本中登记了哪些成交？ | `recorded` | 在该批成功记录 `recorded_at` 时已录入且未撤销的流水，跳过失败尝试 |

例如，先在临时分户导入样例 CSV，再依次执行两次 `check`，可用以下命令检查两次成功时的账本。

```sh
pipenv run python scripts/reconcile.py compare sample.recon.db sample.pios.db --alias test-A --timezone America/New_York --history --ledger-at recorded
```

若本地建账晚于样例中的快照时间，`snapshot` 会提示分户尚未登记。历史模式遇到账户不存在于指定时点、登记和撤销时间异常或所需时间记录无效时返回 2。可用 `--cursor` 单独检查建账后的批次。

两个历史模式都按 SQLite 保存的 UTC 秒末状态还原。截止秒录入的流水计入，截止秒撤销的流水排除，同一秒内的操作先后无法确定。还原依赖本机时钟和保存的登记、撤销记录，不能证明某一事务在当时已经提交。成交日期范围始终由来源快照及 `--timezone` 决定。即使隔天才导入对账单，也不会把次日成交算入上一日。

### 本地文件读取授权演练

对明确指定的本地 JSON 文件，`check` 和 `resume` 可附加 `--grant /path/to/grant.json`。下面是与合成样本匹配的示例，实际使用前按获准时限填写 Unix 秒。

```json
{"source":"synthetic","account":"sample-A","currency":"USD","access":"read_only","enabled":true,"expires_at":1800000000}
```

每次读取、重试和保存前重新检查。删除文件、关闭 enabled、到期、账户或币种不符都会停止后续读取，保留此前成功批次。该开关仅约束带参数的本地演练，不替代券商权限。省略参数仍可手工指定文件。不要在授权文件中填写令牌、密码或真实账号。
