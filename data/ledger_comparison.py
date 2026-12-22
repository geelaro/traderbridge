"""Offline comparison of a verified staging snapshot with one explicitly chosen account."""
from datetime import date, datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from data import account_ledger, holdings, reconciliation
from data.asset_catalog import describe


def _fixed(value):
    # A historical split may leave a scale of 12 with only six significant decimals.
    text = format(Decimal(value), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _balances(rows):
    return [(symbol, _fixed(pos["quantity"])) for symbol, pos in holdings.balances(rows).items()]


def _local_rows(db, alias, currency, start, end):
    account = next((r for r in account_ledger.accounts(db) if r["alias"] == alias), None)
    if not account:
        raise ValueError("未找到指定分户，请核对账户别名及大小写")
    initial, all_rows, fills = [], [], []
    excluded = 0
    for row in account_ledger.history(db, account["id"]):
        if row["cancelled"]:
            continue
        day = date.fromisoformat(row["day"])
        if day > end:
            continue
        unit = describe(row["symbol"], day)["currency"]
        if unit == "XXX":
            raise ValueError("分户账本存在币种未核实的标的")
        if unit != currency:
            excluded += 1
            continue
        all_rows.append(row)
        if day < start or (day == start and row["kind"] == "opening"):
            initial.append(row)
        elif row["kind"] in ("buy", "sell"):
            fills.append((row["external_id"], 1, row["symbol"], day.toordinal(), row["kind"],
                          _fixed(row["quantity"]), _fixed(row["price"]), _fixed(row["fee"])))
        else:
            raise ValueError("区间内有拆股或新增期初，请从调整完成后重新建立核对期初")
    return _balances(initial), _balances(all_rows), fills, excluded


def _describe_fill(rows, index):
    if index is None:
        return None
    ref, _, symbol, day, side, quantity, price, fee = rows[index]
    return dict(reference=ref, symbol=symbol, day=date.fromordinal(day).isoformat(),
                side=side, quantity=quantity, price=price, fee=fee)


def compare(path, book, alias, timezone):
    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("账本时区无效，请使用 IANA 时区名称") from exc
    core = reconciliation._core()
    if not all(callable(getattr(core, k, None)) for k in ("compare_fills", "compare_positions")):
        raise RuntimeError("账本核对需要 pios_core 0.11.0 或更新版本")
    replay = reconciliation.verified_replay(path)
    page = replay.latest
    if page is None:
        raise ValueError("没有核对成功的批次，请先执行 check")
    # Timestamps are integral seconds. The source excludes the opening instant.
    first = datetime.fromtimestamp(replay.since+1, zone)
    last = datetime.fromtimestamp(page.as_of, zone)
    start, end = first.date(), last.date()
    currency = replay.scope.currency
    if currency not in ("USD", "CNY"):
        raise ValueError("当前账本核对仅支持美元或人民币")
    source = []
    for ref, version, symbol, at, side, qty, price, fee in replay.history:
        day = datetime.fromtimestamp(at, zone).date()
        if describe(symbol, day)["currency"] != currency:
            raise ValueError("来源成交标的与核对币种不一致")
        source.append((ref, version, symbol, day.toordinal(), side, qty, price, fee))
    for marks, day in ((replay.opening, start), (page.positions, end)):
        if any(describe(symbol, day)["currency"] != currency for symbol, _ in marks):
            raise ValueError("来源快照标的与核对币种不一致")
    with account_ledger.transaction(book) as db:
        initial, current, ledger, excluded = _local_rows(db, alias, currency, start, end)
    opening = core.compare_positions(replay.opening, initial)
    closing = core.compare_positions(list(page.positions), current)
    fills = [dict(source=_describe_fill(source, i), ledger=_describe_fill(ledger, j), fields=fields,
                  source_version=source[i][1] if i is not None else None)
             for i, j, fields in core.compare_fills(source, ledger)]
    warnings = []
    if first.time() != time.min or last.time() != time(23, 59, 59):
        warnings.append("来源未覆盖完整自然日，账本按整日核对，请检查边界日成交")
    if replay.last_result != "matched":
        warnings.append("最近一次核对失败，本次仅比较上次成功批次")
    return dict(matched=not (opening or closing or fills), source=replay.scope.source,
                account=replay.scope.account, ledger_alias=alias, currency=currency, cursor=page.cursor,
                since=replay.since, as_of=page.as_of, timezone=timezone, start=start.isoformat(),
                end=end.isoformat(), excluded_currency_rows=excluded, warnings=warnings,
                opening_gaps=opening, closing_gaps=closing, fill_gaps=fills)
