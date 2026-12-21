# TraderBridge 原生模块

从仓库根目录运行。使用稳定版 Rust、CPython 3.10 和 Pipenv 项目环境。Windows 构建需安装 MSVC C++ 工具链。先执行 `pipenv install --dev`。构建机另装 maturin 1.16.0，确保其命令可用。运行机器只需安装对应平台的 wheel。

```sh
cargo test --locked --release --workspace --manifest-path native/Cargo.toml
cargo build --locked --release --manifest-path native/daily_grid/Cargo.toml
maturin build --release --locked -i python --manifest-path native/bindings/python/Cargo.toml --out native/target/wheels
pipenv run python -m pip install --no-index --find-links native/target/wheels --force-reinstall pios-core==0.2.0
pipenv run python -c "import pios_core as m; assert m.API_VERSION == 1 and callable(m.size_long) and callable(m.check_long_band); print(m.__version__)"
pipenv run pytest tests/test_daily_grid.py tests/test_native_sizing.py tests/web/test_position_size.py tests/web/test_sim_plans.py -q
```

- `daily_grid` 是默认构建目标。它沿用独立进程和 TBG1，默认回测仍走 Python。
- `crates/pios-types` 和 `crates/pios-risk` 只做纯计算。`bindings/python` 提供 `pios_core`。新增计算先定义输入、精度、错误、独立样本和验收条件，再写 Rust 实现。禁止在绑定或 API 中复制算法。
- 安装后重启 API，使用[仓位试算](../docs/local_api.md#已批准决策的仓位试算)核对。交易日测试应让账本本地日期与新加坡日期一致。CI 先检查实际导入，避免未安装导致原生测试跳过。
- 发布时保存 wheel、平台、提交号、散列与测试结果。包版本跟踪构建，破坏性契约变更需同步升级 API_VERSION 和调用端。回退时停止 API，在项目环境用 `pipenv run python -m pip install --no-index --force-reinstall <已验证的兼容wheel路径>` 恢复，重跑导入检查和测试后重启。首版暂无旧版可退，缺包时试算返回 503，其他业务无需加载扩展。
