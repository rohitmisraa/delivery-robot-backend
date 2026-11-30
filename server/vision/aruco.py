"""ArUco marker detection and pinhole range."""

from __future__ import annotations

from typing import Any


def marker_distance_cm(width_px: float, marker_size_cm: float, focal_px: float) -> float:
    if width_px <= 1:
        return 1e6
    return float(marker_size_cm) * float(focal_px) / float(width_px)


def detect_markers(image_bgr: Any, dictionary_name: str, marker_size_cm: float, focal_px: float) -> list[dict[str, Any]]:
    import cv2

    if not hasattr(cv2, "aruco"):
        return []
    gray = image_bgr if image_bgr.ndim == 2 else cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    dictionary = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, dictionary_name))
    detector = cv2.aruco.ArucoDetector(dictionary, cv2.aruco.DetectorParameters())
    corners, ids, _rejected = detector.detectMarkers(gray)
    if ids is None:
        return []
    width = gray.shape[1]
    found: list[dict[str, Any]] = []
    for marker_id, quad in zip(ids.flatten(), corners):
        pts = quad.reshape(-1, 2)
        cx = float(pts[:, 0].mean()) / float(width)
        side = float(
            max(
                np_norm(pts[0], pts[1]),
                np_norm(pts[1], pts[2]),
                np_norm(pts[2], pts[3]),
                np_norm(pts[3], pts[0]),
            )
        )
        found.append(
            {
                "id": int(marker_id),
                "cx": min(1.0, max(0.0, cx)),
                "w": side,
                "dist_cm": marker_distance_cm(side, marker_size_cm, focal_px),
            }
        )
    return found


def np_norm(a: Any, b: Any) -> float:
    dx = float(a[0] - b[0])
    dy = float(a[1] - b[1])
    return (dx * dx + dy * dy) ** 0.5
