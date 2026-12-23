"""Optional, transactionally installed provenance and account-scoped cycle notes."""
import json


COLUMNS = {
    "pios_pairs": ("id", "account_id", "symbol", "day", "version", "pairs"),
    "pios_origins": ("id", "symbol", "account_id", "batch", "snapshot"),
    "pios_cycle_notes": ("id", "account_id", "symbol", "cycle_id", "day", "created_at",
                         "fields", "snapshot", "entries"),
}


def enabled(db):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pios_origins'").fetchone())


def initialize(db):
    if enabled(db):
        return
    db.execute("""CREATE TABLE pios_pairs (
        id INTEGER PRIMARY KEY, account_id TEXT NOT NULL REFERENCES pios_accounts(id),
        symbol TEXT NOT NULL, day TEXT NOT NULL, version INTEGER NOT NULL, pairs TEXT NOT NULL,
        UNIQUE(account_id,symbol,day,version))""")
    db.execute("""CREATE TABLE pios_origins (
        id INTEGER PRIMARY KEY, symbol TEXT UNIQUE NOT NULL,
        account_id TEXT NOT NULL REFERENCES pios_accounts(id),
        batch TEXT UNIQUE NOT NULL, snapshot TEXT NOT NULL)""")
    db.execute("""CREATE TABLE pios_cycle_notes (
        id INTEGER PRIMARY KEY, account_id TEXT NOT NULL REFERENCES pios_accounts(id),
        symbol TEXT NOT NULL, cycle_id INTEGER NOT NULL REFERENCES pios_entries(id),
        day TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        fields TEXT NOT NULL, snapshot TEXT NOT NULL, entries TEXT NOT NULL)""")


def links(db):
    if not enabled(db):
        return {}
    return {r["symbol"]: r["account_id"] for r in db.execute("SELECT symbol,account_id FROM pios_origins")}


def is_assigned(db, symbol):
    return enabled(db) and db.execute("SELECT 1 FROM pios_origins WHERE symbol=?", (symbol,)).fetchone() is not None


def protected(db, batch):
    return enabled(db) and db.execute("SELECT 1 FROM pios_origins WHERE batch=?", (batch,)).fetchone() is not None


def notes(db, account, day):
    if not enabled(db):
        return []
    return [dict(r, entries=json.loads(r["entries"]), **json.loads(r["snapshot"]))
            for r in db.execute("""SELECT * FROM pios_cycle_notes WHERE account_id=? AND day<=?
                                   ORDER BY day DESC,id DESC""", (account, day))]


def append(db, account, symbol, key, day, fields, cycle, refs, created=None):
    initialize(db)
    snapshot = {k: cycle[k] for k in ("quantity", "basis", "realized", "fees")}
    db.execute("""INSERT INTO pios_cycle_notes(account_id,symbol,cycle_id,day,fields,snapshot,entries,created_at)
                  VALUES (?,?,?,?,?,?,?,coalesce(?,CURRENT_TIMESTAMP))""",
               (account, symbol, key, day, fields, json.dumps(snapshot), json.dumps(refs), created))


def record(db, account, symbol, batch, source):
    initialize(db)
    ids = {r["source_line"]: r["id"] for r in db.execute(
        "SELECT id,source_line FROM pios_entries WHERE batch=?", (batch,))}
    # Preserve missing references as invalid, never point at another account's trade.
    def mapped(key):
        return ids.get(key, -key)

    pending = []
    for note in reversed(source["notes"]):
        refs = [[mapped(i), count] for i, count in note["entries"]]
        if note["cycle_id"] in ids:
            append(db, account, symbol, mapped(note["cycle_id"]), note["day"], note["fields"],
                   note, refs, note["created_at"])
        else:
            # A cancelled opening cannot be a foreign key in the live account ledger.
            pending.append(dict(note, id=-note["id"], cycle_id=mapped(note["cycle_id"]), entries=refs))
    legacy = []
    for note in source["legacy"]:
        changed = any(r["cancelled"] and r["day"] <= note["day"] for r in source["rows"])
        legacy.append(dict(note, first_entry=-note["first_entry"] if changed else mapped(note["first_entry"])))
    edits = {mapped(r["id"]): r["edit_count"] for r in source["rows"] if r.get("edit_count")}
    pairs = {day: (version, None if choices is None else
                   [(mapped(b), mapped(s), q) for b, s, q in choices])
             for day, (version, choices) in source["pairs"].items()}
    snapshot = dict(legacy=legacy + pending, edits=edits, pairs=pairs)
    db.execute("INSERT INTO pios_origins(symbol,account_id,batch,snapshot) VALUES (?,?,?,?)",
               (symbol, account, batch, json.dumps(snapshot)))


def context(db, account, rows, cutoff):
    legacy, saved, edits = [], {}, {}
    if enabled(db):
        for symbol, raw in db.execute("SELECT symbol,snapshot FROM pios_origins WHERE account_id=?", (account,)):
            snapshot = json.loads(raw)
            legacy.extend(n for n in snapshot["legacy"] if n["day"] <= cutoff)
            edits[symbol] = snapshot["edits"]
            for day, (version, pairs) in snapshot["pairs"].items():
                saved[symbol, day] = version, None if pairs is None else [tuple(p) for p in pairs]
        for row in rows:
            changes = edits.get(row["symbol"])
            if changes is not None:
                row["edit_count"] = changes.get(str(row["id"]), 0)
        # Only the last saved choice overrides an imported pairing, including resets.
        for symbol, day, version, raw in db.execute("""
                SELECT symbol,day,version,pairs FROM pios_pairs WHERE id IN (
                    SELECT max(id) FROM pios_pairs WHERE account_id=? GROUP BY symbol,day
                )""", (account,)):
            pairs = json.loads(raw)
            saved[symbol, day] = version, None if pairs is None else [tuple(p) for p in pairs]
    return legacy, saved


def save_pairs(db, account, key, version, pairs):
    initialize(db)
    db.execute("INSERT INTO pios_pairs(account_id,symbol,day,version,pairs) VALUES (?,?,?,?,?)",
               (account, *key, version + 1, json.dumps(pairs)))
