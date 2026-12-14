"""Manual local control using the previous dashboard's mock broker wiring."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from utils.bootstrap import setup_runtime


def _switch():
    from broker import MockBroker
    from data.cache import CacheManager
    from live.kill_switch import KillSwitch
    from live.risk_controller import RiskController
    from utils.notify import Notifier
    from utils.risk import RiskLimits

    broker = MockBroker(initial_cash=10000)
    cache = CacheManager()
    notifier = Notifier(dry_run=True)
    controller = RiskController(risk=RiskLimits(), cache=cache, broker=broker, notifier=notifier)
    return KillSwitch(broker, controller, notifier, cache)


def main(argv=None):
    parser = argparse.ArgumentParser(description="本机 Kill Switch：模拟券商，不会平掉真实持仓。")
    parser.add_argument("action", choices=["status", "preview", "trigger", "reset"])
    parser.add_argument("--reason", default="")
    args = parser.parse_args(argv)
    reason = args.reason.strip()
    if args.action != "status" and not reason:
        parser.error("请提供 --reason")
    if args.action in {"trigger", "reset"}:
        effect = "写入暂停状态，不会平掉实盘持仓" if args.action == "trigger" else "解除暂停，可能恢复交易"
        if input(f"{effect}。原因：{reason}。输入 CONFIRM 继续：") != "CONFIRM":
            parser.error("操作取消")
    switch = _switch()
    if args.action == "reset":
        switch.reset(reason)
    if args.action in {"status", "reset"}:
        result = switch.get_state()
    else:
        result = switch.trigger(reason, dry_run=args.action == "preview")
    print(json.dumps({"broker": "mock", "result": result}, ensure_ascii=False, default=str))
    return int(bool(result.get("errors")))


if __name__ == "__main__":
    setup_runtime()
    raise SystemExit(main())
