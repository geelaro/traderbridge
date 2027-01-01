# 从 ChatGPT 单向归档每日简报

ChatGPT 生成，小橘负责导出。原聊天、Page 和研究看板沿用原流程。这里仅提供接收器，不创建数据仓库、导出任务、交易信号、订单或飞书投递。不要把私聊地址、真实正文、配置、回执或密钥放进源码仓库。使用独立私有数据仓库，并限制写权限给可信导出器。

## 两级独立授权

完整原文已有可信消息身份和抓取证据、但缺资料截止时间等研究证据时，按[原文归档协议 archive-1](briefing-archive.md)单独导出。只有 owner 打开 allow_archive 才会读取 archive/。allow_import 只授权下文的严格 v1。设置页分别勾选「保存待核原文」和「导入符合严格规则的研究版」。旧配置的权限沿用，未声明的原文权限默认关闭。

## 导出契约 v1

UTF-8 JSON（无 BOM）。每个新加坡业务日一个目录，如 `briefings/2025-01-02/`。每次在同一提交追加新文件及新清单，保留全部旧文件。晨报文件名 `0800-v1.json`，午报 `1400-v1.json`，修订依次 v2、v3。单文件最大 2,000,000 字节。以下为字段模板，占位符须由导出器填入实际值。可运行的合成样例见 [export 和 publish](../../tests/web/test_briefing_sync.py)。

```json
{
  "schema_version":"1", "day":"2025-01-02", "slot":"14:00",
  "source":"https://chatgpt.com/c/synthetic",
  "source_id":"20250102-pm", "message_id":"synthetic-pm-1", "source_version":1,
  "event_at":"2025-01-02T13:40:00+08:00",
  "published_at":"2025-01-02T14:03:00+08:00",
  "acquired_at":"2025-01-02T14:06:00+08:00",
  "complete":true, "original_bytes":1234,
  "content":"完整 Markdown 原文及可读链接 https://example.org",
  "content_sha256":"<规范正文摘要>",
  "baseline_source_id":"20250102-am", "baseline_source_version":1,
  "baseline_sha256":"<晨报规范正文摘要>"
}
```

- 每个日期、时段一个全局唯一且跨修订稳定的 source_id。message_id 为原消息标识。两者限 1–128 个 ASCII 字母、数字、点、下划线、冒号或连字符。source 只接受本机白名单中的 ChatGPT /c/ 或 /share/ 完整链接，无需公开分享。晨报用 08:00 并省略三个 baseline 字段。午报必须带晨报身份及源版本，建议同时带摘要。
- 三个带时区的 ISO 时间依次为资料截止、原发布、实际取得，必须依次不减且不能晚于当前时间。day 由导出方提供新加坡业务日期。不得拿排程时间代替。PIOS 独立记录本机 imported_at。即使晨报晚到，也不改时间。
- 导出器须从完整原消息取得原始 UTF-8 字节长度，确认抓取结束后才能声明 complete。正文须保留可读 HTTP(S) 来源。摘要使用 analysis.briefing_delta.content_digest，移除开头一个 BOM，CRLF 和 CR 转 LF，strip 后 UTF-8 SHA-256 小写十六进制。摘要和长度不能证明导出器诚实，无法核实完整性或时间时发布 not_acquired。
- 每日从 manifest-v1.json 开始连续追加快照，两个时段分别填 not_generated、not_acquired 或按源版本从 1 排列的**整个 JSON 文件原始字节** SHA-256 数组。新清单只能在既有数组末尾追加。示例为午报先到，晨报到达时追加 manifest-v2.json 并保留午报数组。

```json
{"schema_version":"1","day":"2025-01-02","08:00":"not_acquired","14:00":["<1400-v1.json 的 64 位小写摘要>"]}
```

## 本机配置与运行

### Windows 工作台

从本机以所有者登录，打开「系统设置 → 简报同步」。使用页面管理时，请勿同时指定外部同步配置路径。测试连接会检查私有仓库名称、数字 ID 和目录树，统计正式目录中的晨报及午报版本文件，不计清单。连接成功仍需通过同步核对正文、来源和基线。

- 读取仓库信息返回 HTTP 404 时，核对仓库名称及令牌获准访问的仓库范围。目录读取失败时检查 Contents 只读权限。遇到请求限额时稍后重试。
- 手动同步与自动同步共用接收器。自动任务首次检查未能确认到期简报时，依次等待 5 分钟、15 分钟后重试。等待期间可以手动同步，实际同步期间仍互斥。
- 只有清单且两期均为 `not_acquired` 时，工作台显示等待发布。源端核验后须追加正式版本及下一份清单。验收时还应在隔离库核对首次入库、午报引用的晨报版本及重复同步不新增记录。

### 文件配置与命令行

仓库根目录执行 `pipenv install`。接收器使用 `requests` 读取 GitHub，进程内 FastAPI 客户端使用 `httpx2`。在源码目录外创建仅本人可读写的配置。先用空的临时目录和合成数据，数据库父目录须存在。Windows 路径可用 C:/Private/ 下的绝对路径。

```json
{
  "directory":"/home/me/private/inbox",
  "database":"/home/me/private/test.db",
  "allowed_sources":["https://chatgpt.com/c/synthetic"],
  "allow_archive":false,
  "allow_import":false
}
```

directory 指向 briefings 的父目录。接 GitHub 时删除 directory，改填 `"repository":"OWNER/REPO","repository_id":123456`，使用实际仓库数字 ID。通过系统凭据管理器注入 BRIEFING_GITHUB_TOKEN，限定该仓库 Contents 只读、Metadata 只读。客户端只发 GET，检查私有属性、名称、ID，拒绝重定向、截断文件树和符号链接，按树中 blob SHA 读取。凭据实际授权范围需在 GitHub 核对。每轮全量扫描，受 API 请求额度限制。

使用本机工作台已有 owner 校验文件或 TRADERBRIDGE_OWNER_PASSWORD，另通过安全环境注入 BRIEFING_OWNER_PASSWORD 供 CLI 登录。未设置工作台认证时拒绝同步。仅进程内挂载同步路由，不启动 HTTP 服务。先 dry-run，核对目标后由 owner 将 allow_import 改为 true，再显式 --apply。改回 false 或撤去开关即可阻止后续确认，已经提交的记录保留。

Linux

```bash
pipenv run python -m briefing_sync /home/me/private/sync.json
pipenv run python -m briefing_sync /home/me/private/sync.json --apply
```

Windows PowerShell

```powershell
pipenv run python -m briefing_sync C:/Private/sync.json
pipenv run python -m briefing_sync C:/Private/sync.json --apply
```

空库 dry-run 示例（不会模拟写入，午报须等真实映射）

```text
briefings/2025-01-02/0800-v1.json pending_import PIOS 1 baseline -
briefings/2025-01-02/1400-v1.json pending_baseline PIOS - baseline -
```

## 核对与恢复

按日期、晨报优先、数值版本顺序处理。退出码 0 表示本轮无异常，1 有缺失、待核对或错误，2 表示运行中断。pending_prior 等待上一版本，missing_version 须补齐原文件，source_conflict 须核对源身份、文件与既存基线，不要覆盖旧文件。pending_baseline 等指定晨报，绝不替换为其他版本。必要时在工作台人工核对后按原有手工规则保存缺基线版本，之后自动同步不会改写这份记录。

同库 briefing_sources 保存源端元数据与 PIOS 版本，和 research_briefings 在同一事务确认。重复正文复用已有版本，基线不同则拒绝。手工导入继续按获取时间选择晨报。独立的数据库同名后缀 .sync.sqlite 文件保存不可变文件指纹 pins 和每个路径最近一次结果 results。指纹用于检测改写，不代表已完成。断网、关机、进程退出或结果不明后重跑同一命令，先回读正文与基线再决定是否确认。保留两份数据库并一起备份。工作台使用同一 TRADERBRIDGE_DB 时可在 /research/briefings 按日期和版本查看原文。验收时仅使用隔离库。

[现有 PIOS 后端内置同步](../../deploy/briefing-sync/README.md)默认关闭，支持启动补录、定时拉取和撤销授权，无需安装外部计划任务。定时触发不代表到期简报已归档。

## 待核区与正式导出的边界

资料不足时，导出器可在私有仓库的 pending/YYYY-MM-DD/ 下保留待核材料。严格研究导入仅消费 briefings/ 下的清单和对应版本。GitHub 递归目录树可包含待核文件名，但不会请求其 blob。正式目录只有清单且两期均为 not_acquired 时，dry-run 输出两行 not_acquired，退出码 1 表示待核。重复运行不写研究库和回执。不要把原始待核文件移入正式目录。

生成端应在形成简报时同步保留以下证据，缺失时维持待核状态。

1. 明确写下实际资料截止时间 event_at（含时区），原发布时点 published_at 及取得时点 acquired_at 各自独立。禁止以聊天出稿时间或计划时间倒填截止时间。
2. 保存原消息身份、稳定期次 ID、源版本与完整 Markdown，来源须有可点击的原始 URL。只有内部引用标记时无法证明链接完整。以原消息核实字节数和抓取完成状态，再计算规范摘要。
3. 午报生成时记录实际使用的晨报 source_id、source_version 和规范摘要，分别导出为 baseline_source_id、baseline_source_version、baseline_sha256。新导出三者一并提供，接收端仍兼容 v1 省略摘要。不得以当天最新晨报猜测。

待证据齐全后，追加正式版本和下一份清单，保留旧清单。该契约不自动变更云端生成任务或本机调度。
