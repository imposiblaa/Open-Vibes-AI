"""When a bar can't reach its targets, how should its blank change?

What a bar can reach depends on its proportions: how long it is against how
thick. For the upper bars of a set, a slightly shorter bar (or thicker stock)
widens the reachable range of the second and third partials; the fundamental
is then still hit by cutting deeper. ``suggest`` searches lengths around the
current one for each candidate stock thickness and returns the smallest change
that brings every target inside the reachable range, with a margin for the
1D-to-3D difference."""

from __future__ import annotations

import multiprocessing as mp
import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass

import numpy as np

from .feasibility import reach
from .targets import BarSpec


@dataclass
class ResizeOption:
    note: str
    length: float
    thickness: float
    change_pct: float      # length change, %
    reachable: bool
    r2_max: float
    r3_range: tuple[float, float]


def fits(r, margin: float) -> bool:
    if not np.isfinite(r.r2_max) or r.ratio2 > r.r2_max * (1 - margin):
        return False
    if r.r3_target is None:
        return True
    lo, hi = r.r3_min, r.r3_max
    return np.isfinite(lo) and np.isfinite(hi) and lo * (1 + margin) <= r.r3_target <= hi * (1 - margin)


def _try(args):
    bar, L, H, material, family, mach, kw = args
    b = BarSpec(bar.note, L, bar.width, H, bar.targets, bar.weights)
    return L, H, reach(b, material, family, mach, kw)


def suggest(bar: BarSpec, material, family, mach, family_kw=None, thicknesses=None,
            steps=(0, -3, 3, -6, 6, -9, -12, -15, -18, -21, -25), margin: float = 0.03,
            jobs=None) -> list[ResizeOption]:
    """Closest reachable blank for each stock thickness (length steps in %)."""
    thicknesses = thicknesses or sorted({bar.thickness, 15.875, 19.05})
    for var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[var] = "1"
    # search outward from the current length, one ring of steps at a time, and stop
    # each thickness at its first reachable length
    rings = [[0], [-3, 3], [-6, 6], [-9], [-12], [-15], [-18], [-21], [-25]]
    found: dict = {}
    first: dict = {}
    with ProcessPoolExecutor(jobs or os.cpu_count(), mp_context=mp.get_context("spawn")) as ex:
        for ring in rings:
            todo = [H for H in thicknesses if H not in found]
            if not todo:
                break
            args = [(bar, bar.length * (1 + st / 100.0), H, material, family, mach, family_kw)
                    for H in todo for st in ring]
            for L, H, r in ex.map(_try, args):
                first.setdefault(H, r)
                if fits(r, margin) and (H not in found or abs(L - bar.length) < abs(found[H][0] - bar.length)):
                    found[H] = (L, r)
    out = []
    for H in thicknesses:
        if H in found:
            L, r = found[H]
            out.append(ResizeOption(bar.note, L, H, 100 * (L / bar.length - 1), True, r.r2_max, (r.r3_min, r.r3_max)))
        else:
            r = first[H]
            out.append(ResizeOption(bar.note, bar.length, H, 0.0, False, r.r2_max, (r.r3_min, r.r3_max)))
    return out
