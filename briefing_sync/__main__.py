import logging

from utils.bootstrap import setup_runtime

setup_runtime()

from briefing_sync.receiver import main

# Keep private repository URLs and timestamped HTTP traces out of CLI output.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

raise SystemExit(main())
