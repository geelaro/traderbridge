"""Opt-in API worker for archived text and end-of-day red lights."""
from datetime import timezone, timedelta
import os
from pathlib import Path

from data import briefings, risk_delivery
from data.cache_base import default_db_path
from utils import feishu_channel as feishu, get_logger
from utils.market_calendar import latest_close

ROOT = Path(__file__).resolve().parents[2]
SGT = timezone(timedelta(hours=8))
logger = get_logger("scheduled_delivery")


def _briefing(path, now, destination, target, token, stopped):
    day = now.date().isoformat()
    slot = "08:00" if now.hour < 14 else "14:00"
    if now.hour < 8:
        return "early"
    row = next((r for r in briefings.history(path, day) if r["slot"] == slot), None)
    if not row:
        return "missing"
    version = row["version"]
    key = path, day, slot, version, destination
    plan = briefings.prepare_delivery(*key)
    if not plan["ready"]:
        return plan["reason"]
    text = briefings.delivery_text(path, day, slot, version, plan["digest"])
    access = token()
    if stopped():
        return "stopped"
    claim = briefings.prepare_delivery(*key, reserve=True, expected_digest=plan["digest"],
                                       expected_context=plan["context"])
    if not claim["reserved"]:
        return claim["reason"]
    receipt = feishu.send_app(target, access, text, f"pios/{destination}/{day}/{slot}/{version}")
    briefings.resolve_delivery(path, claim["attempt"], "delivered", receipt,
                               expected=briefings.DeliveryTarget(destination, day, slot, version))
    return "delivered"


def _risk(path, now, destination, target, token, stopped):
    day = latest_close(now).isoformat()
    plan = risk_delivery.prepare(path, destination, day)
    if plan["status"] != "ready":
        return plan["status"]
    access = token()
    if stopped():
        return "stopped"
    claim = risk_delivery.prepare(path, destination, day, reserve=True, expected=plan["previous"])
    if claim["status"] != "reserved":
        return claim["status"]
    text = f"【PIOS 风险提醒】{day} 美股收盘市场风险为红灯。请在工作台核对行情与风险指标。"
    receipt = feishu.send_app(target, access, text, f"pios/{destination}/{day}/market-red")
    risk_delivery.resolve(path, destination, day, claim["id"], "delivered", receipt)
    return "delivered"


def tick(now, stopped, previous):
    mode = os.getenv("TRADERBRIDGE_FEISHU_AUTO")
    if not mode or mode == "off" or os.getenv("TRADERBRIDGE_SANDBOX") == "1" or stopped():
        return {}
    try:
        path = default_db_path()
        if (mode not in ("briefings", "risk", "both") or not path.is_file()
                or path.name.endswith(".smoke.db")):
            raise ValueError
        _, target, app, secret = feishu.configured_target(ROOT, "app")
        destination = feishu.archive_alias(target)
        if destination != os.getenv("TRADERBRIDGE_FEISHU_AUTO_TARGET"):
            raise ValueError
    except Exception:
        if previous != {"config": "blocked"}:
            logger.warning("自动投递未启动，请核对应用渠道、目标代号和本机数据库")
        return {"config": "blocked"}

    result = {}
    for kind, action in (("briefings", _briefing), ("risk", _risk)):
        if mode not in ("both", kind) or stopped():
            continue
        try:
            result[kind] = action(path, now.astimezone(SGT), destination, target,
                                  lambda: feishu.app_token(app, secret), stopped)
        except Exception:
            # Once reserved, a transport or persistence failure stays unknown.
            result[kind] = "check_receipt"
    if result != previous:
        logger.info("飞书自动投递 %s", result)
    return result
