"""Owner-managed Windows sync. All remote requests use the existing receiver."""
from collections import Counter
from contextlib import closing
from datetime import datetime
import os
import re
import sqlite3
from uuid import uuid4

import requests
from fastapi import HTTPException

from api.schemas.briefings import SGT
from api.services import briefing_vault as vault
from briefing_sync import receiver, schedule, source
from briefing_sync.runtime import Rejected, check, exclusive
from data import briefing_captures
from data.briefings import SyncConflict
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
    target = default_db_path()
    state = vault.load(target)
    config = state.get("config", {})
    return dict(configured=bool(state), revision=config.get("revision", ""),
                repository=config.get("repository", "geelaro/pios-briefings"),
                repository_id=config.get("repository_id", 1519273063),
                allowed_sources=config.get("allowed_sources", []),
                pull_times=config.get("pull_times", ["09:00", "15:00"]),
                allow_archive=config.get("allow_archive", False), allow_import=config.get("allow_import", False),
                automatic=config.get("schedule_enabled", False),
                last=display_last(target, config, state.get("last")))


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


def tier_report(counts, due_missing):
    errors = counts.keys() - {"archived_unverified", "archived", "duplicate", "not_generated",
                              "not_acquired", "empty_source", "pending_baseline"}
    if errors:
        status = "attention"
    elif counts["empty_source"]:
        status = "empty"
    elif due_missing or counts["not_acquired"] or counts["pending_baseline"]:
        status = "waiting"
    elif counts["archived_unverified"] + counts["archived"] + counts["duplicate"]:
        status = "complete"
    else:
        status = "idle"
    return dict(status=status, counts=dict(counts), due_missing=due_missing)


def tier_counters(config):
    return {root: Counter() for root, flag in (("archive", "allow_archive"), ("briefings", "allow_import"))
            if config.get(flag)}


def tier_issue(tiers):
    names = {"archive": "待核原文", "briefings": "正式研究版"}
    notices = {"waiting": "等待补齐", "empty": "暂无清单", "attention": "有异常，请核对"}
    return "，".join(names[root] + notices[t["status"]] for root, t in tiers.items()
                    if t["status"] in notices)


def reports(target, by_tier, missing, receipts):
    """Count linked originals only under the exact research edition in this pass."""
    tiers = {root: tier_report(values, missing[root]) for root, values in by_tier.items()}
    if not {"archive", "briefings"} <= tiers.keys():
        return tiers
    editions = set()
    captures = {}
    for name, (result, version) in receipts.items():
        if result not in ("archived_unverified", "archived", "duplicate"):
            continue
        if not re.fullmatch(r"(archive|briefings)/\d{4}-\d\d-\d\d/(0800|1400)(-capture)?-v\d+\.json", name):
            continue
        root, day, file = name.split("/")
        key = day, file[:2] + ":" + file[2:4], version
        if root == "archive":
            captures[key] = result
        else:
            editions.add(key)
    visible = by_tier["archive"].copy()
    try:
        for day in {k[0] for k in captures} & {k[0] for k in editions}:
            for row in briefing_captures.history(target, day, include_repeats=True):
                result = captures.get((day, row["slot"], row["capture_version"]))
                if result and (day, row["slot"], row["research_version"]) in editions:
                    visible[result] -= 1
    except (sqlite3.Error, SyncConflict, ValueError, KeyError):
        # A failed read must not erase the receipt or hide an unconfirmed match.
        return tiers
    if visible != by_tier["archive"]:
        tiers["archive"]["visible_counts"] = dict(+visible)
    return tiers


def display_last(target, config, last):
    """Split a legacy receipt only when its journal still matches the entire pass."""
    if not last or "tiers" in last or last["code"] == 2:
        return last
    fallback = dict(last, issue="")
    journal = target.with_name(target.name + ".sync.sqlite")
    if journal.is_symlink() or not journal.is_file():
        return fallback
    by_tier = tier_counters(config)
    receipts = {}
    try:
        with closing(sqlite3.connect(journal.as_uri() + "?mode=ro", uri=True, timeout=0)) as db:
            for name, result, version in db.execute("SELECT name, status, version FROM results"):
                # Research slot placeholders predate the briefings/ prefix.
                root = "archive" if name.startswith("archive/") else "briefings"
                if root in by_tier:
                    by_tier[root][result] += 1
                    receipts[name] = result, version
    except sqlite3.Error:
        return fallback
    if not all(by_tier.values()) or sum(by_tier.values(), Counter()) != last["counts"]:
        return fallback
    tiers = reports(target, by_tier, Counter(), receipts)
    issue = tier_issue(tiers)
    if bool(issue) != bool(last["code"]):
        return fallback  # Old scheduler receipts may lack per-feed due slots.
    return dict(last, tiers=tiers, issue=issue)


def run(target, state, header, stop=None):
    automatic = stop is not None
    config = state["config"]
    by_tier = tier_counters(config)
    receipts = {}
    missing = Counter()
    failure = ""

    def record_missing(slots):
        missing.update(root for root, day, slot in slots)

    def current():
        live = vault.load(target).get("config")
        check(live == config and not external(), "schedule_changed")
        return live

    def receive(*args, observe=None, **kwargs):
        nonlocal failure
        failure = ""
        missing.clear()
        receipts.clear()
        for counts in by_tier.values():
            counts.clear()

        def record(name, result, item):
            by_tier[item["tier"]][result] += 1
            receipts[name] = result, item.get("version")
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
                code = schedule.run(current, True, client, receive, stop=stop, backend_config=config,
                                    on_missing=record_missing)
            else:
                with exclusive(target):
                    code = receive(current, True, client, quiet=True)
        issue = (failure or "同步失败，请检查网络和令牌") if code == 2 else ""
    except Rejected as exc:
        if str(exc) in ("already_running", "schedule_changed", "stopped"):
            raise
        issue = reason(exc)
        code = 2
    except Exception:
        issue, code = "同步失败，请检查网络、配置及本机存储", 2
    # Keep the original totals and exit code for existing clients.
    counts = sum(by_tier.values(), Counter())
    tiers = reports(target, by_tier, missing, receipts)
    if code == 1:
        issue = tier_issue(tiers)
    last = dict(at=datetime.now(SGT).isoformat(timespec="seconds"), automatic=automatic,
                counts=dict(counts), tiers=tiers, issue=issue, code=code)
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
