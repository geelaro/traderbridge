"""Import rehearsal on disposable account files."""

import sqlite3

from fastapi import HTTPException

from api.services import local_actions
from api.services.ledger_csv import parse_rows, reconcile_rows, totals
from data import holdings, ledger_imports
from utils.env import load_toml


def account_book(path):
    with holdings.ledger(path) as db:
        ledger_imports.init_imports(db)
        db.execute("BEGIN")
        rows = holdings.entries(db)
        return dict(revision=holdings.revision(rows), balances=totals(holdings.balances(rows)),
                    batches=ledger_imports.batches(db))


def reconcile(paths, symbol=None):
    try:
        ledgers = {key: ledger_imports.read_imports(path) for key, path in paths.items()}
        return reconcile_rows(ledgers, symbol, sandbox=True)
    except (sqlite3.Error, holdings.LedgerConflict) as exc:
        raise HTTPException(409, "账本或导入记录异常，无法对账") from exc


def _parse(text, db, config, positions):
    seen = {r[0] for r in db.execute("SELECT external_id FROM manual_imports WHERE undone_at IS NULL")}
    return parse_rows(text, config, positions, seen)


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
