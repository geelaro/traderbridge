"""Send only a fixed synthetic pair to an explicitly confirmed Feishu app chat."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import uuid

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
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


def run(path, chat):
    if not chat.startswith("oc_") or len(chat) <= 3 or chat != os.getenv("FEISHU_CHAT_ID"):
        raise ValueError("测试窗口与配置不一致")
    app, secret = os.getenv("FEISHU_APP_ID"), os.getenv("FEISHU_APP_SECRET")
    if not app or not secret or path.is_symlink() or not path.name.endswith(".smoke.db"):
        raise ValueError("须提供应用凭据及独立测试库")
    destination = "test-" + hashlib.sha256(chat.encode()).hexdigest()[:24]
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
            json={"receive_id": chat, "msg_type": "text",
                  "content": json.dumps({"text": content}, ensure_ascii=False),
                  "uuid": str(uuid.uuid5(uuid.NAMESPACE_URL, f"pios-smoke/{destination}/{day}/{slot}"))},
        ).get("data")
        if not isinstance(message, dict) or message.get("chat_id") != chat or not message.get("message_id"):
            raise ValueError("缺少匹配窗口的消息回执")
        target = briefings.DeliveryTarget(destination, day, slot, 1)
        briefings.resolve_delivery(path, claim["attempt"], "delivered", message["message_id"], expected=target)
    return briefings.audit_delivery_day(path, destination, day)


def main(argv=None):
    parser = argparse.ArgumentParser(description="仅用于指定飞书测试窗口的两条合成消息")
    parser.add_argument("--send", action="store_true")
    parser.add_argument("--chat-id")
    parser.add_argument("--db", type=Path)
    args = parser.parse_args(argv)
    if not args.send:
        print(json.dumps(MESSAGES, ensure_ascii=False))
        return 0
    if not args.db or not args.chat_id:
        parser.error("发送前须指定 --chat-id 和 --db")
    try:
        result = run(args.db.absolute(), args.chat_id)
    except (ValueError, OSError, sqlite3.Error, requests.RequestException, briefings.PreviewChanged):
        parser.error("未确认完成，请核对渠道与本地回执，勿自动重发")
    print(json.dumps(result))
    return int(bool(result["issues"]))


if __name__ == "__main__":
    sys.exit(main())
