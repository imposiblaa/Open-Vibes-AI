"""Bar geometry: a constant width and a thickness profile h(x) along the length.

The top (struck) face is flat; the undercut is cut into the bottom. All the
profile families here are symmetric about the bar's centre, as real bars are.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Sequence

import math

import numpy as np
from scipy.interpolate import PchipInterpolator


@dataclass
class Profile:
    """A bar of length L and width b whose thickness at position x is h(x).

    ``thickness_fn`` takes an array of x in [0, L] and returns thickness (mm).
    ``params`` records how the profile was made, for reports and caching.
    """

    length: float
    width: float
    thickness: float  # stock (maximum) thickness H
    thickness_fn: Callable[[np.ndarray], np.ndarray]
    kind: str = "custom"
    params: dict = field(default_factory=dict)
    breaks: list = field(default_factory=list)  # x where the shape has corners (e.g. where the cut starts)

    def h(self, x) -> np.ndarray:
        x = np.asarray(x, dtype=float)
        return np.clip(self.thickness_fn(x), 0.0, self.thickness)

    def sample(self, n: int = 401) -> tuple[np.ndarray, np.ndarray]:
        x = np.linspace(0.0, self.length, n)
        return x, self.h(x)

    def min_thickness(self, n: int = 2001) -> float:
        return float(self.sample(n)[1].min())

    def volume(self, n: int = 2001) -> float:
        x, h = self.sample(n)
        return float(np.trapezoid(h, x) * self.width)

    def min_concave_radius(self, n: int = 4001) -> float:
        """Smallest radius of curvature where the cut surface is concave (seen
        from below), i.e. where a ball-end mill of that radius must fit.

        The bottom surface is z = H - h(x); a concave pocket is where
        d2z/dx2 < 0, i.e. h'' > 0.
        """
        x, h = self.sample(n)
        dx = x[1] - x[0]
        d1 = np.gradient(h, dx)
        d2 = np.gradient(d1, dx)
        concave = d2 > 1e-9
        if not np.any(concave):
            return float("inf")
        r = (1.0 + d1[concave] ** 2) ** 1.5 / d2[concave]
        return float(r.min())

    def describe(self) -> str:
        p = ", ".join(f"{k}={v:.3g}" if isinstance(v, float) else f"{k}={v}" for k, v in self.params.items())
        return f"{self.kind}(L={self.length:g}, b={self.width:g}, H={self.thickness:g}; {p})"


# ---------------------------------------------------------------------------
# Profile families
# ---------------------------------------------------------------------------

def uniform(length: float, width: float, thickness: float) -> Profile:
    return Profile(length, width, thickness, lambda x: np.full_like(np.asarray(x, float), thickness),
                   kind="uniform")


def arc(length: float, width: float, thickness: float, depth: float, chord: float) -> Profile:
    """A single circular-arc undercut of the given chord length, centred, with
    maximum depth ``depth`` at the centre (remaining thickness H - depth)."""
    chord = min(chord, length)
    if depth <= 0 or chord <= 0:
        return uniform(length, width, thickness)
    R = (chord ** 2 / 4.0 + depth ** 2) / (2.0 * depth)
    c = length / 2.0

    def fn(x):
        u = np.abs(np.asarray(x, float) - c)
        cut = np.where(u < chord / 2.0, np.sqrt(np.maximum(R ** 2 - u ** 2, 0.0)) - (R - depth), 0.0)
        return thickness - cut

    return Profile(length, width, thickness, fn, kind="arc",
                   params={"depth": depth, "chord": chord, "radius": R},
                   breaks=[c - chord / 2.0, c + chord / 2.0])


def flat_fillet(length: float, width: float, thickness: float, flat: float, radius: float,
                floor: float) -> Profile:
    """A flat-bottomed pocket: remaining thickness ``floor`` over a central flat
    of length ``flat``, blended up to full thickness at each end by a circular
    fillet of ``radius`` tangent to the floor (the shape of the original
    OpenVibes S1 cut). If the radius is smaller than the depth, the fillet is a
    quarter circle followed by a vertical wall."""
    depth = thickness - floor
    c = length / 2.0
    if depth <= 0:
        return uniform(length, width, thickness)

    def fn(x):
        u = np.abs(np.asarray(x, float) - c) - flat / 2.0  # distance past the flat's edge
        h = np.full_like(u, thickness)
        on_flat = u <= 0
        h[on_flat] = floor
        # fillet centre sits radius above the floor's surface, at u = 0
        on_arc = (u > 0) & (u < radius)
        rise = radius - np.sqrt(np.maximum(radius ** 2 - u[on_arc] ** 2, 0.0))
        h[on_arc] = np.minimum(floor + rise, thickness)
        return h

    run = math.sqrt(max(radius ** 2 - (radius - depth) ** 2, 0.0)) if depth < radius else radius
    brk = [c - flat / 2 - run, c - flat / 2, c + flat / 2, c + flat / 2 + run]
    return Profile(length, width, thickness, fn, kind="flat_fillet",
                   params={"flat": flat, "radius": radius, "floor": floor},
                   breaks=sorted({round(b, 9) for b in brk if 0 < b < length}))


def spline(length: float, width: float, thickness: float, start: float,
           knots: Sequence[float]) -> Profile:
    """Free-form symmetric undercut: full thickness for ``start`` mm from each
    end, then a shape-preserving (PCHIP) curve through ``knots``: thicknesses at
    evenly spaced points from the cut's start (exclusive) to the centre
    (inclusive). PCHIP never overshoots its points, so the cut stays within the
    stock and is easy to bound."""
    knots = np.asarray(knots, dtype=float)
    c = length / 2.0
    start = float(np.clip(start, 0.0, c * 0.95))
    xs = np.concatenate([[start], start + (c - start) * np.arange(1, len(knots) + 1) / len(knots)])
    hs = np.concatenate([[thickness], np.minimum(knots, thickness)])
    if start > 1e-6:
        # a full-thickness point at the end makes PCHIP's slope zero where the
        # cut begins, so the cut blends in tangentially instead of with a corner
        xs = np.concatenate([[0.0], xs])
        hs = np.concatenate([[thickness], hs])
    # mirror about the centre so the curve has zero slope there
    xm = np.concatenate([xs, 2 * c - xs[-2::-1]])
    hm = np.concatenate([hs, hs[-2::-1]])
    interp = PchipInterpolator(xm, hm)

    def fn(x):
        x = np.asarray(x, float)
        u = np.where(x > c, 2 * c - x, x)
        return np.where(u <= start, thickness, interp(np.clip(x, start, 2 * c - start)))

    return Profile(length, width, thickness, fn, kind="spline",
                   params={"start": start, "knots": [float(k) for k in knots]},
                   breaks=[start, length - start] if start > 0 else [])


def from_samples(length: float, width: float, thickness: float, xs, hs, kind="samples") -> Profile:
    xs = np.asarray(xs, float)
    hs = np.asarray(hs, float)
    return Profile(length, width, thickness, lambda x: np.interp(x, xs, hs), kind=kind,
                   params={"n": len(xs)})
