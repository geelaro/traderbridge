"""Start one disposable localhost Dashboard with an empty ledger and sample config."""

import argparse
import logging
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SAMPLE = """[[watchlist]]
symbol = "GOOGL"
active = "weekly_macd"

[[watchlist]]
symbol = "510300"
active = "weekly_macd"
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8010)
    args = parser.parse_args()
    original = Path.cwd()
    with TemporaryDirectory(prefix="traderbridge-sandbox-") as folder:
        root = Path(folder).resolve()
        (root / "watchlist.toml").write_text(SAMPLE, encoding="utf-8")
        # Importing utils also initializes project logging, so isolate cwd first.
        os.chdir(root)
        try:
            from utils.bootstrap import setup_runtime
            setup_runtime()
            os.environ.update(TRADERBRIDGE_DB=str(root / "sandbox.db"),
                              TRADERBRIDGE_DAILY_ARCHIVE="0", TRADERBRIDGE_SANDBOX="1")
            for key in tuple(os.environ):
                if key.startswith("FEISHU_") or key == "MYTRADER_DB":
                    del os.environ[key]
            from api.main import app, get_cache, get_provider
            from api.routes.sandbox_imports import router
            app.state.import_root = root
            app.include_router(router, prefix="/api/v1")
            print("本机演练环境，仅使用测试数据。退出后丢弃临时账本和配置。", flush=True)
            try:
                uvicorn.run(app, host="127.0.0.1", port=args.port, proxy_headers=False)
            finally:
                if get_cache.cache_info().currsize:
                    get_cache().close()
                if get_provider.cache_info().currsize:
                    get_provider().cache.close()
        finally:
            logging.shutdown()
            os.chdir(original)


if __name__ == "__main__":
    main()
