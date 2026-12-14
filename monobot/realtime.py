"""In-process SignalBus for sub-millisecond wake-up of SSE and Muse long-poll waiters."""

from __future__ import annotations

import asyncio
from contextlib import suppress


class SignalBus:
    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._event: asyncio.Event | None = None

    def attach(self, loop: asyncio.AbstractEventLoop | None = None) -> None:
        self._loop = loop or asyncio.get_running_loop()
        self._event = asyncio.Event()

    def detach(self) -> None:
        self._loop = None
        self._event = None

    def _swap_and_set(self) -> None:
        prev = self._event
        self._event = asyncio.Event()
        if prev is not None:
            prev.set()

    def notify(self) -> None:
        loop = self._loop
        if loop is None:
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            self._swap_and_set()
        else:
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(self._swap_and_set)

    async def wait(self, timeout: float) -> bool:
        ev = self._event
        if ev is None:
            await asyncio.sleep(min(timeout, 0.25))
            return False
        try:
            await asyncio.wait_for(ev.wait(), timeout=timeout)
            return True
        except asyncio.TimeoutError:
            return False


signal_bus = SignalBus()
