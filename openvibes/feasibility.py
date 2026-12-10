"""What can a bar reach? With the fundamental and the second partial pinned to
their targets, find the lowest and highest third partial any allowed cut can
give. Above roughly G4 on 1/2" stock the classic 1 : 4 : 10 falls outside this
range, which is why real instruments let the third partial's ratio fall going
up the range."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import minimize

from .beam import BeamModel
from .optimize import FAMILIES, Machining, tune_1d
from .targets import BarSpec, cents


@dataclass
class Reach:
    note: str
    ratio2: float
    r2_max: float
    r3_min: float
    r3_max: float
    r3_target: float | None
    r3_min_3d: float | None = None
    r3_max_3d: float | None = None

    @property
    def reachable(self) -> bool:
        lo = self.r3_min_3d or self.r3_min
        hi = self.r3_max_3d or self.r3_max
        return self.r3_target is None or lo <= self.r3_target <= hi


def _extreme(bar: BarSpec, material, family, mach, family_kw, sign, model, u0):
    fam = FAMILIES[family](bar, mach, **(family_kw or {}))
    t1, t2 = bar.targets[0], bar.targets[1]

    def f(u):
        return model.partials(fam.build(u), 3)

    cache = {}

    def fx(u):
        k = tuple(np.round(u, 12))
        if k not in cache:
            cache[k] = f(u)
        return cache[k]

    cons = [
        {"type": "eq", "fun": lambda u: cents(fx(u)[0], t1) / 10},
        {"type": "eq", "fun": lambda u: cents(fx(u)[1], t2) / 10},
        {"type": "ineq", "fun": lambda u: (fam.build(u).min_concave_radius(1201) - mach.tool_radius) / mach.tool_radius},
    ]
    sol = minimize(lambda u: -sign * np.log(fx(u)[2] / t1), u0, method="SLSQP", bounds=[(0, 1)] * fam.n,
                   constraints=cons, options={"maxiter": 200, "ftol": 1e-9, "eps": 1e-4})
    fr = fx(sol.x)
    ok = abs(cents(fr[0], t1)) < 1 and abs(cents(fr[1], t2)) < 1
    return (fr[2] / fr[0]) if ok else np.nan, fam.build(sol.x)


def max_ratio2(bar: BarSpec, material, family, mach, family_kw, model, u0) -> float:
    """Highest second-partial ratio reachable with the fundamental on target."""
    fam = FAMILIES[family](bar, mach, **(family_kw or {}))
    t1 = bar.targets[0]
    cons = [{"type": "eq", "fun": lambda u: cents(model.partials(fam.build(u), 2)[0], t1) / 10},
            {"type": "ineq", "fun": lambda u: (fam.build(u).min_concave_radius(1201) - mach.tool_radius) / mach.tool_radius}]
    sol = minimize(lambda u: -np.log(np.divide(*model.partials(fam.build(u), 2)[::-1])), u0, method="SLSQP",
                   bounds=[(0, 1)] * fam.n, constraints=cons, options={"maxiter": 200, "ftol": 1e-9, "eps": 1e-4})
    f = model.partials(fam.build(sol.x), 2)
    return float(f[1] / f[0]) if abs(cents(f[0], t1)) < 1 else float("nan")


def reach(bar: BarSpec, material="6061-T6", family="spline", machining: Machining | None = None,
          family_kw=None, use_3d: bool = False) -> Reach:
    mach = machining or Machining()
    model = BeamModel(material)
    # start from a design that has partials 1 and 2 right (weights ignore partial 3)
    b2 = BarSpec(bar.note, bar.length, bar.width, bar.thickness, bar.targets[:3].copy(), np.array([1.0, 1.0, 0.0]))
    seed = tune_1d(b2, material, family, mach, model, family_kw=family_kw).u
    r2max = max_ratio2(bar, material, family, mach, family_kw, model, seed)
    lo, plo = _extreme(bar, material, family, mach, family_kw, -1, model, seed)
    hi, phi = _extreme(bar, material, family, mach, family_kw, +1, model, seed)
    r = Reach(bar.note, float(bar.targets[1] / bar.targets[0]), r2max, float(lo), float(hi),
              float(bar.targets[2] / bar.targets[0]) if len(bar.targets) > 2 else None)
    if use_3d:
        from . import fem3d
        for attr, prof, val in (("r3_min_3d", plo, lo), ("r3_max_3d", phi, hi)):
            if not np.isfinite(val):
                continue  # no design hit partials 1 and 2: nothing meaningful to check
            f = fem3d.solve(prof, material, n_modes=10).partials(3)
            setattr(r, attr, float(f[2] / f[0]))
    return r


def suggest(r: Reach, want2: float, want3: float, margin: float = 0.03) -> tuple[float, float]:
    """The reachable ratios closest to what you want, kept a little inside the edge.
    (The third-partial range was found with partial 2 at ``r.ratio2``; if partial
    2 has to come down, re-run feasibility with the suggested schedule.)"""
    r2 = want2 if not np.isfinite(r.r2_max) else min(want2, r.r2_max * (1 - margin))
    lo = (r.r3_min_3d or r.r3_min) * (1 + margin)
    hi = (r.r3_max_3d or r.r3_max) * (1 - margin)
    r3 = want3 if not (np.isfinite(lo) and np.isfinite(hi)) else float(np.clip(want3, lo, hi))
    return r2, r3


def _reach_worker(args):
    bar, material, family, mach, kw, use_3d = args
    return reach(bar, material, family, mach, kw, use_3d)


def survey(project, notes=None, jobs=None, use_3d=False, log=print) -> list[Reach]:
    import multiprocessing as mp
    import os
    from concurrent.futures import ProcessPoolExecutor

    for var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[var] = "1"
    bars = [project.bar(n) for n in notes] if notes else project.bars
    args = [(b, project.material, project.family, project.machining, project.family_kw, use_3d) for b in bars]
    with ProcessPoolExecutor(jobs or os.cpu_count(), mp_context=mp.get_context("spawn")) as ex:
        out = list(ex.map(_reach_worker, args))
    if log:
        for r in out:
            lo, hi = (r.r3_min_3d or r.r3_min), (r.r3_max_3d or r.r3_max)
            log(f"{r.note:>4}: partial 2 up to {r.r2_max:5.2f}x   partial 3 in [{lo:5.2f}, {hi:5.2f}]x"
                f" with partial 2 at {r.ratio2:.2f}x   (want {r.r3_target:.2f}x: {'ok' if r.reachable else 'OUT OF REACH'})")
    return out


def figure(path, rows: list[Reach], want3=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(12, 5), constrained_layout=True)
    xi = np.arange(len(rows))
    lo = np.array([r.r3_min_3d or r.r3_min for r in rows])
    hi = np.array([r.r3_max_3d or r.r3_max for r in rows])
    ax.fill_between(xi, lo, hi, color="#cfe3f1", label="reachable 3rd partial (2nd on target)")
    ax.plot(xi, [r.r3_target for r in rows], "o-", color="#c0392b", ms=4, label="wanted 3rd partial")
    ax.plot(xi, [r.r2_max for r in rows], "s--", color="#d9822b", ms=3, label="highest reachable 2nd partial")
    ax.plot(xi, [r.ratio2 for r in rows], "-", color="#d9822b", lw=0.8, label="wanted 2nd partial")
    ax.set_xticks(xi, [r.note for r in rows], rotation=90)
    ax.set_ylabel("ratio to the fundamental")
    ax.set_title("What each bar can reach with this stock, cut family and machining limits", loc="left", fontsize=10)
    ax.legend(fontsize=8)
    fig.savefig(path, dpi=110)
    plt.close(fig)


def write_schedule(path, project, rows: list[Reach]):
    lines = [f"# Suggested reachable schedule from `openvibes feasibility` on {project.source}",
             "# Paste these [[bars]] into your project file (they carry explicit ratios).", ""]
    for r in rows:
        b = project.bar(r.note)
        want2 = float(b.targets[1] / b.targets[0])
        want3 = float(b.targets[2] / b.targets[0]) if len(b.targets) > 2 else 10.0
        r2, r3 = suggest(r, want2, want3)
        lines += ["[[bars]]", f'note = "{b.note}"', f"length = {b.length:g}", f"width = {b.width:g}",
                  f"ratios = [1, {r2:.3f}, {r3:.3f}]", ""]
    with open(path, "w") as fh:
        fh.write("\n".join(lines))
