"""Per-client queues. A slow browser cannot block /sensor."""

from __future__ import annotations

import queue
import threading
from typing import Any


class EventBus:
    def __init__(self, max_clients: int = 8, queue_size: int = 80) -> None:
        self.max_clients = max_clients
        self.queue_size = queue_size
        self._clients: list[queue.Queue] = []
        self._lock = threading.Lock()

    def subscribe(self) -> queue.Queue:
        mailbox: queue.Queue = queue.Queue(maxsize=self.queue_size)
        with self._lock:
            if len(self._clients) >= self.max_clients:
                raise RuntimeError("too many listeners")
            self._clients.append(mailbox)
        return mailbox

    def unsubscribe(self, mailbox: queue.Queue) -> None:
        with self._lock:
            if mailbox in self._clients:
                self._clients.remove(mailbox)

    def publish(self, item: Any) -> None:
        with self._lock:
            clients = list(self._clients)
        for mailbox in clients:
            if mailbox.full():
                try:
                    mailbox.get_nowait()
                except queue.Empty:
                    pass
            try:
                mailbox.put_nowait(item)
            except queue.Full:
                pass

    @property
    def clients(self) -> int:
        with self._lock:
            return len(self._clients)
