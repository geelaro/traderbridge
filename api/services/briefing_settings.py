"""Owner-managed Windows sync. All remote requests use the existing receiver."""
from collections import Counter
from datetime import datetime
import os
import re
from uuid import uuid4

import requests
from fastapi import HTTPException

from api.schemas.briefings import SGT
from api.services import briefing_vault as vault
from briefing_sync import receiver, schedule, source
from briefing_sync.runtime import Rejected, check, exclusive
from data.cache import default_db_path


def external():
    return bool(os.getenv("TRADERBRIDGE_BRIEFING_SYNC_CONFIG"))


def remote():
    return source.GitHubSession(proxy=os.getenv("HTTPS_PROXY"), timeout=15)


def status():
    if external():
        return {"unavailable": "当前由外部同步配置管理。切换至页面管理前，请移除启动环境中的同步配置路径并重启后端。"}
    if os.name != "nt":
        return {"unavailable": "页面加密保存需要 Windows。此环境可使用外部同步配置。"}
    state = vault.load(default_db_path())
    config = state.get("config", {})
    return dict(configured=bool(state), revision=config.get("revision", ""),
                repository=config.get("repository", "geelaro/pios-briefings"),
                repository_id=config.get("repository_id", 1519273063),
                allowed_sources=config.get("allowed_sources", []),
                pull_times=config.get("pull_times", ["09:00", "15:00"]),
                allow_archive=config.get("allow_archive", False), allow_import=config.get("allow_import", False),
                automatic=config.get("schedule_enabled", False), last=state.get("last"))


def check_revision(state, revision):
    check(state.get("config", {}).get("revision", "") == revision, "schedule_changed")


def update(body, header):
    check(os.name == "nt" and not external(), "unavailable")
    target = default_db_path()
    state = vault.load(target)
    check_revision(state, body.revision)
    if body.action in ("disable", "clear"):
        with exclusive(target, ".briefing-settings.lock"):
            state = vault.load(target)
            check_revision(state, body.revision)
            if body.action == "clear":
                vault.location(target).unlink(missing_ok=True)
                return "已清除本机同步配置及凭据"
            check(bool(state), "missing_config")
            state["config"].update(schedule_enabled=False, schedule_verified=False, revision=uuid4().hex)
            state.pop("owner", None)
            vault.save(target, state)
            return "自动同步已关闭"
    if body.action == "sync":
        check(bool(state), "missing_config")
        return run(target, state, header)
    repo = body.repository.strip().removeprefix("https://github.com/").rstrip("/")
    check(re.fullmatch(r"[\w-]+/[\w.-]+", repo) and body.repository_id > 0, "invalid_repository")
    token = body.token.get_secret_value().strip()
    old = state.get("config", {})
    if not token and (repo, body.repository_id) == (old.get("repository"), old.get("repository_id")):
        token = state["token"]
    check(bool(re.fullmatch(r"[A-Za-z0-9_]{10,512}", token)), "missing_credential")
    config = dict(repository=repo, repository_id=body.repository_id, database=str(target),
                  allowed_sources=sorted(set(body.allowed_sources)), pull_times=body.pull_times,
                  schedule_mode="backend", schedule_enabled=body.automatic,
                  schedule_verified=body.automatic, allow_import=body.allow_import,
                  allow_archive=body.allow_archive, revision=uuid4().hex)
    check(not body.automatic or body.allow_archive or body.allow_import, "no_tier")
    schedule.due(datetime.now(SGT), body.pull_times)
    with remote() as client:
        files, _ = source.snapshot(config, client, token=token)
    if body.action == "test":
        editions = sum(bool(re.fullmatch(r"briefings/\d{4}-\d\d-\d\d/(0800|1400)-v[1-9]\d*\.json", f))
                       for f in files)
        captures = sum(f.startswith("archive/") and "-capture-v" in f for f in files)
        extra = f"原文目录有 {captures} 个抓取文件。" if body.allow_archive else ""
        return f"已连接私有仓库，正式目录有 {editions} 个简报版本文件。{extra}测试连接不会导入。"
    check(bool(config["allowed_sources"]), "missing_sources")
    value = dict(config=config, token=token)
    if body.automatic:
        value["owner"] = header
    with exclusive(target, ".briefing-settings.lock"):
        check_revision(vault.load(target), body.revision)
        vault.save(target, value)
    return "已验证连接并加密保存配置"


def run(target, state, header, stop=None):
    automatic = stop is not None
    config = state["config"]
    counts = Counter()
    failure = ""

    def current():
        live = vault.load(target).get("config")
        check(live == config and not external(), "schedule_changed")
        return live

    def receive(*args, observe=None, **kwargs):
        nonlocal failure
        failure = ""
        counts.clear()

        def record(name, result, item):
            counts[result] += 1
            if observe:
                observe(name, result, item)

        try:
            return receiver.sync(*args, **kwargs, token=state["token"], owner_header=header, observe=record)
        except Rejected as exc:
            # Scheduled jobs convert retryable failures to a numeric result.
            failure = reason(exc)
            raise

    try:
        with remote() as client:
            if automatic:
                code = schedule.run(current, True, client, receive, stop=stop, backend_config=config)
            else:
                with exclusive(target):
                    code = receive(current, True, client, quiet=True)
        if code == 1 and set(counts) == {"not_acquired"}:
            issue = f"已连接 GitHub，源端清单有 {counts['not_acquired']} 期尚未取得正式简报（not_acquired），等待发布。"
        elif code == 1:
            issue = "到期简报尚未全部确认"
        else:
            issue = (failure or "同步失败，请检查网络和令牌") if code else ""
    except Rejected as exc:
        if str(exc) in ("already_running", "schedule_changed", "stopped"):
            raise
        issue = reason(exc)
        code = 2
    except Exception:
        issue, code = "同步失败，请检查网络、配置及本机存储", 2
    last = dict(at=datetime.now(SGT).isoformat(timespec="seconds"), automatic=automatic,
                counts=dict(counts), issue=issue, code=code)
    with exclusive(target, ".briefing-settings.lock"):
        current()
        state["last"] = last
        vault.save(target, state)
    return issue or "已完成同步核对"


def reason(exc):
    if isinstance(exc, source.GitHubReadError):
        stage = {"repository": "仓库信息", "tree": "目录", "blob": "文件"}[exc.stage]
        if exc.limited:
            hint = "请求受限，请稍后重试"
        elif exc.status == 401:
            hint = "请核对令牌是否有效或已过期"
        elif exc.status == 404 and exc.stage == "repository":
            hint = "请核对仓库名称以及令牌是否获准访问该私有仓库"
        elif exc.status in (403, 404):
            hint = "请核对仓库内容及令牌的 Contents 只读权限"
        else:
            hint = "请稍后重试或检查代理"
        return f"GitHub 读取{stage}失败（HTTP {exc.status}），{hint}"
    return {
        "no_tier": "启用自动同步前请选择至少一项写入权限",
        "disabled": "没有启用写入权限",
        "missing_config": "请先保存配置",
        "missing_credential": "请填写有效的 GitHub 令牌。更换仓库时须重新填写。",
        "missing_sources": "请填写至少一个允许导入的 ChatGPT 会话链接",
        "invalid_repository": "请核对仓库名称和数字 ID",
        "invalid_pull_times": "晨报时间必须早于午报时间",
        "github_unavailable": "GitHub 读取失败，请核对仓库、令牌权限及请求额度",
        "unauthorized_repository": "请核对私有仓库名称和数字 ID",
        "owner_required": "所有者认证失败，请重新登录并保存",
        "already_running": "已有同步或配置操作正在运行，请稍后刷新",
        "schedule_changed": "配置已变更，请刷新后重试",
        "empty_source": "正式目录还没有简报清单",
    }.get(str(exc), "操作未完成，请检查同步配置和来源文件")


def process(body, header):
    try:
        return dict(message=update(body, header), state=status())
    except Rejected as exc:
        raise HTTPException(409, reason(exc)) from None
    except requests.RequestException:
        raise HTTPException(502, "无法连接 GitHub，请检查网络和代理") from None
    except Exception:
        raise HTTPException(503, "无法处理同步配置，请检查本机加密存储和网络") from None
