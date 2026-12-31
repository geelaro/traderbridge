"""Offline consistency checks shared by account backup, restore and research audits."""
import json
from decimal import Decimal

from data import account_ledger, account_origins, account_schema, funds, holdings


def validate_book(db):
    """Validate a single transaction and return its tables in restore order."""
    version = db.execute("PRAGMA user_version").fetchone()[0]
    columns_by_table = account_schema.columns(version, origins=account_origins.enabled(db))
    for table, expected in columns_by_table.items():
        columns = db.execute(f"SELECT * FROM {table} LIMIT 0").description
        if tuple(col[0] for col in columns) != expected:
            raise ValueError("分户账本结构不兼容")
    if version >= 3:
        for plan, snapshot in db.execute("SELECT plan, snapshot FROM pios_wealth"):
            if not isinstance(json.loads(plan), dict) or not isinstance(json.loads(snapshot), dict):
                raise ValueError("财富战略版本损坏")
    if version >= 4:
        for wealth_id, snapshot in db.execute("SELECT wealth_id, snapshot FROM pios_budgets"):
            if json.loads(snapshot).get("wealth_version") != wealth_id:
                raise ValueError("预算引用的估值版本不一致")
    if version >= 5:
        account_ledger.check_decisions(db)
    if version >= 6:
        account_ledger.check_sim_plans(db)
    if version >= 7:
        account_ledger.check_sim_events(db)
    if version >= 8:
        account_ledger.check_opportunity_reviews(db)
    if version >= 9:
        account_ledger.check_stress(db)
    if version >= 11:
        account_ledger.check_journal(db)
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("分户流水缺少所属账户")
    if db.execute("""SELECT 1 FROM pios_entries GROUP BY batch
                     HAVING count(DISTINCT account_id) != 1
                     OR count(DISTINCT source_line) != count(*)
                     OR count(undone_at) NOT IN (0, count(*))
                     OR count(DISTINCT undone_at) > 1 LIMIT 1""").fetchone():
        raise ValueError("分户批次归属、行号或撤销状态不一致")
    histories = account_ledger.all_histories(db, account_ledger.accounts(db))
    protected = ({row[0] for row in db.execute("SELECT batch FROM pios_origins")}
                 if "pios_origins" in columns_by_table else set())
    trades = []
    for rows in histories.values():
        trades.extend(rows)
        for row in rows:
            qty, price, fee = (Decimal(row[k]) for k in ("quantity", "price", "fee"))
            split = row["kind"] == "split"
            if (row["kind"] not in ("opening", "buy", "sell", "split")
                    or not all(v.is_finite() for v in (qty, price, fee))
                    or qty <= 0 or fee < 0 or (row["kind"] == "opening" and fee
                    and row["batch"] not in protected)
                    or (split and (price or fee or qty == 1 or "pios_funds" not in columns_by_table))
                    or (not split and price <= 0)):
                raise ValueError("分户流水无效")
        holdings.balances(rows)
    funds.replay(list(histories), account_ledger.fund_rows(db), trades)
    return tuple(columns_by_table)
