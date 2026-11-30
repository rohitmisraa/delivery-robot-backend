"""Tiny HTTP proxy that adds delay, jitter and loss. No Linux tc required."""

from __future__ import annotations

import argparse
import random
import socket
import threading
import time
from typing import Any


def sample_latency_ms(base_ms: float, added_ms: float, jitter_ms: float, rng: random.Random) -> float:
    jitter = rng.uniform(-jitter_ms, jitter_ms) if jitter_ms else 0.0
    return max(0.0, base_ms + added_ms + jitter)


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return ordered[index]


def measure(base_ms: float = 30.0, added_ms: float = 200.0, jitter_ms: float = 40.0, n: int = 100, seed: int = 1) -> dict[str, Any]:
    rng = random.Random(seed)
    samples = [sample_latency_ms(base_ms, added_ms, jitter_ms, rng) for _ in range(n)]
    return {"n": n, "p50": percentile(samples, 50), "p95": percentile(samples, 95), "max": max(samples)}


def _pipe(src: socket.socket, dst: socket.socket, delay_s: float, loss: float, rng: random.Random) -> None:
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            if loss and rng.random() < loss:
                continue
            if delay_s:
                time.sleep(delay_s)
            dst.sendall(data)
    except OSError:
        pass
    finally:
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def serve(listen: tuple[str, int], upstream: tuple[str, int], delay_ms: float, loss: float) -> socket.socket:
    rng = random.Random(1)
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(listen)
    server.listen(16)

    def accept() -> None:
        while True:
            try:
                client, _addr = server.accept()
            except OSError:
                return
            remote = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                remote.connect(upstream)
            except OSError:
                client.close()
                continue
            delay_s = delay_ms / 1000.0
            threading.Thread(target=_pipe, args=(client, remote, delay_s, loss, rng), daemon=True).start()
            threading.Thread(target=_pipe, args=(remote, client, delay_s, loss, rng), daemon=True).start()

    threading.Thread(target=accept, daemon=True).start()
    return server


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--listen", default="127.0.0.1:9000")
    parser.add_argument("--upstream", default="127.0.0.1:8000")
    parser.add_argument("--delay-ms", type=float, default=200)
    parser.add_argument("--loss", type=float, default=0)
    args = parser.parse_args()
    listen = args.listen.split(":")
    upstream = args.upstream.split(":")
    serve((listen[0], int(listen[1])), (upstream[0], int(upstream[1])), args.delay_ms, args.loss)
    print(f"netem {args.listen} -> {args.upstream} delay {args.delay_ms} ms")
    threading.Event().wait()


if __name__ == "__main__":
    main()
