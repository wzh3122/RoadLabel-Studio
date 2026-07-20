"""Dedicated asyncio-loop bridge for non-blocking Qt service calls."""

from __future__ import annotations

import asyncio
import concurrent.futures
import threading
from collections.abc import Coroutine
from typing import Any

from PySide6.QtCore import QObject, Signal


class AsyncRunner(QObject):
    """Run every service coroutine on one background event loop.

    Keeping a single loop avoids cross-loop access to an adapter's async HTTP
    client while allowing cancellation requests to run during a long diagnosis.
    """

    task_failed = Signal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._lock = threading.Lock()
        self._futures: set[concurrent.futures.Future[Any]] = set()
        self._closed = False
        self._thread = threading.Thread(
            target=self._run_loop, name="roadlabel-ui-services", daemon=True
        )
        self._thread.start()
        self._ready.wait(timeout=2)

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._ready.set()
        self._loop.run_forever()
        pending = asyncio.all_tasks(self._loop)
        for task in pending:
            task.cancel()
        if pending:
            self._loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        self._loop.close()

    def submit(self, coroutine: Coroutine[Any, Any, Any]) -> None:
        if self._closed:
            coroutine.close()
            return
        future = asyncio.run_coroutine_threadsafe(coroutine, self._loop)
        with self._lock:
            self._futures.add(future)
        future.add_done_callback(self._done)

    def _done(self, future: concurrent.futures.Future[Any]) -> None:
        with self._lock:
            self._futures.discard(future)
        try:
            future.result()
        except (asyncio.CancelledError, concurrent.futures.CancelledError):
            return
        except BaseException as exc:
            self.task_failed.emit(exc)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        with self._lock:
            futures = tuple(self._futures)
        for future in futures:
            future.cancel()
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=2)

