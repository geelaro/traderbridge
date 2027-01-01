# 待核原文归档契约 archive-1

PIOS 把「完整保存原消息」和「可进入研究」分开判定。归档记录始终为 archived_unverified。它只供每日简报页面阅读，不提供研究证据、历史验证、机会回溯、信号或午报基线。只有独立满足[严格 v1 协议](briefing-sync.md)并经过原有预览、确认和精确基线校验的版本才进入 research_briefings。原文缺证据不阻止归档，缺身份、授权、实际时间或完整性证据则必须留在 pending。

## 从既有抓取导出

1. 可信导出器逐条核对原消息 ID、会话、发布时点、实际取得时点、完整抓取结束状态和原始字节数。只从已证实完整的原始消息提取正文，不能把 pending 的外层 JSON 当成正文，也不能直接改名。保留所有旧文件。无法核实完整性时不发布抓取文件。摘要只能核对传输一致性，无法证明上游真实、完整或只读令牌权限。
2. 独立私有数据仓库按新加坡业务日期追加 `archive/YYYY-MM-DD/0800-capture-v1.json` 或 `1400-capture-v1.json`，同次提交新增当日 `manifest-v1.json`。每个时段的 capture_version 从 1 连续递增，每日清单另行从 1 递增。不要修改 pending/ 或 briefings/。所有 JSON 为 UTF-8 无 BOM，单文件上限 2,000,000 字节。建议为这些文件配置 Git 属性 `archive/**/*.json -text`，避免换行转换破坏文件摘要。
3. 清单为完整快照。schema_version 固定为 archive-1，day 与目录一致，08:00 和 14:00 各自为按 capture_version 排列的**整文件** SHA-256 数组，或 not_acquired（未取得完整原文）、not_generated（未生成）。午报先到时，晨报用 not_acquired。下一清单保留已列哈希的全部前缀，只追加新版本。缺号、缺文件、改写既有版本或摘要不一致时停止对应导入并核对，不得删除旧指纹绕过冲突。
4. 数据样例均为合成消息。见[未知源版本午报](examples/archive/2025-01-01/1400-capture-v1.json)、[对应清单](examples/archive/2025-01-01/manifest-v1.json)、[已知 V1 晨报](examples/archive/2025-01-02/0800-capture-v1.json)和[完整五份样例](examples/archive)。文件保留末尾一个 LF，复制时以原始字节为准。

## 字段和证据

- schema_version 为字符串 archive-1，status 只能是 archived_unverified。day 为 YYYY-MM-DD，slot 为 08:00 或 14:00。published_at 和 acquired_at 是实际带时区的 ISO 时间，发布日按新加坡日期校验。发布时间不得晚于取得时间，取得时间不得在未来。
- source 为白名单中的完整 https://chatgpt.com/c/ 或 /share/ 会话链接，message_id 为真实原消息 ID。确有直接链接时可选填 message_url，限原会话地址加查询或片段。没有直接链接时显示会话链接和原消息 ID，不猜链接。标识符限 1–128 位 ASCII 字母、数字、下划线、点、冒号或连字符。
- capture_version 只表示文件抓取顺序。source_id 是源端期次标识，source_version 是源端修订号，均可为 null。不能根据抓取顺序推定源版本。两个版本号取正整数，最大 999999。
- event_at 为真实资料截止时点，未知必须是 null，已知时不得晚于发布。fact_sources 为事实标识到 HTTP(S) 原始 URL 的对象，未能还原来源时为 null。baseline 晨报固定为 null，午报为包含 source_id、source_version、content_sha256 的晨报对象或 null。归档端不验证该引用的研究资格。
- missing 必须精确列出上述为 null 的证据字段及其非空缺失原因（每项最多 300 字），晨报不用列 baseline。不得用发布时间、抓取时间、计划时刻或最新晨报补齐。全齐时为 {}，也仍然只是归档。
- complete 必须为 true。content 为完整文本（最多 20 万字符），原生引用、换行、BOM 和空格如实保留。original_bytes 为原消息文本 UTF-8 字节数，raw_sha256 为这些字节的 SHA-256，content_sha256 采用 R04B 规范摘要。所有摘要均为 64 位小写十六进制。

「每日投资简报」默认以阅读模式展示 Markdown、表格和支持的图表。阅读模式只解析文本副本，不执行来源 HTML、脚本或组件代码，不自动加载外部图片。无法解析的引用标注为「引用待核」。切换至「原文」可核对保存的完整文本。

以下 Python 示例在源码根目录执行。meta 必须来自已核对的抓取，包含样例中除正文、摘要、长度外的全部字段。raw 是原消息文本字节，expected_size 来自独立抓取证据。先完成源端核对，再向同一 Git 提交添加返回的字节与清单。不要打印真实内容。

```python
import json
from hashlib import sha256
from data.briefing_content import content_digest
from api.schemas.briefing_sync import Capture

def encode_capture(meta, raw, expected_size):
    if len(raw) != expected_size or meta.get("complete") is not True:
        raise ValueError("incomplete")
    text = raw.decode("utf-8")
    item = dict(meta, content=text, original_bytes=len(raw),
                raw_sha256=sha256(raw).hexdigest(), content_sha256=content_digest(text))
    Capture.model_validate(item)
    blob = json.dumps(item, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
    return blob, sha256(blob).hexdigest()
```

原消息和规范正文相同的后续抓取只追加审计映射，不重复展示。已知同一源版本换正文会冲突。同一消息正文变更时，须有更高的可证源版本；若历史源版本未知，先核对，不覆盖。新原消息可按下一次抓取追加。同一消息后来独立通过严格 v1 时，按日期、时段、来源、消息 ID、正文摘要、发布时间和已知证据匹配。每日简报仅展示匹配的研究版，保留归档原始字节和当时缺项。无可靠对应关系时保留待核原文的展示。

同步页分别显示原文归档和研究版导入结果。原文已归档、研究版未发布时，分别显示「归档完成」和「等待发布」。同一次同步中匹配的原文只计入正式研究版的展示数量，原始同步计数和审计记录保持不变。

## 迁移与撤销

旧配置默认不读 archive。Windows 所有者在「系统设置 → 简报同步」勾选「保存待核原文」并保存。是否勾选「导入符合严格规则的研究版」独立决定。首次建议在隔离实例只开原文，关闭自动同步，手工核对后再决定是否授权定时。取消任一勾选并保存即可单独撤销；全部撤销前先关闭自动同步。原有严格清单即使显示 not_acquired，也不会成为归档证据。

文件配置示例（路径改为本机绝对路径，禁止提交凭据）：

```json
{
  "directory": "/home/me/traderbridge/docs/pios/examples",
  "database": "/home/me/private/archive-test.db",
  "allowed_sources": ["https://chatgpt.com/c/synthetic"],
  "allow_archive": true,
  "allow_import": false,
  "schedule_enabled": false
}
```

沿用[本机认证和私有仓库设置](briefing-sync.md)。在隔离环境中先运行 `pipenv run python -m briefing_sync /home/me/private/sync.json`，再加 `--apply` 执行两次。第一次应有五份 archived_unverified，第二次五份 duplicate，研究版数量为零。Windows 可把配置参数换成 C:/Private/sync.json。首次确认在同一研究库惰性创建独立 briefing_captures 表，无需迁移旧简报。保留同库备份和 .sync.sqlite 文件。后端继续用同一锁、定时和限次补拉。若同时授权两级，各自核对到期状态，归档成功并不消除研究级缺报提示。
