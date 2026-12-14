# TraderBridge 的 Codex UI 技能

从本仓库启动 Codex，输入 `$` 选择技能。已打开的会话若未刷新技能列表，可重新打开项目。以下目录随项目提供，保留上游许可证。

| 调用 | 上游版本 | 依赖 |
| --- | --- | --- |
| `$ui-ux-pro-max` | [nextlevelbuilder](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill/tree/dc798091282c826f85948d65968ac75492e62b9d/.claude/skills/ui-ux-pro-max) | Python 3.10+，搜索使用随附的本地数据 |
| `$frontend-design` | [Anthropic](https://github.com/anthropics/skills/tree/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/frontend-design) | 纯 Markdown 指南 |
| `$taste-skill` | [Leonxlnx](https://github.com/Leonxlnx/taste-skill/tree/952435f63acece7d2fcb4b4d3c1786c1c43603e0/skills/taste-skill) | Node.js 22+、Chrome、Edge 或 Chromium，视频工具可选用 FFmpeg |
| `$impeccable` | [pbakaus](https://github.com/pbakaus/impeccable/tree/f62fb69834780a3794a15656a1121ed51e915c05/.agents/skills/impeccable) | 使用上游 Codex 启动器，首次运行需联网下载校验引擎 0.1.42，并写入用户缓存 |

Taste 的上游名称为 `design-taste-frontend`。本项目将入口名称与目录统一为 `taste-skill`，移除了仅适用于 Claude 的 Stop 钩子，保留验收脚本。UI UX Pro Max 使用上游完整自包含目录。请勿将本地浏览器配置和引擎缓存提交到仓库。

在仓库根目录可运行以下检查。Windows 使用 Impeccable 同目录的 `impeccable.cmd`。默认缓存不可写时，可将 `IMPECCABLE_HOME` 设为用户可写的缓存目录。

```sh
python .agents/skills/ui-ux-pro-max/scripts/search.py "financial charts" --domain chart -n 1
node --check .agents/skills/taste-skill/scripts/shoot.mjs
.agents/skills/impeccable/scripts/impeccable engine-probe
```

Codex App Server 的 `skills/list` 应返回以上四个入口，作用域为 `repo`，启用状态为 `true`。
