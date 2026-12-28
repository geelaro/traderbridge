"""Manually release one reviewed, archived briefing. Preview never contacts Feishu."""
import argparse
from datetime import date
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from analysis.briefing_delta import content_digest
from data import briefings
from scripts.briefing_target import archive_alias
from scripts.feishu_channel import ConfigError, app_token, configured_target, send_app, send_hook


def deliver(args):
    channel, target, app, secret = configured_target(ROOT, args.channel, args.chat_id)
    destination = archive_alias(target)
    path = args.db.resolve()
    if path.name.endswith(".smoke.db"):
        raise ConfigError("双报测试库不能用于正式发送")
    day = args.day.isoformat()
    key = path, day, args.slot, args.version, destination
    plan = briefings.prepare_delivery(*key)
    plan.update(channel=channel, destination=destination)
    if not plan["ready"]:
        return plan, 1

    row = briefings.edition(*key[:-1])
    if not row or content_digest(row["content"]) != plan["digest"]:
        raise ConfigError("简报已变更，请重新预检")
    text = row["content"].removeprefix("\ufeff").strip()
    if not text or len(json.dumps({"text": text}, ensure_ascii=False).encode()) > 19000:
        raise ConfigError("简报为空或超出单条文本容量，请先修订原文")
    confirmation = hashlib.sha256(json.dumps(
        [str(path), destination, day, args.slot, args.version, text, channel, app, plan["context"]],
        ensure_ascii=False, sort_keys=True,
    ).encode()).hexdigest()[:24]
    if not args.send:
        return dict(plan, confirm=confirmation), 0
    if args.confirm != confirmation:
        raise ConfigError("确认码不匹配，请重新预检目标和版本")

    token = app_token(app, secret) if channel == "app" else None
    claim = briefings.prepare_delivery(*key, reserve=True, expected_digest=plan["digest"],
                                       expected_context=plan["context"])
    if not claim["reserved"]:
        return dict(claim, destination=destination), 1
    attempt = claim["attempt"]
    print(f"本地投递目标 {destination}，尝试编号 {attempt}", file=sys.stderr)
    if channel == "webhook":
        send_hook(target, text)
        return dict(claim, destination=destination, accepted_by_webhook=True), 1

    evidence = send_app(target, token, text, f"pios/{destination}/{day}/{args.slot}/{args.version}")
    briefings.resolve_delivery(path, attempt, "delivered", evidence,
                               expected=briefings.DeliveryTarget(destination, day, args.slot, args.version))
    return dict(claim, status="delivered", destination=destination), 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="按版本手动投递单份已归档简报，默认只预检")
    parser.add_argument("db", type=Path)
    parser.add_argument("--day", type=date.fromisoformat, required=True)
    parser.add_argument("--slot", choices=["08:00", "14:00"], required=True)
    parser.add_argument("--version", type=int, required=True)
    parser.add_argument("--channel", choices=["app", "webhook"])
    parser.add_argument("--chat-id")
    parser.add_argument("--send", action="store_true")
    parser.add_argument("--confirm")
    args = parser.parse_args(argv)
    if args.send != bool(args.confirm):
        parser.error("--send 和 --confirm 必须一起使用")
    try:
        result, code = deliver(args)
    except ConfigError as exc:
        parser.error(str(exc))
    except (OSError, sqlite3.Error, ValueError, TypeError, OverflowError, requests.RequestException):
        parser.error("未确认完成，请核对归档、渠道和回执，不要自动重发")
    print(json.dumps(result))
    return code


if __name__ == "__main__":
    sys.exit(main())
