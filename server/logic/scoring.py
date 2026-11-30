"""Zone score. One formula, shared with the JS sim and vision."""

from __future__ import annotations


def clamp01(value: float) -> float:
    if value < 0.0:
        return 0.0
    if value > 1.0:
        return 1.0
    return value


def zone_score(edge_frac: float, yolo_frac: float, edge_w: float = 0.8) -> float:
    return clamp01(max(float(edge_frac), float(edge_w) * float(yolo_frac)))


def yolo_fraction(boxes: list[dict], zone_area: float, class_weights: dict[str, float] | None = None) -> float:
    if zone_area <= 0:
        return 0.0
    weights = class_weights or {}
    best = 0.0
    for box in boxes:
        name = str(box.get("class") or box.get("name") or "")
        weight = float(weights.get(name, 1.0))
        area = float(box.get("area") or 0.0)
        best = max(best, weight * area / zone_area)
    return best
