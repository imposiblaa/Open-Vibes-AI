"""Find an undercut that puts a bar's partials on target.

Two stages:

1. ``tune_1d``: weighted least squares on the fast 1D beam model. Residuals are
   the partials' errors in cents (divided by a tolerance), plus a small
   smoothness term for free-form profiles and a penalty if the cut gets
   sharper than the cutter can make. scipy's trust-region-reflective solver
   handles the bounds (minimum thickness, where the cut may start), and several
   starting shapes guard against local minima.

2. ``tune``: output space mapping against the 3D model. The 3D answer for the
   1D-optimal bar differs by a few to a few tens of cents (the bar is wide
   enough to act partly like a plate). Each round, the 1D targets are shifted by
   the 3D/1D ratio and the 1D problem is solved again; it converges to the 3D
   targets in two or three 3D solves.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import least_squares
from scipy.stats import qmc

from . import geometry
from .beam import BeamModel
from .targets import BarSpec, cents


@dataclass
class Machining:
    min_thickness: float = 2.0       # thinnest the bar may get, mm
    tool_radius: float = 3.175       # ball-end mill radius (1/4" ball): smallest concave radius
    end_margin: float = 5.0          # leave at least this much full thickness at each end, mm
    max_start_fraction: float = 0.4  # the cut may start no further in than this fraction of L


# ---------------------------------------------------------------------------
# parameterisations: map a vector in [0,1]^n to a Profile
# ---------------------------------------------------------------------------

class Family:
    name = "base"
    n: int

    def __init__(self, bar: BarSpec, mach: Machining):
        self.bar, self.mach = bar, mach

    def build(self, u: np.ndarray) -> geometry.Profile:
        raise NotImplementedError

    def starts(self, k: int, seed: int = 0) -> np.ndarray:
        s = qmc.Sobol(self.n, seed=seed).random_base2(max(1, math.ceil(math.log2(max(k, 2)))))
        return np.vstack([self.default_start(), s])[:k]

    def default_start(self) -> np.ndarray:
        return np.full(self.n, 0.5)

    def regularisation(self, u: np.ndarray) -> np.ndarray:
        return np.zeros(0)


class SplineFamily(Family):
    """Where the cut starts, plus thickness at ``knots`` evenly spaced points
    from there to the centre."""

    name = "spline"

    def __init__(self, bar, mach, knots: int = 6, smooth: float = 0.3):
        super().__init__(bar, mach)
        self.knots = knots
        self.n = knots + 1
        self.smooth = smooth

    def _decode(self, u):
        b, m = self.bar, self.mach
        start = m.end_margin + u[0] * (m.max_start_fraction * b.length - m.end_margin)
        hs = m.min_thickness + u[1:] * (b.thickness - m.min_thickness)
        return start, hs

    def build(self, u):
        start, hs = self._decode(np.clip(np.nan_to_num(u, nan=0.5), 0.0, 1.0))
        return geometry.spline(self.bar.length, self.bar.width, self.bar.thickness, start, hs)

    def default_start(self):
        # a typical deep central undercut: start ~ 0.2 L, thin in the middle
        u = np.empty(self.n)
        u[0] = 0.45
        u[1:] = np.linspace(0.6, 0.15, self.knots)
        return u

    def regularisation(self, u):
        # penalise wiggles: second differences of the knot thicknesses (in [0,1] units)
        k = np.concatenate([[1.0], u[1:]])
        return self.smooth * np.diff(k, 2)


class FlatFilletFamily(Family):
    """The original OpenVibes S1 cut: central flat at a floor thickness, with
    circular fillets up to full thickness. Three numbers for three partials."""

    name = "flat_fillet"
    n = 3

    def _decode(self, u):
        b, m = self.bar, self.mach
        floor = m.min_thickness + u[2] * (b.thickness - m.min_thickness)
        depth = b.thickness - floor
        rmin = max(m.tool_radius, 1.0)
        radius = rmin + u[1] * (0.45 * b.length - rmin)
        run = math.sqrt(max(radius ** 2 - max(radius - depth, 0.0) ** 2, 0.0)) if depth < radius else radius
        max_flat = max(b.length - 2 * (m.end_margin + run), 0.0)
        flat = u[0] * max_flat
        return flat, radius, floor

    def build(self, u):
        flat, radius, floor = self._decode(np.clip(np.nan_to_num(u, nan=0.5), 0.0, 1.0))
        return geometry.flat_fillet(self.bar.length, self.bar.width, self.bar.thickness, flat, radius, floor)

    def default_start(self):
        return np.array([0.4, 0.2, 0.3])


class ArcFamily(Family):
    """A single circular arc (depth and chord): only two numbers, so it can
    place two partials exactly; useful as a baseline."""

    name = "arc"
    n = 2

    def build(self, u):
        u = np.clip(np.nan_to_num(u, nan=0.5), 0.0, 1.0)
        b, m = self.bar, self.mach
        depth = u[0] * (b.thickness - m.min_thickness)
        chord = 0.2 * b.length + u[1] * (b.length - 2 * m.end_margin - 0.2 * b.length)
        return geometry.arc(b.length, b.width, b.thickness, depth, chord)

    def default_start(self):
        return np.array([0.7, 0.6])


FAMILIES = {"spline": SplineFamily, "flat_fillet": FlatFilletFamily, "arc": ArcFamily}


# ---------------------------------------------------------------------------
# results
# ---------------------------------------------------------------------------

@dataclass
class TuneResult:
    bar: BarSpec
    profile: geometry.Profile
    u: np.ndarray
    freqs_1d: np.ndarray
    errors_cents: np.ndarray          # against the bar's targets, of the model used last
    model: str = "1d"                 # "1d" or "3d"
    freqs_3d: np.ndarray | None = None
    history: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    seconds: float = 0.0

    @property
    def worst_cents(self) -> float:
        return float(np.max(np.abs(self.errors_cents)))

    def summary(self) -> str:
        f = self.freqs_3d if self.freqs_3d is not None else self.freqs_1d
        parts = "  ".join(f"{fi:8.2f} Hz ({e:+5.2f}c)" for fi, e in zip(f, self.errors_cents))
        return f"{self.bar.note:>4} [{self.model}] {parts}  min h {self.profile.min_thickness():.2f} mm"


# ---------------------------------------------------------------------------
# stage 1: 1D least squares
# ---------------------------------------------------------------------------

@dataclass
class Clearance:
    """Keep twisting and side-to-side modes at least ``cents`` away from every
    tuned partial. Those modes aren't tuned, so one sitting near a partial adds an
    out-of-tune tone or a beat when the bar is struck off-centre.

    ``corr`` holds per-mode correction ratios (3D / 1D) for each family, filled in
    by space mapping: the 1D torsion model alone is ~10% off on undercut bars."""

    cents: float = 0.0
    n_torsion: int = 3
    n_lateral: int = 2
    corr: dict = field(default_factory=dict)
    weight: float = 0.1   # per cent of shortfall, against 1 per tol-cent of partial error

    def modes(self, model, prof):
        out = []
        for fam, n, fn in (("torsion", self.n_torsion, lambda: model.torsion(prof, self.n_torsion).freqs),
                           ("lateral", self.n_lateral, lambda: model.bending(prof, self.n_lateral, lateral=True).freqs)):
            if n:
                f = fn()
                c = np.ones(len(f))
                k = np.asarray(self.corr.get(fam, []), float)[: len(f)]
                c[: len(k)] = k
                out += [(fam, i, float(fi)) for i, fi in enumerate(f * c)]
        return out

    def shortfall(self, model, prof, partials) -> np.ndarray:
        """Cents by which each watched mode is too close to its nearest partial (0 if clear)."""
        res = []
        for _, _, f in self.modes(model, prof):
            d = np.min(np.abs(cents(f, partials)))
            res.append(max(0.0, self.cents - d))
        return np.array(res)


def _residuals(u, fam, model, targets, weights, tol, mach, clear=None, real_targets=None, anchor=None):
    prof = fam.build(u)
    n_clear = (clear.n_torsion + clear.n_lateral) if (clear and clear.cents > 0) else 0
    try:
        f = model.partials(prof, len(targets))
    except Exception:
        return np.full(len(targets) + fam.n + 2 + n_clear, 1e3)
    r = weights * cents(f, targets) / tol
    reg = fam.regularisation(u)
    if anchor is not None:
        # stay close to the previous space-mapping round's shape: the 1D problem has
        # more knobs than targets, and a different 1D solution would have a
        # different 1D-to-3D error, undoing the correction just learned
        reg = np.concatenate([reg, 2.0 * (u - anchor)])
    extra = []
    if n_clear:
        sf = clear.shortfall(model, prof, targets if real_targets is None else real_targets)
        extra = list(clear.weight * sf) + [0.0] * (n_clear - len(sf))
    # machinability: concave radius below the cutter's is penalised smoothly
    rad = prof.min_concave_radius(1201)
    pen = 0.0 if not np.isfinite(rad) or rad >= mach.tool_radius else 30.0 * (mach.tool_radius / rad - 1.0)
    return np.concatenate([r, reg, extra, [pen]])


def _clear_stage(u0, fam, model, tgt, real_targets, mach, clear, tol_cents):
    """Second stage: with the partials held on target (equality constraints),
    move the watched modes as far as the remaining freedom allows. Tuning never
    gets worse; if no room exists, the tuned shape comes back unchanged."""
    from scipy.optimize import minimize

    def short(u):
        return clear.shortfall(model, fam.build(u), real_targets)

    s0 = short(u0)
    if not np.any(s0 > 0):
        return u0
    cons = [{"type": "ineq", "fun": lambda u, k=k: tol_cents - abs(cents(model.partials(fam.build(u), len(tgt))[k], tgt[k]))}
            for k in range(len(tgt))]
    cons.append({"type": "ineq", "fun": lambda u: (fam.build(u).min_concave_radius(1201) - mach.tool_radius) / mach.tool_radius})
    reg = lambda u: float(np.sum(fam.regularisation(u) ** 2))
    sol = minimize(lambda u: float(np.sum(short(u) ** 2)) / clear.cents ** 2 + reg(u), u0, method="SLSQP",
                   bounds=[(0, 1)] * fam.n, constraints=cons, options={"maxiter": 150, "ftol": 1e-8, "eps": 1e-4})
    u = np.clip(sol.x, 0, 1)
    ok = all(c["fun"](u) >= -1e-6 for c in cons)
    return u if ok and np.sum(short(u) ** 2) < np.sum(s0 ** 2) else u0


def tune_1d(bar: BarSpec, material="6061-T6", family: str = "spline", machining: Machining | None = None,
            model: BeamModel | None = None, targets: np.ndarray | None = None, tol_cents: float = 1.0,
            starts: int = 6, seed: int = 0, family_kw: dict | None = None, warm: np.ndarray | None = None,
            clear: Clearance | None = None) -> TuneResult:
    import time

    t0 = time.perf_counter()
    mach = machining or Machining()
    model = model or BeamModel(material)
    fam = FAMILIES[family](bar, mach, **(family_kw or {}))
    tgt = bar.targets if targets is None else np.asarray(targets, float)
    w = bar.w()
    w = w / w.max()
    # a warm start (the previous space-mapping round) is nearly right and is also
    # the anchor: no other starts, which could land on a different family of shapes
    x0s = [warm] if warm is not None else list(fam.starts(starts, seed))
    best, good = None, 0
    n_t = len(tgt)
    for x0 in x0s:
        sol = least_squares(_residuals, np.clip(x0, 1e-3, 1 - 1e-3), bounds=(0.0, 1.0), method="trf",
                            args=(fam, model, tgt, w, tol_cents, mach, None, None, warm), x_scale=1.0, diff_step=1e-4,
                            xtol=1e-8, ftol=1e-8, max_nfev=60)
        if best is None or sol.cost < best.cost:
            best = sol
        if np.max(np.abs(sol.fun[:n_t])) < 0.05 and sol.fun[-1] == 0:
            good += 1
            # a warm start that works is enough; otherwise compare two good shapes
            if warm is not None or good >= 2:
                break
    u_best = best.x
    if clear is not None and clear.cents > 0:
        # hold the partials at least as tightly as stage 1 achieved them
        u_best = _clear_stage(u_best, fam, model, tgt, bar.targets, mach, clear, min(tol_cents, 0.25))
    prof = fam.build(u_best)
    f = model.partials(prof, len(tgt))
    res = TuneResult(bar, prof, u_best, f, cents(f, bar.targets), "1d", seconds=time.perf_counter() - t0)
    res.extra_family = fam
    return res


# ---------------------------------------------------------------------------
# stage 2: space mapping against 3D
# ---------------------------------------------------------------------------

def tune(bar: BarSpec, material="6061-T6", family: str = "spline", machining: Machining | None = None,
         tol_cents: float = 1.0, max_rounds: int = 8, use_3d: bool = True, mesh=None, starts: int = 6,
         family_kw: dict | None = None, log=print, clear_cents: float = 0.0) -> TuneResult:
    import time

    from . import fem3d

    t0 = time.perf_counter()
    model = BeamModel(material)
    clear = Clearance(clear_cents) if clear_cents > 0 else None
    res = tune_1d(bar, material, family, machining, model, tol_cents=tol_cents / 4, starts=starts,
                  family_kw=family_kw, clear=clear)
    if log:
        log(f"  1D: {res.summary()}")
    if not use_3d:
        return res
    n = len(bar.targets)
    w = bar.w() / bar.w().max()
    shifted = bar.targets.copy()
    best, best_score, history = None, np.inf, []
    prev = None
    for rnd in range(max_rounds):
        r3 = fem3d.solve(res.profile, material, n_modes=max(10, 3 * n + 4), settings=mesh)
        f3 = r3.partials(n)
        err = cents(f3, bar.targets)
        history.append({"round": rnd, "f1d": res.freqs_1d.tolist(), "f3d": f3.tolist(),
                        "err3d": err.tolist(), "seconds_3d": r3.seconds})
        res.freqs_3d, res.errors_cents, res.model, res.fem3d = f3, err, "3d", r3
        score = float(np.sqrt(np.sum((w * err) ** 2)))
        if log:
            log(f"  3D round {rnd}: {res.summary()}  ({r3.seconds:.1f}s)")
        improved = score < best_score - 0.05
        if score < best_score:
            best, best_score = res, score
        near3 = []
        if clear:
            for m in r3.modes:
                if m.family in ("torsion", "lateral") and m.index < (clear.n_torsion if m.family == "torsion" else clear.n_lateral):
                    d = float(np.min(np.abs(cents(m.freq, bar.targets))))
                    if d < clear.cents - 1:
                        near3.append((m.family, m.index, m.freq, d))
            history[-1]["too_close_3d"] = near3
            if log and near3:
                log("           still too close: " + ", ".join(f"{a} {b + 1} at {c:.0f} Hz ({d:.0f} c)" for a, b, c, d in near3))
        if np.max(np.abs(err) * (w > 0)) <= tol_cents and not near3:
            break
        if rnd > 0 and not improved and not near3:
            break  # space mapping has stalled: the targets are out of reach, keep the best round
        # aim the 1D model so the 3D result lands on target: shift its targets by
        # the 3D error (a fixed-point step). On short thick bars the 3D/1D ratio
        # moves with the design, so the error only shrinks by a steady factor q
        # each round; when that's what's happening, jump ahead by 1/(1-q)
        # (Aitken-style acceleration), per partial and capped.
        e_now = np.log(bar.targets) - np.log(f3)
        gain = np.ones_like(e_now)
        if prev is not None:
            q = np.where(np.abs(prev) > 1e-6, e_now / np.where(np.abs(prev) > 1e-6, prev, 1.0), 0.0)
            steady = (q > 0.1) & (q < 0.85)
            gain = np.where(steady, 1.0 / (1.0 - q), 1.0)
            gain = np.minimum(gain, 4.0)
        prev = e_now
        shifted = shifted * np.exp(gain * e_now)
        if clear:
            # same idea for the watched modes: learn how far 1D is from 3D for each
            for famname, n_ in (("torsion", clear.n_torsion), ("lateral", clear.n_lateral)):
                f3o = [m.freq for m in r3.family(famname)][:n_]
                f1o = (model.torsion(res.profile, n_).freqs if famname == "torsion"
                       else model.bending(res.profile, n_, lateral=True).freqs)[: len(f3o)]
                clear.corr[famname] = list(np.asarray(f3o) / f1o)
        res = tune_1d(bar, material, family, machining, model, targets=shifted, tol_cents=tol_cents / 4,
                      starts=starts, family_kw=family_kw, warm=res.u, clear=clear)
    res = best
    res.history = history
    if np.max(np.abs(res.errors_cents) * (w > 0)) > max(5 * tol_cents, 3.0):
        res.warnings.append("targets not reachable with this cut family and machining limits: "
                            "best compromise returned (see `openvibes feasibility`)")
    res.seconds = time.perf_counter() - t0
    return res
