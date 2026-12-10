import shutil

import numpy as np
import pytest

from openvibes import BeamModel, fem3d, geometry

pytestmark = pytest.mark.skipif(shutil.which("ccx") is None, reason="CalculiX not installed")


def cents(a, b):
    return 1200 * np.log2(np.asarray(a) / np.asarray(b))


def test_uniform_bar_matches_1d_and_classifies_families():
    bar = geometry.uniform(365, 57.15, 12.7)
    r = fem3d.solve(bar, n_modes=10)
    fams = [m.family for m in r.modes]
    assert fams[:5] == ["bending", "bending", "torsion", "lateral", "bending"]
    one_d = BeamModel().solve(bar)
    assert np.all(np.abs(cents(r.partials(3), one_d.partials(3))) < 15)
    assert abs(cents(r.family("torsion")[0].freq, one_d.torsion.freqs[0])) < 15
    assert abs(cents(r.family("lateral")[0].freq, one_d.lateral.freqs[0])) < 5
    assert [m.nodes for m in r.family("bending")[:3]] == [2, 3, 4]


def test_mesh_converged_on_undercut_bar():
    bar = geometry.arc(365, 57.15, 12.7, depth=9.5, chord=250)
    coarse = fem3d.solve(bar, n_modes=8).partials(3)
    fine = fem3d.solve(bar, n_modes=8, settings=fem3d.Mesh3DSettings(nx=120, nz=6, ny=8)).partials(3)
    assert np.all(np.abs(cents(coarse, fine)) < 0.2)
