# 第四阶段 P1 · 批量技术指标与收盘回放

本文记录 P1 试点时的配置。后续[真实行情灰度验证](scan-rollout.md)通过后，普通扫描改为 Rust 优先，显式 `replay_backend="python"` 可固定使用 Python。

[架构图](architecture.svg) · [P0 回放](performance-replay.md) · [后端切换条件](pios/pios-v1.md#rust-plan) · [复测脚本](../tests/benchmark_replay.py)

## 扫描结果

2027-01-02，Windows，基于 `1b9b897` 加本轮变更。使用项目 Pipenv、Python 3.10 和 release 构建的 pios_core 0.31.0。三组均使用相同的扫描器和相同种子的日线，计时包含行情切片、技术指标、信号、回放、PyO3 转换和结果组装。采用合成行情，每个标的 600 根日线，主动策略为日线 MACD/KDJ，监控策略为海龟。

- **Python** 使用优化后的列访问、NumPy 真实波幅和相同周期的 ATR 复用。
- **仅 Rust 回放** 沿用相同的优化后 Python 指标，调用 P0 的 `close_replay`。
- **Rust 指标与回放** 在一次 `scan_daily` 调用里为同一标的的两种策略计算指标并完成 P0 回放。

时间单位为毫秒，内存单位为 MiB。第二组仅做规模复核，用两次预热样本的中位数，不估算 P95。

| 标的 | 路径 | 预热轮次 | 首次 | 预热 P50 | 预热 P95 | 起始工作集 | 峰值工作集 |
|---:|---|---:|---:|---:|---:|---:|---:|
| 20 | 优化 Python | 30 | 434.54 | 631.43 | 958.17 | 84.43 | 86.09 |
| 20 | 仅 Rust 回放 | 30 | 392.24 | 525.65 | 730.43 | 84.68 | 86.45 |
| 20 | Rust 指标与回放 | 30 | 167.98 | 206.27 | 279.38 | 84.77 | 86.26 |
| 500 | 优化 Python | 2 | 12141.19 | 11063.43 | — | 99.87 | 116.48 |
| 500 | 仅 Rust 回放 | 2 | 11600.77 | 11056.14 | — | 99.96 | 116.90 |
| 500 | Rust 指标与回放 | 2 | 4521.62 | 4293.68 | — | 99.93 | 116.11 |

**20 标的完整扫描提速 3.06 倍。** 相对优化后的 Python，Rust 指标与回放的中位数减少 67.3%，P95 减少 70.8%，峰值工作集增加 0.17 MiB（0.20%）。相对仅 Rust 回放，P50 再减少 60.8%。本次首次调用快于部分预热轮次，单次数据受机器负载影响。

**500 标的完整扫描提速 2.58 倍。** 1,000 组策略的预热中位数从 11.06 秒降至 4.29 秒，峰值工作集从 116.48 MiB 变为 116.11 MiB。内存差距很小，无法据此推断长期节省量。

20 标的样本达到项目建议的 P95 至少降低 25%、峰值内存增幅不超过 10% 的性能条件。保留优化 Python 作为默认实现，Rust 供显式只读扫描使用。Linux 差分已接入 CI，本轮实际验证在 Windows 完成，尚未验证跨平台表现和日常真实负载。

## 一致性验证

[差分测试](../tests/test_native_indicators.py)以原策略公开的 `calculate_indicators` 及 Python 回放为参照。20 个种子各 2,000 根日线、两种策略共 80,000 根策略记录，逐根核对未经展示舍入的指标、缺值位置、信号、动作、原因、前后仓位和入场下标。另测横盘、缺价、非有限值、参数差异、截断前缀、预警回调、混合策略和扩展异常。数值比较使用精确相等，缺失值按相同位置匹配。20 标的 93 份和 500 标的 9 份完整扫描输出分别一致。

## 测量边界

脚本为每条路径单建一个进程，预先生成种子 42 起逐标的递增的行情。第一轮单列，包含首次调用及按需加载原生扩展，不含进程启动、构造行情、联网、数据库持久化和浏览器。后续各轮轮换先后次序，串行执行。每轮在计时结束后校验返回数量和所有扫描行的完整 JSON 摘要。P95 使用最近秩。内存为工作进程历史峰值工作集，包含 Python、依赖、输入、原生库及前轮校验分配。结果反映本机负载，跨阶段绝对时间不可直接比较。

## 数据和执行边界

- [Rust 指标](../native/crates/pios-replay/src/indicators.rs)共享真实波幅和同周期 ATR，通过单调队列计算滚动极值。MACD 和 KDJ 采用 pandas 的递推顺序。海龟递归均线由第一个有效收盘价初始化，突破使用前一根通道。没有改变止损和同根禁止反手的规则。
- [Python 适配层](../strategy/daily_batch.py)按标的接收一组策略。收盘价、最高、最低价各传一次，参数独立。日常扫描只取末行，带预警回调时回传全历史供回调读取。保留原扫描顺序、重复策略、监控和孤立持仓。其他策略走原 Python 逻辑。不同标的之间不复用数值，不收集全市场的指标表。
- 仅支持唯一有效索引、float64 的 Close / High / Low、未经改写的日线策略。交易和账务路径不使用本接口。缺少兼容扩展、输入不支持或计算失败时明确报错。传入写信号的 cache 或启用增量 ReplayCache 时拒绝原生扫描，首页增量回放继续使用 Python。

## 使用与复测

```python
from strategy.signal_scanner import SignalScanner

scanner = SignalScanner(provider, indicator_backend="rust", replay_backend="rust")
rows = scanner.scan(config, target_date=day)
```

去掉两个后端参数即可恢复默认 Python。仅指定 `replay_backend="rust"` 可复测 P0 路径。按[原生模块说明](../native/README.md)安装 0.31.0 wheel 后运行以下命令。JSONL 文件使用独占创建，复跑时换用新文件名。第 0 轮为首次调用，后端标签依次为 `python`、`rust`、`fused`。

```powershell
pipenv run check-core
cargo test --locked --release --workspace --manifest-path native/Cargo.toml
pipenv run pytest -q tests/test_native_indicators.py tests/test_native_replay.py tests/test_signal_scanner.py tests/test_golden.py
pipenv run python -m tests.benchmark_replay --cases batch --symbols 20 --repeat 30 --out reports/batch-20.jsonl
pipenv run python -m tests.benchmark_replay --cases batch --symbols 500 --repeat 2 --out reports/batch-500.jsonl
```
