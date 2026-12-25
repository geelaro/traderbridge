"""Preview a whole CSV, then revalidate the exact same content under a write lock."""

import csv
import io
import re
from datetime import date

from fastapi import HTTPException
from pydantic import ValidationError

from api.schemas.holdings import Entry
from api.schemas.accounts import Split
from api.services.holdings import validate_change
from data import holdings

HEADER = ["external_id", "symbol", "day", "kind", "quantity", "price", "fee"]


def totals(positions):
    return [dict(symbol=s, **{k: str(pos[k]) for k in ("quantity", "basis", "realized")})
            for s, pos in positions.items()]


def reconcile_rows(ledgers, symbol=None, *, sandbox, separate_fees=False):
    """Replay accounts independently before adding per-symbol balances."""
    accounts, combined = [], {}
    for account, rows in ledgers.items():
        positions = holdings.balances(rows or [], separate_fees=separate_fees)
        item = dict(account=account, revision=holdings.revision(rows or []),
                    status="ready" if positions else "empty" if rows is not None else "missing",
                    balances=totals(positions))
        if symbol:
            item["entries"] = [
                {**row, "realized": str(row["realized"]) if "realized" in row else None}
                for row in rows or [] if row["symbol"] == symbol
            ]
        accounts.append(item)
        for code, position in positions.items():
            amounts = combined.setdefault(code, {})
            for key in ("quantity", "basis", "realized"):
                amounts[key] = amounts.get(key, 0) + position[key]
    return dict(sandbox=sandbox, accounts=accounts, balances=totals(combined),
                all_accounts_populated=bool(accounts) and all(a["status"] == "ready" for a in accounts))


def parse_rows(text, config, positions, seen, *, allow_splits=False):
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff"), newline=""), strict=True)
    rows, errors = [], []
    try:
        if next(reader, None) != HEADER:
            raise HTTPException(422, "表头须为 " + ",".join(HEADER))
        for fields in reader:
            if not fields:
                continue
            if len(rows) + len(errors) >= 500:
                raise HTTPException(422, "每次最多导入 500 条流水")
            line = reader.line_num
            if len(fields) != len(HEADER):
                errors.append(dict(line=line, reason="列数不符"))
                continue
            raw = dict(zip(HEADER, (value.strip() for value in fields)))
            ref = raw.pop("external_id")
            if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", ref):
                errors.append(dict(line=line, reason="流水编号格式无效"))
                continue
            if ref in seen:
                errors.append(dict(line=line, reason="流水编号重复"))
                continue
            seen.add(ref)
            raw["symbol"] = raw["symbol"].upper()
            try:
                day = date.fromisoformat(raw.pop("day"))
                model = Split if allow_splits and raw["kind"] == "split" else Entry
                entry = model(**raw, day=day, revision=0)
                validate_change(entry, config)
                row = entry.model_dump(mode="json", exclude={"revision"})
                row.update(line=line, external_id=ref, id=-line)
                holdings.apply_entry(positions, row)
                rows.append(row)
            except ValidationError as exc:
                errors.append(dict(line=line, reason=f"{exc.errors()[0]['loc'][0]} 字段无效"))
            except HTTPException as exc:
                errors.append(dict(line=line, reason=exc.detail))
            except holdings.LedgerConflict as exc:
                errors.append(dict(line=line, reason=str(exc)))
            except ValueError:
                errors.append(dict(line=line, reason="日期须为 YYYY-MM-DD"))
    except csv.Error as exc:
        raise HTTPException(422, f"第 {reader.line_num} 行 CSV 格式无效") from exc
    if not rows and not errors:
        raise HTTPException(422, "没有可导入的流水")
    return rows, errors
