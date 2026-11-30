"""Server time authority. Tests can freeze it."""

from __future__ import annotations

import time


class Clock:
    def __init__(self) -> None:
        self.frozen: int | None = None

    def now_ms(self) -> int:
        if self.frozen is not None:
            return int(self.frozen)
        return int(time.time() * 1000)

    def freeze(self, now_ms: int) -> None:
        self.frozen = int(now_ms)

    def advance(self, delta_ms: int) -> int:
        base = self.now_ms() if self.frozen is None else self.frozen
        self.frozen = int(base) + int(delta_ms)
        return self.frozen
