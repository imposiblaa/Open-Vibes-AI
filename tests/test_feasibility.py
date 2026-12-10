import numpy as np

from openvibes.feasibility import reach, suggest
from openvibes.targets import BarSpec, targets_from_ratios


def test_low_bar_reaches_1_4_10_and_a_high_one_does_not():
    f3 = reach(BarSpec("F3", 365, 57.15, 12.7, targets_from_ratios("F3", [1, 4, 10], 442)))
    assert f3.reachable and f3.r3_min < 10 < f3.r3_max and f3.r2_max > 4
    c5 = reach(BarSpec("C5", 257, 44.45, 12.7, targets_from_ratios("C5", [1, 4, 10], 442)))
    assert not c5.reachable and c5.r3_max < 10
    r2, r3 = suggest(c5, 4.0, 10.0)
    assert r2 == 4.0 and r3 < c5.r3_max
