"""Preview a whole CSV, then revalidate the exact same content under a write lock."""

import csv
import io
import re
import sqlite3
from datetime import date

from fastapi import HTTPException
from pydantic import ValidationError

from api.schemas.holdings import Entry
from api.services import local_actions
from api.services.holdings import validate_change
from data import holdings, ledger_imports
from utils.env import load_toml

HEADER = ["external_id", "symbol", "day", "kind", "quantity", "price", "fee"]


def totals(positions):
    return [dict(symbol=s, **{k: str(pos[k]) for k in ("quantity", "basis", "realized")})
            for s, pos in positions.items()]


def account_book(path):
    with holdings.ledger(path) as db:
        ledger_imports.init_imports(db)
        db.execute("BEGIN")
        rows = holdings.entries(db)
        return dict(revision=holdings.revision(rows), balances=totals(holdings.balances(rows)),
                    batches=ledger_imports.batches(db))


def reconcile(paths, symbol=None):
    """Replay each ledger separately so a sale only consumes that account's basis."""
    accounts, combined = [], {}
    for account, path in paths.items():
        try:
            rows = ledger_imports.read_imports(path)
            positions = holdings.balances(rows or [])
        except (sqlite3.Error, holdings.LedgerConflict) as exc:
            raise HTTPException(409, f"账户 {account} 账本或导入记录异常，无法对账") from exc
        item = dict(account=account, revision=holdings.revision(rows or []),
                    status="ready" if positions else "empty" if rows is not None else "missing",
                    balances=totals(positions))
        if symbol:
            item["entries"] = [
                {**row, "realized": str(row["realized"]) if "realized" in row else None}
                for row in rows or [] if row["symbol"] == symbol
            ]
        accounts.append(item)
        for code, position in positions.items():
            amounts = combined.setdefault(code, {})
            for key in ("quantity", "basis", "realized"):
                amounts[key] = amounts.get(key, 0) + position[key]
    return dict(sandbox=True, accounts=accounts, balances=totals(combined),
                all_accounts_populated=all(a["status"] == "ready" for a in accounts))


def _parse(text, db, config, positions):
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff"), newline=""), strict=True)
    seen = {r[0] for r in db.execute("SELECT external_id FROM manual_imports WHERE undone_at IS NULL")}
    rows, errors = [], []
    try:
        if next(reader, None) != HEADER:
            raise HTTPException(422, "表头须为 " + ",".join(HEADER))
        for fields in reader:
            if not fields:
                continue
            if len(rows) + len(errors) >= 500:
                raise HTTPException(422, "每次最多导入 500 条流水")
            line = reader.line_num
            if len(fields) != len(HEADER):
                errors.append(dict(line=line, reason="列数不符"))
                continue
            raw = dict(zip(HEADER, (value.strip() for value in fields)))
            ref = raw.pop("external_id")
            if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", ref):
                errors.append(dict(line=line, reason="流水编号格式无效"))
                continue
            if ref in seen:
                errors.append(dict(line=line, reason="流水编号重复"))
                continue
            seen.add(ref)
            raw["symbol"] = raw["symbol"].upper()
            try:
                day = date.fromisoformat(raw.pop("day"))
                entry = Entry(**raw, day=day, revision=0)
                validate_change(entry, config)
                row = entry.model_dump(mode="json", exclude={"revision"})
                row.update(line=line, external_id=ref, id=-line)
                holdings.apply_entry(positions, row)
                rows.append(row)
            except ValidationError as exc:
                errors.append(dict(line=line, reason=f"{exc.errors()[0]['loc'][0]} 字段无效"))
            except HTTPException as exc:
                errors.append(dict(line=line, reason=exc.detail))
            except holdings.LedgerConflict as exc:
                errors.append(dict(line=line, reason=str(exc)))
            except ValueError:
                errors.append(dict(line=line, reason="日期须为 YYYY-MM-DD"))
    except csv.Error as exc:
        raise HTTPException(422, f"第 {reader.line_num} 行 CSV 格式无效") from exc
    if not rows and not errors:
        raise HTTPException(422, "没有可导入的流水")
    return rows, errors


def preview(path, text):
    config = load_toml(local_actions.WATCHLIST)
    with holdings.ledger(path) as db:
        ledger_imports.init_imports(db)
        db.execute("BEGIN")
        history = holdings.entries(db)
        positions = holdings.balances(history)
        rows, errors = _parse(text, db, config, positions)
    token = None
    if not errors:
        token = local_actions.remember(("import", path), (
            text, holdings.revision(history), local_actions.revision(config),
        ))
    return dict(token=token, errors=errors, rows=rows, balances=[] if errors else totals(positions))


def confirm(path, token):
    text, revision, config_revision = local_actions.consume(("import", path), token)
    with local_actions.config_lock, holdings.ledger(path, writing=True) as db:
        config = load_toml(local_actions.WATCHLIST)
        history = holdings.entries(db)
        if holdings.revision(history) != revision or local_actions.revision(config) != config_revision:
            raise HTTPException(409, "账本或观察列表已变化，请重新预览")
        rows, errors = _parse(text, db, config, holdings.balances(history))
        if errors:
            raise HTTPException(409, "流水校验失败，请重新预览")
        batch = ledger_imports.insert(db, rows)
        return dict(message=f"已导入 {len(rows)} 条流水", batch=batch)


def undo(path, batch, revision):
    try:
        with holdings.ledger(path, writing=True) as db:
            ledger_imports.init_imports(db)
            ledger_imports.undo(db, batch, revision)
    except holdings.LedgerConflict as exc:
        raise HTTPException(409, str(exc)) from exc
