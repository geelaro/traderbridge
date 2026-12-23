"""Manual long-only ledger. No interaction with order or simulated position tables."""

import json
import sqlite3
from contextlib import closing, contextmanager
from decimal import Decimal


class LedgerConflict(ValueError):
    pass


@contextmanager
def ledger(path, *, writing=False):
    # Independent transactions, never commit an existing cache batch.
    with closing(sqlite3.connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        if writing:
            db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS manual_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL,
            day TEXT NOT NULL, kind TEXT NOT NULL, quantity TEXT NOT NULL,
            price TEXT NOT NULL, fee TEXT NOT NULL, cancelled INTEGER NOT NULL DEFAULT 0
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS manual_reviews (
            id INTEGER PRIMARY KEY, symbol TEXT NOT NULL, day TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, fields TEXT NOT NULL,
            quantity TEXT NOT NULL, basis TEXT NOT NULL, realized TEXT NOT NULL,
            first_entry INTEGER NOT NULL REFERENCES manual_entries(id)
        )""")
        yield db


def entries(db, *, symbol=None):
    fields = "e.*"
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='manual_entry_edits'").fetchone():
        fields += ", (SELECT count(*) FROM manual_entry_edits m WHERE m.entry_id=e.id) AS edit_count"
    query = f"SELECT {fields} FROM manual_entries e"
    if symbol is not None:
        query += " WHERE e.symbol=?"
    return [dict(row) for row in db.execute(query + " ORDER BY e.id", () if symbol is None else (symbol,))]


def imported_ids(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='manual_imports'").fetchone():
        return set()
    return {r[0] for r in db.execute("SELECT id FROM manual_imports")}


def edit_history(db, rows):
    if not any(row.get("edit_count") for row in rows):
        return
    by_id = {r["id"]: r for r in rows}
    for edit in db.execute("SELECT * FROM manual_entry_edits ORDER BY id DESC"):
        by_id[edit["entry_id"]].setdefault("edits", []).append(dict(edit))


def balances(rows, *, separate_fees=False):
    """Manual views report gross results. Broker books retain their original fee policy."""
    positions = {}
    for row in rows:
        if row["cancelled"]:
            continue
        apply_entry(positions, row, separate_fees=separate_fees)
    return positions


def apply_entry(positions, row, *, separate_fees=False):
    """Apply one active entry using the same rules for replay and CSV preview."""
    position = positions.setdefault(row["symbol"], {
        "quantity": Decimal(0), "basis": Decimal(0), "realized": Decimal(0),
        "last_day": "", "last_id": 0, "first_entry": row["id"],
    })
    qty, price, fee = (Decimal(row[k]) for k in ("quantity", "price", "fee"))
    held = position["quantity"]
    if row["day"] < position["last_day"]:
        raise LedgerConflict("请按该标的的成交日期顺序录入")
    if row["kind"] == "split":
        if not held or qty <= 0 or qty == 1 or price or fee:
            raise LedgerConflict("拆股须有持仓，倍率为非 1 正数，单价与费用均为 0")
        adjusted = held * qty
        if adjusted != adjusted.quantize(Decimal("0.000001")) or adjusted >= 10 ** 9:
            raise LedgerConflict("拆股后数量超出账本精度，请先核对零股处理")
        position["quantity"] = adjusted
    elif row["kind"] == "sell":
        if qty > held:
            raise LedgerConflict("卖出数量不能超过当前持仓")
        removed = position["basis"] if qty == held else position["basis"] * qty / held
        position["quantity"] -= qty
        position["basis"] -= removed
        row["realized"] = qty * price - (0 if separate_fees else fee) - removed
        position["realized"] += row["realized"]
    else:
        if held and row["kind"] == "opening":
            raise LedgerConflict("该标的已有持仓，请使用买入记录加仓")
        position["quantity"] += qty
        position["basis"] += qty * price + (0 if separate_fees else fee)
    position.update(last_day=row["day"], last_id=row["id"])


def revision(rows):
    return len(rows) + sum(r["cancelled"] + r.get("edit_count", 0) for r in rows)


def correct(db, change):
    """Validate the original sequence and archive the old values in the same write transaction."""
    rows = entries(db)
    if revision(rows) != change.revision:
        raise LedgerConflict("持仓已变化，请刷新后再修改")
    target = next((r for r in rows if r["id"] == change.entry_id and r["symbol"] == change.symbol), None)
    if not target or target["cancelled"]:
        raise LedgerConflict("该流水不存在或已撤销")
    if change.entry_id in imported_ids(db):
        raise LedgerConflict("批量导入的记录需整批更正")
    before = target.copy()
    target.update(day=change.day.isoformat(), kind=change.kind, quantity=format(change.quantity, "f"),
                  price=format(change.price, "f"), fee=format(change.fee, "f"))
    if (before["day"] == target["day"] and before["kind"] == target["kind"]
            and all(Decimal(before[k]) == Decimal(target[k]) for k in ("quantity", "price", "fee"))):
        raise LedgerConflict("流水内容没有变化")
    balances(rows, separate_fees=True)
    init_edits(db)
    db.execute("""INSERT INTO manual_entry_edits(entry_id,day,kind,quantity,price,fee)
                  VALUES (:id,:day,:kind,:quantity,:price,:fee)""", before)
    db.execute("""UPDATE manual_entries SET day=:day, kind=:kind, quantity=:quantity,
                  price=:price, fee=:fee WHERE id=:id""", target)


def record(db, change):
    rows = entries(db)
    if revision(rows) != change.revision:
        raise LedgerConflict("持仓已变化，请刷新后再试")
    if change.kind == "undo":
        pos = balances(rows).get(change.symbol)
        if not pos or pos["last_id"] != change.entry_id:
            raise LedgerConflict("仅可撤销该标的最后一笔有效记录")
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='manual_imports'").fetchone():
            if db.execute("SELECT 1 FROM manual_imports WHERE id=?", (change.entry_id,)).fetchone():
                raise LedgerConflict("批量导入的记录需整批撤销")
        db.execute("UPDATE manual_entries SET cancelled=1 WHERE id=?", (change.entry_id,))
    else:
        db.execute("""INSERT INTO manual_entries(symbol,day,kind,quantity,price,fee)
                      VALUES (?,?,?,?,?,?)""",
                   (change.symbol, change.day.isoformat(), change.kind,
                    str(change.quantity), str(change.price), str(change.fee)))
        balances(entries(db))  # Any invalid trade rolls back the transaction.


def review_history(db, day, *, symbol=None):
    return [dict(row) for row in db.execute(
        "SELECT * FROM manual_reviews WHERE day <= ? AND (? IS NULL OR symbol=?) ORDER BY day DESC, id DESC",
        (day, symbol, symbol))]


def append_review(db, change, position):
    db.execute("""INSERT INTO manual_reviews
        (symbol, day, fields, quantity, basis, realized, first_entry)
        VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (change.symbol, change.day.isoformat(), change.fields.model_dump_json(),
         str(position["quantity"]), str(position["basis"]), str(position["realized"]),
         position["first_entry"]))


def read_entries(path):
    """Snapshot manual rows without initializing tables on a new research database."""
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='manual_entries'").fetchone():
            return []
        return entries(db)


def init_edits(db):
    db.execute("""CREATE TABLE IF NOT EXISTS manual_entry_edits (
        id INTEGER PRIMARY KEY, entry_id INTEGER NOT NULL REFERENCES manual_entries(id),
        changed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
        day TEXT NOT NULL, kind TEXT NOT NULL, quantity TEXT NOT NULL, price TEXT NOT NULL, fee TEXT NOT NULL
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS manual_edits_entry ON manual_entry_edits(entry_id)")


def init_cycle_reviews(db):
    db.execute("""CREATE TABLE IF NOT EXISTS manual_cycle_reviews (
        id INTEGER PRIMARY KEY, symbol TEXT NOT NULL, cycle_id INTEGER NOT NULL REFERENCES manual_entries(id),
        day TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        fields TEXT NOT NULL, snapshot TEXT NOT NULL, entries TEXT NOT NULL)""")


def cycle_notes(db, day, *, symbol=None):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='manual_cycle_reviews' AND type='table'").fetchone():
        return []
    return [dict(row, entries=json.loads(row["entries"]), **json.loads(row["snapshot"]))
            for row in db.execute("""SELECT * FROM manual_cycle_reviews WHERE day<=? AND (? IS NULL OR symbol=?)
                                    ORDER BY day DESC,id DESC""", (day, symbol, symbol))]


def append_cycle_note(db, change, cycle, entries):
    init_cycle_reviews(db)
    snapshot = {key: cycle[key] for key in ("quantity", "basis", "realized", "fees")}
    db.execute("""INSERT INTO manual_cycle_reviews(symbol,cycle_id,day,fields,snapshot,entries)
                  VALUES (?,?,?,?,?,?)""",
               (change.symbol, change.cycle_id, change.day.isoformat(), change.fields.model_dump_json(),
                json.dumps(snapshot), json.dumps(entries)))
