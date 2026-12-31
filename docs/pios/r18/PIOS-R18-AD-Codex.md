# Codex 执行指令 | PIOS V1.1 · R18-A 至 R18-D

请直接在 `geelaro/traderbridge` 实现并验收 A、B、C、D。完成代码、测试、CLI 实跑、复现与交付报告。不要停在方案评审。Bryan 已于 2026-12-31 确认按原方案冻结研究实验参数，可直接使用。审批范围限研究模拟。保留原有真实持仓、任务和生产行为。

## 1. 开工与执行边界

1. 阅读仓库 `AGENTS.md`、`docs/pios/pios-progress.md` 的 R15–R17、`docs/pios/pios-v1.md` 的 R18/VIX、`native/README.md`。核对 `git status --short`、`git rev-parse HEAD` 及相关变更。参考提交为 `6b4b0cf29bccb01df88653c4150aa5515f3b83ff`。在现有分支兼容增量实现，保留无关改动，禁止自动回滚用户文件。按仓库规则分阶段本地提交，禁止推送、建 PR、发消息。
2. 本轮到 D 为止。无 UI、无新 Web 路由、无 R18-E/F 发布或整轮签字，不更新进度为 4/4。允许添加本轮需要的只读 CLI、独立研究库、脱敏文档与测试。不得改 watchlist、生产定时任务、真实配置、旧交易后端。不要启动 API、券商、订单、通知、风控停机、数据下载或数据回填。测试和运行隔离日志、临时目录及 DB，依赖安装使用独立 Pipenv 环境。
3. 真实行情仅允许读取明确定位的行情缓存和独立 VIX 档案。按现有项目配置只解析市场文件路径，确认存在后显式传给 CLI。禁止扫描个人目录、读取 owner 账本、实盘状态表或输出凭据。源库禁止建表、迁移、写入、备份全库或刷新。用只读事务、表/列白名单、路径别名与符号链接防护。若缺少授权行情文件，继续用离线合成 fixture 完成 A–D 实现和全部可运行用例，将实际行情审计与运行单独标 BLOCKED，写出确切缺项。不要将合成行情冒充真实历史。
4. 新增模拟、金额、仓位、风险与批量数值核心用 Rust，PyO3 暴露给 Python。Python 负责只读提取、协议、研究编排、权限、统计抽样索引、持久化与报告。analysis 层无 I/O。禁止生产路径双实现或原生失败时静默回退。保留已有接口与黄金值。每一阶段先写可重复失败的测试，再实现、运行、修复和复测。可并行推进无依赖部分，前置检查失败不得据此出具有效性结论。

## 2. 冻结协议

以下唯一 JSON 代码块与第 4 节实验细则共同确定 v1。将 JSON 提取为 `docs/pios/r18/protocol.v1.json`，将下列摘要**固定为独立测试常量和运行时受信值**。使用 Python `json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(',', ':'), allow_nan=False).encode('ascii')`，无 BOM、无换行。拒绝重复 key、非有限数字和未定义字段。摘要只覆盖规范化 JSON，另将本指令正文原样存档并记录其独立哈希。旧 run 引用其原始说明与协议。变动必须另起版本，研究主运行拒绝以改写后的 hash 自证。敏感性子实验只允许由冻结网格生成并记录父 hash、参数差异和子 hash。测试负例在临时副本上做。

**protocol_sha256** `8be3d65e026c4312ed9e27e9cdf0d56af53d5af48976a1e7e6fed33ca871de6e`

```json
{
  "id": "PIOS-R18-AD-v1.0.0",
  "frozen_on": "2026-12-31",
  "status": "FROZEN",
  "scope": [
    "A",
    "B",
    "C",
    "D"
  ],
  "source_spec_sha256": "5562cfad5ce0f998c85bf33b136b7f00441e80c5739b8dfbbbbc0b32b621074b",
  "reference_commit": "6b4b0cf29bccb01df88653c4150aa5515f3b83ff",
  "calendar": {
    "name": "XNYS",
    "timezone": "America/New_York",
    "last_session": "2026-12-28",
    "expected_sessions": 1260,
    "annualization": 252,
    "known_spy_gaps_to_verify": [
      "2009-08-11",
      "2015-04-09"
    ],
    "spy_audit_start": "2006-12-29",
    "stress_months": [
      [
        "2007-10",
        "2009-06"
      ],
      [
        "2020-02",
        "2020-06"
      ],
      [
        "2022-01",
        "2022-12"
      ]
    ]
  },
  "walk_forward": {
    "index": "1-based inclusive",
    "columns": [
      "train_start",
      "train_end",
      "validation_start",
      "validation_end",
      "test_start",
      "test_end"
    ],
    "folds": [
      [
        1,
        504,
        505,
        630,
        631,
        756
      ],
      [
        127,
        630,
        631,
        756,
        757,
        882
      ],
      [
        253,
        756,
        757,
        882,
        883,
        1008
      ],
      [
        379,
        882,
        883,
        1008,
        1009,
        1134
      ],
      [
        379,
        882,
        883,
        1008,
        1135,
        1260
      ]
    ],
    "locked": [
      1009,
      1260
    ],
    "refit_on_lock": false,
    "carry_state": true,
    "fit_primary": false,
    "select_challenger": false,
    "initial_mark_session": 630
  },
  "portfolio": {
    "currency": "USD",
    "nav": "100000.000000",
    "exposure_pct": {
      "U": {
        "core": 70,
        "active": 30,
        "initial_debt": 0
      },
      "L": {
        "core": 70,
        "active": 50,
        "initial_debt": 20
      }
    },
    "new_borrowing": false,
    "sell_core": false,
    "short": false,
    "lot_shares": 1,
    "cash_day_count": "ACT/365",
    "liquidate_at_end": false
  },
  "rules": {
    "primary": "P0",
    "arms": [
      "P0",
      "B0",
      "B1",
      "B2",
      "B3",
      "B4",
      "B5",
      "B5p",
      "B6"
    ],
    "comparators": [
      "B0",
      "B2"
    ],
    "hi": 20,
    "lo": 16,
    "cross": "previous >= threshold and current < threshold",
    "stage1_max_gross_pct": 100,
    "stage2_max_gross_pct": 80,
    "cooldown_sessions": 5,
    "restore_consecutive_sessions": 5,
    "restore_vix_inclusive_min": 20,
    "restore_vix_exclusive_max": 30,
    "restore_close_gt_sma": 200,
    "restore_vol20_max_pct": 30,
    "restore_max_gross_pct": 100,
    "buffer_nav_bp": 100,
    "trade_condition": "notional > nav_buffer + estimated_roundtrip_cost",
    "b2_cash_pct": 20,
    "b2_frequency": "first_session_each_month",
    "b5p_vol20_gt_pct": 25,
    "b6_sma": 200,
    "execution": "next_open",
    "missing_execution": "cancel_and_flag",
    "requires_pit_for_L2": true,
    "price_only_is_exploratory": true,
    "r17_weights_pct": [
      30,
      25,
      25,
      20
    ],
    "r17_history_without_evidence": "NOT_TESTED"
  },
  "costs": {
    "primary": "C1",
    "columns": [
      "commission_bp_side",
      "half_spread_bp_side",
      "slippage_bp_side",
      "cash_pct_pa",
      "debt_pct_pa"
    ],
    "scenarios": {
      "C0": [
        0,
        0,
        0,
        0,
        0
      ],
      "C1": [
        1,
        1,
        3,
        2,
        6
      ],
      "C2": [
        2,
        2,
        6,
        1,
        9
      ],
      "C3": [
        5,
        5,
        15,
        0,
        12
      ],
      "C4": [
        10,
        10,
        30,
        0,
        12
      ]
    }
  },
  "sensitivity": {
    "hi": [
      18,
      20,
      22
    ],
    "lo": [
      14,
      16,
      18
    ],
    "valid_pair": "hi > lo",
    "one_at_a_time": {
      "stage2_max_gross_pct": [
        70,
        80,
        90
      ],
      "restore_consecutive_sessions": [
        3,
        5,
        10
      ],
      "cooldown_sessions": [
        0,
        5,
        10
      ],
      "buffer_nav_bp": [
        0,
        50,
        100,
        200
      ],
      "sma": [
        150,
        200,
        250
      ],
      "restore_vol20_max_pct": [
        25,
        30,
        35
      ],
      "total_bp_side": [
        0,
        5,
        10,
        25,
        50
      ],
      "cash_pct_pa": [
        0,
        2,
        4
      ],
      "debt_pct_pa": [
        6,
        9,
        12
      ],
      "execution": [
        "next_open",
        "next_close",
        "second_next_open"
      ]
    },
    "b2_no_rebalance": true,
    "synthetic_gaps_pct": [
      -5,
      -10
    ],
    "synthetic_slippage_multipliers": [
      2,
      3,
      4,
      5
    ],
    "synthetic_correlation": [
      "0.60",
      "0.95",
      "1.00"
    ]
  },
  "bootstrap": {
    "paired": true,
    "iterations": 5000,
    "seed": 18,
    "block_sessions": 20,
    "other_blocks": [
      10,
      60
    ],
    "ci_percent": 95,
    "method": "moving_block_percentile",
    "prng": "PCG64"
  },
  "gate": {
    "per_scenario": [
      "U",
      "L"
    ],
    "oos_sessions": 630,
    "locked_sessions": 252,
    "min_completed_cycles": 10,
    "min_locked_completed_cycles": 2,
    "min_events_each_stage": 5,
    "min_actual_adjustments": 5,
    "min_regimes": 2,
    "min_days_per_regime": 60,
    "regime_60d_neutral_abs_pct": 5,
    "min_delta_sharpe_b0_b2": "0.10",
    "min_mdd_reduction_b0_pp": 2,
    "min_relative_mdd_reduction_b0_pct": 15,
    "min_delta_cagr_b0_pp": -2,
    "min_delta_cagr_b2_pp": -1,
    "min_positive_folds_vs_b0": 3,
    "locked_positive_delta_sharpe_vs": [
      "B0",
      "B2"
    ],
    "locked_mdd_no_worse_than": "B0",
    "locked_min_delta_cagr_b0_pp": -2,
    "C2_positive_delta_sharpe_and_mdd_no_worse_than": "B0",
    "min_robust_threshold_pairs": 6,
    "total_threshold_pairs": 8,
    "require_both_sharpe_ci_lower_gt_zero": true
  },
  "monitor": {
    "windows_sessions": [
      63,
      126,
      252
    ],
    "min_sessions": 126,
    "min_execution_events": 5,
    "review_nonoverlapping_windows": 2,
    "review_window_sessions": 63,
    "review_max_delta_sharpe_b0": 0,
    "review_max_cumulative_excess_b0": 0,
    "invalidate_sessions": 252,
    "invalidate_delta_sharpe_le": 0,
    "invalidate_delta_cagr_b0_lt_pp": -2,
    "monthly_cost_breach_count": 2,
    "auto_schedule": false,
    "auto_resume": false
  }
}
```

## 3. 工作顺序和每阶段交付

### A · 数据审计与冻结

新增 `data/pios_validation_snapshot.py`、`scripts/pios_r18.py audit`。参考 `data/vix_history.py`、`data/company_prices.py`、`data/cache.py`、`data/sources.py`、`utils/market_calendar.py`。输出 manifest.json、coverage.csv、缺口清单和仅含行情的可重放输入。按第 4 节检查历史两处 SPY 缺口、主窗、预热及压力期。不要用动态今天或模糊的“最近五年”替换截止日。记录交易日索引对应的真实起止日。行情快照和研究结果留在独立 output/r18/，不进 Git。

### B · Rust 组合与成本

新增 `native/crates/pios-risk/src/r18.rs` 或子模块，复用 `vix.rs` 和 `continuous.rs` 的穿越、门槛和原有黄金语义。不可直接将单次 vix_simulation 当长期净值引擎。实现按交易日有序的状态机、净值、费用、风险和指标。更新 `native/bindings/python/src/lib.rs`、`scripts/check_core.py`、必要版本文件及锁文件。通过 `r18_replay`、`r18_metrics` 和契约版本检查。用独立手算核对金额，验证所有原有 R15/R17 接口。先使合成会计与时序黄金通过，再运行历史模拟。

### C · 滚动样本外与报告

新增 `analysis/pios_validation.py`、CLI `run`。生成运行前完整实验清单。主 P0 不选参，关闭可选自适应 challenger。F1–F3 只作时间顺序检验，F4/F5 锁定，不允许预览测试收益后更改规则。逐日结果一次性按日期归属并连续计价。全部组 U/L × C0–C4，完整 B5 缺数据时保留 NOT_TESTED，B5p 另列。P0 的 8 组阈值和其余单因素敏感性按 U/L × C1 运行，去重保留原标签。B2 另测不再平衡。保留失败、零交易、受限和不可评估的分母。按冻结规则逐条件输出观测值、阈值、通过状态及理由。

### D · 实验库、恢复与模拟监控

新增 `data/pios_validation_runs.py` 和 CLI `replay/status/monitor`。独立 SQLite 建 experiment、run、attempt、observations、decision_events、metrics、status_events 或等价结构。唯一约束、原子提交、崩溃恢复、重复和并发运行均不得重复计费或追加同一事件。失败尝试可追溯。运行身份绑定 snapshot_hash、protocol_hash、细则 hash、源码 commit/差异 hash、核心版本、交易日历版本、schema、seed 和子配置。输入与结果按稳定顺序序列化。剔除运行时钟、绝对路径等非经济字段后计算经济结果 hash。同一构建下回放逐日定点金额、状态、摘要一致，跨平台统计量明示容差。

`status` 只读，无副作用。只可在专用库执行人工触发的 `monitor`，以冻结版本后、具有真实获取时间的新观测为输入。禁止自动任务、外发或真实交易。用合成时间序列测试暂停、证伪、修订及人工恢复，不能把合成前瞻测试计入 L3。恢复演练需从独立备份重建研究库，在新输出目录按原输入重算，核对各表行数、旧版本、事件唯一性和经济 hash。

### 执行口径补充

下列细节消除原稿中的可选实现歧义。不得根据回测结果更换口径。

- 时间索引从 1 起。第 630 日收盘初始化，初始费用只记一次。第 631 日收益以第 630 日扣初始费用前的净资金为分母。基准初始结构不同的组按其自身目标一次建仓，单列从共同起点转换的成本差异，禁止重复扣开仓费用。B0、P0 等接受相同初始融资的组以实际借款记账。B1/B2 无新贷款。B0 的市值漂移只记录，禁止通过隐性再平衡修饰结果。每日被动敞口超限只提示，主动操作不得加剧违规，偿债和降低风险的动作仍可模拟。
- 金额按 6 位定点，整股 1 股，普通金额四舍五入至微美元，成本向上、可买数量向下取整，所有组一致。不允许借费用透支。按参考开盘价成交，分拆扣佣金、半点差、滑点一次。单因素改变总 bp 时保留 C1 的 1:1:3 占比，其余条件固定。第 2 阶段与恢复都按交易前 NAV 算目标。冷却从实际执行或已处理事件日算起，后续完整 N 个交易日抑制同阶段重复动作，抑制记录不重启冷却。缓冲未成交不得伪记成交。恢复或同日多信号冲突时取风控允许的较低敞口。
- B5p 条件为 VIX 触发且（SPY 低于 MA200 或 20 日年化波动大于 25%）。B6 以上一收盘判定趋势状态改变时调整。20 日波动用 21 个连续有效收盘的 20 个简单收益、样本标准差乘 sqrt(252)。市场状态按上一日 60 日收益分组，超过 5% 为上涨，低于 −5% 为下跌，其余震荡。MA 与波动另列。低波动牛市单列上涨且 20 日年化波动不高于 25% 的子集。
- 事件周期从首次合格穿越至满足恢复条件止，两阶段合并只计一个周期，阶段覆盖各记一次。纯 NO_OP 独立列出。locked 完整周期要求起止均在锁定区间。样本充分度按 U/L 分开判定。换手取各执行日成交绝对额除以当日交易前 NAV 后求和，开仓另列。阈值按未四舍五入的指标判断。bootstrap 以 PCG64 和 18 为种子，各块长独立重置，使用非循环连续块，起点等概率有放回抽取，拼足 N 后截断，所有对照共享索引，百分位用线性插值。区间无定义不能判通过。
- 年化收益差均为 P0 减基准。完整 OOS 分别需 ≥−2pp 和 ≥−1pp，锁定期相对 B0 需 ≥−2pp。统计门槛未过但数据充分时记 HISTORICAL_UNSUPPORTED，并保留方向性结果。缺执行价、总回报或最低样本标记 DATA_INSUFFICIENT，可单独展示价格收益诊断。L1 历史快照不得标为 L2。历史数据早已可见，locked 代表本实验流程锁定。无真实前瞻资料不得声称实时有效。
- 监控 252 日任一指定基准的 dSharpe ≤ 0，或相对 B0 的 dCAGR < −2pp 时触发失效判定。成本复核按有成交月份的实际估计单边成本除以成交额，连续两个月高于 C1 的 5bp 时提示，缺成本证据则报告未知。数据阻断作为运行原因独立于证据状态。禁止自动恢复、调参或改变任何真实仓位。

## 4. 冻结实验细则

### 4.1 R18 分层证据与范围

**工程通过 ≠ 策略有效。** 分离两个状态字段：

- engineering_status = NOT_RUN / PASS / FAIL / BLOCKED。
- evidence_status = NOT_RUN / DATA_INSUFFICIENT / HISTORICAL_UNSUPPORTED / HISTORICAL_SUPPORTED / PROSPECTIVE_OBSERVING / REVIEW_REQUIRED / INVALIDATED。有效性仅针对固定策略版本、数据版本、实验组合/成本/期限；不是获准交易。

| 证据 | 可得结论 |
|---|---|
| L0 合成算例 | 规则、会计、无未来数据、失败和隔离路径正确 |
| L1 历史冻结快照（当前可做） | 在既定历史可重建市场数据、假设成本下，评价时间顺序 OOS；不是历史真实可得证明 |
| L2 历史严格 PIT | 每项输入具有真实首次公开/入库和版本，回放时知晓；无记录不得标成 L2 |
| L3 前瞻纸面观察 | 自冻结之日起按实际取得的信号、下一可交易价格、模拟成交和实际估计成本留存；不得回溯改信号 |
| L4 实账 | 本任务不在范围 |

R18 优先验证 **VIX 作为 SPY 战术暴露/现金/融资复核信号**，不验证 VIX 交易、不验证个股基本面或跨资产完整组合、不评价真实持仓。R17 的四维历史数据不足，提交专门 coverage 结论 NOT_TESTED（不是 0 分或未通过），另用合成契约证明缓冲机制；将未来 R17 四维独立、时点化档案作为研究输入扩展接口。长期核心仓不因短期策略自动转仓或出售。

### 4.2 数据审计：必须先于回测

#### 4.2.1 安全提取与 manifest
Codex 在用户拥有数据的本机上运行。CLI 强制显式 `--cache-db`、`--vix-db`、`--as-of`、`--output-dir`；路径存在且只读，拒绝默认生产 db、owner book 作为输出路径；禁止在线抓取、缓存刷新、账本打开、通知、.env 中凭据使用；禁止写源数据。使用 mode=ro、PRAGMA query_only=ON、只读事务；WAL 活跃时禁止仅复制 .db 而忽略 WAL；用一致性 SQLite 只读快照或停写后提取经济字段，记录两档案读取时间/源版本，若读前后发生修改则拒绝同一运行。输出目录在独立 research sandbox。

用明确截止日 2026-12-28（美东 session）构建 XNYS 标准交易日序列，校验交易时段、节假日/提前收盘/DST；VIX 日线收盘发布时间可能晚于 SPY 常规收盘，信号最早在 VIX 收盘实际可获知后生成。回顾快照模式只作“当日收盘之后可知、下一常规开盘之前可知”的**待验证市场发布时间假设**，若实际 observed 晚于下一开盘不能称为 PIT。严格模式用真实 available_at/observed_at，时间晚到则顺延或按冻结规则取消，并保存原因；不把补录 observed 改成过去时间。

SQL 示意（参数绑定，按 schema 检查）：

    SELECT date,open,high,low,close,volume,source FROM ohlcv_daily
    WHERE symbol='SPY' AND date BETWEEN ? AND ? ORDER BY date;
    SELECT day,close,observed FROM observations
    WHERE day BETWEEN ? AND ? AND observed <= ? ORDER BY day,observed;

VIX 同日多版本选择 as_of 截止前最新记录；若 observed 多格式需 Python 转 UTC 比较，不能依赖混合字符串词典序。档案优先，缓存 fallback 单独列出且无 PIT 证明；主 1260 日实验要求完整、同定义 Cboe VIX。无法确认来源的价格记待核实。不得把 source='test' 的合成 fixture 混入实际行情。

`data_manifest.json` / `coverage.csv` 含：
- snapshot_id/content_sha256、源码 commit、研究规则/配置 hash、交易日历版本、时区、各数据源、extract_at/as_of、输入日期范围、记录数、字段定义、拆股和分红口径。
- 交易日级 expected、VIX close/availability/source、SPY O/H/L/C/source、分红或 TR、缺口类型（ABSENT/INVALID/DUPLICATE/WRONG_SESSION/LATE/UNKNOWN_SOURCE）、完整率、首末日、前后缺口。
- 价格有限且 >0、OHLC 逻辑 high >= max(open,close) / low <= min(open,close)、volume 非负、重复、非交易日、拆股异常、跨源价格尺度；检查缓存中 open=0 的默认填充值。
- 早期两缺口是否仍存在；若修复需来源、日期、字段和新快照 hash，不修改源库；数据修订不覆盖旧运行。

#### 4.2.2 验证窗口与缺口政策

- 主实验：从截止日向前取**恰好 1,260 个期望 XNYS session**，不是取 1,260 个非空交集（后者会隐藏缺口）。首日由本机日历生成，不凭记忆填日期。预期两收盘字段覆盖 100%；实际 open/分红覆盖尚需检查。若少于 1260 或中间缺一条，输出 DATA_INSUFFICIENT，不拼接或跳交易日。
- 缺信号（VIX 或必要指标价）：不能判断穿越，本日无新调仓；保留风险监控、日志；不得跨缺口触发。缺执行开盘：取消该次交易或明确延迟（主版取消，不到下一根偷偷成交）。缺估值价：记 NULL，当日/P&L 与相邻收益不可评；连续主 OOS 失败，允许单独报告可审计的完整子段，不补 0、不 forward fill、不以次日价代替。
- SPY 总回报：优先用一致拆股处理的可执行原始/拆股调整开盘与收盘，加真实除息/现金股息和支付日可得性（禁止重复计入）。若只有全回报复权 OHLC，单独标明合成总回报/非原始成交价；主执行模拟应使用同一价格刻度并与现金分红核对。若无分红数据则运行 PRICE_ONLY 并与相同口径基准比较，不能作为扣除全部真实成本的有效结论。只有 close：额外探索使用信号后下一交易日收盘模拟并延后持有生效，不假造开盘。
- 2008/2020 压力期不在近五年主验证窗口；从本机更老缓存逐窗重新审计 2007-10~2009-06、2020-02~2020-06、2022-01~2022-12、低波动牛市（训练中冻结状态定义）。2009-08-11、2015-04-09 的全历史缺口不必然污染前两个压力子段：需检查各子段和 warmup 是否完整，另做独立证据，不与主 OOS 合并、不可补值。1990~SPY 缓存首日：VIX 单变量覆盖不可冒充 SPY 策略历史。全历史前高因缺口不能认定，使用明确起点的窗口内累计高点。
- MA200 需要 200 个连续收盘；252/756/1260 VIX 百分位需要足够连续本源样本，可从主窗口前真实 VIX 档案取得独立预热，主窗口内不足时标 NULL；百分位不能全样本 rank 或逆向补齐。过去 1/5/20 变化、20/60 日波动同理。除主历史截点，其他日期为拟定审计范围，非已核实行情覆盖。

### 4.3 冻结实验协议（仅研究）

本次已确认，首次计算或展示 OOS 结果前须固化 `protocol.json`，canonical JSON hash。修改阈值、基准、成本、判断门槛或样本划分必须新版本；既有 OOS 一旦被浏览或用于策略构思，只能称历史伪样本外，未来新数据才是真正未知样本。预注册候选与失败标准。所有实验（包括放弃、失败、零交易）都记录。

#### 4.3.1 索引划分（1-based，含首尾）
主样本 1260 个交易日；每年约 252 个交易日（年化 convention）。主规则不拟合收益标签，训练用于估计可用性/风险与可选 challenger；初始 504+126 用来设计和验证（如已见结果如实降低置信度），后续只前移。最后 252 为锁定留出。

| Fold | 训练 | 验证 | OOS 评估 |
| --- | --- | --- | --- |
| F1 | 1–504 | 505–630 | 631–756 |
| F2 | 127–630 | 631–756 | 757–882 |
| F3 | 253–756 | 757–882 | 883–1008 |
| F4 | 379–882 | 883–1008 | 1009–1134（锁定） |
| F5 | 同 F4 冻结 | 同 F4 冻结 | 1135–1260（锁定） |

- F1–F3 滚动只可访问测试日前的数据，训练验证只能为预注册的自适应 challenger 选择；**主规则 20/16 在所有 fold 固定且不选参**。旧 OOS 成为后续训练/验证时只允许按冻结算法自动更新 challenger，不可反向修改已评估 fold。F4/F5 共用锁定配置（不使用 1009–1260 对模型拟合/选参）。不得挑选已看 OOS 表现最佳版本作为本次成功。如果以后选择新版本，已观察区间归为历史，需另开未知 holdout/前瞻。
- 每个预测/事件标签的结束日期必须 < 验证/测试期起始日；如果用未来 1/5/20/60 日收益作为标签，隔离对应 lookahead（如 60 日 purge，禁止跨边界训练标签），标签未到期不纳入。纯无标签 VIX 状态规则无需凭空丢掉 60 天。训练状态/指标允许向前读取先前历史作为 warmup，不计测试收益。
- OOS 为 630 个连续交易日（不重复）：各日计入一次。以第 630 日收盘建立各场景共同的合成期初持仓（按同一价格和初始费用模型，核心与主动股数固定；非实际历史成交，不计为策略信号）；用第 630 日交易前初始 NAV 为收益分母，初始费用归入第 631 日收益并另列。第 630 日收盘信号可在第 631 日开盘执行；隔夜跳空由该合成期初持仓承担。不同投资基准的期初政策差异显式说明。主连续资金曲线携带 shares/cash/debt/pending/state，禁止每折归零/强制平仓；fold 指标用该段期初 NAV 归一化，为诊断另可附独立起点试验但不拼接。再对锁定 252 日单列结果。初始化费用计一次，初始状态与首次真实信号动作明确区分；不对同一成交重复收费。回撤指标分全程 peak 与折内重置 peak；不把折内数取平均当作全程 MDD。

#### 4.3.2 本次预注册 VIX 规则、仓位与恢复

模拟独立美元账户 NAV0=100,000（独立研究资金）。核心初始 70% NAV 的 SPY 份额保持不变（除拆股/分红）；战术仓 SPY 初始 30% 或 50%，现金/债务按自融资恒等式。研究只允许多头、无追加保证金/外部现金流、初始杠杆场景仅用于评估退出已有融资，不是加杠杆建议。统一开仓费用与融资，现金缓冲/最终仓位计算使用实际 NAV。核心不出售，目标低于核心价值则只卖可用战术仓并记录 limited_by_core，不能标达到目标。杠杆场景：
- U：现金出资 SPY 100%（核心 70%、战术 30%，无融资）。
- L：SPY 120%（核心 70%、战术 50%，初始借款目标 20%），所有额外杠杆只在实验初始存在；费用使精确比例有微小偏差，求可行股数不超预算；不得自动追加借款。若融资、保证金、负 NAV 等约束失效，停止该模拟并标风险违规，不向实账发起清仓。

默认 thresholds hi=20, lo=16，严格 prev >= level AND now < level。21→20→19 在 19 触发 20；17→15 触发 16；21→15 合并事件，15→14→16 不重复；重入需要真实上穿/从相应阈值以上再次下穿，不因数据缺失或重启伪造。
- 第一阶段：只对 L 的已有融资做降低杠杆复核；按当前成交前净值将 gross exposure 目标降至最多 100%，必要时额外卖出战术份额覆盖本户剩余借款；卖出所得扣成本后先偿债，不能重复记作现金。U 下第一阶段为 NO_OP；现金目标不自动扩大。
- 第二阶段：目标 SPY exposure <=80% NAV（现金目标约 20%，若仍有贷款先偿还，核心保护/冻结资金/预算优先）。若双穿越，合并成一次净动作，先偿债、后留现金。实施按目标差额的可执行股数而不是每次再卖出固定 20%，避免同一阶段反复减仓。若本来已 <= 目标，不反向购买；保留真实状态。
- 恢复规则（已冻结的研究假设）：当已进入阶段且连续 5 个完整 session 20 <= VIX <30、SPY close > MA200、20 日收盘收益波动年化 <=30%，可把战术仓恢复到最多 100% 未杠杆总敞口，使用可用现金；不恢复初始杠杆、不因 VIX 急升自动放宽额度。仅在状态转换时处理，不每日维持目标。状态恢复目标与主减仓规则均纳入预注册及敏感性。低位持续不输出重复卖出。
- 默认再触发冷却 5 个完整交易日（以实际执行/已处理的 discretionary event 为锚）；冷却期间若更严格第 2 阶段可处理，硬风险提示不受缓冲/冷却吞掉。冷却中普通事件记录 SUPPRESSED，不延迟复造。幂等 key snapshot/rule/arm/strategy/decision_session + stage set；恢复时保留 pending/last_action/state。
- 缓冲：仅当拟模拟成交金额严格大于 NAV × 1% + 预计往返成本（等于保持）才做普通调整；在 R17 风格的风险或证伪拦截出现时输出 priority risk review，不自动清仓。R17 native 连续仓位输入 cost/slippage 是每股定点金额，研究成本由 bps 换算为每股，往返计划门槛和单边实际成本分开；明确本规则是 R17-inspired VIX 专项而非历史四维验证。
- 对折中出现新的高风险信号或融资违规，不生成真实指令；模拟记录不得带券商订单字段。

#### 4.3.3 对照组（全部走同一时钟、估值、成本、资金约束）

每个场景 U/L 均跑主策略与对照，按组分别汇报。主比较对象不是事后收益最好的组，而是预注册的同场景维持现状 B0 和简单降风险 B2；SPY B1 为市场机会成本基线。基准资金约束差异公开。

| ID | 规则 |
| --- | --- |
| B0 原组合不调整 | 同初始核心、主动仓、现有融资不调整（现金利息/融资利息、分红一致）；不因策略信号重置。 |
| B1 SPY 买入持有 | 100% SPY、无借款，不需调仓；U 与 B0 可能相同，保留但不当独立证据。L 比较时初始杠杆不同，明确。 |
| B2 固定现金 | 80% SPY/20% 现金、无贷款（初始化一次性退出 L 的贷款及相应成本）；每月首个交易日按上一收盘下单，在统一缓冲/核心/约束内恢复目标；用于识别单纯降 exposure 带来的回撤下降。另报不再平衡版本作敏感性。 |
| B3 仅下穿20 | 只行第一阶段，之后相同恢复规则，不做第二阶段；U 可能是 NO_OP。 |
| B4 仅下穿16 | 只行第二阶段（有贷款则先偿还），相同恢复规则。 |
| B5 VIX + 趋势/估值/组合风险 | 完整版需要历史时点化估值、完整组合持仓/风险等，本次缺则 NOT_TESTED；可另跑 B5p 代理：VIX 两阶段且 SPY < MA200 或 20 日波动年化 >25% 时才降低战术仓，恢复同主方案，缺项不发信号。明确不是估值或真实组合风险验证。 |
| B6 简单趋势 | SPY 上一收盘 >= MA200 时目标最多 100% SPY，低于时目标核心 + 现金（战术 0）；不恢复杠杆，执行同缓冲。用于排除简单趋势已解释的优势。 |
| P0 主实验 | 两阶段 + 固定恢复/冷却/缓冲（本节两阶段规则）。 |

所有组以相同初始总净资金估值并同一市场收益数据；目标计算遵循核心份额锁定，对比初始建仓收费、交易成本和实际暴露；B2 有明确初始政策差异。再列平均和中位暴露、beta（同源 SPY 超额收益回归）、每年暴露和现金比；可选预注册 risk-matched 80% 固定/训练估算目标权重（不能用 OOS 平均仓位反向调基准）。记录哪些基准等价、哪些 unsatisfied。若固定现金目标受核心涨幅限制，记录实际 exposure 而不是假造恒定比例。

### 4.4 自融资模拟与成本

#### 4.4.1 时间顺序与计算口径
交易日 d-1 收盘全部必要字段可获知后生成 target review；d 的 NYSE regular open 执行（有真实 open/及时信号）。事件发生在 d 收盘最早 d+1 成交。序列为：
1. 上一 close 对持仓估值，保存 NAV_{d-1}；按跨日 elapsed calendar days 对上一收盘 cash/debt 计提利息（ACT/365，节假日和周末不漏）。股息按明确除息/支付及应收口径处理，税费不确定则不捏造。
2. 用 d open 给旧持仓重估（隔夜跳空由旧仓承担），冻结前收决定的目标；以 d open 和实际可用现金/价格重算成交股数，**不能把 d close 用于 d open**；先偿债，再留现金；无融资新增/卖空。执行成本按实际单向成交收取；优先预算，不得通过扣费后负现金隐式加杠杆。
3. d close 对新持仓估值，NAV_d = shares × close + cash + accrued_receivables − loan。组合回报 r_d = NAV_d / NAV_{d-1} −1；费用不能重复从收益再扣一次。若 NAV<=0、价格非有限、约束无可行解，报告原因并停止相应实验。固定点 Decimal/Money 或整数 cents + microshares；定义舍入向保守值，误差上界明确。统计浮点可用，禁止跨金额边界。
4. 保存 d 日收盘信号供下一可交易 session。无交易记录也留状态、原因、可用性。

`trade_notional = abs(delta_shares) * mid/open`。两种等价实现择一：按 adverse fill 计滑点（买 open×(1+spread_half+slip)，卖 open×(1−...), 再扣佣金）；或按 open 成交并分别扣等价费用。不能两种都扣。Roundtrip estimate 仅决定缓冲，实际只在成交日收单边成本。不计最终强制平仓（主结果按市值估值），另列可变现净值压力（若平仓则全组同口径）。资金净流自融资，卖出净款债务偿还 + 现金增量，借款利息计入债务或现金一次。

#### 4.4.2 成本方案（假设，不是券商真实费率）

| 场景 | 佣金/每边 | 半点差/每边 | 滑点/每边 | 合计每边 | 现金年息 | 融资年息 |
| --- | --- | --- | --- | --- | --- | --- |
| C0 理想/归因 | 0 | 0 | 0 | 0 bp | 0% | 0% |
| C1 主 | 1 bp | 1 bp | 3 bp | 5 bp | 2% | 6% |
| C2 不利 | 2 bp | 2 bp | 6 bp | 10 bp | 1% | 9% |
| C3 压力 | 5 bp | 5 bp | 15 bp | 25 bp | 0% | 12% |
| C4 极端 | 10 bp | 10 bp | 30 bp | 50 bp | 0% | 12% |

冻结税费模型：交易税/监管费、每单最低佣金和市场冲击若有可追溯费率可建扩展情景；现阶段为未计、非完整实际成本。用现金收益与融资利息分项报告；可选授权历史逐日现金/融资曲线只能按已公布时间向后应用并记录来源，不能用当前费率伪作历史。现金机会成本 = 同口径 SPY 基准相对 NAV 的结果差异；辅以逐日 lagged cash weight × (SPY return−cash return) 作为解释性归因（不把这项当作实际费用或重复扣除）。融资节省与现金拖累分开；总成本、bps/年、成本前后差异、净收益均报告。大规模实际成交容量与税后的财富效果未验证。

压力测试：主历史真实隔夜 gap 直接计量；另合成 -5%/-10% overnight 独立压力，波动/滑点 ×2~×5；单 SPY 无跨资产相关性结论，另以完全合成多资产风险样本（相关系数 .6→.95→1、独立冲击和预算）验硬约束，不宣称真实组合。跌停/停牌假设当天不可交易，保持原仓、记录无法执行；只回放合成状态。

### 4.5 敏感性、统计指标、证据标准

#### 4.5.1 固定实验矩阵
主阈值 (20,16)；一因素扰动（其余默认）：
- hi ∈ {18,20,22}，lo ∈ {14,16,18}，约束 hi>lo；二维全矩阵 8 个有效组合（18,18 无效）；
- stage2 target ∈ {70%,80%,90%}；恢复确认 ∈ {3,5,10} session；冷却 ∈ {0,5,10}；
- buffer ∈ {0%,0.5%,1%,2%} NAV（成本仍计）；趋势 MA ∈ {150,200,250}；恢复波动上限 ∈ {25%,30%,35%}；
- 成本 0/5/10/25/50 bps，现金年息 0/2/4%，融资 6/9/12%；费用单因素及联合 C0–C4。执行延迟 next-open vs next-close vs next-next-open，结果分别标明；不要换成最有利价格。
- 所有主/对照和敏感性输出同一实验表；不要无约束 Cartesian 爆炸。8 个阈值组合 + 其他 OAT（去重，以 canonical 参数 hash）× U/L × C1；成本压力 C0–C4 对主和全部基准；固定名单，不允许看 OOS 后剔除失败参数。敏感性是诊断、**不是选择器**。后续版本若实现训练期选参挑战者：先固定小网格和目标（净 Sharpe、同分取更低 turnover，再取字典序），只训练/验证、预注册并独立报告；不影响 P0。可选报告邻域通过率和对成本的 break-even，所有候选都保留。禁止发布单一最高收益排名作为策略证明。

#### 4.5.2 指标字典
共同日期、同一资金及成本口径、同一 benchmark， full OOS 与 fold/locked 分开。主按净 NAV：
- CAGR = (NAV_end/NAV_start)^(252/N)−1（N=有初始 NAV 后有效收益交易日数；有缺口不能冒充连续）。附累计净回报，收益差以百分点记；比较期初归一化财富。
- MDD = max(1 − NAV_t / max_{s<=t} NAV_s)，正值表示损失；包含前置期初 NAV，列 peak/trough/recovery；未恢复记未完成+截至样本末天数。
- vol = std(r,n−1)×sqrt(252)；Sharpe = sqrt(252)×mean(r−rf)/std(r−rf)，以同一现金参考利率按实际日间隔存储，零方差/样本不足为 NULL；Calmar = CAGR/MDD（MDD=0 不硬造无穷大）。
- 极端损失：最差交易日、最差 5/20 日复合收益、日 95% ES（尾部样本数与口径）、压力子段，所有样本数明确。5/20 日重叠窗口标注相关，不独立计数。
- turnover = sum(abs(executed trade notional)) / 相应日交易前 NAV（双向金额累计的单边换手，并明确初始建仓是否另列）· 年化 ×252/N；成交/信号/合并穿越/拒绝/缓冲/错过数、净成本、现金利息、融资利息、现金机会成本、曝光和累计活跃周期。
- paired daily excess、年化 tracking error/IR（零方差 NULL）、主/各策略日收益相关性/共下跌期相关性、 beta；不要从 VIX 与 SPY 两序列推断真实组合的相关性。
- 预先定义市场状态（上一日收盘/MA200、20 日波动阈值、过去 60 日收益正负和绝对值 <=5% 定义震荡；冲突按固定优先级或分维度列出，不用未来价格分类）；各状态 n / distinct cycles、风险收益。历史 2008、2020、2022 压力另列，不能伪造数据或拿历史补录当未来未知。

#### 4.5.3 统计与策略有效性门槛（已冻结）
首轮目标是风险调整优势并限制机会成本，不要求任何行情都跑赢 SPY。主比较 P0 vs B0（同初始场景）及 B2（低暴露对照），B1/B6 为额外诊断。U/L 分别判定，不互相补救。设 `dSharpe=S(P0)−S(B)`、`dCAGR=CAGR(P0)−CAGR(B)`、`MDD_reduction=MDD(B0)−MDD(P0)`。对完整 OOS C1、同交易日且可核实的可执行价格及总回报：
1. dSharpe vs B0 及 B2 均 >=0.10；vs B0 MDD 降幅 >=2 个百分点且相对改善 >=15%（若 B0 MDD=0 不能假定改善）；dCAGR vs B0 >=−2 个百分点/年、vs B2 >=−1 个百分点/年。若仅改善 MDD 而不能胜过 B2 的风险调整收益，结论为降暴露有效、择时优势未证。
2. 至少 3/5 fold dSharpe vs B0>0，锁定 252 日合并 dSharpe vs B0、B2 均>0 且 MDD 不高于 B0，净 CAGR 差 vs B0 >=−2pp。F4/F5 不允许重调；fold 太少/Sharpe 无定义不计通过。
3. C2 下 P0 vs B0 Sharpe 差仍 >0、MDD 不恶化；C3/C4 单列失效成本边界。阈值邻域至少 70%（8 组至少 6）满足 C1 OOS dSharpe>0 vs B0、MDD 不恶化、dCAGR>=−2pp；邻域不用于选出最佳参数，70% 为研究门槛不是统计置信。
4. 预注册配对 block bootstrap：固定 seed=18、5000 次、主块长 20 个连续交易日，10/60 天敏感性；按共同日期对所有策略、基准、rf 同步采样，保留局部依赖，重算 dSharpe/dCAGR 和重建 NAV 的抽样 MDD，分别报 95% percentile CI；不对独立日简单重采样，不以 bootstrap 路径当实际交易路径。主 dSharpe vs B0/B2 下限均 >0 作为强证据，其他多重比较只探索展示/注明多重检验；若 CI 跨 0 则至多“方向性历史证据、未确证”。区间不能消除单历史路径/研究者事先见过市场的问题。
5. 证据最低门槛（防止 1260 行虚假充足）：完整 OOS 630 日和 locked 252 日、至少 10 个互不重叠的真实触发-恢复/结束周期（周期从首次合格穿越开始，恢复后结束；末尾未结束单列），OOS 两阶段各至少 5 个独立可执行或有明确约束原因的信号事件、locked 至少 2 个独立完整周期；报告实际交易/NO_OP 数，主策略至少 5 个实际调仓事件，否则观察不足。必须包含至少两个上一日定义的不同市场状态，每状态 >=60 日；压力期不足明确限制。若数据仅价格收益、无分红或可执行价/PIT 不足，先报告 L1 探索，不冒充完整、严格有效；仅 L1 可标 HISTORICAL_SUPPORTED 的限定结论（完整总回报与可执行价及上述门槛通过），不能标 PIT 或批准上线。
6. 不满足样本最低条件为 DATA_INSUFFICIENT；数据充分但收益或稳健性门槛不满足为 HISTORICAL_UNSUPPORTED（包括正收益但低于等暴露基准）；工程、账务、时点、越权违规 engineering_status=FAIL/BLOCKED（不发布有效性），不是策略的统计亏损。不能改口降低 gate 以达成 R18。本轮使用上文已冻结参数和门槛。

#### 4.5.4 未来模拟持续监控/失效
前瞻从冻结后新交易日开始固定输入版本和真实时间，按 63/126/252 日滚动看 coverage、净 dSharpe、净 dCAGR、MDD、turnover、cost、触发频率；至少 126 日、5 个独立执行事件后才可评衰减，不足 NOT_ENOUGH_OBSERVATIONS。月末只读生成研究报告；不设自动任务/通知。本轮预注册规则：
- 任何缺必要输入、来源晚到、无有效价格、失效审批/未来数据：当次模拟/review 暂停，状态 DATA_BLOCKED/REVIEW_REQUIRED，记录可恢复日期，不自动下单；无效 NAV/成本或越权为工程失败。
- 硬风险上限、证伪、实际/假设融资约束超限：立即暂停研究动作、保留提示。没有用户批准的实盘阈值；研究示例 gross 不超初始限制、新债务增量禁止；模拟账户约束与真实账本无联系。
- 有 126 日且达到事件数时，如果连续两个互不重叠 63 日窗 dSharpe vs B0<=0 且净累计超额<=0，进入 REVIEW_REQUIRED；完整 252 日 dSharpe vs B0/B2<=0 或 相对 B0 的 dCAGR < −2pp/年、或一次明确预注册证伪（如成本后稳健性失效）标 INVALIDATED/建议停止模拟策略。连续两次窗口（例如每月）假设成本边界被突破则复核成本。滚动窗口重复样本不能当独立证据；报告全量。
- 仅研究状态停用，不触发旧 live kill switch；不得自动加杠杆、清仓、切换策略或修改参数/实盘 watchlist；恢复需新的人工确认、数据修复记录、冻结新版本、独立回放及新前瞻窗口，旧结果永久保留。失效是实验证据状态，不是对持仓的交易命令。

## 5. 严格验收和交付

下表保留原始 44 个 ID。每个 ID 映射到一个或多个实际运行的 pytest node ID 或 Rust test 名称。测试断言必须覆盖该行各分支。P04 在本轮分成 P04-CLI 和 P04-Web。前者测试只读查询、写入越界、重复请求幂等及暂停隔离。后者仅在有 Web 功能后执行，本轮明示 DEFERRED_WEB，不新建 Web 功能，不标完整 P04 已通过。原 43 个非 Web 专项与 P04-CLI 都必须有执行证据。合成 fixture 验工程契约，真实数据复查按独立证据列记录。不要拿测试数量替代覆盖矩阵。

| ID | Given / When | Then |
| --- | --- | --- |
| D01 | 参考 XNYS 1260 边界、VIX&SPY完整 | 期望 1260/有效 1260；最后日2026-12-28，起点由日历算；fold不受自然日数影响 |
| D02 | 删除一个中间 SPY close，VIX 均齐 | 1260 expected/1259 valid；日期可追溯，主报告 DATA_INSUFFICIENT，不能 inner join 变 1259 然后当完整 |
| D03 | 删除 VIX 相邻前收，序列21→缺失→15 | 无任何下穿；保留缺数据原因及独立风险检查 |
| D04 | 缺 SPY open（或 0）且信号有效 | 不模拟 open 成交；取消并标记，主可执行 coverage 不足，close-only 作为不同情景 |
| D05 | 同日 VIX 两版、晚于 cutoff 的修订 | 选截止前版；历史严格模式由真实 observed 判断，补录不能被提前使用 |
| D06 | 缓存晚补入 2009-08-11/2015-04-09 | 旧快照及旧结论不变，新快照另报；修复原因和来源可追溯；超长回撤未获足够历史不能输出全历史 |
| D07 | 非交易日、重复、非法价、分红未知、不同刻度 OHLC | 拒绝或明确标记；价格收益模式降级，既无股息也不伪填已知为零 |
| D08 | DST、节假日、提前收盘；VIX 收盘晚于 SPY | 使用 XNYS 后一可交易 regular open 和可得时间；过期/晚到拒绝；时区不能改变 session |
| D09 | 1990 起 VIX、SPY 仅 2006 后/主近1260 | 2008/2020 独立审计（warmup 含在内），只用同一区间共同覆盖；无 SPY 的年份不模拟 |
| W01 | 1260 日、F1..F5 | OOS 630 个交易日无交叠；锁定252；F5 使用F4冻结版本；无训练标签跨越测试 |
| W02 | 修改 OOS 任意未来价格，重算 earlier dates | 截该日之前的信号、选参、现金/成交及 NAV 完全相同；后续结果允许变化 |
| W03 | 训练标签为 60 日 forward return，训练尾不足 | 标签结束跨切点 purge/标 pending；不泄漏；主无标签规则不无故删日期 |
| W04 | 故意把 OOS 最优阈值写回候选主参数/改成本 | hash 和版本冲突，拒绝旧 run_id；已评估 OOS 不能再当未知测试 |
| W05 | F1末有持仓、债务、pending及冷却 | F2开端接续同一状态；拼接净 NAV 等于不分折一次运行，成本不重复 |
| S01 | 21→20→19 / 17→15 / 21→15 / 15→14→16 | 分别仅20、仅16、合并两阶段一条事件、无新；同 R15 契约 |
| S02 | 持续低 VIX、边界反复穿越、cooldown5 | 无重复出售，suppressed可追溯，冷却不吞更严格阶段与风险提示 |
| S03 | U/L 且 phase1、phase2 | U第一阶段NO_OP；L先偿债，第二阶段留现金；目标受核心锁定与现金限制；不出售核心、不新增融资 |
| S04 | VIX升到40 / 恢复条件满足5日 | 前者不自动加杠杆；后者仅使用可用现金恢复最多100% exposure，贷款不重建 |
| S05 | 四维全0.4/全0.8、maximum10%；fundamental缺或与macro同源 | 原R17 4/8%黄金不变；证据不全不可生成有效历史四维仓位，不变相重权 |
| S06 | 差额 = buffer+往返费用；比其大一最小交易单位 | 前者保持，后者才允许普通模拟；hard risk/invalidated 始终优先提示 |
| S07 | 核心市值已经>目标，主动仓不足 | 只卖实际主动仓可售量，标 limited；不得卖未来/pending、不得宣称达到目标 |
| C01 | NAV1000，8股×100，现金200；次日open110，卖2股，50bp总单边费，close120 | overnight+80；成交额220、费1.10、现金418.90、6股close720、NAV1138.90、收益13.89%；绝不使用close120成交 |
| C02 | 卖出100、费用2、本户债务60 | 净款98，偿债60，增现金38；偿债金额只记一次 |
| C03 | 买入/卖出等额10000，5bp/边，价格不变、零利息 | 各单成本5、合计10（实际股数及资金充足）；不得重复扣往返预估10 |
| C04 | 现金36500、融资36500，年息2%/6%，隔3个自然日，无价格变动 | 利息收入6、融资成本18；净−12；按上一余额只计一次 |
| C05 | 只有500可用现金、买入需500+费用；或含冻结/在途 | 缩量或不交易，现金不为负；冻结、负债等不重复扣减；不允许用他户偿付（若扩展多账户） |
| C06 | 成本全0 vs 高成本、无交易或同一固定交易轨迹 | 无交易执行费0；固定成交轨迹价格相同下高成本终值不高于低成本；动态轨迹可能改变，不错误硬断言整体单调 |
| C07 | 隔夜−10%跳空/停牌/负NAV | 旧仓承担gap，不用止损价成交；不可交易或 insolvent有明确状态，禁止自动真实清仓 |
| C08 | 有合成拆股/现金分红；含股息与TR复权价 | 拆股前后经济价值一致，现金股息计一次；重复计股息的输入模式拒绝 |
| B01 | 恒定 SPY、无借款、无成本/R17不触发 | B1净收益0、P0相同；Sharpe/Calmar零分母NULL；基准不虚增收益 |
| B02 | 全组同路径/日期/资金，L与U | 同文档初始化与资金口径；B0同起始暴露、B1市场基准；无借款组利息0；B2现金机会成本明确 |
| B03 | 仅VIX/SPY不存在估值与组合输入 | 完整 B5 和 R17预测力 NOT_TESTED；B5p 仅代理标识，无“真实组合全验证” |
| M01 | NAV100→120→90→120 | MDD25%；peak120、trough90，恢复最后一天；未恢复版本记 open，不记0 |
| M02 | CAGR/N=252，NAV100→110，风险基准全同收益 | CAGR10%；净超额0、IR分母0→NULL；频率一致 |
| M03 | 合成全负/零变动/小样本/收益异常 | 保留亏损、无策略活动、零方差和不足标记；不删除坏参数，拒绝 NaN/无限进报告 |
| M04 | 同seed/同blocks重复；两策略日收益完全相同 | paired bootstrap 一致、超额与差值为0（定义可用时）；不能按不同日期独立抽样 |
| M05 | 主收益正但不及B2；敏感性仅一个参数表现好；锁定期失败 | engineering=PASS可与HISTORICAL_UNSUPPORTED同时存在；禁止把回测正收益当有效 |
| M06 | 630观测但独立周期少/锁定期无信号 | DATA_INSUFFICIENT，即使回报很漂亮也不下成功结论 |
| P01 | 冻结后历史重跑两次、重启、并发 | run_key/经济 hash相同；事件唯一、无重复预算/记录、旧版可读 |
| P02 | 模拟崩溃、缺native、native契约不匹配 | 明确FAIL/BLOCKED，保留失败证据；不静默Python回退；恢复从专用库重放 |
| P03 | 临时数据 fixture 及真实账本哨兵（不可打开） | source SQLite 逻辑内容/文件 hash不变（稳定只读测试）；账本、真实持仓、旧交易状态、watchlist、定时任务均不打开/写入；无网络/broker/live/通知 |
| P04 | GET report、未授权研究写、重复 preview（若做UI） | GET零写入，owner/local约束，重复确认409；只写独立研究库；暂停不触发 kill switch |
| P05 | 126/252日模拟净优势衰减、成本越界、证伪；恢复请求 | 按冻结门槛生成 append-only REVIEW_REQUIRED/INVALIDATED；旧规则不变，人工确认新版本后才继续新模拟；真实账本零变更 |
| P06 | 报告查看/版本修订/备份恢复 | 工程PASS与有效性证据独立；所有失败与缺样本可查；报告可由对应快照及协议恢复，结果 not-run 不能展示绿色上线状态 |

### 5.1 必跑命令和复现

在隔离的项目开发环境按最新仓库约定安装依赖，更新必要的 native 锁文件后运行下列命令。若仓库改变了测试路径，先定位等价路径并记录。不得为变绿修改原黄金值、删除断言或放宽阈值。

```bash
cargo test --locked --release --workspace --manifest-path native/Cargo.toml
pipenv run install-core
pipenv run check-core
pipenv run pytest tests/test_pios_r18_data.py tests/test_pios_r18_protocol.py tests/test_native_r18.py tests/test_pios_r18_report.py tests/test_pios_r18_isolation.py -q -ra --junitxml=output/r18/acceptance.xml
pipenv run pytest tests/test_check_core.py tests/web/test_vix.py tests/web/test_continuous.py tests/web/test_studies.py tests/test_native_sizing.py tests/test_layer_boundaries.py tests/test_golden.py -q -ra
pipenv run pytest -q -ra
git diff --check
```

创建并实跑 CLI。下面是约定形式，按当前系统替换实际路径。没有可读本机行情时仍应使用显式标记为 synthetic 的完整 1260 日期 fixture 独立跑通 audit、run、replay、status、monitor。测试中使用合成输入模式的显式开关和独立目录，真实模式拒绝测试源。输出目录不得与输入、生产文件或以前已完成的实验混用。

```bash
pipenv run python -m scripts.pios_r18 audit --cache-db "$MARKET_DB" --vix-db "$VIX_DB" --as-of 2026-12-28 --output-dir output/r18/snapshot
pipenv run python -m scripts.pios_r18 run --snapshot output/r18/snapshot/manifest.json --protocol docs/pios/r18/protocol.v1.json --output-dir output/r18/run
pipenv run python -m scripts.pios_r18 replay --run-id "$RUN_ID" --research-db output/r18/run/r18.db --output-dir output/r18/replay
pipenv run python -m scripts.pios_r18 status --run-id "$RUN_ID" --research-db output/r18/run/r18.db
pipenv run python -m scripts.pios_r18 monitor --run-id "$RUN_ID" --research-db output/r18/run/r18.db --observations "$OBSERVATIONS" --output-dir output/r18/monitor
```

真实 monitor 仅在有专门提供的冻结后输入时手动运行。缺新数据时运行合成监控验收并把真实前瞻标为 NOT_RUN。真实 snapshot_cutoff 由提取器记录显式时区和真实读取时点，重放从该快照读取，不能把它设置为历史美东收盘时间。缺核心能力时明确非零退出；测试命令失败时定位原因、修复、重新运行受影响组并记录首轮与最终结果。CI 适配 Linux/Windows，未运行平台如实标出。新增验收禁用 importorskip、xfail 或静默跳过来宣称通过。

### 5.2 交付和停止条件

1. 输出可复现的 manifest.json、protocol.json、coverage.csv、folds.csv、experiments.csv、daily_nav.csv、events.csv、metrics.csv、sensitivity.csv、bootstrap.json、gate_report.json、report.md、研究库与独立回放核对记录。原始行情、库、个人路径和真实结果不得入 Git。仓库仅纳入代码、冻结协议、测试、必要构建改动与脱敏操作说明。
2. 提交 `acceptance_matrix.csv`，至少含 case_id、subcase、test_node、fixture_kind、expected、actual、status、evidence_path、reason。脚本核对 44 个原始 ID 无缺失，测试结果与原始日志一致。每项区分 PASS、FAIL、BLOCKED、NOT_RUN、DEFERRED_WEB。禁止硬编码 PASS。明确显示实测 Rust、Python、相关回归、全量回归的通过/失败/跳过，重叠测试数量不累加。若真实缓存不可得，D01/D06/D09 等真实复核另列 BLOCKED。
3. 最终回复列出每阶段实际成果与本地提交、运行命令和退出码、协议/快照/结果 hash、重放是否一致、覆盖清单、失败或阻断项、未测试环境、真实账本及交易路径未触达的测试证据。明确区分 A–D 工程验收、真实行情验收、U/L 策略结论和证据等级。未运行不填数，不承诺盈利。工程通过不要求策略跑赢。若有阻断，完成其余工作后报告最小缺项和续跑命令。
4. 交付止于 R18-D。不得擅自开始 E/F，改变冻结参数、修订投资规则、推送远端、触发通知或执行交易。
