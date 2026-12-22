"""Local manual briefing review. Never calls a model or sends a notification."""
import argparse
from datetime import date, datetime
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api.services.briefing_preview import PreviewUnavailable, preview


def _summary(report):
    def ref(row):
        return {k: row[k] for k in ("day", "slot", "version", "digest")}

    def revision(review):
        return review["revision"] if review else None

    morning = report["morning"]
    selected = report["review"]
    extra = {"alerts": report["alerts"]} if "alerts" in report else {}
    return dict(mode=report["mode"], cutoff=report["cutoff"], edition=ref(report["edition"]),
                review_revision=revision(selected),
                outcome=selected["assessment"]["outcome"] if selected else None,
                morning=dict(edition=ref(morning["edition"]), review_revision=revision(morning["review"]))
                if morning else None,
                text_delta=report["text_delta"]["state"] if report["text_delta"] else None,
                evidence=[{k: row[k] for k in ("id", "version", "category", "status", "reliability")}
                          for row in report["evidence"]],
                pending_spcx=report["pending_spcx"], issues=report["issues"], **extra)


def main(argv=None):
    parser = argparse.ArgumentParser(description="只读人工复核预览，不调用模型或发送消息")
    parser.add_argument("db", type=Path, help="本地研究库")
    parser.add_argument("--day", type=date.fromisoformat, required=True, help="新加坡业务日 YYYY-MM-DD")
    parser.add_argument("--slot", choices=["08:00", "14:00"], required=True)
    parser.add_argument("--version", type=int, required=True, help="简报原文版本")
    parser.add_argument("--as-of", type=datetime.fromisoformat, help="带时区的截止时间，默认当前时间")
    parser.add_argument("--details", action="store_true", help="包含原文、来源、证据全文及人工核对内容")
    parser.add_argument("--alerts", action="store_true", help="列出仍存在的证据质量提醒，需 pios_core 0.12.0")
    parser.add_argument("--alerts-since", type=datetime.fromisoformat, help="仅列出此带时区时点后新出现的活跃提醒")
    args = parser.parse_args(argv)
    try:
        report = preview(args.db.resolve(), args.day.isoformat(), args.slot, args.version, as_of=args.as_of,
                         alerts=args.alerts, alerts_since=args.alerts_since)
    except PreviewUnavailable as exc:
        parser.error(str(exc))
    except (OSError, sqlite3.Error, ValueError, KeyError, RecursionError,
            TypeError, AttributeError, OverflowError):
        parser.error("无法生成预览，请检查研究库路径、归档内容与引用格式")
    print(json.dumps(report if args.details else _summary(report), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
