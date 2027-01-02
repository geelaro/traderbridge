"""Diagnose the extension loaded by this interpreter, without opening a ledger."""
import sys


# Shared by local upgrades and both native CI runners. Check capabilities,
# not the package version, so compatible builds can also pass.
FEATURES = {
    "收盘策略回放": ("close_replay", "scan_daily"),
    "前瞻行情档案": ("pit_select",),
    "R18": ("r18_buffer", "r18_replay", "r18_metrics", "r18_bootstrap"),
    "持仓与复盘": ("holding_totals", "holding_breakdown", "holding_cycles", "current_holdings",
                  "holding_summary", "intraday_report"),
    "券商资产": ("broker_portfolio", "account_assets", "currency_assets", "usd_value"),
    "估值与绩效": ("sum_amounts", "portfolio_returns", "return_attribution"),
    "交易核对": ("position_after_fill", "reconcile_fills", "compare_positions", "compare_fills"),
    "研究与提醒": ("evidence_notices", "sim_notice_runs", "scenario_calibration",
                  "earnings_gap", "pe_rank", "event_returns", "reward_risk"),
    "组合风险": ("vix_market", "vix_simulation", "candidate_risk", "risk_contribution", "look_through", "original_value", "stress_balance"),
    "仓位与模拟执行": ("continuous_review", "size_long", "allocate_long", "check_long_band", "replay_long_order", "execution_delta"),
}


def main():
    print(f"Python: {sys.executable}")
    try:
        import pios_core as core
    except (ImportError, OSError) as exc:
        print(f"无法加载 pios_core: {exc}", file=sys.stderr)
        return 1
    print(f"pios_core {getattr(core, '__version__', '未知版本')} · {getattr(core, '__file__', '')}")
    compatible = getattr(core, "API_VERSION", None) == 1
    if not compatible:
        print("接口不兼容，需要 API_VERSION=1", file=sys.stderr)
    for feature, methods in FEATURES.items():
        missing = [method for method in methods if not callable(getattr(core, method, None))]
        if missing:
            print(f"{feature}缺少接口 " + ", ".join(missing), file=sys.stderr)
            compatible = False
    if not compatible:
        return 1
    print(f"已检查 {sum(map(len, FEATURES.values()))} 个可调用接口，覆盖" + "、".join(FEATURES) + "。")
    return 0


if __name__ == "__main__":
    status = main()
    if status:
        print("请在项目根目录运行 pipenv run install-core，安装后重启 API。", file=sys.stderr)
    sys.exit(status)
