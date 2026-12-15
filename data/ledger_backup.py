"""Authenticated exports of manual entries and reviews only. Never restore in place."""

import json
import os
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from Crypto.Cipher import AES
from Crypto.Protocol.KDF import scrypt

from data import holdings, ledger_imports

MAGIC = b"TBLEDGER\x01"
TABLES = ("manual_entries", "manual_reviews")


def _cipher(password, salt, nonce):
    key = scrypt(password.encode("utf-8"), salt, 32, N=2**17, r=8, p=1)
    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
    cipher.update(MAGIC)
    return cipher


def _snapshot(db):
    result = {}
    tables = TABLES
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='manual_imports'").fetchone():
        tables += ("manual_imports",)
    for table in tables:
        cursor = db.execute(f"SELECT * FROM {table} ORDER BY id")
        result[table] = dict(columns=[col[0] for col in cursor.description],
                             rows=[list(row) for row in cursor])
    return result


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


def backup(source: Path, target: Path, password: str):
    if len(password) < 12 or not password.strip():
        raise ValueError("备份口令至少需要 12 个字符")
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        payload = json.dumps(_snapshot(db), ensure_ascii=False).encode()
    salt, nonce = os.urandom(16), os.urandom(12)
    ciphertext, tag = _cipher(password, salt, nonce).encrypt_and_digest(payload)
    with TemporaryDirectory(dir=target.parent) as folder:
        _private_folder(folder)
        tmp = Path(folder) / "encrypted"
        tmp.write_bytes(MAGIC + salt + nonce + tag + ciphertext)
        _publish(tmp, target)


def restore(source: Path, target: Path, password: str):
    blob = source.read_bytes()
    if not blob.startswith(MAGIC) or len(blob) <= len(MAGIC) + 44:
        raise ValueError("备份格式或版本无效")
    body = blob[len(MAGIC):]
    cipher = _cipher(password, body[:16], body[16:28])
    snapshot = json.loads(cipher.decrypt_and_verify(body[44:], body[28:44]))
    if any(Path(str(target) + suffix).exists() for suffix in ("", "-wal", "-shm", "-journal")):
        raise FileExistsError("恢复目标或关联文件已存在")
    with TemporaryDirectory(dir=target.parent) as folder:
        _private_folder(folder)
        tmp = Path(folder) / "restored.db"
        with holdings.ledger(tmp, writing=True) as db:
            tables = TABLES
            if "manual_imports" in snapshot:
                ledger_imports.init_imports(db)
                tables += ("manual_imports",)
            for table in tables:
                columns = [col[0] for col in db.execute(f"SELECT * FROM {table} LIMIT 0").description]
                if snapshot[table]["columns"] != columns:
                    raise ValueError("账本结构不兼容")
                params = ",".join("?" for _ in columns)
                db.executemany(f"INSERT INTO {table} VALUES ({params})", snapshot[table]["rows"])
            if _snapshot(db) != snapshot or db.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("恢复数据不一致")
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("恢复文件损坏")
            holdings.balances(holdings.entries(db))
        _publish(tmp, target)
