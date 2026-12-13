# 本地 Dashboard API（迁移中）

新版界面先复用项目原有的数据、策略与分析模块。此阶段只提供只读数据接口，
旧 Streamlit Dashboard 继续保留用于数据对照；尚未迁移回测、风险报告和设置页。

## 启动

在项目根目录运行：

```bash
pipenv install --dev
pipenv run uvicorn api.main:app --host 127.0.0.1 --port 8000
```

接口文档：`http://127.0.0.1:8000/docs`。只绑定本机回环地址，不要将
Uvicorn 改为 `--host 0.0.0.0`；当前没有鉴权。

## 第一批接口

| 路径 | 内容 |
| --- | --- |
| `GET /api/v1/health` | 服务状态 |
| `GET /api/v1/context` | Watchlist 的标的、名称和主策略 |
| `GET /api/v1/market-state?date=YYYY-MM-DD` | SPY/QQQ/中国大盘压力与情绪、VIX、近 90 根相对走势 |
| `GET /api/v1/signals?date=YYYY-MM-DD` | 当日研究信号、实际 K 线日期、个股情绪和数据覆盖 |
| `GET /api/v1/position-watch?date=YYYY-MM-DD` | 收盘价假设持仓、止损距离和个股情绪 |

`date` 可省略，默认为运行机器的当前日期。历史日期只使用当时的日线 VIX，
不会混入今天的实时 VIX。市场和个股情绪分数为 0–100，响应只返回数字，
显示层不需附加 `/100`。市场基准、信号和假设持仓价格附有实际数据日期，
VIX 另给出日线日期及当前值来源。接口不会把
“无信号”与“某标的数据缺失”混为一谈。

这些接口不会提交订单、修改 watchlist、推送飞书或写入信号历史。
`position-watch` 仅表示策略回放后的假设持仓，不是券商实盘持仓。
行情源如需更新，`DataProvider` 仍可能写入原有 OHLCV 缓存。

运行接口契约测试：

```bash
pipenv run pytest tests/test_api.py -q
```
