"""Local target selection for archived briefing records."""
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def archive_alias(target):
    return "feishu-" + hashlib.sha256(target.encode()).hexdigest()[:24]


def add_target_options(parser):
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--destination", help="单个投递目标的本地代号")
    group.add_argument("--channel", choices=["app", "webhook"], help="按本地飞书配置定位正式投递记录")


def resolve_target(parser, args):
    if args.destination is not None:
        return args.destination
    # Explicit aliases must remain usable without transport dependencies.
    from scripts.feishu_channel import ConfigError, configured_target
    try:
        _, target, _, _ = configured_target(ROOT, args.channel, address_only=True)
    except ConfigError as exc:
        parser.error(str(exc))
    except (OSError, UnicodeError):
        parser.error("无法读取本地飞书配置")
    return archive_alias(target)
