"""Cold-start the real ASGI entry point against the synthetic R14B databases."""
from contextlib import contextmanager
from multiprocessing import get_context
import os
import socket
import sys
from unittest.mock import patch

import httpx2


def _serve(control, book, research, missing):
    os.environ.update(
        TRADERBRIDGE_ACCOUNTS_DB=str(book), TRADERBRIDGE_DB=str(research),
        TRADERBRIDGE_DAILY_ARCHIVE="0", TRADERBRIDGE_TODAY_WARMUP="0",
    )
    if missing:
        # Block the wheel before importing the API, including module-level imports.
        sys.modules["pios_core"] = None

    # Importing the broker guard initializes SDK logging even with all connections blocked.
    os.environ["APPDATA" if os.name == "nt" else "HOME"] = str(book.parent)
    import uvicorn
    from api.main import app
    from api.services import local_actions

    local_actions.WATCHLIST = book.parent / "watchlist.toml"
    attempts = []

    def deny(*args, **kwargs):
        attempts.append(True)
        raise AssertionError("Unexpected broker or outbound connection")

    # Windows uses loopback sockets to set up its asyncio event loop.
    class Server(uvicorn.Server):
        async def serve(self, sockets=None):
            with patch.object(socket.socket, "connect", deny), patch.object(socket.socket, "connect_ex", deny):
                await super().serve(sockets=sockets)

        async def on_tick(self, counter):
            return control.poll() or await super().on_tick(counter)

        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            if self.started:
                control.send(sockets[0].getsockname()[1])

    server = Server(uvicorn.Config(app, log_level="warning", lifespan="on", ws="none"))

    with socket.socket() as listener, patch("broker.futu.FutuBroker.__init__", deny), \
            patch("broker.mock.MockBroker.__init__", deny):
        listener.bind(("127.0.0.1", 0))
        server.run(sockets=[listener])
    assert not attempts


@contextmanager
def cold_api(book, research, missing, auth):
    ctx = get_context("spawn")
    parent, child = ctx.Pipe()
    process = ctx.Process(target=_serve, args=(child, book, research, missing))
    with parent, child:
        process.start()
        child.close()
        try:
            assert parent.poll(90), "API startup timed out"
            port = parent.recv()
            with httpx2.Client(base_url=f"http://127.0.0.1:{port}", auth=auth, trust_env=False) as client:
                yield client
        finally:
            # On Windows polling a closed pipe can raise WinError 109. Keep our
            # endpoint alive until the server has observed the shutdown message.
            if process.is_alive():
                try:
                    parent.send("stop")
                except BrokenPipeError:
                    pass  # The exit-code assertion below still checks the child.
            process.join(15)
            if process.is_alive():
                process.terminate()
                process.join()
            code = process.exitcode
            process.close()
        assert code == 0
