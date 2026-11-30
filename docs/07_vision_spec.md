# Vision spec

Per frame:
1. Decode, resize to 320 wide.
2. YOLOv8n imgsz=320 conf>=YOLO_CONF -> objects with zone (L/C/R by box cx).
3. Canny on the lower `ZONE_LOWER_FRAC` of the frame, then one 3x3 dilation.
   Raw Canny is a one-pixel contour, which can never reach `ZONE_BLOCKED`
   (0.5). The dilation is the contour's visible mass. A blank floor stays near 0.
4. zone_score as in 05 (single formula, shared with decision).
5. ArUco detect -> marker {id, cx (0..1), w (px)}.
6. Build Scene {seq, ts, zones{L,C,R}, objects[], marker?}.

Zone split: vertical thirds of frame width, lower 60% of height.
Acceptance: replay.py over >=20 images (people, boxes, bare floor,
glare, doorways); zones judged correct by eye, documented.