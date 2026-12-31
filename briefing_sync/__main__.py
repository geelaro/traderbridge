import logging

from utils.bootstrap import setup_runtime

setup_runtime()

from briefing_sync.receiver import main

# Keep private repository URLs and timestamped HTTP traces out of CLI output.
for name in ("httpx", "httpcore", "httpx2", "httpcore2"):
    logging.getLogger(name).setLevel(logging.WARNING)

raise SystemExit(main())
