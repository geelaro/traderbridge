"""Local owner review of one externally verified research day at a time."""
from fastapi import HTTPException

from analysis.pios_validation import assess
from api import r18_scheduler as scheduler
from api.services import local_actions
from data import pit_archive as pit, pios_validation_runs as runs, r18_forward as forward
from data.pios_validation_snapshot import digest, encode

KIND = "r18-observation"


def authorize(key, revision):
    cfg = scheduler.settings()
    if (not scheduler.available() or cfg.get("revision", "") != revision
            or (cfg.get("enabled") and cfg.get("run") != key)):
        raise HTTPException(409, "采集设置或研究版本已变化，请刷新后重新预览")


def preview(body):
    authorize(body.run_id, body.revision)
    db, key = forward.research_target()
    if body.run_id != key:
        raise HTTPException(409, "研究版本已变化，请刷新")
    row = body.row.model_dump()
    for field in ("nav", "trade", "cost", "new_debt"):
        if row[field] is not None:
            row[field] = int(row[field])
    row.update(approval=True, price_valid=True)
    at = pit.now()
    coverage, attempts = forward.coverage(at)
    args = (body.side, row, body.risk, body.falsified)
    head, payload = forward.candidate(db, key, coverage, attempts, at, *args)
    if body.head != head:
        raise HTTPException(409, "已有新观测，请刷新")
    token = local_actions.remember(KIND, (key, body.revision, head, args, digest(encode(payload))))
    return dict(token=token, receipts=payload["rows"][-1]["pit_receipts"], count=len(payload["rows"]))


def confirm(token):
    key, revision, head, args, fingerprint = local_actions.consume(KIND, token)
    authorize(key, revision)

    def commit(db, current, coverage, attempts, at):
        new_head, payload = forward.candidate(db, current, coverage, attempts, at, *args)
        if head != new_head or digest(encode(payload)) != fingerprint:
            raise HTTPException(409, "行情回执或观测已变化，请重新预览")
        authorize(current, revision)
        payload["confirmed_at"] = at.isoformat()
        result = runs.append(db, current, payload, assess, expected_head=head)
        return forward.observation_state(result, payload["rows"], coverage)

    # A stale form must not replace the last successful worker status with INPUT_BLOCKED.
    def checked_commit(*args):
        try:
            return commit(*args)
        except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError, IndexError, RuntimeError):
            raise HTTPException(409, "时点证据或历史前缀无效，请核对后重新预览") from None

    report = forward.checkpoint(False, monitor=checked_commit, run_id=key)
    return {"monitor": report["monitor"]}
