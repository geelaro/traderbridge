"""Read-only trade analysis. Manual pair changes update attribution metadata only."""
from collections import defaultdict
from decimal import Decimal
from importlib import import_module
import sqlite3

from fastapi import HTTPException

from api.services import local_actions
from api.services.holdings import asset_for, cycle_trades, instruments
from data import account_ledger, account_origins, holdings, intraday

PAIR = ("buy_id", "sell_id", "quantity", "buy_fee", "sell_fee", "gross", "net", "return_pct")
SUMMARY = ("count", "wins", "gross", "fees", "net")


def _calculate(groups):
    try:
        core = import_module("pios_core")
        if core.API_VERSION != 1 or not callable(getattr(core, "intraday_report", None)):
            raise ImportError
        return core.intraday_report(groups)
    except (ImportError, AttributeError, OSError) as exc:
        raise HTTPException(503, "做 T 统计需要兼容的 pios_core 0.16.0 或更新版本") from exc
    except (ValueError, TypeError, OverflowError, RuntimeError) as exc:
        raise HTTPException(422, "做 T 计算失败，请核对流水金额和数量") from exc


def _fills(rows):
    groups = defaultdict(list)
    for row in rows:
        if row["cancelled"] or row["kind"] not in ("buy", "sell"):
            continue
        groups[row["symbol"], row["day"]].append(
            (row["id"], row["kind"] == "buy", *(format(Decimal(row[k]), "f")
                                                for k in ("quantity", "price", "fee"))))
    return groups


def _eligible(fills):
    return len({r[1] for r in fills}) == 2


def _detail(key, fills, version, manual, output):
    pairs, remaining, error = output
    return dict(symbol=key[0], day=key[1], version=version, manual=manual is not None,
                invalid_pairs=[dict(buy_id=b, sell_id=s, quantity=q) for b, s, q in (manual or [])] if error else [],
                issue=error, pairs=[dict(zip(PAIR, row, strict=True)) for row in pairs],
                fills=[dict(id=i, buy=buy, quantity=q, price=p, fee=f) for i, buy, q, p, f in fills],
                remaining=[dict(id=i, quantity=q) for i, q in remaining])


def _cycle_rows(rows, current, cycle_id):
    if current and cycle_id is not None:
        raise HTTPException(422, "持仓周期与当前持仓筛选不能同时使用")
    active = [r for r in rows if not r["cancelled"]]
    try:
        core = import_module("pios_core")
        if core.API_VERSION != 1 or not callable(getattr(core, "holding_cycles", None)):
            raise ImportError
        cycles = core.holding_cycles(cycle_trades(active), {})
    except (ImportError, AttributeError, OSError) as exc:
        raise HTTPException(503, "按周期查询做 T 需要 pios_core 0.17.0 或更新版本") from exc
    except (ValueError, TypeError, ArithmeticError, RuntimeError) as exc:
        raise HTTPException(409, "请核对持仓周期流水") from exc
    selected = [c for c in cycles if (not c["closed"] if current else c["cycle_id"] == cycle_id)]
    if not current and not selected:
        raise HTTPException(404, "持仓周期不存在，请刷新")
    ids = {i for c in selected for i in c["entry_ids"]}
    return [r for r in active if r["id"] in ids]


def board(path, config, symbol, writable, *, current=False, cycle_id=None):
    with holdings.ledger(path) as db:
        db.execute("BEGIN")
        rows = holdings.entries(db)
        saved = intraday.selections(db)
    revision = holdings.revision(rows)
    if current or cycle_id is not None:
        rows = _cycle_rows(rows, current, cycle_id)
        # Same-symbol trades on a day cannot span two cycles. Keep stale
        # selections for visible days so invalid pair IDs still raise a warning.
        days = {(r["symbol"], r["day"]) for r in rows}
        saved = {k: v for k, v in saved.items() if k in days}
    groups = _fills(rows)
    keys = {k for k, v in groups.items() if _eligible(v)}
    keys.update(k for k, (_, manual) in saved.items() if manual)
    assets = instruments(config)
    by_currency = defaultdict(list)
    for key in sorted(keys, key=lambda k: (k[1], k[0]), reverse=True):
        if symbol and key[0] != symbol:
            continue
        currency = asset_for(assets, key[0])["currency"]
        by_currency[currency].append(key)
    sections = []
    for currency, selected in by_currency.items():
        inputs = [(groups[k], saved.get(k, (0, None))[1]) for k in selected]
        outputs, totals = _calculate(inputs)
        days = [_detail(k, fills, saved.get(k, (0, None))[0], manual, output)
                for k, (fills, manual), output in zip(selected, inputs, outputs, strict=True)]
        sections.append(dict(currency=currency, days=days,
                             totals=dict(zip(SUMMARY, totals, strict=True)) if currency != "XXX" else None))
    return dict(revision=revision, symbols=sorted({k[0] for k in keys}),
                sections=sections, writable=writable)


def adjust(path, config, body, *, account=None, accounts_db=None):
    key = body.symbol, body.day.isoformat()
    selections = None if body.pairs is None else [
        (p.buy_id, p.sell_id, format(p.quantity, "f")) for p in body.pairs]
    try:
        transaction = (account_ledger.transaction(path, write=True) if account else
                       local_actions.manual_write(path, accounts_db, body.symbol))
        with transaction as db:
            if account:
                rows = account_ledger.history(db, account)
                _, saved = account_origins.context(db, account, rows, key[1])
            else:
                rows = holdings.entries(db)
                saved = intraday.selections(db)
            version, prior = saved.get(key, (0, None))
            if body.revision != holdings.revision(rows) or body.version != version:
                raise HTTPException(409, "流水或配对已变化，请刷新后重新调整")
            fills = _fills(rows)[key]
            if not _eligible(fills) and not (prior and selections is None):
                raise HTTPException(409, "当日没有可配对的买卖流水")
            if selections is not None and asset_for(instruments(config), body.symbol)["currency"] == "XXX":
                raise HTTPException(409, "请先核对标的币种")
            outputs, totals = _calculate([(fills, selections)])
            detail = _detail(key, fills, version, selections, outputs[0])
            if detail["issue"]:
                raise HTTPException(422, detail["issue"])
            if body.save:
                if account:
                    account_origins.save_pairs(db, account, key, version, selections)
                else:
                    intraday.append(db, key, version, body.revision, selections)
                detail["version"] += 1
            return dict(day=detail, totals=dict(zip(SUMMARY, totals, strict=True)))
    except sqlite3.Error as exc:
        raise HTTPException(409, "配对暂时无法保存，请刷新后重试") from exc


def review_matches(rows, saved, *, details=True):
    """Same-day pairs cannot cross cycle boundaries. Never update the saved choices."""
    groups = _fills(rows)
    keys = sorted({(r["symbol"], r["day"]) for r in rows}, reverse=True)
    keys = [k for k in keys if _eligible(groups[k]) or saved.get(k, (0, None))[1]]
    inputs = [(groups[k], saved.get(k, (0, None))[1]) for k in keys]
    outputs, totals = _calculate(inputs)
    days = [_detail(k, fills, saved.get(k, (0, None))[0], manual, output)
            for k, (fills, manual), output in zip(keys, inputs, outputs, strict=True)] if details else []
    return dict(days=days, totals=dict(zip(SUMMARY, totals, strict=True)))


def orphaned_matches(saved, visible_days, cutoff):
    """Return enough context to preview resetting stale choices without any trades."""
    missing = sorted((key for key, (_, pairs) in saved.items()
                      if pairs and key[1] <= cutoff and key not in visible_days), reverse=True)
    return [_detail(key, [], *saved[key], ([], [], "原买卖流水已不存在")) for key in missing]
