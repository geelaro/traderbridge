"""Offline manual and multi-account ledger recovery. Passwords are prompted locally."""

import argparse
import getpass
import sqlite3
import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from utils.bootstrap import setup_runtime
setup_runtime()

from data.ledger_backup import backup, restore


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["backup", "restore"])
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--accounts", action="store_true", help="使用独立分户账本格式")
    args = parser.parse_args()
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
