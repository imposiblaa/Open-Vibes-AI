import numpy as np

from openvibes import BeamModel
from openvibes.optimize import Clearance, tune_1d
from openvibes.targets import BarSpec, cents

F3 = BarSpec("F3", 365, 57.15, 12.7, np.array([175.4078162, 701.631265, 1954.043073]))


def nearest(model, prof, clear):
    return min(np.min(np.abs(cents(f, F3.targets))) for _, _, f in clear.modes(model, prof))


def test_clearance_pushes_watched_modes_away_and_keeps_partials():
    m = BeamModel()
    free = tune_1d(F3, model=m)
    clear = Clearance(220)
    held = tune_1d(F3, model=m, clear=clear)
    assert held.worst_cents < 0.5
    assert nearest(m, held.profile, clear) > nearest(m, free.profile, clear) + 20
