# 离线核对持仓与成交

此工具只读取你指定的本地 JSON 文件。它在独立的 `.recon.db` 文件里保存期初、核对通过的快照和成交修订，以及尝试记录。不读取交易账户、不改手工账本、不发消息，也不参与价格有效性判断。暂存文件是明文 SQLite，请只用脱敏数据，保存在私有目录。

## 复现一笔成交的修订

从项目根目录运行，先按[原生模块说明](../../../native/README.md)安装 pios_core 0.10.0。用新文件名创建期初，已有文件不会被覆盖。以下 315360000 秒仅为复现固定日期的合成样本而设。核对其他文件时，应按来源实际时效设置允许的最大秒数。

```sh
pipenv run python scripts/reconcile.py init sample.recon.db docs/pios/r13/opening.json
pipenv run python scripts/reconcile.py check sample.recon.db docs/pios/r13/batch.json --max-age 315360000
pipenv run python scripts/reconcile.py check sample.recon.db docs/pios/r13/correction.json --max-age 315360000
pipenv run python scripts/reconcile.py status sample.recon.db
pipenv run python scripts/reconcile.py verify sample.recon.db
```

合成账户 sample-A 期初持有 10 股 GOOGL。首批买入 2 股，持仓应为 12 股。第二批重复提供原成交，并将同一编号的数量修订为 3 股，期末应为 13 股。第二次核对返回 `accepted=1`、`duplicates=1`。复核结果为 2 个成功批次、2 条成交版本、当前位置 `batch-2`。

## 文件格式与边界

- [期初](opening.json)和[核对批次](batch.json)均需提供来源、脱敏账户代号、三位大写币种、完整持仓和 UTC 秒时间戳。来源、账户、币种在一个库内固定。标的按原文精确匹配。余额为零的标的可省略。
- 首批 `previous` 为空串，后续等于上次成功批次的 `cursor`。新位置必须唯一，`as_of` 严格递增且不能晚于当前时间。仅提交 `complete=true` 的完整批次。成交时间须晚于期初且不晚于快照，允许重复提供历史成交。
- [修订](correction.json)沿用成交编号，版本从 1 连续增加。同版本内容冲突或缺少中间版本时拒绝整批。每笔成交仅最新版本参与数量回放。价格、费用和数量用十进制字符串表示，最多六位小数。只支持单币种买卖和非负期末持仓，不处理卖空、拆股或撤销。工具检查持仓数量及成交版本一致性，不核算现金余额，也不证明文件来源真实或交易完整。
- `check` 返回码 0 表示匹配，1 表示数量差异，2 表示文件、进度或校验错误。差异项 `gaps` 依次为标的、回放数量、快照数量。失败不推进进度。中断后先用 `status` 查看上次成功位置、快照时点和最近一次尝试结果，避免重复提交成功批次。
- `status` 无需原生扩展。尚未有成功批次时，`as_of` 和 `last_success_utc` 为空。`verify` 逐批检查历史数量、修订重复和成功记录计数，按各批当时时点回放，不重新判断今天的行情时效。两条查询都以只读方式打开暂存库。
