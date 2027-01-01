"""One pass. Reconcile every edition against the archive, never trust a cursor."""
import argparse
from contextlib import closing
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx2
import requests
from pydantic import ValidationError

from api.access import DashboardAccess
from api.book_setup import LocalOwner, book_path
from api.routes.briefing_sync import router
from api.schemas.briefing_sync import Capture, Export
from briefing_sync.source import GitHubSession, snapshot
from briefing_sync.runtime import Rejected, check, credential, exclusive, read_config, may_write

HOST = "http://127.0.0.1:8000"
SLOTS = ("08:00", "14:00")


def local_client(target, authorize, owner_header=None):
    app = FastAPI()
    path = book_path()
    setup = LocalOwner(path) if path else None
    app.add_middleware(DashboardAccess, setup=setup)
    app.state.target = target
    app.state.authorize = authorize
    app.include_router(router)
    client = TestClient(app, base_url=HOST, headers={
        "Origin": HOST, "X-TraderBridge-Action": "confirm"})
    if owner_header is None:
        client.auth = ("owner", credential("BRIEFING_OWNER_PASSWORD"))
    else:
        client.headers["Authorization"] = owner_header
    return client


def post(client, endpoint, payload):
    response = client.post(endpoint, json=payload)
    check(response.status_code not in (401, 403), "owner_required")
    if response.status_code == 409:
        reason = response.json()["detail"]
        raise Rejected(reason if reason.isascii() else "retry")
    check(response.status_code == 200, "request_failed")
    return response.json()


def reconcile(client, item, apply, raw=None):
    capture = isinstance(item, Capture)
    payload = raw.decode("utf-8") if capture else item.model_dump(mode="json")
    prefix = "/capture" if capture else ""
    archived = "archived_unverified" if capture else "archived"
    state = post(client, prefix + "/preview", payload)
    if not state["mapped"]:
        if not apply:
            return ("duplicate" if state["duplicate"] else "pending_import"), state
        post(client, prefix + "/confirm", {"token": state["token"]})
        # Also covers a concurrent confirmation. Never advance on the response alone.
        saved = post(client, prefix + "/preview", payload)
        check(saved["mapped"] and saved["digest"] == item.content_sha256
              and saved["baseline"] == state["baseline"], "retry")
        return ("duplicate" if state["duplicate"] else archived), saved
    return "duplicate", state


def parse(raw, day, slot, version, allowed, capture=False):
    data = json.loads(raw.decode("utf-8"))
    version_key = "capture_version" if capture else "source_version"
    check(data["day"] == day and data["slot"] == slot and data[version_key] == version,
          "path_mismatch")
    check(capture or all(isinstance(data.get(k), str) for k in ("event_at", "published_at", "acquired_at")),
          "missing_time")
    try:
        item = (Capture if capture else Export).model_validate(data)
    except ValidationError as exc:
        error = exc.errors(include_input=False)[0]
        reason = error["msg"].removeprefix("Value error, ")
        raise Rejected(reason if re.fullmatch("[a-z_]+", reason) else "invalid_export") from None
    check(item.source in allowed, "unauthorized_source")
    return item


def manifests(files, read, day, pin, root="briefings"):
    prefix = f"{root}/{day}/"
    names = [name for name in files if name.startswith(prefix + "manifest-")]
    check(names, "missing_manifest")
    previous = {}
    for n in range(1, len(names) + 1):
        name = prefix + f"manifest-v{n}.json"
        check(name in files, "missing_manifest_version")
        raw = read(name)
        doc = json.loads(raw.decode("utf-8"))
        check(doc["day"] == day and doc["schema_version"] == ("archive-1" if root == "archive" else "1"), "invalid_manifest")
        for slot in SLOTS:
            value = doc[slot]
            old = previous.get(slot)
            if isinstance(value, list):
                check(value and all(isinstance(h, str) and re.fullmatch("[a-f0-9]{64}", h)
                                    for h in value), "invalid_manifest")
            else:
                check(value in ("not_generated", "not_acquired"), "invalid_manifest")
            if isinstance(old, list):
                check(isinstance(value, list) and value[:len(old)] == old, "source_conflict")
        pin(name, sha256(raw).hexdigest())
        previous = doc
    return previous


def sync(config_path, apply, remote, *, observe=None, scheduled_config=None, stopped=lambda: False,
         quiet=False, token=None, owner_header=None):
    config = read_config(config_path)
    if scheduled_config is not None:
        check(config == scheduled_config, "schedule_changed")
    target = Path(config["database"])
    check(target.is_absolute() and not target.name.endswith(".pios.db")
          and not target.is_symlink() and target.parent.is_dir(), "invalid_target")
    allowed = config["allowed_sources"]
    check(isinstance(allowed, list) and allowed, "invalid_allowlist")

    check(not apply or may_write(config), "disabled")
    files, read = snapshot(config, remote, stopped=stopped, token=token)
    roots = []
    if config.get("allow_archive") is True:
        roots.append("archive")
    if config.get("allow_import") is True or (not apply and not roots):
        roots.append("briefings")
    results = []
    for root in roots:
        names = {name for name in files if name.startswith(root + "/")}
        results.append(sync_tier(config_path, config, target, allowed, names, read, root, apply,
                                 observe, stopped, quiet, owner_header))
    check(files, "empty_source")
    return max(results)


def sync_tier(config_path, config, target, allowed, files, read, root, apply,
              observe, stopped, quiet, owner_header):
    capture = root == "archive"
    flag = "allow_archive" if capture else "allow_import"
    suffix = "-capture" if capture else ""

    def authorize():
        check(not stopped(), "stopped")
        current = read_config(config_path)
        check(apply and current == config and current.get(flag) is True, "disabled")

    if apply:
        authorize()
    if not files:
        if not quiet:
            print(root, "empty_source")
        if observe:
            observe(root, "empty_source", {"tier": root})
        return 1
    days = set()
    for name in files:
        match = re.fullmatch(root + r"/(\d{4}-\d\d-\d\d)/(?:manifest|(?:0800|1400)"
                             + suffix + r")-v[1-9]\d{0,5}\.json", name)
        check(match, "invalid_path")
        days.add(date.fromisoformat(match[1]).isoformat())
    journal = target.with_name(target.name + ".sync.sqlite")
    check(not journal.is_symlink(), "invalid_journal")
    failed = False
    with local_client(target, authorize, owner_header) as client:
        client.app.state.capture_only = capture
        client.app.state.allowed_sources = allowed
        post(client, "/authorize", {})
        location = journal if apply else (
            journal.as_uri() + "?mode=ro" if journal.exists() else ":memory:")
        with closing(sqlite3.connect(location, uri=True, isolation_level=None)) as db:
            if apply:
                authorize()
            if apply or location == ":memory:":
                db.execute("CREATE TABLE IF NOT EXISTS pins(name TEXT PRIMARY KEY, hash TEXT)")
                db.execute("CREATE TABLE IF NOT EXISTS results(name TEXT PRIMARY KEY, status TEXT, version INT, baseline INT, digest TEXT)")

            def pin(name, digest):
                if apply:
                    authorize()
                    db.execute("INSERT OR IGNORE INTO pins VALUES (?,?)", (name, digest))
                saved = db.execute("SELECT hash FROM pins WHERE name=?", (name,)).fetchone()
                check(not saved or saved[0] == digest, "source_conflict")

            def report(name, status, state=None):
                nonlocal failed
                state = state or {}
                if observe:
                    # A duplicate or a missing slot has the same status in both feeds.
                    observe(name, status, dict(state, tier=root))
                failed |= status not in ("archived", "archived_unverified", "duplicate", "pending_import", "pending_prior", "not_generated")
                if not quiet:
                    print(name, status, "capture" if capture else "PIOS", state.get("version", "-"), "baseline", state.get("baseline", "-"))
                if apply:
                    authorize()
                    db.execute("INSERT OR REPLACE INTO results VALUES (?,?,?,?,?)",
                               (name, status, state.get("version"), state.get("baseline"), state.get("digest")))

            for (name,) in db.execute("SELECT name FROM pins").fetchall():
                if name.startswith(root + "/") and name not in files:
                    report(name, "missing_version")
                    days.discard(name.split("/")[1])
            for day in sorted(days):
                try:
                    doc = manifests(files, read, day, pin, root)
                except (Rejected, ValueError, KeyError, TypeError) as exc:
                    report(root + "/" + day, str(exc) if isinstance(exc, Rejected) else "invalid_manifest")
                    continue
                for slot in SLOTS:
                    prefix = f"{root}/{day}/{slot.replace(':', '')}{suffix}-v"
                    hashes = doc[slot]
                    if isinstance(hashes, str):
                        report(("archive/" if capture else "") + day + " " + slot, hashes)
                        hashes = []
                    names = {prefix + str(i) + ".json" for i in range(1, len(hashes)+1)}
                    if any(f.startswith(prefix) and f not in names for f in files):
                        report(("archive/" if capture else "") + day + " " + slot, "unlisted_version")
                        continue
                    waiting = False
                    for version, digest in enumerate(hashes, 1):
                        name = f"{prefix}{version}.json"
                        try:
                            check(name in files, "missing_version")
                            raw = read(name)
                            check(sha256(raw).hexdigest() == digest, "source_conflict")
                            item = parse(raw, day, slot, version, allowed, capture)
                            pin(name, digest)
                            if waiting:
                                report(name, "pending_prior")
                                continue
                            status, state = reconcile(client, item, apply, raw)
                            waiting = not apply and not state["mapped"]
                            report(name, status, state)
                        except (requests.RequestException, httpx2.HTTPError):
                            # GitHub and the in-process Starlette client use distinct exception types.
                            report(name, "retry")
                            break
                        except (Rejected, ValueError, KeyError, TypeError) as exc:
                            report(name, str(exc) if isinstance(exc, Rejected) else "invalid_export")
                            break
    return int(failed)


def main():
    parser = argparse.ArgumentParser(prog="python -m briefing_sync")
    parser.add_argument("config", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--scheduled", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        with GitHubSession(timeout=20) as remote:
            if args.scheduled:
                from briefing_sync.schedule import run
                return run(args.config, args.apply, remote, sync)
            if args.apply:
                config = json.loads(args.config.read_text("utf-8"))
                check(may_write(config), "disabled")
                with exclusive(Path(config["database"])):
                    return sync(args.config, True, remote, scheduled_config=config)
            return sync(args.config, False, remote)
    except Rejected as exc:
        print(exc)
    except Exception as exc:
        # Validation, transport and filesystem exceptions can contain private material.
        print("sync_failed", type(exc).__name__)
    return 2
