# 第四阶段 P0 · 收盘策略回放

[P1 批量指标与回放实测](performance-indicators.md)进一步对照相同输入下三条完整扫描路径。

[第三阶段基准](performance-baseline.md) · [架构图](architecture.svg) · [原生模块](../native/README.md) · [替换门槛](pios/pios-v1.md#rust-plan)

**决定保留优化后的 Python 为默认后端。** Rust 单独计算日线 MACD/KDJ 和海龟回放的收益明显。20 标的完整扫描的 P95 从 729.64 ms 降至 597.94 ms，改善 18.1%，低于建议的 25%。主进程峰值多 0.41 MiB，增幅约 0.47%，在 10% 以内。下一步更值得测量的是指标计算、行情切片与结果提取。

## 测量结果

2027-01-02，Windows，基于 `8a41f11` 加本轮变更，项目 Pipenv、Python 3.10、release 构建的 pios_core 0.30.0。通用 Python 对照使用原 DataFrame 回调路径，关闭本次数组访问优化。每项分别用三个独立进程，对同一输入先各调用一次，然后轮换顺序串行运行 30 轮。下表时间单位为毫秒，内存单位为 MiB。

| 负载 | 路径 | 首次调用 | 预热 P50 | 预热 P95 | 起始工作集 | 峰值工作集 |
|---|---|---:|---:|---:|---:|---:|
| 完整扫描 | 通用 Python | 1438.10 | 996.31 | 1168.68 | 84.65 | 86.64 |
| 完整扫描 | 优化 Python | 703.95 | 586.79 | 729.64 | 84.73 | 87.01 |
| 完整扫描 | Rust | 532.23 | 530.56 | 597.94 | 84.70 | 87.42 |
| 日线 MACD/KDJ 末行 | 通用 Python | 258.33 | 262.94 | 419.29 | 86.00 | 86.05 |
| 日线 MACD/KDJ 末行 | 优化 Python | 29.69 | 34.14 | 86.39 | 86.31 | 86.38 |
| 日线 MACD/KDJ 末行 | Rust | 13.01 | 2.02 | 3.52 | 86.24 | 87.08 |
| 海龟末行 | 通用 Python | 168.40 | 192.00 | 360.50 | 85.80 | 85.90 |
| 海龟末行 | 优化 Python | 30.31 | 26.37 | 64.73 | 86.48 | 86.57 |
| 海龟末行 | Rust | 134.06 | 3.11 | 8.04 | 86.27 | 86.77 |
| 两种策略全表 | 通用 Python | 88.05 | 76.82 | 93.78 | 85.86 | 86.00 |
| 两种策略全表 | 优化 Python | 17.48 | 15.03 | 17.70 | 85.64 | 85.80 |
| 两种策略全表 | Rust | 13.35 | 4.19 | 6.21 | 85.76 | 86.40 |

- 完整扫描为 20 标的各 600 根交易日行情，每个标的同时运行两种策略。包含输入切片、指标、回放、扫描结果构造。末行测量为同规模预计算指标的 20 次回放。全表使用一个标的 2,000 根日线，每种策略均返回完整 DataFrame。
- 每次 Rust 调用传入一整个标的、一种策略的各列数组。计时包含 Python 列转换、PyO3 和结果构造。首次调用含按需加载扩展，排除解释器启动和样本预生成。海龟的首次调用存在明显抖动，单次值仅供参考。
- 输入为固定种子 42 起逐标的递增的合成行情，未接入实时源、数据库持久化或券商。P95 取最近秩。峰值为每个进程的工作集高水位，包含运行时和输入。结果校验在每轮计时之外，进程峰值可能含上轮校验分配。各场景独立测量，分项耗时不直接相加。

### 500 标的规模复核

同一批 500 个标的各 600 根日线，共 1,000 组策略。每组后端首次调用一次，再交替运行两次，九份扫描结果摘要相同。时间单位为秒，峰值为主进程工作集。

| 路径 | 首次调用 | 两次预热中位数 | 峰值 MiB |
|---|---:|---:|---:|
| 通用 Python | 25.18 | 24.74 | 116.47 |
| 优化 Python | 14.42 | 14.16 | 116.13 |
| Rust | 11.61 | 12.71 | 116.70 |

优化 Python 相对通用路径节省约 42.8%，Rust 在优化 Python 基础上再节省约 10.2%。这组样本只用于复核规模，不估计 P95。机器负载存在波动，跨阶段不使用第三阶段的绝对耗时计算加速比。

## 用法和边界

```python
from strategy import DailyMACD_KDJ
from strategy.actions import latest_action, replay_actions
from strategy.signal_scanner import SignalScanner

strategy = DailyMACD_KDJ()
frame = strategy.calculate_indicators(bars)
last = latest_action(strategy, frame, backend="rust")
table = replay_actions(strategy, frame, backend="rust")
scanner = SignalScanner(provider, replay_backend="rust")
rows = scanner.scan(config, target_date=day)
```

- 针对未改写回调的 `DailyMACD_KDJ` 和 `TurtleTrading`，Python 缓存列数组、起算下标和持仓信息，继续调用已有退出方法。自定义策略及替换回调保留通用路径。增量缓存与持久化检查点继续走 Python。
- 显式 Rust 路径要求新策略实例、唯一有效索引、整数 Signal 及已计算的 Close、ATR，海龟另需 High、Low。扫描器只对上述两种策略启用原生回放，其余策略和组合信号仍按原逻辑执行。该试点仅供只读扫描，传入用于写信号的 cache 或启用增量 ReplayCache 均会报错。扩展缺失、版本不兼容或内核失败时显式报错，恢复时去掉后端参数即可使用优化 Python。
- 仅处理收盘假设仓位。日线 MACD/KDJ 使用当前 ATR 及持仓期最高收盘价，移动止损优先。海龟使用入场前一根的 ATR 和从入场根开始的盘中高低点。无效收盘价不推进状态，同根不反手。此处不涉及次日开盘成交、资金、订单或真实交易。独立 daily_grid 不变。

## 校验和复跑

[差分测试](../tests/test_native_replay.py)在 20 个独立种子、两种策略各 2,000 根日线上逐根核对动作、原因、前后仓位、入场下标以及完整索引和类型，共 80,000 根。另用自定义参数逐前缀核对末行、海龟冻结 ATR 和高低点，覆盖预热、缺价、精确触发、同根竞争、历史修订和缓存恢复。基准运行每轮核对扫描结果、末行或全表摘要。Windows 实测通过，Linux 差分已加入 CI，尚未在本机验证。

按[原生模块说明](../native/README.md)安装 release wheel 后运行。输出目录若有同名文件，请指定新文件名。原始记录的第 0 轮为首次调用。

```powershell
pipenv run check-core
cargo test --locked --release --workspace --manifest-path native/Cargo.toml
pipenv run pytest -q tests/test_native_replay.py tests/test_trade_actions.py tests/test_golden.py tests/test_signal_scanner.py tests/web/test_today_incremental.py tests/web/test_today_persistence.py
pipenv run python -m tests.benchmark_replay --out reports/replay.jsonl
pipenv run python -m tests.benchmark_replay --cases scan --symbols 500 --repeat 2 --out reports/replay-500.jsonl
```
