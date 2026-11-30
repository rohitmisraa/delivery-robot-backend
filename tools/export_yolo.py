"""Export YOLOv8n to ONNX. The VPS image does not include torch."""

from __future__ import annotations

import argparse
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--weights", default="yolov8n.pt")
    parser.add_argument("--out", default="models/yolov8n.onnx")
    parser.add_argument("--imgsz", type=int, default=320)
    args = parser.parse_args()
    try:
        from ultralytics import YOLO
    except ImportError:
        print("ultralytics is not installed in this environment.")
        print("On a machine with the training stack, run:")
        print(f"  yolo export model={args.weights} format=onnx imgsz={args.imgsz}")
        print(f"Then copy the onnx file to {args.out}. The server runs with ONNX Runtime only.")
        return
    model = YOLO(args.weights)
    exported = model.export(format="onnx", imgsz=args.imgsz)
    destination = Path(args.out)
    destination.parent.mkdir(parents=True, exist_ok=True)
    Path(exported).replace(destination)
    print(destination)


if __name__ == "__main__":
    main()
