# 日线 MACD/KDJ 批量搜索

`engine.optimize.grid_search` 和 `walk_forward` 默认使用 Python。传入 `backend="rust"` 后，只有训练窗口的 `daily_macd_kdj` 搜索使用本地 Rust 程序。样本外回测仍走 Python。切换回 Python 只需去掉参数。未编译、协议不匹配和不支持的策略都会报错，避免把回退的时间算成 Rust 性能。

## 使用

Cargo 工作区统一将可执行文件写入 `native/target/release`。旧版 `native/daily_grid/target` 的产物不会加载，升级后请重新构建。

在仓库根目录使用项目 Pipenv 环境与稳定版 Rust 工具链。Rust 程序只使用标准库，无需修改 Pipfile。重新编译后再跑对照测试，避免使用过期的本地二进制文件。

若使用本机已放在 `reports/rust-tools` 的隔离工具链，在当前 PowerShell 窗口先执行以下设置。已通过系统安装 Cargo 的机器跳过此步。运行已构建的程序无需设置这些变量。

```powershell
$env:CARGO_HOME = "$PWD\reports\rust-tools\cargo"
$env:RUSTUP_HOME = "$PWD\reports\rust-tools\rustup"
$env:PATH = "$env:CARGO_HOME\bin;$env:PATH"
```

```powershell
cargo build --locked --release --manifest-path native/daily_grid/Cargo.toml
cargo test --locked --release --manifest-path native/daily_grid/Cargo.toml
pipenv run pytest tests/test_daily_grid.py -q
pipenv run python -m tests.benchmark_daily_grid --bars 300 750 2000 --repeat 3
pipenv run python -m tests.benchmark_daily_grid --bars 300 --verify-paths
```

单标的搜索和自选股滚动优化预览使用正常行情提供器。自选股中其他策略自动沿用 Python。预览不写配置。

```powershell
pipenv run python -m engine.optimize -s daily_macd_kdj --symbol AAPL --backend rust
pipenv run python scripts/optimize.py --daily-backend rust
```

## 计算边界

- Python 读取 OHLC、过滤缺失行、枚举参数。使用既有指标算法，在单个训练窗口内分别复用 27 组 MACD、27 组 KDJ 和一条 ATR 序列。同日两个信号冲突时，MACD 死叉覆盖 KDJ 金叉。
- 每批参数启动一次本地子进程。每批按 262,144 个“参数组合 × 日线根数”划分，权益值目标约为 2 MiB，另计成交、协议及传输缓冲。单组超长历史始终完整传入。输入为正数且有限的日线 OHLC，采用固定资金模式、默认做多规则、次期开盘市价成交、默认佣金和滑点。Rust 按参数顺序模拟预热、仓位、跳空后购买力限制、跟踪止损、死叉离场与期末强平。没有券商、数据库、网络或实盘入口。
- Python 按窗口复用日期索引，直接用权益数组构造独立的 Series。两条路径共用 `BacktestEngine.result_from_curve`、原评分和稳定排序。每组返回每日权益和逐笔交易。优化器按批消费结果，按需保留前 N 名。直接调用者若收集全部结果，仍需为全部权益曲线和成交记录分配内存。更改策略、成交规则或费用计算时，必须同步更新本内核与差分测试。
- 二进制协议使用小端字节序。输入为 `TBG1`、两个 u32（行数、组合数）、三个 f64（本金、佣金率、滑点）、三列 f64（开盘、收盘、ATR）。每组为起始下标 u32、三个 f64（风险比例、仓位上限、ATR 倍数）和每根一个信号字节（0 无、1 金叉、2 死叉）。输出以 `TBG1` 开始，每组按预热后长度返回 f64 权益，再给出 u32 交易数和交易记录（入场与离场下标 u32、数量 u64、成交价两个 f64、退出原因 u8）。

## 离线对照方法

基准显式传入合成行情的首尾日期，保证日线数量不随运行日期变化。`--verify-paths` 依次将两条网格路径与未缓存的策略公开接口对照，核对参数顺序、逐笔成交和每日权益。该检查在计时之外执行。排名与所有评分字段在计时结束后核对。

### 分批版本复测

Linux x64、Python 3.10、Rust release，合成日线使用 `make_ohlcv(seed=42)`。基线为 `f8b2095`。每次搜索保留全部 2,187 组结果，均与对应基线的排名和字段一致。

| 路径 | 日线根数 | 基线 | 分批及指标复用后 | 测量方法 |
|---|---:|---:|---:|---|
| Python 完整搜索 | 300 | 52.36 秒 | 34.22 秒 | 各一次，包含指标和回测 |
| Rust 路径的 Python 主进程峰值常驻内存 | 2,000 | 183.9 MiB | 106.0 MiB | 每个版本分别启动三个独立进程，取 Linux `ru_maxrss` 中位数，不含 Rust 子进程 |
| Rust 完整搜索 | 2,000 | 17.03 秒 | 16.83 秒 | 与内存复测同一批次，交替运行，取中位数 |

2,000 根日线分为 17 批，增加了进程启动次数。计时受并发测试负载影响，未观察到稳定的 Rust 速度提升。300 根日线的逐组检查覆盖 30,533 笔交易及 588,303 个每日权益点，两种后端与未缓存策略均逐值一致。

## 早期版本的本机离线测量

Windows x64，Python 3.10.11，Rust 1.100.1 GNU release。使用 `make_ohlcv(seed=42)`，每档 2,187 个组合。表中 Python 是第一阶段优化后的原路径，取一次完整搜索耗时。Rust 取三次中位数，包含指标、子进程启动、数据传输、回测、统计和排序。计时排除行情生成、网络与编译。部分运行有其他任务并发，数据仅供估算。倍数包含指标复用与 Rust 循环的共同收益。

| 日线根数 | Python | Rust 批量路径 | 提速 | 排序及所有 OptResult 字段一致 |
|---:|---:|---:|---:|---:|
| 300 | 58.97 s | 6.69 s | 8.82 倍 | 2,187 / 2,187 |
| 750 | 96.12 s | 9.16 s | 10.50 倍 | 2,187 / 2,187 |
| 2,000 | 208.74 s | 14.85 s | 14.06 倍 | 2,187 / 2,187 |

全量测试结束后单独串行运行 `pipenv run python -m tests.benchmark_daily_grid --bars 300`。两条路径各跑一次，Python 为 52.120 秒，Rust 为 5.757 秒，提速 9.05 倍，2,187 组结果全部一致。

逐笔成交与每日权益的逐值核对覆盖额外的 3 个种子与本金场景，每个场景 3 组参数。完整网格核对的是参数搜索输出。上述结果不代表真实行情接入延迟或实盘表现。
