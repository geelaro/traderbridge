"""Batch metadata in a single isolated account ledger."""

from uuid import uuid4

from data import holdings


def init_imports(db):
    db.execute("""CREATE TABLE IF NOT EXISTS manual_imports (
        id INTEGER PRIMARY KEY REFERENCES manual_entries(id),
        batch TEXT NOT NULL, external_id TEXT NOT NULL, source_line INTEGER NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, undone_at TEXT
    )""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS active_external_id
                  ON manual_imports(external_id) WHERE undone_at IS NULL""")


def batches(db):
    return [dict(row) for row in db.execute("""
        SELECT batch, count(*) AS size, created_at, undone_at
        FROM manual_imports GROUP BY batch, created_at, undone_at ORDER BY max(id) DESC
    """)]


def insert(db, rows):
    batch = uuid4().hex
    stamp = db.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0]
    for row in rows:
        cur = db.execute("""INSERT INTO manual_entries(symbol,day,kind,quantity,price,fee)
                            VALUES (:symbol,:day,:kind,:quantity,:price,:fee)""", row)
        db.execute("""INSERT INTO manual_imports(id,batch,external_id,source_line,created_at)
                      VALUES (?,?,?,?,?)""", (cur.lastrowid, batch, row["external_id"], row["line"], stamp))
    return batch


def undo(db, batch, revision):
    if revision != holdings.revision(holdings.entries(db)):
        raise holdings.LedgerConflict("账本已更新，请刷新后再试")
    latest = db.execute("SELECT batch FROM manual_imports WHERE undone_at IS NULL ORDER BY id DESC LIMIT 1").fetchone()
    if not latest or latest[0] != batch:
        raise holdings.LedgerConflict("只能撤销最近一批有效导入")
    db.execute("UPDATE manual_entries SET cancelled=1 WHERE id IN (SELECT id FROM manual_imports WHERE batch=?)",
               (batch,))
    db.execute("UPDATE manual_imports SET undone_at=CURRENT_TIMESTAMP WHERE batch=?", (batch,))
    holdings.balances(holdings.entries(db))
