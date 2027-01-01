# 在现有 PIOS 后端启用每日简报

日常只需运行原工作台后端。FastAPI 启动时自动核对最近到期的晨午报并补录历史，之后按新加坡时间 09:00 和 15:00 检查。无需安装 Windows 任务、Linux timer 或另一个服务。电脑关机、休眠或后端停止期间不会准时拉取，恢复运行后核对。浏览器可以关闭。

Windows 可从现有「系统设置 → 简报同步」选择授权范围，无需另设配置文件。原文归档和研究版分别授权，任一项可单独撤销。详见[归档协议及迁移](../../docs/pios/briefing-archive.md)。下面步骤适用于外部文件配置，不能同时使用两种配置方式。

## 一次性配置

1. 使用同一工作台环境执行 `pipenv install` 更新运行依赖。按[接收协议](../../docs/pios/briefing-sync.md)在源码目录外准备仅本人可读写的 sync.json，明确 database 绝对路径、allowed_sources、repository 和 repository_id。先在隔离环境验收。后端只接受与该实例当前研究库路径完全相同的 database，不能单独更改账本路径来适配同步。
2. 在本机受保护的启动环境中提供 BRIEFING_OWNER_PASSWORD 和 BRIEFING_GITHUB_TOKEN。前者须通过工作台已有 owner 校验，后者限定到独立私有数据仓库，Contents、Metadata 只读。也可由服务管理器使用 CREDENTIALS_DIRECTORY 下的两个同名文件提供。接收器只读取，不改全局环境。不要在命令行、仓库、日志、共享配置中保存明文凭据。实际 token 范围在 GitHub 检查。
3. 先在 sync.json 顶层增加或更新以下字段。未配置时内置同步默认关闭。

```json
{
  "schedule_mode": "backend",
  "pull_times": ["09:00", "15:00"],
  "schedule_enabled": false,
  "schedule_verified": false,
  "allow_archive": false,
  "allow_import": false
}
```

4. 手工预检 `pipenv run python -m briefing_sync C:/Private/sync.json`，Linux 替换为实际路径。核对来源、时间、摘要和基线。空库时研究版午报须等待真实晨报映射。隔离库中只测原文时将 allow_archive 设为 true 并保持 allow_import 为 false，再次预检。测试严格 v1 则须授权 allow_import，执行两次 `pipenv run python -m briefing_sync C:/Private/sync.json --apply`，检查 /research/briefings 原文、版本、基线和重复结果。预检本身不会批准导入。
5. 通过验收且明确批准目标库后，由 owner 将目标配置中的 schedule_enabled、schedule_verified 设为 true，按需启用 allow_import 或 allow_archive（可同时开启）。schedule_verified 是本机验收声明。给原后端启动环境增加唯一的配置路径变量 TRADERBRIDGE_BRIEFING_SYNC_CONFIG，例为 C:/Private/sync.json 或 /home/me/private/sync.json。按原方式重新启动工作台。无需更改交易归档开关。若曾试用旧的外部定时任务，请先停用它，勿同时运行。

## 运行核对与停止

- pull_times 为两个递增的 HH:MM，固定使用新加坡时区。09:00 起核对当日晨报，15:00 起核对当日两期，09:00 前核对前一天两期。每轮扫描历史，启动时重新核对一次。后端每分钟检查本机时间和授权，已处理时段不会每分钟请求远端。多 worker 共用同库独立锁，手工写入和后台同步互斥。
- 缺当日清单、缺报、基线待核或网络故障时，等待 5 分钟、再等 15 分钟，最多三次。只有本机正文、版本映射与基线回读通过才算当期完成。查看后端 briefing_sync 日志的 result 和 next。0 表示本轮无异常，1 为存在待核项（含历史或尚未到期的 not_acquired），2 为运行失败或授权受阻。具体原因可运行手工预检，归档结果以每日简报页面为准。日志不包含原文和凭据。
- 停用时先把 schedule_enabled、allow_import、allow_archive 改为 false，移除上述配置路径变量并重启原后端。每次确认前重新核对授权，已提交的版本保留。关闭后端可中断等待。网络请求有超时，关闭过程中停止后续确认。需要恢复时重新核对配置、授权并重启。
- 只需应急补录时使用普通 CLI。旧的单轮计划兼容参数不属于部署流程，backend 模式会拒绝旧计划调用。
