"""Offline microbenchmarks. Run with pipenv run python -m tests.benchmark_account_queries."""
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from utils.bootstrap import setup_runtime

setup_runtime()

from api.services import account_transfer, local_actions
from data import account_ledger as ledger, account_origins as origins, holdings


def measure(operation):
    reference = operation()
    samples = []
    for _ in range(11):
        start = perf_counter()
        result = operation()
        samples.append(1000 * (perf_counter() - start))
        assert result == reference
    print(f"{operation.__name__}: {median(samples):.3f} ms (median, 11 runs)")


def trade(i, symbol):
    return dict(symbol=symbol, line=i+1, external_id=f"t{i}", kind="buy",
                day="2025-01-01", price="10", fee="0", quantity="1")


def benchmark(manual, db):
    origins.initialize(db)
    accounts = [ledger.register(db, "IBKR", f"acct{i}") for i in range(10)]
    for account in accounts:
        ledger.insert(db, account, (trade(i, f"S{i%200}") for i in range(4000)))
    owner = accounts[0]
    manual.executemany("""INSERT INTO manual_entries(symbol,day,kind,quantity,price,fee)
                          VALUES (:symbol,:day,:kind,:quantity,:price,:fee)""",
                       (trade(i, "KO" if i % 200 == 0 else f"S{i%200}") for i in range(10000)))
    # Simulate 200 migrated symbols and repeated overrides of a single day's pair selection.
    snapshot = json.dumps(dict(legacy=[], edits={}, pairs={}))
    db.executemany("INSERT INTO pios_origins(symbol,account_id,batch,snapshot) VALUES(?,?,?,?)",
                   ((f"S{i}", owner, str(i), snapshot) for i in range(200)))
    for i in range(3000):
        origins.save_pairs(db, owner, ("S1", "2025-01-01"), i, [])
    rows = ledger.history(db, owner)

    def preview():
        result = account_transfer._snapshot(manual, db, owner, "KO")
        assert len(result["rows"]) == 50 and not result["others"] and result["target"] == 4000
        return result

    def context():
        result = origins.context(db, owner, rows, "2025-02-01")
        assert result[1]["S1", "2025-01-01"] == (3000, [])
        return result

    measure(preview)
    measure(context)


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        root = Path(folder)
        watchlist = root / "watchlist.toml"
        watchlist.write_text('[[watchlist]]\nsymbol="KO"\n', encoding="utf-8")
        with patch.object(local_actions, "WATCHLIST", watchlist), \
                holdings.ledger(root / "old.db", writing=True) as manual, \
                ledger.transaction(root / "accounts.pios.db", create=True) as db:
            benchmark(manual, db)
