import numpy as np

from openvibes import BeamModel, geometry
from openvibes.feasibility import Reach
from openvibes.resize import fits
from openvibes.tunability import Budget, Tolerances, envelope, error_spread, report

BAR = geometry.spline(365, 57.15, 12.7, 80, [9.5, 8.0, 6.5, 4.5, 5.0, 5.5])


def test_envelope_lowering_is_easier_than_raising_the_fundamental():
    env = envelope(BAR, BeamModel(), 3, Budget())
    assert np.all(env.down > 5) and np.all(env.up > 0)
    assert env.down[0] > env.up[0]
    bigger = envelope(BAR, BeamModel(), 3, Budget(max_grind_mm=1.2, max_trim_mm=4.0))
    assert np.all(bigger.down >= env.down - 1e-6)


def test_cnc_reference_on_playing_surface_shrinks_the_error():
    m = BeamModel()
    a = error_spread(BAR, m, 3, Tolerances(reference="cut-face"), 80)
    b = error_spread(BAR, m, 3, Tolerances(reference="top"), 80)
    assert b.std[0] < 0.75 * a.std[0]


def test_report_and_resize_fit():
    r = report(BAR, BeamModel(), 3, samples=40)
    assert 0 <= r.fixable_fraction <= 1 and len(r.bias) == 3
    ok = Reach("X", 4.0, 5.0, 6.0, 9.0, 8.0)
    assert fits(ok, 0.03) and not fits(Reach("X", 4.0, 4.05, 6.0, 9.0, 8.0), 0.03)
    assert not fits(Reach("X", 4.0, 5.0, 6.0, 8.1, 8.0), 0.03)
