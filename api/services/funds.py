"""Preview and confirm local cash movements against one consistent account snapshot."""

from hashlib import sha256
from decimal import Decimal
import json

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

from api.services import local_actions
from data import account_ledger as ledger
from data.funds import CURRENCIES, replay


def _read(db):
    accounts = [a["id"] for a in ledger.accounts(db)]
    rows = ledger.fund_rows(db)
    trades = [t for account in accounts for t in ledger.history(db, account)]
    revision = sha256(json.dumps([accounts, rows, trades], sort_keys=True).encode()).hexdigest()
    return accounts, rows, trades, revision


def _report(accounts, rows, trades, revision):
    result = replay(accounts, rows, trades)
    latest = next((r for r in reversed(rows) if not r["undone_at"]), None)
    result.update(revision=revision, latest=latest, currencies=CURRENCIES)
    return jsonable_encoder(result, custom_encoder={Decimal: str})


def overview(path):
    if not path.exists():
        return _report([], [], [], "")
    with ledger.transaction(path) as db:
        return _report(*_read(db))


def _simulate(accounts, rows, trades, row):
    candidate = dict(row, id=(rows[-1]["id"] if rows else 0) + 1)
    result = replay(accounts, [*rows, candidate], trades, validating=candidate)
    impacts = [r for r in result["history"] if r["id"] == candidate["id"] and r["kind"] == row["kind"]]
    balances = [b for b in result["balances"] if any(
        (b["account_id"], b["currency"]) == (r["account_id"], r["currency"]) for r in impacts)]
    return jsonable_encoder(dict(impacts=impacts, balances=balances), custom_encoder={Decimal: str})


def preview(path, body):
    row = body.model_dump(mode="json")
    with ledger.transaction(path) as db:
        accounts, rows, trades, revision = _read(db)
        result = _simulate(accounts, rows, trades, row)
    result["token"] = local_actions.remember(("funds", path), (row, revision))
    return result


def confirm(path, token):
    row, revision = local_actions.consume(("funds", path), token)
    with ledger.transaction(path, write=True) as db:
        accounts, rows, trades, current = _read(db)
        if current != revision:
            raise HTTPException(409, "账户、持仓或资金记录已变化，请重新预览")
        _simulate(accounts, rows, trades, row)
        ledger.save_fund(db, row)
    return {"message": "已登记资金记录"}


def undo(path, body):
    with ledger.transaction(path, write=True) as db:
        accounts, rows, trades, revision = _read(db)
        latest = next((r for r in reversed(rows) if not r["undone_at"]), None)
        if revision != body.revision or not latest or latest["id"] != body.id:
            raise HTTPException(409, "只能撤销当前账本最近一笔有效资金记录，请刷新")
        ledger.undo_fund(db, body.id)
        replay(accounts, ledger.fund_rows(db), trades)
    return {"message": "已撤销资金记录，两端余额已同步重算"}
