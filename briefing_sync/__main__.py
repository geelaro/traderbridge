from utils.bootstrap import setup_runtime

setup_runtime()

from briefing_sync.receiver import main

raise SystemExit(main())
