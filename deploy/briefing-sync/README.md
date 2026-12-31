# PIOS 本机简报计划

独立调用一次 `python -m briefing_sync ... --scheduled`。不依赖工作台常驻，不通过交易进程。默认不安装、不启用、不开写。接收端只读私有 GitHub，使用与工作台相同的本机 owner 校验。先按[接收协议](../../docs/pios/briefing-sync.md)准备开发依赖、实际私有仓库名称及数字 ID、允许的来源和**隔离库**配置。不得把配置或凭据放入代码目录。

在 sync.json 顶层加入以下字段（已有 allow_import 只保留一份）。初次手工预检设 schedule_enabled 为 true，操作系统任务仍未启用。

```json
{
  "pull_times": ["09:00", "15:00"],
  "schedule_enabled": true,
  "schedule_verified": false,
  "allow_import": false
}
```

pull_times 使用新加坡时间，每天两个递增 HH:MM。Windows 安装时写入 +08:00，改时间后重新安装。Linux 还须同步修改两个 OnCalendar 并重新加载定时器。建议在云端导出后预留 30 分钟。每日 09:00 起核对当日晨报，15:00 起核对两期，09:00 前核对前一天两期。每次仍会扫描历史补录。

## Windows 任务计划程序

用本机 owner 登录，在仓库根目录运行 **Windows PowerShell 5.1**。无需管理员。请先审阅 task.ps1。确保本机允许执行该脚本，不要关闭执行策略。

```powershell
pipenv install --dev
$py = (pipenv --py | Select-Object -Last 1).Trim()
$task = (Resolve-Path .\deploy\briefing-sync\task.ps1).Path
& $task Secrets
# 将本人配置放入 $env:LOCALAPPDATA\TraderBridge-BriefingSync\sync.json
& $task Run -Python $py
& $task Install -Python $py
& $task Status
```

Secrets 隐藏输入，依次输入现有本机 owner 口令、仅限该私有数据仓库的 GitHub Contents 与 Metadata 只读凭据。使用 Windows 当前用户 DPAPI 加密保存在上述私有目录，限制该目录及代码目录写权限。仅在运行进程内解密，不写入任务参数。工作台本身须已有可用的 owner 校验文件或独立的工作台认证配置。避免使用其他账户执行。

Install 注册为禁用，默认仅预检。可用 `& $task Enable` 启用纯预检。确认隔离预检来源、路径、基线和测试结果后，由 owner 明确将 schedule_verified 和 allow_import 改为 true。前者是手工验收声明，不能代替 owner 鉴权。先在隔离库运行以下命令，核对原文和版本，再选择是否为目标库单独复验授权。

```powershell
& $task Disable
& $task Run -Python $py -Apply
& $task Run -Python $py -Apply
# 两次结果均核对无误，且已批准定时写入后才继续
& $task Remove
& $task Install -Python $py -Apply
& $task Enable
& $task Status
```

Status 查看下次运行、上次返回码及 last.log 尾部。只有用户登录时可运行，开机登录和错过触发时间后补拉。停用时先将 schedule_enabled、allow_import 改为 false，再执行 Disable，需要删除时执行 Remove 并确认。移除任务不会删除本机凭据或数据。

## Linux systemd 用户定时器

使用支持 LoadCredential 的 systemd。模板假定仓库位于 ~/traderbridge，虚拟环境为 .venv。路径不同时修改 service 副本。以本人用户在仓库根目录执行 Bash。凭据文件只允许本人读取，优先放在加密磁盘。

```bash
PIPENV_VENV_IN_PROJECT=1 pipenv install --dev
umask 077
dir="$HOME/.config/briefing-sync"
units="$HOME/.config/systemd/user"
mkdir -p "$dir" "$units"
chmod 700 "$dir"
# 将已核对的配置保存为 "$dir/sync.json"
for key in owner github; do
  read -rsp "$key: " value && printf '%s' "$value" > "$dir/$key"
  unset value
  echo
done
cp deploy/briefing-sync/briefing-sync.{service,timer} "$units/"
systemctl --user daemon-reload
systemctl --user start briefing-sync.service
journalctl --user -u briefing-sync.service -n 20
systemctl --user list-timers --all briefing-sync.timer
```

上述步骤仅手动预检。隔离验收后显式设置两项写入授权，使用 `systemctl --user edit --full briefing-sync.service` 在 ExecStart 末尾追加 `--apply`。手动 start 两次并核对日志及归档版本。批准后再启用定时器。

```bash
systemctl --user enable --now briefing-sync.timer
systemctl --user status briefing-sync.timer
```

停用时先撤销配置中的开关，然后执行

```bash
systemctl --user disable --now briefing-sync.timer
systemctl --user stop briefing-sync.service
```

用户管理器启动两分钟后补拉，Persistent 负责补错过的日历触发。未开启 linger 时通常需登录。启用定时器可能立即补拉。

## 判断是否成功

- 操作系统和同库 .schedule.lock 互斥锁防重叠。锁文件允许保留，进程退出后释放锁。预检不写研究库与同步回执，可能创建锁文件。
- preflight_only 仅表示预检。只有写入模式逐期回读映射、摘要和基线成功才报告 due_verified。due_verified_other_issues 表示到期版本已核对，但还有其他异常或未获取期次，退出码仍为 1。未到午报时间时，午报若已标记 not_acquired 也会出现此状态。
- 无当日清单、未到稿、缺少精确基线或网络故障时，写入模式按需等待 5 分钟、再等 15 分钟，最多三次。到期仍缺报会报告 due_unconfirmed。缺权限、撤销或更改配置后停止，已提交的记录保留。每次确认前重新检查配置。退出码 0 表示本轮无异常，1 需要核对，2 为运行失败或被阻止。超过 50 分钟由系统停止，下一轮重新核对。关机、离线和缺元数据时无法保证准时入库。
