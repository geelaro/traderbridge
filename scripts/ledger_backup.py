"""Offline manual and multi-account ledger recovery. Passwords are prompted locally."""

import argparse
import getpass
import json
import sqlite3
import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from utils.bootstrap import setup_runtime
setup_runtime()

from analysis.briefing_delta import content_digest
from data.research_links import verify_links
from data.ledger_backup import backup, compare_accounts, restore


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="compare --accounts 恢复副本.pios.db 当前账本.pios.db 或 verify-links --accounts 分户账本.pios.db 研究库.db。"
               "退出码 0 一致、1 有差异或无引用、2 失败。",
    )
    parser.add_argument("action", choices=["backup", "restore", "compare", "verify-links"])
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--accounts", action="store_true", help="使用独立分户账本格式")
    args = parser.parse_args()
    if args.action == "verify-links":
        if not args.accounts or not args.source.name.endswith(".pios.db"):
            parser.error("核对请使用 verify-links --accounts 分户账本.pios.db 研究库.db")
        try:
            report = verify_links(args.source, args.target, content_digest=content_digest)
        except (ValueError, LookupError, TypeError, AttributeError, ArithmeticError, OSError, sqlite3.Error):
            parser.error("核对失败，请检查两个库的路径、版本及数据完整性")
        print(json.dumps(report))
        if not any(r["checked"] for r in report.values()) or any(
                r["missing"] or r["mismatch"] for r in report.values()):
            raise SystemExit(1)
        return
    if args.action == "compare":
        if not args.accounts or not all(p.name.endswith(".pios.db") for p in (args.source, args.target)):
            parser.error("比对请使用 --accounts 恢复副本.pios.db 当前账本.pios.db")
        try:
            report = compare_accounts(args.source, args.target)
        except (ValueError, KeyError, TypeError, ArithmeticError, OSError, sqlite3.Error):
            parser.error("比对失败，请检查两个独立分户账本的路径、版本及数据完整性")
        print(json.dumps(report, ensure_ascii=False))
        if report["changes"] or report["reordered"] or report["restored_version"] != report["current_version"]:
            raise SystemExit(1)
        return
    if args.target.suffix != (".tbvault" if args.action == "backup" else ".db"):
        parser.error("备份文件须使用 .tbvault，恢复目标须使用 .db")
    book = args.source if args.action == "backup" else args.target
    if book.name.endswith(".pios.db") != args.accounts:
        parser.error("分户账本请同时使用 --accounts 和 .pios.db 后缀")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass("请输入备份口令：")
            if args.action == "backup":
                if password != getpass.getpass("请再次输入口令："):
                    parser.error("两次口令不一致")
                backup(args.source, args.target, password, accounts=args.accounts)
            else:
                restore(args.source, args.target, password, accounts=args.accounts)
    except FileExistsError:
        parser.error("目标已存在，请使用新文件名")
    except (EOFError, getpass.GetPassWarning):
        parser.error("请在支持隐藏输入的本地终端执行")
    except (ValueError, KeyError, TypeError, ArithmeticError, OSError, sqlite3.Error):
        parser.error("操作失败，请检查路径、账本结构、备份完整性和口令（至少 12 字符）")
    label = "分户账户与流水" if args.accounts else "手工流水及复盘"
    print(label + "已加密备份" if args.action == "backup" else "已恢复至独立数据库，原账本未变更")


if __name__ == "__main__":
    main()
