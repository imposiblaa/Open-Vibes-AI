import shutil

import numpy as np
import pytest

from openvibes.optimize import tune, tune_1d
from openvibes.targets import BarSpec, note_freq, targets_from_ratios


def f3_bar(ratios=(1, 4, 10)):
    return BarSpec("F3", 365, 57.15, 12.7, targets_from_ratios("F3", ratios, a4=442))


def test_note_freq():
    assert note_freq("A4") == pytest.approx(440)
    assert note_freq("A4", 442) == pytest.approx(442)
    assert note_freq("F3", 442) == pytest.approx(175.4078162, rel=1e-7)
    assert note_freq("Gb3") == pytest.approx(note_freq("F#3"))


LEGACY_F3 = np.array([175.4078162, 701.631265, 1954.043073])  # original OpenVibes targets, 1 : 4 : 11.14


def test_spline_hits_classic_ratios():
    r = tune_1d(f3_bar(), family="spline")
    assert r.worst_cents < 0.1
    assert r.profile.min_thickness() >= 2.0 - 1e-6


@pytest.mark.parametrize("family", ["spline", "flat_fillet"])
def test_legacy_targets(family):
    bar = BarSpec("F3", 365, 57.15, 12.7, LEGACY_F3)
    assert tune_1d(bar, family=family).worst_cents < 0.1


def test_flat_fillet_cannot_reach_1_4_10_on_f3():
    # a known limit of the three-number shape: worth reporting, not hiding
    assert tune_1d(f3_bar(), family="flat_fillet").worst_cents > 10


def test_other_ratios_and_materials():
    bar = f3_bar((1, 3, 6))
    r = tune_1d(bar, material="7075-T6")
    assert r.worst_cents < 0.2


@pytest.mark.skipif(shutil.which("ccx") is None, reason="CalculiX not installed")
def test_space_mapping_converges_in_3d():
    r = tune(BarSpec("F3", 365, 57.15, 12.7, LEGACY_F3), family="flat_fillet", tol_cents=0.5, log=None)
    assert r.model == "3d" and r.worst_cents <= 0.5
    assert len(r.history) <= 4
