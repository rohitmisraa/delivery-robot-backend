"""One frame in, one Scene out."""

from __future__ import annotations

import time
from typing import Any

import numpy as np

from server.config import SHARED
from server.vision.aruco import detect_markers
from server.vision.detector import Detector, NullDetector
from server.vision.edges import boxes_to_yolo_fractions, edge_fractions, quality_flag, score_zones


def decode_jpeg(payload: bytes) -> np.ndarray:
    import cv2

    array = np.frombuffer(payload, dtype=np.uint8)
    image = cv2.imdecode(array, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("not a jpeg")
    return image


def resize_width(image: np.ndarray, width: int) -> np.ndarray:
    import cv2

    height = image.shape[0]
    if image.shape[1] == width:
        return image
    scale = width / image.shape[1]
    return cv2.resize(image, (width, max(1, int(round(height * scale)))), interpolation=cv2.INTER_AREA)


def process_image(
    image_bgr: np.ndarray,
    seq: int,
    detector: Detector | None = None,
    cfg: dict[str, Any] | None = None,
    baseline: np.ndarray | None = None,
) -> dict[str, Any]:
    cfg = cfg or SHARED
    detector = detector or NullDetector()
    started = time.perf_counter()
    width = int(cfg["YOLO_IMGSZ"])
    frame = resize_width(image_bgr, width)
    gray = frame if frame.ndim == 2 else __import__("cv2").cvtColor(frame, __import__("cv2").COLOR_BGR2GRAY)
    objects = detector.detect(frame if frame.ndim == 3 else __import__("cv2").cvtColor(frame, __import__("cv2").COLOR_GRAY2BGR))
    edges = edge_fractions(gray, float(cfg["ZONE_LOWER_FRAC"]), baseline)
    yolo = boxes_to_yolo_fractions(
        objects,
        frame.shape[1],
        frame.shape[0],
        float(cfg["ZONE_LOWER_FRAC"]),
        float(cfg["PERSON_CLASS_W"]),
    )
    zones = score_zones(edges, yolo, float(cfg["EDGE_W"]))
    color = frame if frame.ndim == 3 else __import__("cv2").cvtColor(frame, __import__("cv2").COLOR_GRAY2BGR)
    markers = []
    try:
        markers = detect_markers(color, str(cfg["ARUCO_DICT"]), float(cfg["MARKER_SIZE_CM"]), float(cfg["CAM_FOCAL_PX"]))
    except Exception:
        markers = []
    marker = None
    if markers:
        marker = min(markers, key=lambda item: (abs(float(item["cx"]) - 0.5), float(item["dist_cm"])))
    flag = quality_flag(gray, float(cfg["GLARE_SAT_FRAC"]), float(cfg["DARK_FRAC"]))
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    scene = {
        "seq": int(seq),
        "age_ms": 0,
        "zones": zones,
        "edge_fracs": edges,
        "objects": objects,
        "marker": marker,
        "markers": markers,
        "quality_flag": flag,
        "stage_ms": round(elapsed_ms, 3),
        "detector": getattr(detector, "name", "unknown"),
    }
    return {"scene": scene, "frame": color}


def encode_jpeg(image_bgr: np.ndarray, quality: int = 70) -> bytes:
    import cv2

    ok, buf = cv2.imencode(".jpg", image_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
    if not ok:
        raise RuntimeError("jpeg encode failed")
    return bytes(buf)


def blocked_labels(zones: dict[str, float], threshold: float) -> dict[str, bool]:
    return {name: float(zones.get(name, 0.0)) >= threshold for name in ("L", "C", "R")}
