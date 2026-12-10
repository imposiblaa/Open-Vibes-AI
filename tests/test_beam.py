import time

import numpy as np
import pytest

from openvibes import BeamModel, geometry
from openvibes.materials import Material

# free-free Euler-Bernoulli roots of cos(bL) cosh(bL) = 1
BETA_L = np.array([4.730040745, 7.853204624, 10.99560784, 14.13716549, 17.27875966])


def cents(a, b):
    return 1200 * np.log2(np.asarray(a) / np.asarray(b))


def eb_uniform(mat, L, b, h, n=5):
    A, I = b * h, b * h ** 3 / 12
    return BETA_L[:n] ** 2 / (2 * np.pi * L ** 2) * np.sqrt(mat.E * I / (mat.rho * A))


def test_euler_bernoulli_limit_matches_analytic():
    m = BeamModel("6061-T6", n_elements=200, shear=False, rotary=False)
    bar = geometry.uniform(365, 57.15, 12.7)
    f = m.bending(bar, 5).freqs
    exact = eb_uniform(m.material, 365, 57.15, 12.7)
    assert np.all(np.abs(cents(f, exact)) < 0.01), cents(f, exact)


def test_uniform_ratios():
    m = BeamModel("6061-T6", shear=False, rotary=False)
    f = m.partials(geometry.uniform(500, 40, 5), 3)
    assert f[1] / f[0] == pytest.approx(2.7565, rel=1e-4)
    assert f[2] / f[0] == pytest.approx(5.4039, rel=1e-4)


def test_timoshenko_lowers_frequencies_more_for_higher_modes_and_thicker_bars():
    bar = geometry.uniform(365, 57.15, 12.7)
    eb = BeamModel(shear=False, rotary=False).partials(bar, 3)
    tm = BeamModel().partials(bar, 3)
    drop = cents(tm, eb)
    assert np.all(drop < 0) and drop[0] > drop[1] > drop[2]
    thick = geometry.uniform(180, 38.1, 12.7)
    drop_thick = cents(BeamModel().partials(thick, 3), BeamModel(shear=False, rotary=False).partials(thick, 3))
    assert drop_thick[2] < drop[2]


def test_timoshenko_against_exact_solution():
    from tests._timoshenko_exact import free_free_timoshenko
    mat = Material("test", E=70e3, nu=0.3, rho=2.7e-9)
    L, b, h = 200.0, 30.0, 20.0   # deliberately thick: L/h = 10
    kappa = 5 / 6
    exact = free_free_timoshenko(mat, L, b, h, kappa, n=3)
    f = BeamModel(mat, n_elements=300, kappa=kappa).partials(geometry.uniform(L, b, h), 3)
    assert np.all(np.abs(cents(f, exact)) < 0.05), (f, exact)


def test_mesh_convergence_on_undercut_bar():
    bar = geometry.arc(365, 57.15, 12.7, depth=9.0, chord=240)
    ref = BeamModel(n_elements=1200).partials(bar, 5)
    f = BeamModel().partials(bar, 5)
    assert np.all(np.abs(cents(f, ref)) < 0.1), cents(f, ref)


def test_mode_shapes_and_nodes_uniform():
    m = BeamModel(shear=False, rotary=False, n_elements=400)
    L = 400.0
    fam = m.bending(geometry.uniform(L, 40, 6), 3)
    n1 = fam.nodes(0)
    assert len(n1) == 2 and n1[0] / L == pytest.approx(0.2242, abs=2e-4)
    assert len(fam.nodes(1)) == 3 and len(fam.nodes(2)) == 4


def test_undercut_raises_partial_ratios():
    bar0 = geometry.uniform(365, 57.15, 12.7)
    bar1 = geometry.arc(365, 57.15, 12.7, depth=8.0, chord=200)
    m = BeamModel()
    f0, f1 = m.partials(bar0), m.partials(bar1)
    assert f1[0] < f0[0]
    assert (f1[1] / f1[0]) > (f0[1] / f0[0])


def test_other_families_sane():
    res = BeamModel().solve(geometry.uniform(365, 57.15, 12.7))
    mat = res.material
    from openvibes.beam import rect_torsion_constant
    J = rect_torsion_constant(np.array(57.15), np.array(12.7))
    Ip = 57.15 * 12.7 * (57.15 ** 2 + 12.7 ** 2) / 12
    ct = np.sqrt(mat.G * J / (mat.rho * Ip))
    assert res.torsion.freqs[0] == pytest.approx(ct / (2 * 365), rel=1e-3)
    assert res.axial.freqs[0] == pytest.approx(np.sqrt(mat.E / mat.rho) / (2 * 365), rel=1e-3)
    assert res.lateral.freqs[0] > res.bending.freqs[0] * 3


def test_fast_path_is_fast():
    m = BeamModel()
    bar = geometry.arc(365, 57.15, 12.7, depth=9.0, chord=240)
    m.partials(bar)
    t = time.perf_counter()
    for _ in range(20):
        m.partials(bar)
    assert (time.perf_counter() - t) / 20 < 0.05  # ~3 ms on an idle core
