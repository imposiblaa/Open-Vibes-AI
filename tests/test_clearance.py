import numpy as np

from openvibes import BeamModel
from openvibes.optimize import Clearance, tune_1d
from openvibes.targets import BarSpec

F3 = BarSpec("F3", 365, 57.15, 12.7, np.array([175.4078162, 701.631265, 1954.043073]))


def test_clearance_stage_clears_modes_without_detuning():
    m = BeamModel()
    free = tune_1d(F3, model=m)
    clear = Clearance(220)
    before = clear.shortfall(m, free.profile, F3.targets)
    assert before.sum() > 10          # the freely tuned F3 has a twisting mode within 220 cents
    held = tune_1d(F3, model=m, clear=clear)
    after = clear.shortfall(m, held.profile, F3.targets)
    assert after.sum() < 0.5 * before.sum()
    assert held.worst_cents <= 0.3    # tuning is a hard constraint: never traded away


def test_no_clearance_needed_returns_the_tuned_shape():
    m = BeamModel()
    a = tune_1d(F3, model=m)
    b = tune_1d(F3, model=m, clear=Clearance(50))
    assert np.allclose(a.u, b.u)
