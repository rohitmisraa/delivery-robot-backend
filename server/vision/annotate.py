"""Draw zones, boxes and the marker on a copy of the frame."""

from __future__ import annotations

from typing import Any


def annotate(image_bgr: Any, scene: dict[str, Any]) -> Any:
    import cv2

    canvas = image_bgr.copy()
    height, width = canvas.shape[:2]
    y0 = int(height * 0.4)
    for x in (width // 3, (2 * width) // 3):
        cv2.line(canvas, (x, y0), (x, height - 1), (80, 80, 80), 1)
    zones = (scene or {}).get("zones") or {}
    colors = {"L": (0, 180, 255), "C": (0, 220, 120), "R": (255, 180, 0)}
    spans = {"L": (0, width // 3), "C": (width // 3, (2 * width) // 3), "R": ((2 * width) // 3, width)}
    for name, (x0, x1) in spans.items():
        score = float(zones.get(name, 0.0))
        if score >= 0.5:
            cv2.rectangle(canvas, (x0, y0), (x1 - 1, height - 1), colors[name], 2)
    for obj in (scene or {}).get("objects") or []:
        x = int(obj["x"])
        y = int(obj["y"])
        w = int(obj["w"])
        h = int(obj["h"])
        cv2.rectangle(canvas, (x, y), (x + w, y + h), (0, 0, 255), 2)
        cv2.putText(
            canvas,
            f"{obj.get('class', '')} {float(obj.get('conf', 0)):.2f}",
            (x, max(12, y - 4)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.4,
            (0, 0, 255),
            1,
            cv2.LINE_AA,
        )
    marker = (scene or {}).get("marker")
    if marker:
        cx = int(float(marker["cx"]) * width)
        cv2.line(canvas, (cx, 0), (cx, height - 1), (255, 255, 0), 1)
        cv2.putText(
            canvas,
            f"id {marker['id']}",
            (min(cx + 4, width - 60), 16),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.4,
            (255, 255, 0),
            1,
            cv2.LINE_AA,
        )
    return canvas
