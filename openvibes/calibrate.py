"""Calibrate the material from a tap test of an uncut blank.

Every frequency of a bar of fixed shape scales exactly with sqrt(E / rho) (the
shear modulus follows E at fixed Poisson's ratio), so one measured frequency of
a plain rectangular blank pins down the effective stiffness of *your* stock.
Weigh the blank too and the density comes for free.

How to measure: hang the blank on two loops of string at about 22% of its
length from each end, tap it at the centre with something hard, and read the
lowest strong peak in a phone spectrum app (or record it and use
``openvibes calibrate --wav``)."""

from __future__ import annotations

import numpy as np

from . import geometry
from .beam import BeamModel
from .materials import Material, get_material


def from_tap(length, width, thickness, measured_hz, material="6061-T6", mass_g=None, partial=1) -> Material:
    base = get_material(material)
    if mass_g:
        rho = mass_g * 1e-6 / (length * width * thickness)  # t/mm^3
        base = base.scaled(rho=rho)
    f_model = BeamModel(base).partials(geometry.uniform(length, width, thickness), partial)[partial - 1]
    E = base.E * (measured_hz / f_model) ** 2
    return Material(f"{base.name} (calibrated)", E=E, nu=base.nu, rho=base.rho)


def peaks_from_wav(path, n=6, fmin=50.0):
    """Strongest spectral peaks of a recording (Hz, dB), for reading tap tests."""
    from scipy.io import wavfile
    from scipy.signal import find_peaks

    rate, data = wavfile.read(path)
    data = data.astype(float)
    if data.ndim > 1:
        data = data.mean(axis=1)
    i0 = int(np.argmax(np.abs(data)))
    seg = data[i0:i0 + min(len(data) - i0, rate * 4)]
    seg = seg * np.hanning(len(seg))
    spec = np.abs(np.fft.rfft(seg, 8 * len(seg)))
    fr = np.fft.rfftfreq(8 * len(seg), 1 / rate)
    db = 20 * np.log10(spec / spec.max() + 1e-12)
    ok = fr > fmin
    pk, _ = find_peaks(db * ok, prominence=10)
    pk = pk[np.argsort(db[pk])[::-1][:n]]
    return sorted((float(fr[p]), float(db[p])) for p in pk)
