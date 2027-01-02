# VIX 与 SPY 独立时点档案

## 边界

仅留存公开行情的本机接收证据。结果为 LOCAL_RECEIPT_ONLY，发布时刻未知时保留空值，行情终值状态为 UNVERIFIED。没有将该档案接入冻结回测、生产缓存、账户、交易、通知或计划任务。禁止用本次采集时间反推历史发布，禁止将该结果升级为 L2 或前瞻策略验收。SPY 分红、公司行动及其原始版本仍须独立核实。

## Windows 项目根目录操作

项目 Pipenv 需安装 pios_core 0.28.2、0.29.0、0.30.0 或 0.31.0（API 1）。首次部署依项目原有 Rust 工具链运行 `pipenv run install-core`，用 `pipenv run check-core` 确认 pit_select。旧版 0.28.1 可继续用于原有 R18 路径，不能运行 PIT 选择。

```powershell
pipenv run python -m scripts.pit_archive collect --retry
pipenv run python -m scripts.pit_archive verify
pipenv run python -m scripts.pit_archive report 2026-12-29 2026-12-30 --as-of 2026-12-31T13:00:00Z
pipenv run python -m scripts.pit_archive backup
pipenv run python -m scripts.pit_archive rescue
```

- collect 只请求最近已收盘的 XNYS 交易日。Cboe 只接受官方 VIX 历史 CSV 和一次同路径 cdn-api 官方跳转。Yahoo Chart 只取 SPY 日线的 quote 开收盘价，事件随原始响应保留。没有使用 adjclose。拆股处理会改变价格时拒收。输入价格以十进制字符串留存，拆股检查调用项目共享函数。
- 手动单实例运行。可在当日官方播发结束后、晚间及次日开盘前分别执行，结合实际节假日、早收盘及服务条款安排。可选 --retry 在截止前留有一分钟时对网络错误或旧行情再试一次。HTTP 限流、异常格式需人工排查。非零退出表示采集失败、迟到或完整性故障，查看 report 的 attempts。没有后台常驻进程。
- report 包含起止日，按完整 XNYS 日历输出。as-of 必须带时区。Rust 按 UTC 微秒校验收盘后发起、接收、校验、落盘的顺序，落盘必须早于下一常规开盘且不晚于查询截点。每个标的取最后合格版本。同一微秒按事件顺序。TIMELY 仅代表收件合时，EARLY、LATE、MISSING、PENDING 不补值。adjacent_complete 要求查询范围内相邻两天双标的均合格。日历库版本变化需复核。
- output/pit 保存原始响应与验证事件的 SHA-256 内容对象及串联回执。事件落盘刷新后读取 committed_at。相同价格保留请求事件，变化时链接前版。回执独占创建，破损或并发冲突须停止检查。保留首次接收时间，使用前确保系统 UTC 校时可靠。哈希链本身不能证明外部时间或阻止有权限的人整体重写。
- 每次运行后独立留存 head。用 `verify --head <摘要>` 检查活动档案，防止无声截尾。backup 仅复制回执引用的文件至 output/pit-backups/摘要，并从副本重放逐项比对。用 `verify --backup <摘要>` 独立检查指定备份。恢复时先停采、保留损坏目录，在空目录还原已校验副本，再按外部记录的 head 检查。单机副本不能替代异地容灾。异常中断后未形成回执的孤立对象不参与回放。
- rescue 仅以 SQLite 只读事务查询项目根目录 trading_data.db 的 SPY、^VIX 日线与每日市场归档的限定 VIX 字段，以及 trading_data.db.vix.db 的 observations。检查链接、源文件和 WAL 的大小及修改时间。输出 output/pit-history/摘要/market.json。归档旁证单列，永不写入前瞻档案。无权重、成本、样本或门槛变动。

## 本机证据记录 · 2026-12-31

- 2021-12-20 至 2026-12-28，双标的各 1,260 天价格。独立 VIX 合时 1 天，连续有效对 0。12 月 14、15、18、21、22 日提供额外旁证，28 日重合。16、17、23、24 日归档沿用前日行情。11 月 27、30 日、12 月 1、2 日缓存和档案价格不同，保留冲突。核验 c-final、frozen、market、review/final、review/strict-final、snapshot 六份已有 L1 快照内容摘要，目标窗口内观察时间均只有 2026-12-29T12:42:15.203163+00:00。
- 历史抢救文件 SHA-256 为 `7de44724de27c3c68cedf1160cd41a0bb941da04177843bdb3f96822f9ef4c77`。仅核查明确的项目行情资料，未扫描个人备份或读取交易日志正文。
- 12 月 30 日双标的在 31 日美东开盘前取得。7 条请求含最初网络错误、307、成功响应及重复观察。原始备份 head 为 `51d5a8f160a03f19fed2f050132726ba9b16a388739416158c2b1674e24c13ce`。12 月 29 日缺失，未形成连续日对。该样本位于冻结窗口之外，未用于历史补齐。长期连续性、来源终值和策略表现仍未验证。
