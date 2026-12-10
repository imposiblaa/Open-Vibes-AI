"""Pick each bar's width so its untuned modes stay clear of its partials.

Width barely changes the tuned partials (the undercut adjusts for it) but moves
the side-to-side mode almost in proportion, and the twisting modes too. A bar
whose side-to-side mode lands on a partial beats or rings with an out-of-tune
tone when struck, and the undercut can't move it much: the width can. Here
every bar is tuned (1D + 3D) at each candidate stock width, and the width that
keeps those modes furthest from the partials, while still tuning, is suggested."""

from __future__ import annotations

import multiprocessing as mp
import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass

import numpy as np

from .optimize import tune
from .targets import BarSpec, cents


@dataclass
class WidthTrial:
    note: str
    width: float
    worst_cents: float
    clearance: float          # cents from the nearest untuned mode to the nearest partial
    nearest: str              # which mode and partial that was


def _trial(args):
    bar, width, material, family, mach, kw = args
    b = BarSpec(bar.note, bar.length, width, bar.thickness, bar.targets, bar.weights)
    r = tune(b, material, family, mach, 1.0, family_kw=kw, log=None)
    best = (np.inf, "")
    for m in r.fem3d.modes:
        if m.family in ("torsion", "lateral") and m.freq < 1.3 * b.targets[-1]:
            c = cents(m.freq, r.freqs_3d)
            k = int(np.argmin(np.abs(c)))
            if abs(c[k]) < best[0]:
                best = (abs(float(c[k])), f"{m.family} {m.index + 1} {c[k]:+.0f} c from partial {k + 1}")
    return WidthTrial(bar.note, width, r.worst_cents, best[0], best[1])


def survey(project, widths_mm, notes=None, jobs=None) -> list[WidthTrial]:
    for var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[var] = "1"
    bars = [project.bar(n) for n in notes] if notes else project.bars
    args = [(b, w, project.material, project.family, project.machining, project.family_kw)
            for b in bars for w in widths_mm]
    with ProcessPoolExecutor(jobs or os.cpu_count(), mp_context=mp.get_context("spawn")) as ex:
        return list(ex.map(_trial, args))


def best_per_bar(trials: list[WidthTrial], slack_cents: float = 2.0) -> dict[str, WidthTrial]:
    """Most clearance among the widths that tune nearly as well as the best one
    (within ``slack_cents`` of its worst-partial error): tuning first, then clearance."""
    out = {}
    for note in dict.fromkeys(t.note for t in trials):
        ts = [t for t in trials if t.note == note]
        floor = min(t.worst_cents for t in ts)
        ok = [t for t in ts if t.worst_cents <= max(floor + slack_cents, 1.0)]
        out[note] = max(ok, key=lambda t: t.clearance)
    return out
