import numpy as np
import pytest

from openvibes import geometry, strike
from openvibes.strike import MALLETS, rigid_contact_time

BAR = geometry.arc(365, 57.15, 12.7, depth=8.5, chord=230)


def test_mallet_presets_have_their_contact_times():
    for m in MALLETS.values():
        assert rigid_contact_time(m.mass_g, m.K(), m.exponent, 1.5) == pytest.approx(m.contact_ms, rel=1e-3)


def test_energy_never_exceeds_the_mallets():
    m = MALLETS["hard"]
    s = strike.simulate(BAR, mallet=m, speed=1.5, damping=strike.Damping(0, 0))
    bar_energy = np.sum(0.5 * (2 * np.pi * s.freqs) ** 2 * s.amplitude ** 2)  # N*mm
    mallet_energy = 0.5 * m.mass_g * 1e-6 * (1.5e3) ** 2
    assert 0 < bar_energy < mallet_energy


def test_centre_strike_silences_antisymmetric_modes():
    s = strike.simulate(BAR, x_strike=BAR.length / 2)
    lv = s.partial_levels(3)
    assert lv[1] < -100 and lv[2] > -40


def test_softer_mallets_are_longer_and_darker():
    soft = strike.simulate(BAR, mallet="soft", x_strike=0.4 * BAR.length)
    hard = strike.simulate(BAR, mallet="hard", x_strike=0.4 * BAR.length)
    assert soft.contact_ms > hard.contact_ms
    assert soft.partial_levels(3)[2] < hard.partial_levels(3)[2] - 10


def test_off_centre_strike_excites_torsion():
    s0 = strike.simulate(BAR, x_strike=0.4 * BAR.length, y_offset=0.0)
    s1 = strike.simulate(BAR, x_strike=0.4 * BAR.length, y_offset=15.0)
    assert "torsion" not in s0.family and "torsion" in s1.family


def test_render_is_audio():
    s = strike.simulate(BAR, x_strike=0.4 * BAR.length)
    a = s.render(0.5, 8000)
    assert a.shape == (4000,) and np.max(np.abs(a)) == pytest.approx(1.0)
