"""T7: twenty synthetic frames, zone labels from the same blocked threshold the robot uses."""

import numpy as np

from server.config import shared_dict
from server.vision.pipeline import blocked_labels, process_image

CFG = shared_dict()


def _frame(blocked: set[str], seed: int) -> np.ndarray:
    image = np.full((240, 320, 3), 48, np.uint8)
    rng = np.random.default_rng(seed)
    spans = {"L": (4, 102), "C": (110, 208), "R": (216, 316)}
    for name in blocked:
        x0, x1 = spans[name]
        noise = rng.integers(0, 256, size=(140, x1 - x0, 3), dtype=np.uint8)
        image[98:238, x0:x1] = noise
    return image


CASES = [
    ("bare-floor", set()),
    ("bare-floor-2", set()),
    ("center-clutter", {"C"}),
    ("left-clutter", {"L"}),
    ("right-clutter", {"R"}),
    ("left-right-doorway", {"L", "R"}),
    ("left-center", {"L", "C"}),
    ("center-right", {"C", "R"}),
    ("all-clutter", {"L", "C", "R"}),
    ("person-center", {"C"}),
    ("box-left", {"L"}),
    ("box-right", {"R"}),
    ("glare-floor", set()),
    ("dark-floor", set()),
    ("rack-center", {"C"}),
    ("rack-left", {"L"}),
    ("aisle", {"L", "R"}),
    ("clear-again", set()),
    ("drop-zone", {"C"}),
    ("bin-right", {"R"}),
]


def test_t7_zones_at_least_18_of_20():
    correct = 0
    threshold = float(CFG["ZONE_BLOCKED"])
    for index, (name, expected) in enumerate(CASES):
        image = _frame(expected, seed=100 + index)
        if name == "glare-floor":
            image[:] = 255
        if name == "dark-floor":
            image[:] = 0
        result = process_image(image, index, cfg=CFG)
        labels = blocked_labels(result["scene"]["zones"], threshold)
        got = {key for key, value in labels.items() if value}
        if got == expected:
            correct += 1
    assert correct >= 18, correct
