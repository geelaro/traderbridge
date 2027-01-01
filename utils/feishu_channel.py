"""Synchronous Feishu transports for local CLI and opt-in scheduled delivery. No implicit retries."""
import hashlib
import json
import os
import re
import uuid

import requests
from dotenv import dotenv_values

BASE = "https://open.feishu.cn/open-apis"


def _post(route, **kwargs):
    response = requests.post(BASE + route, timeout=10, allow_redirects=False, **kwargs)
    return _confirmed_response(response)


def _confirmed_response(response):
    if response.status_code != 200:
        raise ValueError("飞书请求未确认")
    body = response.json()
    if not isinstance(body, dict) or type(body.get("code")) is not int or body["code"] != 0:
        raise ValueError("飞书未返回成功状态")
    return body


class ConfigError(ValueError):
    pass


def configured_target(root, channel=None, chat=None, *, address_only=False):
    local = dotenv_values(root / ".env", encoding="utf-8-sig")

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
    if address_only:
        return channel, configured, None, None
    for key in ("FEISHU_APP_ID", "FEISHU_APP_SECRET"):
        if not setting(key):
            raise ConfigError(f"缺少 {key}")
    return channel, configured, setting("FEISHU_APP_ID"), setting("FEISHU_APP_SECRET")


def archive_alias(target):
    return "feishu-" + hashlib.sha256(target.encode()).hexdigest()[:24]


def target_alias(target):
    return "test-" + hashlib.sha256(target.encode()).hexdigest()[:24]


def _valid_identifier(value):
    return isinstance(value, str) and value.isascii() and value.isprintable() and bool(value) and " " not in value


def app_token(app, secret):
    token = _post("/auth/v3/tenant_access_token/internal",
                  json={"app_id": app, "app_secret": secret}).get("tenant_access_token")
    if not _valid_identifier(token):
        raise ValueError("未取得应用授权")
    return token


def send_hook(target_id, content):
    response = requests.post(target_id, timeout=10, allow_redirects=False,
                             json={"msg_type": "text", "content": {"text": content}})
    _confirmed_response(response)


def send_app(target_id, token, content, request_key):
    message = _post(
        "/im/v1/messages", headers={"Authorization": "Bearer " + token},
        params={"receive_id_type": "chat_id"},
        json={"receive_id": target_id, "msg_type": "text",
              "content": json.dumps({"text": content}, ensure_ascii=False),
              "uuid": str(uuid.uuid5(uuid.NAMESPACE_URL, request_key))},
    ).get("data")
    if (not isinstance(message, dict) or message.get("chat_id") != target_id
            or not _valid_identifier(message.get("message_id"))):
        raise ValueError("缺少匹配窗口的消息回执")
    return message["message_id"]
