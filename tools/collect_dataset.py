"""Copy tagged frames into data/dataset for a later training pass."""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", default="data/dataset")
    parser.add_argument("--dest", default="data/dataset")
    parser.add_argument("--tag", default="untagged")
    args = parser.parse_args()
    source = Path(args.source)
    dest = Path(args.dest)
    dest.mkdir(parents=True, exist_ok=True)
    count = 0
    if source.exists():
        for path in source.glob("*.jpg"):
            target = dest / path.name
            if path.resolve() != target.resolve():
                shutil.copy2(path, target)
            sidecar = dest / f"{path.stem}.json"
            if not sidecar.exists():
                sidecar.write_text(json.dumps({"tag": args.tag, "image": path.name}), encoding="utf-8")
            count += 1
    print(f"dataset {dest} frames={count}")


if __name__ == "__main__":
    main()
