"""Object detector interface. ONNX YOLOv8n when a model file is present."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

import numpy as np


class Detector(Protocol):
    name: str

    def detect(self, image_bgr: np.ndarray) -> list[dict[str, Any]]:
        ...


class NullDetector:
    name = "none"

    def detect(self, image_bgr: np.ndarray) -> list[dict[str, Any]]:
        return []


class FixtureDetector:
    """Test double. boxes are in pixel coordinates of the incoming image."""

    name = "fixture"

    def __init__(self, boxes: list[dict[str, Any]] | None = None) -> None:
        self.boxes = list(boxes or [])

    def detect(self, image_bgr: np.ndarray) -> list[dict[str, Any]]:
        return list(self.boxes)


def letterbox(image: np.ndarray, size: int) -> tuple[np.ndarray, float, int, int]:
    import cv2

    height, width = image.shape[:2]
    scale = min(size / width, size / height)
    resized_w = int(round(width * scale))
    resized_h = int(round(height * scale))
    resized = cv2.resize(image, (resized_w, resized_h), interpolation=cv2.INTER_LINEAR)
    canvas = np.full((size, size, 3), 114, dtype=np.uint8)
    pad_x = (size - resized_w) // 2
    pad_y = (size - resized_h) // 2
    canvas[pad_y : pad_y + resized_h, pad_x : pad_x + resized_w] = resized
    return canvas, scale, pad_x, pad_y


def nms(boxes: list[list[float]], scores: list[float], iou_thresh: float = 0.45) -> list[int]:
    if not boxes:
        return []
    order = sorted(range(len(boxes)), key=lambda i: scores[i], reverse=True)
    keep: list[int] = []
    while order:
        current = order.pop(0)
        keep.append(current)
        ax1, ay1, ax2, ay2 = boxes[current]
        rest: list[int] = []
        for index in order:
            bx1, by1, bx2, by2 = boxes[index]
            ix1, iy1 = max(ax1, bx1), max(ay1, by1)
            ix2, iy2 = min(ax2, bx2), min(ay2, by2)
            iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
            inter = iw * ih
            area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
            area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
            union = area_a + area_b - inter
            iou = inter / union if union else 0.0
            if iou <= iou_thresh:
                rest.append(index)
        order = rest
    return keep


def parse_yolo(output: np.ndarray, conf: float, scale: float, pad_x: int, pad_y: int, width: int, height: int) -> list[dict[str, Any]]:
    pred = np.asarray(output)
    if pred.ndim == 3:
        pred = pred[0]
    if pred.shape[0] < pred.shape[1]:
        pred = pred.T
    boxes_xywh = pred[:, :4]
    class_scores = pred[:, 4:]
    class_ids = class_scores.argmax(axis=1)
    confidences = class_scores.max(axis=1)
    # COCO person is class 0 for the default YOLOv8 names we care about by id.
    names = {0: "person"}
    raw_boxes: list[list[float]] = []
    raw_scores: list[float] = []
    raw_meta: list[tuple[str, float]] = []
    for xywh, class_id, score in zip(boxes_xywh, class_ids, confidences):
        if float(score) < conf:
            continue
        cx, cy, bw, bh = [float(v) for v in xywh]
        x1 = (cx - bw / 2.0 - pad_x) / scale
        y1 = (cy - bh / 2.0 - pad_y) / scale
        x2 = (cx + bw / 2.0 - pad_x) / scale
        y2 = (cy + bh / 2.0 - pad_y) / scale
        x1 = min(max(x1, 0.0), width - 1)
        y1 = min(max(y1, 0.0), height - 1)
        x2 = min(max(x2, 0.0), width - 1)
        y2 = min(max(y2, 0.0), height - 1)
        if x2 - x1 < 1 or y2 - y1 < 1:
            continue
        label = names.get(int(class_id), f"class_{int(class_id)}")
        raw_boxes.append([x1, y1, x2, y2])
        raw_scores.append(float(score))
        raw_meta.append((label, float(score)))
    kept = nms(raw_boxes, raw_scores)
    found: list[dict[str, Any]] = []
    for index in kept:
        x1, y1, x2, y2 = raw_boxes[index]
        label, score = raw_meta[index]
        found.append(
            {
                "class": label,
                "conf": score,
                "x": x1,
                "y": y1,
                "w": x2 - x1,
                "h": y2 - y1,
            }
        )
    return found


class YoloOnnx:
    name = "yolov8n"

    def __init__(self, model_path: str, conf: float = 0.4, imgsz: int = 320) -> None:
        import onnxruntime as ort

        self.conf = conf
        self.imgsz = imgsz
        self.session = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
        self.input_name = self.session.get_inputs()[0].name

    def detect(self, image_bgr: np.ndarray) -> list[dict[str, Any]]:
        canvas, scale, pad_x, pad_y = letterbox(image_bgr, self.imgsz)
        blob = canvas[:, :, ::-1].astype(np.float32) / 255.0
        blob = np.transpose(blob, (2, 0, 1))[None, ...]
        output = self.session.run(None, {self.input_name: blob})[0]
        height, width = image_bgr.shape[:2]
        return parse_yolo(output, self.conf, scale, pad_x, pad_y, width, height)


def load_detector(model_path: str, conf: float, imgsz: int) -> Detector:
    path = Path(model_path)
    if not path.is_file():
        return NullDetector()
    try:
        return YoloOnnx(str(path), conf=conf, imgsz=imgsz)
    except Exception:
        return NullDetector()
