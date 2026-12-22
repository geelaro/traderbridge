"""Offline comparison of a verified staging snapshot with one explicitly chosen account."""
from bisect import bisect_right
from datetime import date, datetime, time, timezone as tz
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


def _account_rows(db, alias):
    account = next((r for r in account_ledger.accounts(db) if r["alias"] == alias), None)
    if not account:
        raise ValueError("未找到指定分户，请核对账户别名及大小写")
    return account["created_at"], account_ledger.history(db, account["id"])


def _utc_second(value, field="分户账本登记或撤销"):
    # SQLite CURRENT_TIMESTAMP stores UTC without a zone suffix.
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.isoformat(" ") != value or len(value) != 19:
            raise ValueError
    except (ValueError, TypeError) as exc:
        raise ValueError(f"{field}时间格式无效") from exc
    return int(stamp.replace(tzinfo=tz.utc).timestamp())


def _recorded_cutoffs(replay):
    cutoffs = {}
    last = replay.since
    for page, _ in replay.checkpoints:
        stamp = _utc_second(replay.recorded_at[page.cursor], "核对成功记录")
        if stamp < max(last, page.as_of):
            raise ValueError("核对成功时间早于来源快照或上一批成功时间")
        cutoffs[page.cursor] = last = stamp
    return cutoffs


class _LedgerTimeline:
    def __init__(self, registered, rows):
        self.registered = _utc_second(registered)
        self.entries = []
        self.changes = []
        for row in rows:
            created = _utc_second(row["created_at"])
            undone = _utc_second(row["undone_at"]) if row["undone_at"] is not None else None
            if created < self.registered or (undone is not None and undone < created):
                raise ValueError("分户登记、流水录入与撤销时间顺序异常")
            self.entries.append((created, undone, row))
            self.changes.append(created)
            if undone is not None:
                self.changes.append(undone)
        self.changes.sort()

    def version(self, cutoff):
        if cutoff < self.registered:
            raise ValueError("账本截止时该分户尚未登记，无法还原账本")
        return bisect_right(self.changes, cutoff)

    def active(self, cutoff):
        for created, undone, row in self.entries:
            if created <= cutoff and (undone is None or cutoff < undone):
                yield dict(row, cancelled=False, undone_at=None)


def _local_rows(rows, currency, start, end):
    initial, all_rows, fills = [], [], []
    excluded = 0
    for row in rows:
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


def compare(path, book, alias, timezone, *, cursor=None, history=False, ledger_at="current"):
    if ledger_at not in ("current", "snapshot", "recorded"):
        raise ValueError("未知的账本时间选项")
    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("账本时区无效，请使用 IANA 时区名称") from exc
    core = reconciliation._core()
    if not all(callable(getattr(core, k, None)) for k in ("compare_fills", "compare_positions")):
        raise RuntimeError("账本核对需要 pios_core 0.11.0 或更新版本")
    replay = reconciliation.verified_replay(path)
    if not replay.checkpoints:
        raise ValueError("没有核对成功的批次，请先执行 check")
    if cursor is not None and history:
        raise ValueError("不能同时指定单个批次和全部历史")
    selected = replay.checkpoints if history else replay.checkpoints[-1:]
    if cursor is not None:
        selected = [(p, n) for p, n in replay.checkpoints if p.cursor == cursor]
        if not selected:
            raise ValueError("找不到指定的成功批次，请核对 cursor")
    if replay.scope.currency not in ("USD", "CNY"):
        raise ValueError("当前账本核对仅支持美元或人民币")
    recorded = _recorded_cutoffs(replay) if ledger_at == "recorded" else {}
    with account_ledger.transaction(book) as db:
        registered, rows = _account_rows(db, alias)
    timeline = _LedgerTimeline(registered, rows) if ledger_at != "current" else None
    source, reports = [], []
    local_key = None
    for page, stop in selected:
        end = datetime.fromtimestamp(page.as_of, zone).date()
        cutoff = recorded.get(page.cursor, page.as_of) if timeline else None
        key = (end, timeline.version(cutoff) if timeline else None)
        if local_key != key:
            active = timeline.active(cutoff) if timeline else rows
            first_day = datetime.fromtimestamp(replay.since+1, zone).date()
            local_rows = _local_rows(active, replay.scope.currency, first_day, end)
            local_key = key
        # Normalize each revision once, stopping at the current page's boundary.
        for ref, version, symbol, at, side, qty, price, fee in replay.history[len(source):stop]:
            day = datetime.fromtimestamp(at, zone).date()
            if describe(symbol, day)["currency"] != replay.scope.currency:
                raise ValueError("来源成交标的与核对币种不一致")
            source.append((ref, version, symbol, day.toordinal(), side, qty, price, fee))
        report = _compare_page(core, replay, page, source, local_rows, alias, zone, ledger_at)
        report["ledger_cutoff"] = cutoff
        reports.append(report)
    if not history:
        return reports[0]
    first_gap = next((r["cursor"] for r in reports if not r["matched"]), None)
    return dict(matched=first_gap is None, first_mismatch=first_gap,
                latest_matched=reports[-1]["matched"], fill_history=_fill_history(reports), batches=reports)


def _fill_history(reports):
    """Group consecutive gaps by stable fill ID, keeping recurrences separate."""
    intervals, active = [], {}
    for report in reports:
        cursor = report["cursor"]
        refs = {(gap["source"] or gap["ledger"])["reference"] for gap in report["fill_gaps"]}
        for ref in active.keys() - refs:
            active.pop(ref)["absent_from"] = cursor
        for ref in sorted(refs):
            if ref not in active:
                active[ref] = dict(reference=ref, first=cursor, absent_from=None)
                intervals.append(active[ref])
            active[ref]["last"] = cursor
    return intervals


def _compare_page(core, replay, page, source, local_rows, alias, zone, ledger_at):
    # Timestamps are integral seconds. The source excludes the opening instant.
    first = datetime.fromtimestamp(replay.since+1, zone)
    last = datetime.fromtimestamp(page.as_of, zone)
    start, end = first.date(), last.date()
    currency = replay.scope.currency
    for marks, day in ((replay.opening, start), (page.positions, end)):
        if any(describe(symbol, day)["currency"] != currency for symbol, _ in marks):
            raise ValueError("来源快照标的与核对币种不一致")
    initial, current, ledger, excluded = local_rows
    opening = core.compare_positions(replay.opening, initial)
    closing = core.compare_positions(list(page.positions), current)
    fills = [dict(source=_describe_fill(source, i), ledger=_describe_fill(ledger, j), fields=fields,
                  source_version=source[i][1] if i is not None else None)
             for i, j, fields in core.compare_fills(source, ledger)]
    warnings = []
    if first.time() != time.min or last.time() != time(23, 59, 59):
        warnings.append("来源未覆盖完整自然日，账本按整日核对，请检查边界日成交")
    if ledger_at != "current":
        event = "来源快照" if ledger_at == "snapshot" else "本地核对成功时间"
        warnings.append(f"按{event}所在秒末的登记和撤销记录还原账本，无法区分同秒操作先后")
    elif page is not replay.latest:
        warnings.append("历史批次与当前账本有效流水对比，未还原当时的账本版本")
    if page is replay.latest and replay.last_result != "matched":
        warnings.append("最近一次核对失败，本次仅比较上次成功批次")
    return dict(matched=not (opening or closing or fills), source=replay.scope.source,
                ledger_at=ledger_at,
                account=replay.scope.account, ledger_alias=alias, currency=currency, cursor=page.cursor,
                since=replay.since, as_of=page.as_of, timezone=zone.key, start=start.isoformat(),
                end=end.isoformat(), excluded_currency_rows=excluded, warnings=warnings,
                opening_gaps=opening, closing_gaps=closing, fill_gaps=fills)
