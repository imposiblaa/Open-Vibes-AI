"""How far can a finished bar be corrected by hand, and how far off will it be?

Tuning after machining only removes material: grinding the underside (which
mostly lowers partials, and lowers different partials depending on where) and
trimming the ends (which raises everything). So each bar has a *tuning
envelope*: for each partial, how many cents it can be moved down and up while
the others are held, within a grinding budget.

Machining and material errors then decide whether the bar will land inside that
envelope. ``error_spread`` simulates them (Monte Carlo on the fast model): stock
thickness and length tolerances, a smooth error in the cut depth, and the
spread of stiffness and density between batches of aluminium.

``cnc_bias`` puts the two together: aim the CNC slightly off target so that the
expected errors sit in the middle of the tuning envelope. In practice that means
aiming a little sharp, because lowering by grinding is easy and raising (trimming
the ends) is limited."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import linprog

from . import analysis
from .beam import BeamModel
from .geometry import Profile
from .measure import trim_sensitivity
from .targets import cents


@dataclass
class Budget:
    max_grind_mm: float = 0.6      # deepest grind at any one spot
    max_trim_mm: float = 2.0       # most you'd trim off each end
    hold_cents: float = 1.0        # how still the other partials must stay


@dataclass
class Envelope:
    down: np.ndarray   # cents each partial can be lowered (others held), >= 0
    up: np.ndarray     # cents each partial can be raised (others held), >= 0
    budget: Budget

    def text(self) -> list[str]:
        return [f"partial {k + 1}: -{d:.0f} / +{u:.0f} c" for k, (d, u) in enumerate(zip(self.down, self.up))]


def _knobs(profile: Profile, model: BeamModel, n: int, spot: float = 10.0):
    """Columns: cents per mm for each grind spot, then for trimming each end."""
    tm = analysis.tuning_map(profile, model, n, spot=spot, depth=0.1)
    M = tm.cents * 10.0                       # cents per mm of grind depth
    t = trim_sensitivity(profile, model, n)   # cents per mm trimmed from each end
    return np.column_stack([M, t]), tm.x


def envelope(profile: Profile, model: BeamModel, n: int = 3, budget: Budget | None = None) -> Envelope:
    """Linear programme per partial and direction: push partial k as far as
    possible with every other partial held within ``hold_cents``."""
    b = budget or Budget()
    A, _ = _knobs(profile, model, n)
    nv = A.shape[1]
    bounds = [(0, b.max_grind_mm)] * (nv - 1) + [(0, b.max_trim_mm)]
    down, up = np.zeros(n), np.zeros(n)
    for k in range(n):
        others = [j for j in range(n) if j != k]
        A_ub = np.vstack([A[others], -A[others]]) if others else None
        b_ub = np.full(2 * len(others), b.hold_cents) if others else None
        for sign, out in ((+1, up), (-1, down)):
            res = linprog(-sign * A[k], A_ub=A_ub, b_ub=b_ub, bounds=bounds, method="highs")
            out[k] = max(0.0, sign * float(A[k] @ res.x)) if res.success else 0.0
    return Envelope(down, up, b)


@dataclass
class Tolerances:
    thickness_mm: float = 0.05     # stock thickness (1 sigma) after planing
    length_mm: float = 0.15
    width_mm: float = 0.05
    cut_depth_mm: float = 0.03     # smooth error in the machined undercut (1 sigma)
    stiffness_pct: float = 1.0     # E batch to batch (1 sigma); 0 if you tap-test your stock
    density_pct: float = 0.3
    # how the CNC is zeroed: "cut-face" cuts a fixed depth into the stock, so any
    # stock-thickness error ends up in the thin centre; "top" zeroes on the playing
    # surface (bar clamped face down) and cuts to a remaining thickness, so stock
    # error only shows at the uncut ends. Probe the stock and use "top" if you can.
    reference: str = "cut-face"


@dataclass
class Spread:
    mean: np.ndarray
    std: np.ndarray
    p05: np.ndarray
    p95: np.ndarray
    samples: np.ndarray = field(repr=False, default=None)   # (n_samples, n_partials), cents
    tolerances: Tolerances = None

    def text(self) -> list[str]:
        return [f"partial {k + 1}: {m:+.1f} ± {s:.1f} c (90% in [{a:+.0f}, {b:+.0f}])"
                for k, (m, s, a, b) in enumerate(zip(self.mean, self.std, self.p05, self.p95))]


def error_spread(profile: Profile, model: BeamModel, n: int = 3, tol: Tolerances | None = None,
                 samples: int = 200, seed: int = 0) -> Spread:
    """Monte Carlo: how far off the partials of a machined bar are likely to be,
    in cents, relative to the design (1D model; the 3D correction is the same
    for every sample and cancels out)."""
    tol = tol or Tolerances()
    rng = np.random.default_rng(seed)
    base = model.partials(profile, n)
    L0, b0, H0 = profile.length, profile.width, profile.thickness
    xk = np.linspace(0, 1, 7)
    out = np.zeros((samples, n))
    for s in range(samples):
        dH = rng.normal(0, tol.thickness_mm)
        dL = rng.normal(0, tol.length_mm)
        db = rng.normal(0, tol.width_mm)
        bump = rng.normal(0, tol.cut_depth_mm, len(xk))       # smooth cut-depth error along the bar
        bump = 0.5 * (bump + bump[::-1])                       # machines cut symmetric errors mostly
        L = L0 + dL

        def fn(x, L=L, dH=dH, bump=bump):
            x = np.asarray(x, float)
            x0 = x * (L0 / L)                                  # stretch the design onto the new length
            h0 = profile.thickness_fn(x0)
            cut = (H0 - h0) > 1e-6                             # depth error only where it was cut
            h = h0 + (np.where(cut, 0.0, dH) if tol.reference == "top" else dH)
            return h - np.where(cut, np.interp(x0 / L0, xk, bump), 0.0)

        p = Profile(L, b0 + db, H0 + dH, fn)
        mat = model.material.scaled(E=model.material.E * (1 + rng.normal(0, tol.stiffness_pct / 100)),
                                    rho=model.material.rho * (1 + rng.normal(0, tol.density_pct / 100)))
        m = BeamModel(mat, n_elements=model.n_elements)
        out[s] = cents(m.partials(p, n), base)
    return Spread(out.mean(0), out.std(0), np.percentile(out, 5, 0), np.percentile(out, 95, 0), out, tol)


@dataclass
class TunabilityReport:
    envelope: Envelope
    spread: Spread
    bias: np.ndarray            # cents to aim the CNC sharp (+) or flat (-), per partial
    fixable_fraction: float     # share of simulated bars a grind plan within budget fully corrects
    fixable_with_bias: float

    def text(self) -> str:
        lines = ["tuning envelope (others held):"] + ["  " + t for t in self.envelope.text()]
        lines += ["expected error off the CNC:"] + ["  " + t for t in self.spread.text()]
        lines.append("aim the CNC: " + ", ".join(f"partial {k + 1} {b:+.0f} c" for k, b in enumerate(self.bias)))
        lines.append(f"bars fixable by hand within budget: {100 * self.fixable_fraction:.0f}% as designed, "
                     f"{100 * self.fixable_with_bias:.0f}% with that aim")
        return "\n".join(lines)


def _fixable(A, errs, budget: Budget, tol_cents: float = 2.0) -> float:
    """Share of error vectors (cents, + = sharp) a removal plan within budget can bring within tol."""
    nv = A.shape[1]
    bounds = [(0, budget.max_grind_mm)] * (nv - 1) + [(0, budget.max_trim_mm)]
    ok = 0
    for e in errs:
        # need A d = -e (within tol): feasibility LP
        A_ub = np.vstack([A, -A])
        b_ub = np.concatenate([-e + tol_cents, e + tol_cents])
        res = linprog(np.ones(nv), A_ub=A_ub, b_ub=b_ub, bounds=bounds, method="highs")
        ok += bool(res.success)
    return ok / max(len(errs), 1)


def report(profile: Profile, model: BeamModel, n: int = 3, budget: Budget | None = None,
           tol: Tolerances | None = None, samples: int = 120) -> TunabilityReport:
    budget = budget or Budget()
    env = envelope(profile, model, n, budget)
    spr = error_spread(profile, model, n, tol, samples)
    A, _ = _knobs(profile, model, n)
    # aim so the error cloud sits in the middle of what removal can correct:
    # corrections available are [-down, +up]; errors e need -e in that range
    bias = (env.down - env.up) / 2.0 - spr.mean
    # don't aim further than the error spread warrants
    bias = np.clip(bias, -2.5 * spr.std, 2.5 * spr.std)
    f0 = _fixable(A, spr.samples, budget)
    f1 = _fixable(A, spr.samples + bias, budget)
    return TunabilityReport(env, spr, bias, f0, f1)


def error_budget(profile: Profile, model: BeamModel, n: int = 3, tol: Tolerances | None = None,
                 samples: int = 80) -> dict[str, np.ndarray]:
    """Std of each partial (cents) from each tolerance on its own: where precision matters."""
    tol = tol or Tolerances()
    out = {}
    for name in ("thickness_mm", "length_mm", "width_mm", "cut_depth_mm", "stiffness_pct", "density_pct"):
        only = Tolerances(**{k: (getattr(tol, k) if k in (name, "reference") else 0.0) for k in vars(tol)})
        out[name] = error_spread(profile, model, n, only, samples).std
    return out


def from_config(t: dict) -> tuple[Budget, Tolerances, str]:
    """[tunability] table -> (budget, tolerances, aim) where aim is "report" or "apply"."""
    b = Budget(float(t.get("max_grind_mm", Budget.max_grind_mm)), float(t.get("max_trim_mm", Budget.max_trim_mm)))
    tol = Tolerances(**{k: (str(t[k]) if k == "reference" else float(t[k]))
                        for k in vars(Tolerances()) if k in t})
    if "cnc_reference" in t:
        tol.reference = str(t["cnc_reference"])
    return b, tol, str(t.get("aim", "report"))
