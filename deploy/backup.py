"""Nightly SQLite backup plus gzip of yesterday's cycle log."""

from __future__ import annotations

import argparse
import gzip
import shutil
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path


def backup_db(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(source)
    dst = sqlite3.connect(destination)
    with dst:
        src.backup(dst)
    dst.close()
    src.close()


def gzip_old_logs(log_dir: Path, keep_days: int) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(days=keep_days)
    packed = 0
    for path in log_dir.glob("cycles-*.csv"):
        stamp = path.stem.replace("cycles-", "")
        try:
            day = datetime.strptime(stamp, "%Y%m%d").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if day >= cutoff:
            continue
        gz = path.with_suffix(path.suffix + ".gz")
        if gz.exists():
            path.unlink()
            continue
        with path.open("rb") as raw, gzip.open(gz, "wb") as packed_file:
            shutil.copyfileobj(raw, packed_file)
        path.unlink()
        packed += 1
    return packed


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="data/robot.db")
    parser.add_argument("--logs", default="logs")
    parser.add_argument("--out", default="logs/backup")
    parser.add_argument("--keep-days", type=int, default=30)
    args = parser.parse_args()
    source = Path(args.db)
    if not source.exists():
        raise SystemExit(f"no database at {source}")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    destination = Path(args.out) / f"robot-{stamp}.db"
    backup_db(source, destination)
    packed = gzip_old_logs(Path(args.logs), args.keep_days)
    print(f"backup {destination} gzipped {packed}")


if __name__ == "__main__":
    main()
