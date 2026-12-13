# 持仓个股决策卡

截至 2026 年 12 月 11 日美股收盘，TraderBridge 周线策略模拟持有 GOOGL、BRK.B、KO、TSLA 和 AMZN。此处仅收录个股，未计入 ETF 或实盘账户数据。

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
