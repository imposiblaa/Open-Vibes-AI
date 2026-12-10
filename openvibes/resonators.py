"""Resonator tubes: the closed-bottom tubes hanging under each bar, which boost
its fundamental.

A tube closed at one end resonates when its effective length is a quarter
wavelength: f = c / (4 (L + d)), where d is the end correction at the open
end (about 0.61 radii for a plain open pipe; the bar sitting just above the
mouth makes it a little longer, which is why builders cut tubes slightly long
and tune them with a sliding plug). The next resonance is at 3f, so a
quarter-wave tube helps only the fundamental of a 1 : 4 : 10 bar.

c depends on air temperature: c = 331.3 + 0.606 T(°C) m/s, so a resonator cut
in a cold shop sounds sharp in a warm hall (about 3 cents per °C)."""

from __future__ import annotations

from dataclasses import dataclass


def speed_of_sound(temp_c: float = 21.0) -> float:
    return 331.3 + 0.606 * temp_c  # m/s


@dataclass
class Tube:
    note: str
    freq: float
    inner_diameter_mm: float
    length_mm: float          # physical length from the closed bottom to the mouth
    end_correction_mm: float


def tube_for(note: str, freq: float, inner_diameter_mm: float, temp_c: float = 21.0,
             end_correction: float = 0.61) -> Tube:
    c = speed_of_sound(temp_c) * 1000.0  # mm/s
    r = inner_diameter_mm / 2.0
    d = end_correction * r
    return Tube(note, freq, inner_diameter_mm, c / (4.0 * freq) - d, d)


def cents_per_degree(temp_c: float = 21.0) -> float:
    """How far a tube's pitch moves per °C of air temperature."""
    import math
    return 1200 * math.log2(speed_of_sound(temp_c + 1) / speed_of_sound(temp_c))
