"""Reconcile explicitly supplied local JSON snapshots. Never contacts a broker."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3
import stat
import sys
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from data import reconciliation as sync


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ReadGrant(Record):
    source: str
    account: str
    currency: str
    access: Literal["read_only"]
    expires_at: int = Field(gt=0, lt=2**63)
    enabled: bool


def _authorized(path, scope):
    """Re-read local consent at every adapter checkpoint, including retries."""
    if path is None:
        return True
    try:
        grant = _load(path, ReadGrant)
    except (OSError, ValueError, RecursionError):
        return False
    return (grant.enabled and _now() < grant.expires_at
            and sync.Scope(grant.source, grant.account, grant.currency) == scope)


class Position(Record):
    symbol: str
    quantity: str


class Snapshot(Record):
    source: str
    account: str
    currency: str = Field(pattern="^[A-Z]{3}$")
    as_of: int = Field(ge=0, lt=2**63-1)
    positions: list[Position]

    def scope(self):
        return sync.Scope(self.source, self.account, self.currency)

    def marks(self):
        return tuple((p.symbol, p.quantity) for p in self.positions)


class Fill(Record):
    reference: str
    version: int = Field(gt=0, lt=2**32)
    symbol: str
    at: int = Field(ge=0, lt=2**63)
    side: Literal["buy", "sell"]
    quantity: str
    price: str
    fee: str


class Batch(Snapshot):
    previous: str
    cursor: str
    complete: bool
    fills: list[Fill]

    def page(self):
        return sync.Page(self.scope(), self.previous, self.cursor, self.as_of, self.complete, self.marks(),
                         tuple((f.reference, f.version, f.symbol, f.at, f.side, f.quantity, f.price, f.fee)
                               for f in self.fills))


def _unique(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("JSON 中存在重复字段")
    return obj


def _load(path, model):
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError("请选择本地 JSON 文件")
    with path.open(encoding="utf-8-sig") as source:
        return model.model_validate(json.load(source, object_pairs_hook=_unique))


def _now():
    return int(time.time())


def run(args):
    path = args.db
    if not path.name.endswith(".recon.db"):
        raise ValueError("独立核对文件须以 .recon.db 结尾")
    if args.action == "compare":
        from data.ledger_comparison import compare
        return compare(path, args.book, args.alias, args.timezone, cursor=args.cursor,
                       history=args.history, ledger_at=args.ledger_at)
    if args.action == "receipt":
        return sync.receipt(path, _load(args.file, Batch).page())
    if args.action == "verify":
        return sync.verify(path)
    if args.action == "init":
        opening = _load(args.file, Snapshot)
        if opening.as_of > _now():
            raise ValueError("期初不能来自未来")
        sync.initialize(path, opening.scope(), opening.as_of, opening.marks())
    result = sync.status(path, history=args.action == "status" and args.history)
    scope = result.pop("scope")
    if args.action in ("check", "resume"):
        if args.max_age < 0:
            raise ValueError("快照有效秒数不能为负")
        def authorized(key):
            return key == scope and _authorized(args.grant, key)

        if args.action == "resume":
            readers = (lambda file=file: _load(file, Batch).page() for file in args.files)
            return sync.resume(path, scope, authorized, readers, _now, args.max_age, retries=args.retries)

        def read_page(key, previous):
            return _load(args.file, Batch).page()

        outcome = sync.advance(path, scope, authorized, read_page, _now, args.max_age, retries=args.retries)
        return dict(outcome, matched=not outcome["gaps"])
    return dict(result, scope=asdict(scope))


def main(argv=None):
    parser = argparse.ArgumentParser(description="离线持仓与成交核对，不写入交易账本")
    operations = parser.add_subparsers(dest="action", required=True)
    for name, title in [("init", "建立独立期初"), ("check", "核对下一批成交与持仓"),
                        ("resume", "核实已保存原件，按顺序续接剩余批次"),
                        ("status", "查询上次尝试与成功位置"), ("receipt", "只读确认指定文件是否已成功保存"),
                        ("compare", "对照指定分户的持仓与逐笔成交"), ("verify", "只读复核所有已保存批次")]:
        cmd = operations.add_parser(name, help=title)
        cmd.add_argument("db", type=Path, help="独立文件，后缀 .recon.db")
        if name in ("init", "check", "receipt"):
            cmd.add_argument("file", type=Path, help="本地 UTF-8 JSON")
        if name == "status":
            cmd.add_argument("--history", action="store_true", help="列出成功批次和核对尝试，不输出持仓和成交明细")
        if name == "compare":
            selection = cmd.add_mutually_exclusive_group()
            selection.add_argument("--cursor", help="只对比指定的成功批次，默认使用最近成功批次")
            selection.add_argument("--history", action="store_true", help="依次对比全部成功批次并标出首次差异")
            cmd.add_argument("--ledger-at", choices=["current", "snapshot", "recorded"], default="current",
                             help="按当前状态（默认）、来源快照时间或本地核对成功时间读取分户账本")
            cmd.add_argument("book", type=Path, help="只读分户账本文件")
            cmd.add_argument("--alias", required=True, help="账本中的账户别名")
            cmd.add_argument("--timezone", required=True, help="成交日期采用的时区，例如 America/New_York")
        if name == "resume":
            cmd.add_argument("files", nargs="+", type=Path, help="按同步顺序提供的本地批次 JSON")
        if name in ("check", "resume"):
            cmd.add_argument("--grant", type=Path, help="额外核对本地只读授权文件，有效期按 Unix 秒")
            cmd.add_argument("--retries", type=int, choices=range(4), default=0,
                             help="每批读取超时或连接中断后的额外重试次数，默认 0，最多 3 次")
            cmd.add_argument("--max-age", type=int, required=True, help="允许的最大快照年龄（秒）")
    args = parser.parse_args(argv)
    try:
        result = run(args)
    except PermissionError:
        parser.error("读取权限不足或只读授权已撤销、过期或与账户不符")
    except FileExistsError:
        parser.error("目标已存在，请选择新的核对文件")
    except ValidationError as exc:
        error = exc.errors(include_input=False)[0]
        # Never echo the provided values or unexpected keys.
        location = ".".join(str(k) for k in error["loc"] if isinstance(k, int) or k in
                            (Batch.model_fields.keys() | Position.model_fields.keys() | Fill.model_fields.keys()))
        parser.error(f"请检查 JSON 字段格式（{location or '根对象'}）")
    except (OSError, sqlite3.Error, UnicodeError, json.JSONDecodeError, TypeError, OverflowError, RecursionError):
        parser.error("无法读取或保存，请检查文件路径、核对库结构及 JSON 格式")
    except (ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False))
    return 1 if result.get("matched") is False else 0


if __name__ == "__main__":
    sys.exit(main())
