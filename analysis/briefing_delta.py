"""Pure briefing comparison. Text differences never imply an investment signal."""
from collections import Counter
from hashlib import sha256
import re

CHECKS = ("催化", "趋势", "支撑阻力", "触发", "确认", "失效", "风险")
FIELDS = ("增量证据", "机会确认", "逻辑失效", "行动变化")
_TAG = re.compile(r"^SPCX[ \t·|｜]+(催化|趋势|支撑阻力|触发|确认|失效|风险)\s*[:：]\s*(.+)$", re.I)


def content_digest(content):
    text = content.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip()
    return sha256(text.encode("utf-8")).hexdigest()


def _lines(text):
    return [line.strip() for line in text.removeprefix("\ufeff").splitlines() if line.strip()]


def _extra(lines, other):
    # Consume matching occurrences regardless of paragraph order, in linear time.
    remaining = Counter(other)
    extra = []
    for line in lines:
        if remaining[line]:
            remaining[line] -= 1
        else:
            extra.append(line)
    return extra


def compare(morning, noon):
    if morning is None:
        return dict(state="missing_baseline", added=[], removed=[])
    before, after = _lines(morning), _lines(noon)
    added, removed = _extra(after, before), _extra(before, after)
    return dict(state="different" if added or removed else "same", added=added, removed=removed)


def _status(value):
    if value in ("未覆盖", "缺失", "暂无数据", "\u2014"):
        return "uncovered"
    if value.startswith("获取失败"):
        return "failed"
    return "covered"


def suggestions(text):
    """Only explicit SPCX tags can prefill a draft. Never infer a negative from silence."""
    found = {}
    for line in _lines(text):
        match = _TAG.fullmatch(line)
        if match:
            key, value = match.groups()
            found.setdefault(key, []).append(value.strip())
    checks = {}
    for key in CHECKS:
        entries = found.get(key, [])
        note = "\n".join(entries)
        # Preserve conflicting excerpts for review without asserting coverage.
        statuses = {_status(entry) for entry in entries}
        status = statuses.pop() if len(statuses) == 1 else "uncovered"
        if len(note) > 2000:
            status, note = "uncovered", ""
        checks[key] = dict(status=status, note=note)
    return checks
