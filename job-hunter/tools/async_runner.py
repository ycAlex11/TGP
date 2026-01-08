# tools/async_runner.py
from __future__ import annotations

import asyncio
import threading
from concurrent.futures import Future
from typing import Any, Optional


class AsyncLoopRunner:
    """
    Run all async MCP/anyio work on a dedicated, long-lived event loop thread.
    This prevents cross-loop / cross-task cleanup errors (anyio cancel scope).
    """

    def __init__(self, thread_name: str = "mcp-async-loop"):
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        self._thread_name = thread_name

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return

        def _run() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            self._ready.set()
            loop.run_forever()

        self._thread = threading.Thread(target=_run, name=self._thread_name, daemon=True)
        self._thread.start()
        self._ready.wait()

    def run(self, coro, timeout: Optional[float] = None) -> Any:
        """
        Schedule coroutine onto the dedicated loop and block until result.
        """
        if not self._thread or not self._thread.is_alive():
            self.start()
        assert self._loop is not None
        fut: Future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return fut.result(timeout=timeout)

    def call_soon_threadsafe(self, fn, *args) -> None:
        if not self._thread or not self._thread.is_alive():
            self.start()
        assert self._loop is not None
        self._loop.call_soon_threadsafe(fn, *args)

    def stop(self) -> None:
        if self._loop and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._loop.stop)
