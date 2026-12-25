"""Diagnose the extension loaded by this interpreter, without opening a ledger."""
import sys


def main():
    print(f"Python: {sys.executable}")
    try:
        import pios_core as core
    except (ImportError, OSError) as exc:
        print(f"无法加载 pios_core: {exc}", file=sys.stderr)
        return 1
    print(f"pios_core {getattr(core, '__version__', '未知版本')} · {getattr(core, '__file__', '')}")
    methods = ("holding_cycles", "current_holdings", "holding_summary", "broker_portfolio", "account_assets", "currency_assets", "intraday_report")
    missing = [method for method in methods if not callable(getattr(core, method, None))]
    if getattr(core, "API_VERSION", None) != 1 or missing:
        print("接口不兼容，缺少 " + ", ".join(missing or ["API_VERSION=1"]), file=sys.stderr)
        return 1
    print("持仓周期、当前持仓、标的汇总、券商合并估值、分户资产、分币种汇总和做 T 接口可用。")
    return 0


if __name__ == "__main__":
    status = main()
    if status:
        print("请在项目根目录运行 pipenv run install-core，安装后重启 API。", file=sys.stderr)
    sys.exit(status)
