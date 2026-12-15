# 持仓个股决策卡

截至 2026 年 12 月 11 日美股收盘，TraderBridge 周线策略模拟持有 GOOGL、BRK.B、KO、TSLA 和 AMZN。此处仅收录个股，未计入 ETF 或实盘账户数据。

在 Dashboard 的 **研究 → 持仓决策卡** 可直接查看总览、切换个股和调整测算参数，也可下载下列原始文件。卡内持仓及财务数据保留建卡快照。页面上方的估值表随分析日期更新，采用该日及此前 14 天内最近的有效日收盘价，最早取到 2026-12-11。行情日期逐股列出，缺价留空。点击“带入测算”会切换到对应个股并更新测算股价，保留手填参数与复盘记录。离线文件不会主动联网。

| 文件 | 用途 |
| --- | --- |
| [交互版合集](portfolio-decision-cards.html) | 在 GitHub 文件页下载原始 HTML，用浏览器打开后可修改估值和仓位参数、填写复盘记录。 |
| [PDF 合集](portfolio-decision-cards.pdf) | 查看持仓总览和每只股票的两页决策卡，共 11 页。 |
| [单股文件包](portfolio-decision-cards.zip) | 解压后按股票代码分别查看 HTML 和 PDF。 |

交互版的“保存整套”会下载包含修改内容的 HTML 副本。该操作不会更新 GitHub、PDF 或压缩包。

## 计算口径

- 使用 [watchlist.toml](../../watchlist.toml) 的策略配置回放三年行情。参考止损线只用于提示风险，周线策略按 MACD 死叉退出。
- 财务数据截至 2026 年第三季度。亚马逊二季度自由现金流由近四季合计减去其余三季推算。各股的数据来源及待复核事项见卡片第二页。
- 总览按持有五年、要求年化回报 10%、期末市盈率 25 倍反推利润增速。仓位和损失预算为压力测试示例。

## 本地开发

在仓库根目录使用 Python 3.10 或更高版本执行以下命令。生成 HTML 只用 Python 标准库，可以离线运行，无需启动交易服务。

```bash
python docs/decision-cards/src/build.py --check
python docs/decision-cards/src/build.py
```

第一条命令检查源码生成的合集与已发布的 HTML 是否一致。修改源码后，请用第二条命令重新生成文件，再用浏览器打开 `docs/decision-cards/output/portfolio-decision-cards.html` 预览。输出目录由 Git 忽略，重复生成会覆盖其中的 HTML。请另存个人复盘记录。

| 文件 | 修改内容 |
| --- | --- |
| [cards.json](src/cards.json) | 五家公司的研究判断、模拟持仓、财务数据与来源链接。股价按美元计，利润及现金流按亿美元计，股本按亿股计。 |
| [card.html](src/card.html) | 单股模板、默认测算输入、确认指标表、复盘表。 |
| [overview.html](src/overview.html) | 总览布局、日期和本期研究结论。 |
| [index.html](src/index.html) | 单卡与合集共用的页面外框。 |
| [styles.css](src/styles.css) | 浏览器、移动端和打印样式。 |
| [app.js](src/app.js) | 估值与仓位交互计算、卡片切换、复盘记录和副本下载。 |
| [build.py](src/build.py) | 快照日期、季度标签、初始估值和现金流计算、HTML 生成。 |

数据来自本期模拟持仓快照，生成器不会联网获取新行情。更新报告期时，请同步修改数据、日期、研究文字及总览。调整默认估值假设时，请一并检查模板的初始值、生成器的初始测算和 JavaScript 的重置参数。

发布新版时，将核对过的合集 HTML 从 `output/` 复制回本目录，再运行 `--check`。PDF 和压缩包为独立快照，构建命令只生成 HTML。可用浏览器的“打印当前内容”导出总览或单股 PDF。
