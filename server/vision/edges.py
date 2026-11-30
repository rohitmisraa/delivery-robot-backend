"""Canny zone fractions on the lower part of the frame."""

from __future__ import annotations

from typing import Any

import numpy as np

from server.logic.scoring import zone_score


def auto_canny(gray: np.ndarray) -> np.ndarray:
    import cv2

    median = float(np.median(gray))
    low = int(max(0, 0.66 * median))
    high = int(min(255, 1.33 * median))
    if high <= low:
        high = min(255, low + 30)
    return cv2.Canny(gray, low, high)


def zone_bounds(width: int, height: int, lower_frac: float) -> tuple[int, list[tuple[int, int]]]:
    y0 = int(round(height * (1.0 - lower_frac)))
    cuts = [0, width // 3, (2 * width) // 3, width]
    spans = [(cuts[i], cuts[i + 1]) for i in range(3)]
    return y0, spans


def edge_fractions(
    gray: np.ndarray,
    lower_frac: float = 0.60,
    baseline: np.ndarray | None = None,
) -> dict[str, float]:
    y0, spans = zone_bounds(gray.shape[1], gray.shape[0], lower_frac)
    region = gray[y0:, :]
    edges = auto_canny(region)
    if baseline is not None and baseline.shape == edges.shape:
        edges = np.where(baseline > 0, 0, edges)
    # Canny thins a contour to one pixel, so a real obstacle never covers half a
    # zone. One 3x3 dilation turns that contour into the obstacle's visible mass
    # without lighting up a blank floor. ZONE_BLOCKED stays 0.5.
    import cv2

    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=1)
    names = ("L", "C", "R")
    fractions: dict[str, float] = {}
    for name, (x0, x1) in zip(names, spans):
        tile = edges[:, x0:x1]
        area = max(int(tile.size), 1)
        fractions[name] = float(np.count_nonzero(tile)) / float(area)
    return fractions


def score_zones(
    edge_fracs: dict[str, float],
    yolo_fracs: dict[str, float],
    edge_w: float,
) -> dict[str, float]:
    return {
        name: zone_score(edge_fracs.get(name, 0.0), yolo_fracs.get(name, 0.0), edge_w)
        for name in ("L", "C", "R")
    }


def quality_flag(gray: np.ndarray, sat_frac: float, dark_frac: float) -> bool:
    total = max(int(gray.size), 1)
    bright = float(np.count_nonzero(gray >= 250)) / total
    dark = float(np.count_nonzero(gray <= 15)) / total
    return bright >= sat_frac or dark >= dark_frac


def boxes_to_yolo_fractions(
    boxes: list[dict[str, Any]],
    width: int,
    height: int,
    lower_frac: float,
    person_weight: float,
) -> dict[str, float]:
    y0, spans = zone_bounds(width, height, lower_frac)
    zone_h = max(height - y0, 1)
    names = ("L", "C", "R")
    best = {name: 0.0 for name in names}
    for box in boxes:
        x = float(box["x"])
        y = float(box["y"])
        w = float(box["w"])
        h = float(box["h"])
        cx = x + w / 2.0
        cy = y + h / 2.0
        if cy < y0:
            continue
        weight = person_weight if str(box.get("class")) == "person" else 1.0
        area = max(w, 0.0) * max(h, 0.0) * weight
        for name, (x0, x1) in zip(names, spans):
            if x0 <= cx < x1:
                zone_area = max((x1 - x0) * zone_h, 1)
                best[name] = max(best[name], area / zone_area)
    return best
