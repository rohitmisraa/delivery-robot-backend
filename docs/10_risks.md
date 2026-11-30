# Risks and mitigations

| Risk                        | Impact | Mitigation                          | Gate           |
|-----------------------------|--------|-------------------------------------|----------------|
| CAM brownout on Wi-Fi TX    | lost frames | separate 5 V, bulk cap         | 10-min fps test|
| L298N stall current > 2 A/ch| driver damage | measure stall; limit PWM   | wheels-up test |
| Ultrasonic cross-talk       | false clear | median-3, mount offset        | T2             |
| 5 V->3.3 V divider missing  | pin damage | verify divider before ECHO    | pre-power      |
| YOLO misses walls/boxes     | collision | Canny zone fallback           | T7             |
| Dead-reckon path drift      | misleading map | label "estimated", don't control | dashboard review |
| Config drift server/firmware| divergent behavior | gen_config.py + CI diff | every commit |