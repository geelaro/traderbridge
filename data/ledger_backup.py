"""Authenticated logical backups of manual or multi-account books. Never restore in place."""

from hashlib import sha256
import json
import os
import sqlite3
import subprocess
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from Crypto.Cipher import AES
from Crypto.Protocol.KDF import scrypt

from data import account_ledger, account_origins, funds, holdings, intraday, ledger_imports, wealth_archive

MAGIC = b"TBLEDGER\x01"
ACCOUNT_MAGIC = b"TBACCOUNTS\x01"
ARCHIVE_MAGIC = b"TBVALUATIONS\x01"
ACCOUNT_COLUMNS = {
    "pios_accounts": ("id", "broker", "alias", "created_at"),
    "pios_entries": ("id", "account_id", "external_id", "batch", "source_line", "symbol",
                     "day", "kind", "quantity", "price", "fee", "created_at", "undone_at"),
}
ACCOUNT_TABLES = tuple(ACCOUNT_COLUMNS)
FUND_COLUMNS = ("id", "account_id", "external_id", "day", "kind", "currency", "amount",
                "debt", "peer", "target_currency", "received", "created_at", "undone_at")
TABLES = ("manual_entries", "manual_reviews")
OPTIONAL_MANUAL = {
    "manual_imports": ledger_imports.init_imports,
    "manual_entry_edits": holdings.init_edits,
    "manual_intraday": intraday.init_intraday,
    "manual_cycle_reviews": holdings.init_cycle_reviews,
}


def _cipher(password, salt, nonce, magic):
    key = scrypt(password.encode("utf-8"), salt, 32, N=2**17, r=8, p=1)
    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
    cipher.update(magic)
    return cipher


def _snapshot(db, tables):
    result = {}
    for table in tables:
        # Registration order is part of the account overview. UUIDs are not chronological.
        order = "rowid" if table == "pios_accounts" else "id"
        cursor = db.execute(f"SELECT * FROM {table} ORDER BY {order}")
        result[table] = dict(columns=[col[0] for col in cursor.description],
                             rows=[list(row) for row in cursor])
    return result


def _check_accounts(db):
    columns_by_table = ACCOUNT_COLUMNS.copy()
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version >= 2:
        columns_by_table["pios_funds"] = FUND_COLUMNS
    if version >= 3:
        columns_by_table["pios_wealth"] = ("id", "plan", "snapshot", "created_at")
        for plan, snapshot in db.execute("SELECT plan, snapshot FROM pios_wealth"):
            if not isinstance(json.loads(plan), dict) or not isinstance(json.loads(snapshot), dict):
                raise ValueError("财富战略版本损坏")
    if version >= 4:
        columns_by_table["pios_budgets"] = ("id", "wealth_id", "snapshot", "created_at")
        for wealth_id, snapshot in db.execute("SELECT wealth_id, snapshot FROM pios_budgets"):
            if json.loads(snapshot).get("wealth_version") != wealth_id:
                raise ValueError("预算引用的估值版本不一致")
    if version >= 5:
        columns_by_table["pios_decisions"] = ("id", "asset", "horizon", "version", "snapshot", "recorded_at")
        account_ledger.check_decisions(db)
    if version >= 6:
        columns_by_table["pios_sim_plans"] = ("id", "decision_id", "account_id", "snapshot", "recorded_at")
        columns_by_table["pios_sim_checks"] = ("id", "plan_id", "snapshot", "recorded_at")
        account_ledger.check_sim_plans(db)
    if version >= 7:
        columns_by_table["pios_sim_events"] = ("id", "account_id", "plan_id", "ref", "kind", "snapshot", "recorded_at")
        account_ledger.check_sim_events(db)
    if version >= 8:
        columns_by_table["pios_opportunity_reviews"] = ("id", "asset", "horizon", "opportunity_version", "version", "snapshot", "recorded_at")
        account_ledger.check_opportunity_reviews(db)
    if version >= 9:
        columns_by_table["pios_stress"] = ("id", "wealth_id", "snapshot", "recorded_at")
        account_ledger.check_stress(db)
    if version >= 10:
        columns_by_table["pios_sim_plans"] += ("batch",)
    if version >= 11:
        columns_by_table["pios_journal"] = ("id", "kind", "subject", "version", "review_id", "snapshot", "recorded_at")
        account_ledger.check_journal(db)
    if account_origins.enabled(db):
        columns_by_table.update(account_origins.COLUMNS)
    for table, expected in columns_by_table.items():
        columns = db.execute(f"SELECT * FROM {table} LIMIT 0").description
        if tuple(col[0] for col in columns) != expected:
            raise ValueError("分户账本结构不兼容")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("分户流水缺少所属账户")
    if db.execute("""SELECT 1 FROM pios_entries GROUP BY batch
                     HAVING count(DISTINCT account_id) != 1
                     OR count(DISTINCT source_line) != count(*)
                     OR count(undone_at) NOT IN (0, count(*))
                     OR count(DISTINCT undone_at) > 1 LIMIT 1""").fetchone():
        raise ValueError("分户批次归属、行号或撤销状态不一致")
    accounts = [a["id"] for a in account_ledger.accounts(db)]
    trades = []
    for account_id in accounts:
        rows = account_ledger.history(db, account_id)
        trades.extend(rows)
        for row in rows:
            qty, price, fee = (Decimal(row[k]) for k in ("quantity", "price", "fee"))
            split = row["kind"] == "split"
            if (row["kind"] not in ("opening", "buy", "sell", "split")
                    or not all(v.is_finite() for v in (qty, price, fee))
                    or qty <= 0 or fee < 0 or (row["kind"] == "opening" and fee
                    and not account_origins.protected(db, row["batch"]))
                    or (split and (price or fee or qty == 1 or "pios_funds" not in columns_by_table))
                    or (not split and price <= 0)):
                raise ValueError("分户流水无效")
        holdings.balances(rows)
    funds.replay(accounts, account_ledger.fund_rows(db), trades)
    return tuple(columns_by_table)


def _ordered_rows(db, tables, table):
    if table not in tables:
        return
    for row in db.execute(f"SELECT * FROM {table} ORDER BY id"):
        values = tuple(row)
        # v10 assigns batch 1 to every pre-existing single-plan decision.
        if table == "pios_sim_plans" and "batch" not in row.keys():
            values += (1,)
        yield values


def _changes(old, current):
    """Merge primary-key ordered streams without retaining both histories."""
    added = missing = changed = 0
    a, b = next(old, None), next(current, None)
    while a is not None or b is not None:
        if a is None or (b is not None and b[0] < a[0]):
            added += 1
            b = next(current, None)
        elif b is None or a[0] < b[0]:
            missing += 1
            a = next(old, None)
        else:
            changed += a != b
            a, b = next(old, None), next(current, None)
    return dict(added=added, missing=missing, changed=changed)


def compare_accounts(restored: Path, current: Path):
    """Report changes relative to a restored baseline, without returning private records."""
    if restored.samefile(current):
        raise ValueError("请使用两个独立的分户账本")
    with account_ledger.transaction(restored.resolve()) as old, account_ledger.transaction(current.resolve()) as new:
        before, after = _check_accounts(old), _check_accounts(new)
        versions = [db.execute("PRAGMA user_version").fetchone()[0] for db in (old, new)]
        changes = {}
        for table in dict.fromkeys(before + after):
            diff = _changes(_ordered_rows(old, before, table), _ordered_rows(new, after, table))
            if any(diff.values()):
                changes[table] = diff
        left, right = ([r[0] for r in db.execute("SELECT id FROM pios_accounts ORDER BY rowid")]
                       for db in (old, new))
        common = set(left).intersection(right)
        reordered = [k for k in left if k in common] != [k for k in right if k in common]
        return dict(restored_version=versions[0], current_version=versions[1],
                    reordered=reordered, changes=changes)


def _private_folder(folder):
    """Protect new files, including SQLite journals, before writing any data."""
    if os.name != "nt":
        return  # TemporaryDirectory is already private on POSIX.
    system = Path(os.environ["SystemRoot"]) / "System32"
    # Windows chmod does not set access rights. Only change the fresh temp directory.
    try:
        user = subprocess.check_output([system / "whoami.exe", "/user", "/fo", "csv", "/nh"])
        sid = user.strip().rsplit(b",", 1)[-1].strip(b'"').decode("ascii")
        if not sid.startswith("S-1-"):
            raise OSError("无法确定本机用户标识")
        subprocess.run([system / "icacls.exe", folder, "/inheritance:r",
                        "/grant:r", f"*{sid}:(OI)(CI)F"], check=True, capture_output=True)
    except subprocess.CalledProcessError as exc:
        raise OSError("无法限制临时账本目录的访问权限") from exc


def _publish(tmp, target):
    if os.name != "nt":
        tmp.chmod(0o600)
    # Windows requires a writable handle for fsync. Do not truncate the snapshot.
    with tmp.open("r+b") as f:
        os.fsync(f.fileno())
    # Both publish atomically without replacing an existing destination.
    if os.name == "nt":
        os.rename(tmp, target)
    else:
        os.link(tmp, target)


def _restore_snapshot(db, snapshot, accounts):
    tables = ACCOUNT_TABLES if accounts else TABLES
    if accounts and "pios_funds" in snapshot:
        account_ledger.enable_funds(db)
        tables += ("pios_funds",)
        if "pios_wealth" in snapshot:
            account_ledger.enable_wealth(db)
            tables += ("pios_wealth",)
            if "pios_budgets" in snapshot:
                account_ledger.enable_budgets(db)
                tables += ("pios_budgets",)
                if "pios_decisions" in snapshot:
                    account_ledger.enable_decisions(db)
                    tables += ("pios_decisions",)
                    if "pios_sim_plans" in snapshot:
                        account_ledger.enable_sim_plans(db)
                        tables += ("pios_sim_plans", "pios_sim_checks")
                        if "pios_sim_events" in snapshot:
                            account_ledger.enable_sim_events(db)
                            tables += ("pios_sim_events",)
                            if "pios_opportunity_reviews" in snapshot:
                                account_ledger.enable_opportunity_reviews(db)
                                tables += ("pios_opportunity_reviews",)
                                if "pios_stress" in snapshot:
                                    account_ledger.enable_stress(db)
                                    tables += ("pios_stress",)
    if accounts and "batch" in snapshot.get("pios_sim_plans", {}).get("columns", []):
        account_ledger.enable_multi(db)
    if accounts and "pios_journal" in snapshot:
        account_ledger.enable_journal(db)
        tables += ("pios_journal",)
    if accounts and "pios_origins" in snapshot:
        account_origins.initialize(db)
        tables += tuple(account_origins.COLUMNS)
    if not accounts:
        for table, initialize in OPTIONAL_MANUAL.items():
            if table in snapshot:
                initialize(db)
                tables += (table,)
    for table in tables:
        columns = [col[0] for col in db.execute(f"SELECT * FROM {table} LIMIT 0").description]
        if snapshot[table]["columns"] != columns:
            raise ValueError("账本结构不兼容")
        params = ",".join("?" for _ in columns)
        db.executemany(f"INSERT INTO {table} VALUES ({params})", snapshot[table]["rows"])
    if _snapshot(db, tables) != snapshot or db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("恢复数据不一致")
    if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise ValueError("恢复文件损坏")
    if accounts:
        _check_accounts(db)
    else:
        holdings.balances(holdings.entries(db))


def _verify_account_snapshot(snapshot):
    """Exercise the actual restore constraints without writing plaintext to disk."""
    with closing(sqlite3.connect(":memory:")) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        account_ledger.initialize(db)
        try:
            _restore_snapshot(db, snapshot, accounts=True)
        except sqlite3.IntegrityError as exc:
            raise ValueError("分户账本试恢复失败，请检查重复流水编号和账户约束") from exc


def _check_password(password):
    if len(password) < 12 or not password.strip():
        raise ValueError("备份口令至少需要 12 个字符")


def backup(source: Path, target: Path, password: str, *, accounts=False):
    _check_password(password)
    if accounts:
        with account_ledger.transaction(source.resolve()) as db:
            snapshot = _snapshot(db, _check_accounts(db))
        _verify_account_snapshot(snapshot)
    else:
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            existing = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            tables = TABLES + tuple(t for t in OPTIONAL_MANUAL if t in existing)
            snapshot = _snapshot(db, tables)
    _encrypt(snapshot, target, password, ACCOUNT_MAGIC if accounts else MAGIC)


def _encrypt(snapshot, target, password, magic):
    payload = json.dumps(snapshot, ensure_ascii=False).encode()
    salt, nonce = os.urandom(16), os.urandom(12)
    ciphertext, tag = _cipher(password, salt, nonce, magic).encrypt_and_digest(payload)
    with TemporaryDirectory(dir=target.parent) as folder:
        _private_folder(folder)
        tmp = Path(folder) / "encrypted"
        tmp.write_bytes(magic + salt + nonce + tag + ciphertext)
        _publish(tmp, target)


def restore(source: Path, target: Path, password: str, *, accounts=False):
    if target.name.endswith(".pios.db") != accounts:
        raise ValueError("分户恢复目标必须使用独立的 .pios.db 后缀")
    snapshot = _decrypt(source, password, ACCOUNT_MAGIC if accounts else MAGIC)
    _require_new(target)
    if accounts:
        _require_new(wealth_archive.location(target))
    with TemporaryDirectory(dir=target.parent) as folder:
        _private_folder(folder)
        tmp = Path(folder).resolve() / "restored.db"
        book = account_ledger.transaction(tmp, create=True) if accounts else holdings.ledger(tmp, writing=True)
        with book as db:
            _restore_snapshot(db, snapshot, accounts)
        _publish(tmp, target)


def _decrypt(source, password, magic):
    blob = source.read_bytes()
    if not blob.startswith(magic) or len(blob) <= len(magic) + 44:
        raise ValueError("备份格式或版本无效")
    body = blob[len(magic):]
    cipher = _cipher(password, body[:16], body[16:28], magic)
    return json.loads(cipher.decrypt_and_verify(body[44:], body[28:44]))


def _require_new(target):
    if any(os.path.lexists(str(target) + suffix) for suffix in ("", "-wal", "-shm", "-journal")):
        raise FileExistsError("恢复目标或关联文件已存在")


def _archive_context(book):
    """Bind the archive to a logical backup, not the database path or SQLite layout."""
    if not book.name.endswith(".pios.db") or book.is_symlink():
        raise ValueError("请指定分户账本原路径")
    with account_ledger.transaction(book.resolve()) as db:
        snapshot = _snapshot(db, _check_accounts(db))
        owners = {a["id"] for a in account_ledger.accounts(db)}
    return sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest(), owners


def backup_archive(book: Path, target: Path, password: str):
    _check_password(password)
    revision, owners = _archive_context(book)
    rows = wealth_archive.export_rows(book, owners)
    _encrypt(dict(revision=revision, rows=rows), target, password, ARCHIVE_MAGIC)


def restore_archive(source: Path, book: Path, password: str):
    snapshot = _decrypt(source, password, ARCHIVE_MAGIC)
    target = wealth_archive.location(book)
    _require_new(target)
    revision, owners = _archive_context(book)
    if snapshot["revision"] != revision:
        raise ValueError("请先恢复同一备份时点的分户账本")
    with TemporaryDirectory(dir=target.parent) as folder:
        _private_folder(folder)
        tmp = Path(folder).resolve() / "restored.db"
        wealth_archive.restore_rows(tmp, owners, snapshot["rows"])
        _require_new(target)
        _publish(tmp, target)


def compare_archives(restored: Path, current: Path):
    if restored.samefile(current) or wealth_archive.location(restored).samefile(wealth_archive.location(current)):
        raise ValueError("请使用独立的分户账本及估值归档")
    before, owners = _archive_context(restored)
    after, current_owners = _archive_context(current)
    changes = _changes(iter(wealth_archive.export_rows(restored, owners)),
                       iter(wealth_archive.export_rows(current, current_owners)))
    return dict(book_changed=before != after, changes=changes)
