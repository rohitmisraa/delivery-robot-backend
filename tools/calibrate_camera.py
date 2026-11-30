"""Estimate CAM_FOCAL_PX from one photo of a marker of known width."""

from __future__ import annotations

import argparse

from server.config import shared_dict


def focal_from_width(width_px: float, distance_cm: float, marker_cm: float) -> float:
    if width_px <= 0 or distance_cm <= 0:
        raise ValueError("width and distance must be positive")
    return width_px * distance_cm / marker_cm


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", default="")
    parser.add_argument("--distance-cm", type=float, default=100)
    parser.add_argument("--width-px", type=float, default=0)
    args = parser.parse_args()
    cfg = shared_dict()
    width = args.width_px
    if args.image and width <= 0:
        import cv2

        from server.vision.aruco import detect_markers

        image = cv2.imread(args.image)
        if image is None:
            raise SystemExit(f"could not read {args.image}")
        markers = detect_markers(image, str(cfg["ARUCO_DICT"]), float(cfg["MARKER_SIZE_CM"]), float(cfg["CAM_FOCAL_PX"]))
        if not markers:
            raise SystemExit("no marker in the photo")
        width = float(markers[0]["w"])
    if width <= 0:
        raise SystemExit("pass --width-px or --image")
    focal = focal_from_width(width, args.distance_cm, float(cfg["MARKER_SIZE_CM"]))
    print(f"CAM_FOCAL_PX {focal:.1f}  (current {cfg['CAM_FOCAL_PX']})")
    print("Put that value in server/config.py and run tools/gen_config.py")


if __name__ == "__main__":
    main()
