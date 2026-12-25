"""Persistent local books with per-account revisions and one-use confirmations."""

from fastapi import HTTPException

from api.services import local_actions
from api.services.account_valuation import current_rows
from api.services.ledger_csv import HEADER, parse_rows, reconcile_rows, totals
from api.schemas.accounts import ManualRow
from data import account_ledger as ledger
from data import account_origins, holdings
from utils.env import load_toml


def register(path, body):
    broker = body.broker_name or body.broker
    with ledger.transaction(path, create=True) as db:
        account = ledger.register(db, broker, body.alias)
    return dict(id=account, broker=broker, alias=body.alias)


def overview(path, symbol, *, current=False):
    if not path.exists():
        return dict(reconcile_rows({}, symbol, sandbox=False), assigned={})
    with ledger.transaction(path) as db:
        accounts = ledger.accounts(db)
        histories = ledger.all_histories(db, accounts)
        assigned = account_origins.links(db)
        protected = {r[0] for r in db.execute("SELECT batch FROM pios_origins")} if assigned else set()
    visible = {key: current_rows(rows) for key, rows in histories.items()} if current else histories
    result = reconcile_rows(visible, symbol, sandbox=False, separate_fees=current)
    result["assigned"] = assigned
    for item, account in zip(result["accounts"], accounts, strict=True):
        item.update(alias=account["alias"], broker=account["broker"])
        rows = histories[account["id"]]
        # Writes and valuation snapshots always use the full ledger revision.
        item["revision"] = holdings.revision(rows)
        item["cancelled_symbols"] = sorted({r["symbol"] for r in rows if r["cancelled"]})
        latest = next((r for r in reversed(rows) if not r["cancelled"]), None)
        item["last_batch"] = latest["batch"] if latest and latest["batch"] not in protected else None
        if latest:
            batch = [r for r in rows if r["batch"] == latest["batch"]]
            item["last_import"] = dict(size=len(batch), created_at=latest["created_at"],
                                       symbols=sorted({r["symbol"] for r in batch}))
    return result


def _check(text, config, history):
    seen = {row["external_id"] for row in history if not row["cancelled"]}
    positions = holdings.balances(history)
    rows, errors = parse_rows(text, config, positions, seen, allow_splits=True)
    return rows, errors, positions


def preview(path, account, body):
    text = body.as_csv(HEADER) if isinstance(body, ManualRow) else body.text
    config = load_toml(local_actions.WATCHLIST)
    with ledger.transaction(path) as db:
        history = ledger.history(db, account)
    rows, errors, positions = _check(text, config, history)
    token = None
    if not errors:
        token = local_actions.remember(("account-import", path, account), (
            text, holdings.revision(history), local_actions.revision(config),
        ))
    return dict(account=account, token=token, rows=rows, errors=errors,
                balances=[] if errors else totals(positions))


def confirm(path, account, token):
    text, revision, config_revision = local_actions.consume(("account-import", path, account), token)
    with local_actions.config_lock, ledger.transaction(path, write=True) as db:
        config = load_toml(local_actions.WATCHLIST)
        history = ledger.history(db, account)
        if revision != holdings.revision(history) or config_revision != local_actions.revision(config):
            raise HTTPException(409, "账户或观察列表已变化，请重新预览")
        rows, errors, positions = _check(text, config, history)
        if errors:
            raise HTTPException(409, "流水校验失败，请重新预览")
        batch = ledger.insert(db, account, rows)
    return dict(account=account, batch=batch, revision=revision + len(rows), balances=totals(positions))


def undo(path, account, body):
    with local_actions.config_lock, ledger.transaction(path, write=True) as db:
        history = ledger.history(db, account)
        if holdings.revision(history) != body.revision:
            raise HTTPException(409, "账户已变化，请刷新后重试")
        before = holdings.balances(history)
        ledger.undo(db, account, body.batch)
        rows = ledger.history(db, account)
        after = holdings.balances(rows)
        listed = {r["symbol"].strip().upper() for r in load_toml(local_actions.WATCHLIST).get("watchlist", [])}
        for symbol, position in after.items():
            if symbol not in listed and position["quantity"] > before[symbol]["quantity"]:
                raise HTTPException(409, f"撤销会恢复 {symbol} 持仓，请先将其加入观察列表")
        balances = totals(after)
    return dict(account=account, revision=holdings.revision(rows), balances=balances)


def current(path, account, config, provider):
    from api.services.holdings import cycles

    with ledger.transaction(path) as db:
        rows = ledger.history(db, account)
    return cycles(config, None, provider, None, current=True, rows=rows)


def flows(path, account, symbol, page, cancelled, *, current=False):
    with ledger.transaction(path) as db:
        revision = ledger.account_revision(db, account)
        rows = ledger.symbol_history(db, account, symbol)
    if current and cancelled:
        raise HTTPException(422, "已撤销流水不属于有效持仓周期")
    if cancelled:
        rows = [r for r in rows if r["cancelled"]]
    else:
        # Replay the full symbol in chronological order before slicing realized P&L.
        if current:
            rows = current_rows(rows)
        holdings.balances(rows, separate_fees=current)
    size = 12
    end = max(0, len(rows) - (page - 1) * size)
    entries = [
        dict(r, realized=str(r["realized"]) if "realized" in r else None)
        for r in reversed(rows[max(0, end - size):end])
    ]
    return dict(revision=revision, entries=entries, pages=(len(rows)+size-1)//size, page=page)
