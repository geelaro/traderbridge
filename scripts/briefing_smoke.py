"""Local Feishu connectivity check. Only fixed synthetic messages may be sent."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import uuid

import requests
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from analysis.briefing_delta import content_digest
from data import briefings

BASE = "https://open.feishu.cn/open-apis"
SGT = timezone(timedelta(hours=8))
MESSAGES = (
    ("08:00", "【PIOS 测试 1/2】晨报演练。模拟数据，验证同一窗口投递，无需交易。"),
    ("14:00", "【PIOS 测试 2/2】午报演练。相对测试晨报无新增事件，无需交易。"),
)


def _post(route, **kwargs):
    response = requests.post(BASE + route, timeout=10, allow_redirects=False, **kwargs)
    if response.status_code != 200:
        raise ValueError("飞书请求未确认")
    body = response.json()
    if not isinstance(body, dict) or body.get("code") != 0:
        raise ValueError("飞书未返回成功状态")
    return body


class ConfigError(ValueError):
    pass


def configured_target(channel=None, chat=None):
    local = dotenv_values(ROOT / ".env", encoding="utf-8-sig")

    def setting(key):
        return (os.environ.get(key, local.get(key)) or "").strip()

    hook = setting("FEISHU_WEBHOOK")
    configured = setting("FEISHU_CHAT_ID")
    if chat is not None and (chat != configured or channel == "webhook"):
        raise ConfigError("测试窗口与配置不一致")
    if channel is None:
        if chat is None and hook and configured:
            raise ConfigError("配置了两个渠道，请明确指定 --channel app 或 --channel webhook")
        channel = "webhook" if hook and chat is None else "app"
    if channel == "webhook":
        if not re.fullmatch(r"https://open[.]feishu[.]cn/open-apis/bot/v2/hook/[A-Za-z0-9_-]+", hook):
            raise ConfigError("请检查 FEISHU_WEBHOOK 的飞书机器人地址")
        return channel, hook, None, None
    if not re.fullmatch(r"oc_[A-Za-z0-9_-]+", configured):
        raise ConfigError("请检查 FEISHU_CHAT_ID")
    for key in ("FEISHU_APP_ID", "FEISHU_APP_SECRET"):
        if not setting(key):
            raise ConfigError(f"缺少 {key}")
    return channel, configured, setting("FEISHU_APP_ID"), setting("FEISHU_APP_SECRET")


def target_alias(target):
    return "test-" + hashlib.sha256(target.encode()).hexdigest()[:24]


def _send_pair(path, channel, target_id, app, secret):
    destination = target_alias(target_id)
    now = datetime.now(SGT)
    day, stamp = now.date().isoformat(), now.isoformat(timespec="seconds")
    print(f"本地回执查询代号 {destination}，业务日 {day}", file=sys.stderr)
    token = None
    for slot, content in MESSAGES:
        item = dict(day=day, slot=slot, content=content, digest=content_digest(content),
                    event_at=stamp, acquired_at=stamp, source="synthetic")
        state = briefings.inspect_import(path, item)
        if state["version"] != 1:
            raise ValueError("请使用专用测试库")
        briefings.append(path, item, state, stamp)
        args = path, day, slot, 1, destination
        if channel == "webhook":
            # A bot acknowledgement has no chat or message ID. Keep each attempt
            # unknown. Only a successful first POST in this run enables the second.
            claim = briefings.reserve_delivery(*args)
            if not claim["reserved"]:
                raise ValueError("测试已有尝试，请人工核实")
            response = requests.post(target_id, timeout=10, allow_redirects=False,
                                     json={"msg_type": "text", "content": {"text": content}})
            if response.status_code != 200:
                raise ValueError("机器人请求未确认")
            body = response.json()
            if not isinstance(body, dict) or body.get("code") != 0:
                raise ValueError("机器人未确认接收")
            continue
        preview = briefings.prepare_delivery(*args)
        if preview["reason"] == "already_delivered":
            continue
        if not preview["ready"]:
            raise ValueError("存在未核实的回执或基线异常")
        if token is None:
            token = _post("/auth/v3/tenant_access_token/internal",
                          json={"app_id": app, "app_secret": secret}).get("tenant_access_token")
            if not isinstance(token, str) or not token:
                raise ValueError("未取得应用授权")
        claim = briefings.prepare_delivery(*args, reserve=True)
        if not claim["reserved"] or claim["digest"] != item["digest"]:
            raise ValueError("预约冲突或内容变化")
        message = _post(
            "/im/v1/messages", headers={"Authorization": "Bearer " + token},
            params={"receive_id_type": "chat_id"},
            json={"receive_id": target_id, "msg_type": "text",
                  "content": json.dumps({"text": content}, ensure_ascii=False),
                  "uuid": str(uuid.uuid5(uuid.NAMESPACE_URL, f"pios-smoke/{destination}/{day}/{slot}"))},
        ).get("data")
        if not isinstance(message, dict) or message.get("chat_id") != target_id or not message.get("message_id"):
            raise ValueError("缺少匹配窗口的消息回执")
        target = briefings.DeliveryTarget(destination, day, slot, 1)
        briefings.resolve_delivery(path, claim["attempt"], "delivered", message["message_id"], expected=target)
    result = briefings.audit_delivery_day(path, destination, day)
    if channel == "webhook":
        result["accepted_by_webhook"] = 2
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description="飞书本机双报测试，默认仅预览")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--send", action="store_true", help="向本机已配置的渠道发送两条固定测试消息")
    mode.add_argument("--check", action="store_true", help="离线检查配置，不读取凭据以外的业务数据")
    mode.add_argument("--status", action="store_true", help="只读查询今天的本地回执")
    parser.add_argument("--channel", choices=["app", "webhook"])
    parser.add_argument("--chat-id", help="可选，必须与环境中的群 ID 一致")
    parser.add_argument("--db", type=Path, default=ROOT / "feishu.smoke.db")
    args = parser.parse_args(argv)
    if not (args.send or args.check or args.status):
        print(json.dumps(MESSAGES, ensure_ascii=False))
        return 0
    try:
        channel, target, app, secret = configured_target(args.channel, args.chat_id)
        destination = target_alias(target)
        path = args.db.absolute()
        if path.is_symlink() or not path.name.endswith(".smoke.db"):
            raise ConfigError("请使用独立的 .smoke.db 文件")
        if args.check:
            print(json.dumps(dict(channel=channel, destination=destination, configured=True)))
            return 0
        if args.status:
            day = datetime.now(SGT).date().isoformat()
            if not path.is_file():
                print(json.dumps(dict(day=day, status="not_attempted")))
                return 1
            result = briefings.audit_delivery_day(path, destination, day)
        else:
            result = _send_pair(path, channel, target, app, secret)
    except ConfigError as exc:
        parser.error(str(exc))
    except (ValueError, OSError, sqlite3.Error, requests.RequestException, briefings.PreviewChanged):
        parser.error("未确认完成，请核对渠道与本地回执，勿自动重发")
    print(json.dumps(result))
    if result.get("accepted_by_webhook"):
        print("机器人已接受两次请求，请在目标群核实两条消息。", file=sys.stderr)
        return 0
    return int(bool(result["issues"]))


if __name__ == "__main__":
    sys.exit(main())
