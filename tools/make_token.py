"""Create a device token and print it once."""

from __future__ import annotations

import argparse

from server.app import create_app
from server.auth.tokens import new_token, token_hash
from server.storage import repos


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", default="board")
    parser.add_argument("--role", default="motor", choices=["motor", "cam"])
    parser.add_argument("--kind", default="real", choices=["real", "sim"])
    parser.add_argument("--db", default="data/robot.db")
    args = parser.parse_args()
    app = create_app({"db_path": args.db, "start_threads": False, "vision_enabled": False, "seed_markers": False})
    raw = new_token()
    conn, lock = app.extensions["db"]
    with lock:
        device_id = repos.insert_device(
            conn, args.name, args.role, args.kind, token_hash(raw), app.extensions["clock"].now_ms()
        )
    print(f"id={device_id}")
    print(raw)


if __name__ == "__main__":
    main()
