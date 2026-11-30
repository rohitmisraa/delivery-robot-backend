"""T7 report: per-zone accuracy on the 20-image replay set."""

from __future__ import annotations

from server.config import shared_dict
from server.vision.pipeline import blocked_labels, process_image
from tests.integration.test_vision import CASES, _frame


def evaluate() -> dict:
    cfg = shared_dict()
    threshold = float(cfg["ZONE_BLOCKED"])
    rows = []
    correct = 0
    for index, (name, expected) in enumerate(CASES):
        image = _frame(expected, seed=100 + index)
        if name == "glare-floor":
            image[:] = 255
        if name == "dark-floor":
            image[:] = 0
        result = process_image(image, index, cfg=cfg)
        labels = blocked_labels(result["scene"]["zones"], threshold)
        got = {key for key, value in labels.items() if value}
        ok = got == expected
        correct += int(ok)
        rows.append({"name": name, "expected": sorted(expected), "got": sorted(got), "pass": ok})
    return {"correct": correct, "total": len(CASES), "pass": correct >= 18, "rows": rows}


def main() -> None:
    report = evaluate()
    print(f"T7 {report['correct']}/{report['total']} pass={report['pass']}")
    for row in report["rows"]:
        mark = "ok" if row["pass"] else "MISS"
        print(f"  {mark} {row['name']} expected={row['expected']} got={row['got']}")


if __name__ == "__main__":
    main()
