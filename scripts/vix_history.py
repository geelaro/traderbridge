"""Run pipenv run python -m scripts.vix_history for an explicit local backfill."""
from utils.bootstrap import setup_runtime


def main():
    setup_runtime()
    from datetime import datetime, timezone
    from data.cache import default_db_path
    from data.sources import CBOEVixSource
    from data.vix_history import append
    from utils.market_calendar import latest_close

    end = latest_close(datetime.now(timezone.utc)).isoformat()
    frame = CBOEVixSource().fetch("^VIX", "1990-01-01", end)
    if frame.empty or not frame.index.is_unique:
        raise SystemExit("未取得有效的 Cboe 历史序列，未写入")
    rows = [(stamp.date().isoformat(), value) for stamp, value in frame.Close.items()]
    count = append(default_db_path(), rows, datetime.now(timezone.utc).isoformat())
    print(f"Cboe VIX · {len(rows)} 条 · 新增或修订 {count} 条 · 最新 {max(rows)[0]} · 目标 {end}")


if __name__ == "__main__":
    main()
