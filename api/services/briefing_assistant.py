"""Read-only research assistance. Model text is untrusted and never an action."""
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Citation(_Record):
    ref: int = Field(ge=1)
    version: int = Field(ge=1)
    quote: str = Field(min_length=1, max_length=500)


class Finding(_Record):
    kind: Literal["observation", "conflict", "question"]
    note: str = Field(min_length=1, max_length=800)
    uncertainty: str = Field(min_length=1, max_length=400)
    citations: list[Citation] = Field(min_length=1, max_length=8)


class Draft(_Record):
    findings: list[Finding] = Field(min_length=1, max_length=12)


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate key")
    return obj


def _context(report):
    # Only ephemeral row numbers cross the model boundary. Restore provenance locally.
    fields = ("version", "asset_id", "category", "status", "reliability", "statement", "published_at")
    rows = [dict(ref=i, **{k: row[k] for k in fields}) for i, row in enumerate(report["evidence"], 1)]
    return json.dumps(dict(cutoff=report["cutoff"], evidence=rows), ensure_ascii=False)


def _validate(text, evidence):
    if not isinstance(text, str) or len(text) > 64000:
        raise ValueError("invalid response")
    draft = Draft.model_validate(json.loads(text, object_pairs_hook=_unique))
    findings = []
    for item in draft.findings:
        if not item.note.strip() or not item.uncertainty.strip():
            raise ValueError("missing explanation")
        citations = []
        seen = set()
        for cite in item.citations:
            if cite.ref > len(evidence) or cite.ref in seen:
                raise ValueError("unknown or repeated citation")
            seen.add(cite.ref)
            row = evidence[cite.ref - 1]
            if row["version"] != cite.version or not cite.quote.strip() or cite.quote not in row["statement"]:
                raise ValueError("citation mismatch")
            fields = ("id", "version", "asset_id", "source", "category", "status", "reliability",
                      "published_at", "acquired_at", "recorded_at")
            citations.append(dict(quote=cite.quote, **{key: row[key] for key in fields}))
        if item.kind == "conflict" and len(citations) < 2:
            raise ValueError("conflict requires two records")
        findings.append(dict(kind=item.kind, note=item.note, uncertainty=item.uncertainty, citations=citations))
    return findings


def assist(report, generate):
    """Preserve the manual report on every model failure, without echoing provider data."""
    def fallback(reason):
        return dict(report, assistance=dict(status="fallback", reason=reason))

    if not report["evidence"]:
        return fallback("no_evidence")
    context = _context(report)
    if len(context.encode("utf-8")) > 48000:
        return fallback("context_too_large")
    try:
        response = generate(context, Draft.model_json_schema())
    except TimeoutError:
        return fallback("timeout")
    except (OSError, RuntimeError, ValueError, RecursionError):
        return fallback("unavailable")
    try:
        findings = _validate(response, report["evidence"])
    except (ValueError, RecursionError):
        return fallback("invalid_response")
    return dict(report, mode="assisted", assistance=dict(status="draft", findings=findings))
