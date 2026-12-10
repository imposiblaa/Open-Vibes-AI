from openvibes.widths import WidthTrial, best_per_bar


def test_best_width_prefers_clearance_among_tuned():
    ts = [WidthTrial("G5", 38.1, 1.0, 12, ""), WidthTrial("G5", 41.3, 1.2, 120, ""), WidthTrial("G5", 44.5, 9.0, 300, ""),
          WidthTrial("C6", 38.1, 6.0, 40, ""), WidthTrial("C6", 41.3, 4.5, 80, "")]
    b = best_per_bar(ts)
    assert b["G5"].width == 41.3          # 44.5 clears more but doesn't tune
    assert b["C6"].width == 41.3          # both tune about as well (6.0 vs 4.5 c): more clearance wins
