"""Offline manual review from one point-in-time research snapshot."""
from datetime import datetime

from analysis.briefing_delta import CHECKS, compare, content_digest
from api.schemas.briefing_reviews import Assessment
from api.schemas.briefings import SGT
from api.schemas.evidence import Revision
from data import briefing_reviews as reviews, research_evidence


class PreviewUnavailable(ValueError):
    """User-facing diagnostics without archived content."""


def _edition(db, day, slot, version, cutoff):
    row = reviews.edition(db, day, slot, version)
    if not row or any(datetime.fromisoformat(row[k]) > cutoff for k in ("imported_at", "acquired_at")):
        raise PreviewUnavailable("指定时点尚无该简报版本")
    if content_digest(row["content"]) != row["digest"]:
        raise PreviewUnavailable("简报原文与归档摘要不一致")
    return row


def _citation(row):
    return {k: row[k] for k in ("day", "slot", "version", "digest", "source", "event_at",
                                 "acquired_at", "imported_at", "content")}


def _assessment(review, row, baseline=None):
    if not review:
        return None
    if review["digest"] != row["digest"] or review["baseline_digest"] != (baseline and baseline["digest"]):
        raise PreviewUnavailable("人工核对与简报版本不一致")
    return dict(revision=review["revision"], saved_at=review["saved_at"],
                assessment=Assessment.model_validate(review["assessment"]).model_dump(mode="json"))


def _alerts(db, stamp, claims, since):
    try:
        import pios_core as core
    except ImportError:
        core = None
    if getattr(core, "API_VERSION", None) != 1 or not callable(getattr(core, "evidence_notices", None)):
        raise PreviewUnavailable("证据提醒需要 pios_core 0.12.0 或更新版本")
    ids = [item["id"] for item in claims]
    revisions = list(research_evidence.visible_revisions(db, stamp, ids))
    fields = ("id", "asset_id", "source", "version", "status", "reliability")
    rows = [tuple(item[key] for key in fields) for item in revisions]
    notices = []
    for index, active in core.evidence_notices(rows):
        latest = revisions[index]
        issues = []
        for kind, start in active:
            first = revisions[start]
            if since is None or first["recorded_at"] > since:
                issues.append(dict(kind=kind, first_version=first["version"], recorded_at=first["recorded_at"]))
        if issues:
            notices.append(dict(id=latest["id"], version=latest["version"], issues=issues))
    return dict(since=since, notices=notices)


def preview(path, day, slot, version, *, as_of=None, alerts=False, alerts_since=None):
    now = datetime.now(SGT)
    if as_of is not None and (as_of.utcoffset() is None or as_of > now):
        raise PreviewUnavailable("截止时间须带时区且不能晚于当前时间")
    cutoff = (as_of or now).astimezone(SGT)
    stamp = cutoff.isoformat(timespec="microseconds")
    since = None
    if alerts_since is not None:
        if alerts_since.utcoffset() is None or alerts_since > cutoff:
            raise PreviewUnavailable("提醒起点须带时区且不能晚于截止时间")
        since = alerts_since.astimezone(SGT).isoformat(timespec="microseconds")
    ref = dict(day=day, slot=slot, version=version)
    with reviews.transaction(path) as db:
        row = _edition(db, day, slot, version, cutoff)
        base = _edition(db, day, "08:00", row["baseline"], cutoff) if row["baseline"] else None
        review = reviews.review(db, row, cutoff=stamp)
        selected = _assessment(review, row, base)
        morning = None
        if base:
            morning = dict(edition=_citation(base), review=None)
        if review and review["morning_revision"]:
            frozen = reviews.review(db, base, review["morning_revision"], cutoff=review["saved_at"])
            if not frozen:
                raise PreviewUnavailable("原核对引用的晨报记录不可用")
            morning["review"] = _assessment(frozen, base)
        # Pick the latest visible revision before filtering citations. A corrected
        # claim may have moved to another edition and must then disappear here.
        claims = []
        for item in research_evidence.read_snapshot(db, stamp):
            if item.get("briefing") != ref:
                continue
            claim = Revision.model_validate(item)
            if claim.acquired_at < datetime.fromisoformat(row["acquired_at"]) or max(
                    claim.acquired_at, claim.published_at, claim.recorded_at) > cutoff:
                raise PreviewUnavailable("引用证据的时间与简报或截止时间不一致")
            claims.append(claim.model_dump(mode="json"))
        extra = {}
        if alerts or since is not None:
            extra["alerts"] = _alerts(db, stamp, claims, since)
    issues = []
    if slot == "14:00" and not base:
        issues.append("缺少晨报基线")
    if not selected:
        issues.append("尚无人工核对")
    if not claims:
        issues.append("没有直接引用该版本的研究证据")
    checks = selected["assessment"]["checks"] if selected else {}
    pending = [key for key in CHECKS if checks.get(key, {}).get("status") != "covered"]
    delta = compare(base and base["content"], row["content"]) if slot == "14:00" else None
    return dict(mode="manual", cutoff=stamp, edition=_citation(row), morning=morning,
                text_delta=delta, review=selected, evidence=claims, pending_spcx=pending, issues=issues, **extra)
