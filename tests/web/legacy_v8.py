"""Read the synthetic restored book with the original schema-v8 reader."""
import os
from pathlib import Path
import subprocess
import sys

REVISION = "4b7d48969e1f96b9d5ecd3672de3dddbd527c98a"


def verify_legacy_reader(path):
    root = Path(__file__).resolve().parents[2]
    if subprocess.run(["git", "cat-file", "-e", REVISION], cwd=root, capture_output=True).returncode:
        if os.getenv("TRADERBRIDGE_REQUIRE_V8"):
            raise AssertionError("Missing pinned ledger revision")
        return False
    package = path.parent / "v8-reader" / "data"
    package.mkdir(parents=True)
    # Isolate ledger readers from the package's market-data re-exports.
    (package / "__init__.py").touch()
    for module in ("holdings.py", "account_ledger.py"):
        (package / module).write_bytes(subprocess.check_output(
            ["git", "show", f"{REVISION}:data/{module}"], cwd=root,
        ))
    before = path.read_bytes()
    subprocess.run(
        [sys.executable, "-I", "-S", "-c", READER, str(package.parent), str(path)],
        cwd=package.parent, check=True, timeout=30,
    )
    assert path.read_bytes() == before
    return True


READER = """
from pathlib import Path
import sys
sys.path.insert(0, sys.argv[1])
from data import account_ledger as ledger
with ledger.transaction(Path(sys.argv[2])) as db:
    assert db.execute('PRAGMA user_version').fetchone()[0] == 8
    ledger.check_decisions(db)
    ledger.check_sim_plans(db)
    ledger.check_sim_events(db)
    ledger.check_opportunity_reviews(db)
    plan, = ledger.sim_plans(db)
    assert ledger.sim_checks(db, plan['id'])
    assert len(ledger.sim_events(db, plan_id=plan['id'])) == 2
    assert ledger.opportunity_reviews(db)
"""
