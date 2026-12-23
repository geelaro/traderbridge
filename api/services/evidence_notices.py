"""Shared Rust replay for offline briefing previews and the evidence board."""


class NoticesUnavailable(ValueError):
    pass


def active_notices(revisions, since=None):
    try:
        import pios_core as core
    except ImportError:
        core = None
    if getattr(core, "API_VERSION", None) != 1 or not callable(getattr(core, "evidence_notices", None)):
        raise NoticesUnavailable("证据提醒需要 pios_core 0.12.0 或更新版本")
    fields = ("id", "asset_id", "source", "version", "status", "reliability")
    rows, stamps = [], []
    for item in revisions:
        rows.append(tuple(item[key] for key in fields))
        stamps.append(item["recorded_at"])
    notices = []
    for index, active in core.evidence_notices(rows):
        record_id, _, _, version, _, _ = rows[index]
        issues = []
        for kind, start in active:
            if since is None or stamps[start] > since:
                issues.append(dict(kind=kind, first_version=rows[start][3], recorded_at=stamps[start]))
        if issues:
            notices.append(dict(id=record_id, version=version, issues=issues))
    return dict(since=since, notices=notices)
