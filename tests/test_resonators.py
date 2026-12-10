import pytest

from openvibes import resonators as rz


def test_quarter_wave_tube():
    t = rz.tube_for("A4", 440.0, 40.0, temp_c=20.0, end_correction=0.61)
    c = 331.3 + 0.606 * 20
    assert t.length_mm + t.end_correction_mm == pytest.approx(c * 1000 / (4 * 440))
    assert t.end_correction_mm == pytest.approx(12.2)
    assert 2.5 < rz.cents_per_degree(20) < 3.5
