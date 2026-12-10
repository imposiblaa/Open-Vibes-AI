import numpy as np
import pytest

from openvibes import BeamModel, analysis, geometry, measure
from openvibes.targets import cents


def strike_signal(parts, rate=44100, seconds=4.0, noise=1e-4):
    t = np.arange(int(rate * seconds)) / rate
    sig = sum(a * np.exp(-6.9078 / T * t) * np.sin(2 * np.pi * f * t) for f, a, T in parts)
    return sig + noise * np.random.default_rng(0).standard_normal(len(t)), rate


def test_recording_partials_and_decay():
    sig, rate = strike_signal([(175.6, 1, 35), (702.4, 0.5, 8), (1957, 0.3, 2.5)])
    ps = measure.analyse_recording(sig, rate, expected=[175, 700, 1950])
    assert [round(p.freq, 1) for p in ps] == [175.6, 702.4, 1957.0]
    assert [p.t60 for p in ps] == pytest.approx([35, 8, 2.5], rel=0.05)
    auto = measure.analyse_recording(sig, rate)
    assert [round(p.freq) for p in auto] == [176, 702, 1957]


def test_grind_plan_reaches_targets_with_few_steps():
    bar = geometry.spline(365, 57.15, 12.7, 80, [9.5, 8.0, 6.5, 4.5, 5.0, 5.5])
    m = BeamModel()
    targets = m.partials(bar)
    tm = analysis.tuning_map(bar, m)
    trim = measure.trim_sensitivity(bar, m)
    assert np.all(trim > 0)
    for offset in ([+12, +6, -3], [-10, -5, +4], [4, -2, -12]):
        measured = targets * 2 ** (np.array(offset) / 1200)
        plan = measure.grind_plan(measured, targets, tm.x, tm.cents, trim_cents_per_mm=trim)
        assert np.all(np.abs(plan.predicted_cents) < 1.0), plan.text()
        assert len(plan.steps) <= 4


def test_grind_plan_without_trim_flags_flat_fundamental():
    bar = geometry.spline(365, 57.15, 12.7, 80, [9.5, 8.0, 6.5, 4.5, 5.0, 5.5])
    m = BeamModel()
    targets = m.partials(bar)
    tm = analysis.tuning_map(bar, m)
    plan = measure.grind_plan(targets * 2 ** (-15 / 1200), targets, tm.x, tm.cents)
    assert plan.trim_mm == 0 and any("shorten" in n for n in plan.notes)
