"""Things you want to know about a finished design: where its nodes are, which
other modes sit near its partials, and how to fine-tune it by hand."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .beam import BeamModel
from .geometry import Profile
from .targets import cents


def fundamental_nodes(profile: Profile, model: BeamModel) -> np.ndarray:
    """Where the cord holes go: the two nodes of the first bending mode, mm from the left end."""
    return model.bending(profile, 1).nodes(0)


def nearby_modes(tuned: np.ndarray, others: list[tuple[float, str, int]], within_cents: float = 150.0):
    """Non-bending modes within ``within_cents`` of any tuned partial: these can
    beat against or colour the partial when they're excited."""
    out = []
    for f, fam, i in others:
        if fam == "bending":
            continue
        c = cents(f, tuned)
        j = int(np.argmin(np.abs(c)))
        if abs(c[j]) <= within_cents:
            out.append({"family": fam, "index": i, "freq": float(f), "partial": j + 1,
                        "cents_from_partial": float(c[j])})
    return out


@dataclass
class TuningMap:
    x: np.ndarray          # centre of each grinding spot, mm from the left end (left half)
    cents: np.ndarray      # (n_partials, n_spots): change from removing `depth` mm at that spot (both sides)
    hz: np.ndarray
    depth: float
    spot: float

    def advice(self) -> list[str]:
        """Plain-language summary: the best spot to raise or lower each partial."""
        lines = []
        for k in range(self.cents.shape[0]):
            c = self.cents[k]
            lo, hi = int(np.argmin(c)), int(np.argmax(c))
            lines.append(f"partial {k + 1}: lower it most at x={self.x[lo]:.0f} mm ({c[lo]:+.2f} c per {self.depth} mm),"
                         f" raise it most at x={self.x[hi]:.0f} mm ({c[hi]:+.2f} c)")
        return lines


def tuning_map(profile: Profile, model: BeamModel, n_partials: int = 3, spot: float = 10.0,
               depth: float = 0.1) -> TuningMap:
    """Change in each partial from grinding ``depth`` mm off the bottom over a
    ``spot``-wide patch, mirrored on both halves (tuners keep bars symmetric).
    Removing material where a mode bends a lot lowers it (less stiffness);
    removing it where the mode moves a lot but bends little, like the ends,
    raises it (less mass)."""
    base = model.partials(profile, n_partials)
    L = profile.length
    xs = np.arange(spot / 2, L / 2, spot)
    dc = np.zeros((n_partials, len(xs)))
    dh = np.zeros_like(dc)
    for j, xc in enumerate(xs):
        def fn(x, xc=xc):
            x = np.asarray(x, float)
            u = np.minimum(x, L - x)
            w = np.clip(1 - np.abs(u - xc) / (spot / 2), 0, 1)  # triangular, so the patch is smooth-ish
            return profile.thickness_fn(x) - depth * np.minimum(1.0, 2 * w)
        p2 = Profile(L, profile.width, profile.thickness, fn)
        f = model.partials(p2, n_partials)
        dc[:, j] = cents(f, base)
        dh[:, j] = f - base
    return TuningMap(xs, dc, dh, depth, spot)
