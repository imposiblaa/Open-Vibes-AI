"""From a real bar back to the model.

``analyse_recording``: read a recording of a struck bar (a phone is fine: hang
the bar on cords at its nodes, hit it, record a few seconds), find its partials,
and measure how fast each one dies away (T60 and Q). The Q values can go
straight into the project's [damping] table.

``grind_plan``: after machining, the bar is never exactly on pitch. Give the
measured partials and it works out how much to grind off where, using the
design's hand-tuning map (how many cents each partial moves per 0.1 mm removed
at each spot). Only removal is possible, so it's a non-negative least-squares
problem; a fundamental that's already flat can only be fixed by shortening the
bar (it says so).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import nnls
from scipy.signal import butter, find_peaks, hilbert, sosfiltfilt

from .targets import cents


@dataclass
class Partial:
    freq: float
    level_db: float
    t60: float | None
    q: float | None


def _load(path):
    from scipy.io import wavfile

    rate, data = wavfile.read(path)
    data = data.astype(float)
    if data.ndim > 1:
        data = data.mean(axis=1)
    return rate, data / (np.max(np.abs(data)) or 1.0)


def analyse_recording(path_or_signal, rate: int | None = None, expected=None, n: int = 6,
                      fmin: float = 60.0) -> list[Partial]:
    """Partials of a recorded strike, strongest first unless ``expected`` (Hz)
    is given, in which case the peak nearest each expected frequency is used."""
    if isinstance(path_or_signal, str):
        rate, x = _load(path_or_signal)
    else:
        x = np.asarray(path_or_signal, float)
    i0 = int(np.argmax(np.abs(x)))
    x = x[i0:]
    seg = x[: min(len(x), int(rate * 3))]
    win = seg * np.hanning(len(seg))
    nfft = 1 << int(np.ceil(np.log2(len(win) * 8)))
    spec = np.abs(np.fft.rfft(win, nfft))
    fr = np.fft.rfftfreq(nfft, 1 / rate)
    db = 20 * np.log10(spec / spec.max() + 1e-12)
    mask = fr > fmin
    pk, _ = find_peaks(np.where(mask, db, -200), prominence=12, distance=int(20 / (fr[1] - fr[0])))
    if expected is not None:
        chosen = []
        for f in expected:
            near = pk[np.abs(fr[pk] - f) < 0.06 * f]
            if len(near):
                chosen.append(near[np.argmax(db[near])])
        pk = np.array(chosen, int)
    else:
        # strongest first; drop window side-lobes and noise: anything 50 dB down,
        # or within 8% of a stronger peak
        keep = []
        for p in pk[np.argsort(db[pk])[::-1]]:
            if db[p] < -50 or any(abs(fr[p] - fr[k]) < 0.08 * fr[k] for k in keep):
                continue
            keep.append(p)
        pk = np.array(keep[:n], int)
    out = []
    for p in pk:
        # refine the peak by fitting a parabola to the log spectrum around it
        a, b, c = db[p - 1], db[p], db[p + 1]
        off = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0
        f = fr[p] + off * (fr[1] - fr[0])
        t60, q = _decay(x, rate, f)
        out.append(Partial(float(f), float(db[p]), t60, q))
    return sorted(out, key=lambda p: p.freq) if expected is None else out


def _decay(x, rate, f, bw=0.04):
    """T60 from the slope of the band-passed envelope (in dB) of one partial."""
    lo, hi = f * (1 - bw), min(f * (1 + bw), 0.49 * rate)
    if lo <= 0 or hi <= lo:
        return None, None
    sos = butter(4, [lo, hi], btype="band", fs=rate, output="sos")
    env = np.abs(hilbert(sosfiltfilt(sos, x)))
    env_db = 20 * np.log10(env / (env.max() or 1) + 1e-12)
    t = np.arange(len(env)) / rate
    # fit the straight part of the decay: from just after the attack until the
    # envelope reaches the noise floor (or 40 dB down). Long rings may only fall a
    # few dB within the clip; the slope is still well defined.
    ipk = int(np.argmax(env_db[: int(0.3 * rate)] if len(env_db) > 0.3 * rate else env_db))
    tail = env_db[-max(len(env_db) // 10, 1):]
    # only treat the tail as noise if the partial has actually died away by then
    floor = float(np.median(tail)) + 6 if float(np.median(tail)) < -30 else -200.0
    use = (t > t[ipk] + 0.05) & (t < t[-1] - 0.25) & (env_db > max(-40.0, floor))  # skip filter edge effects
    if use.sum() < rate * 0.1:
        return None, None
    slope = np.polyfit(t[use], env_db[use], 1)[0]  # dB/s
    if slope >= 0:
        return None, None
    t60 = -60.0 / slope
    sigma = 6.9078 / t60
    return float(t60), float(np.pi * f / sigma)


@dataclass
class GrindStep:
    x_mm: float          # from each end (do both halves)
    depth_mm: float


@dataclass
class GrindPlan:
    steps: list[GrindStep]
    trim_mm: float                # shorten by this much at EACH end (0 = no trimming)
    predicted_cents: np.ndarray   # error left after the plan
    start_cents: np.ndarray
    notes: list[str]

    def text(self) -> str:
        lines = [f"now: " + ", ".join(f"partial {k + 1} {c:+.1f} c" for k, c in enumerate(self.start_cents))]
        if self.trim_mm:
            lines.append(f"trim {self.trim_mm:.2f} mm off EACH end (shortens the bar by {2 * self.trim_mm:.2f} mm)")
        if self.steps:
            lines.append("grind the underside (on both halves, mirrored):")
            for s in self.steps:
                lines.append(f"  {s.depth_mm:.2f} mm at {s.x_mm:.0f} mm from each end")
        elif not self.trim_mm:
            lines.append("no grinding helps")
        lines.append("then: " + ", ".join(f"partial {k + 1} {c:+.1f} c" for k, c in enumerate(self.predicted_cents)))
        return "\n".join(lines + self.notes)


def trim_sensitivity(profile, model, n: int = 3, trim: float = 0.5) -> np.ndarray:
    """Cents each partial moves per mm trimmed off each end (always positive: shorter is sharper)."""
    from .geometry import Profile
    from .targets import cents as _c
    base = model.partials(profile, n)
    L2 = profile.length - 2 * trim
    p2 = Profile(L2, profile.width, profile.thickness, lambda x: profile.thickness_fn(np.asarray(x) + trim))
    return _c(model.partials(p2, n), base) / trim


def grind_plan(measured, targets, tuning_map_x, tuning_map_cents_per_01mm, weights=None,
               max_depth: float = 1.0, min_step: float = 0.02, trim_cents_per_mm=None,
               trim_cost: float = 0.5, l1: float = 0.5, max_trim: float = 5.0) -> GrindPlan:
    """Non-negative grind depths at each map spot that bring ``measured`` to ``targets``.

    Linearised: each 0.1 mm at spot j moves partial k by M[k, j] cents. The
    linear model holds for small changes (a few tens of cents); re-measure after
    each round of grinding and run it again."""
    measured = np.asarray(measured, float)
    targets = np.asarray(targets, float)[: len(measured)]
    M = np.asarray(tuning_map_cents_per_01mm, float)[: len(measured)] * 10.0  # cents per mm
    x = np.asarray(tuning_map_x, float)
    err = cents(measured, targets)  # positive = sharp; need a change of -err
    w = np.ones(len(err)) if weights is None else np.asarray(weights, float)[: len(err)]
    w = w / w.max()
    # a tiny ridge keeps depths small and spread sensibly when several spots work
    cols = M
    cost = np.ones(M.shape[1])
    if trim_cents_per_mm is not None:
        # trimming the ends is one more non-negative "knob", cheaper per mm than grinding
        cols = np.column_stack([M, np.asarray(trim_cents_per_mm, float)[: len(err)]])
        cost = np.concatenate([cost, [trim_cost]])
    A = w[:, None] * cols
    b = w * -err
    # least squares plus an L1 cost on the amount removed: the L1 term makes the
    # answer sparse (a few spots to grind, not a dozen), which is what you want at the bench
    lam = l1

    def f(d):
        r = A @ d - b
        return float(r @ r + lam * cost @ d + 1e-4 * d @ d), 2 * A.T @ r + lam * cost + 2e-4 * d

    from scipy.optimize import minimize
    d0 = nnls(np.vstack([A, 0.1 * np.eye(A.shape[1])]), np.concatenate([b, np.zeros(A.shape[1])]))[0]
    bounds = [(0, max_depth)] * M.shape[1] + ([(0, max_trim)] if trim_cents_per_mm is not None else [])
    sol = minimize(f, np.minimum(d0, [b_[1] for b_ in bounds]), jac=True, method="L-BFGS-B", bounds=bounds).x
    # drop dust and re-fit the depths on the spots that remain
    keep = sol >= min_step
    if keep.any():
        sol2 = np.zeros_like(sol)
        sol2[keep] = nnls(A[:, keep], b)[0] if keep.sum() <= A.shape[0] else sol[keep]
        sol = np.minimum(sol2, [b_[1] for b_ in bounds])
    d = sol[: M.shape[1]]
    trim = float(sol[M.shape[1]]) if trim_cents_per_mm is not None else 0.0
    left = err + cols @ sol
    notes = []
    if err[0] < -2 and np.all(M[0] <= 1e-9 * np.abs(M).max()):
        notes.append("the fundamental is flat and grinding can only lower it here: shorten the bar slightly")
    if err[0] < -2 and trim_cents_per_mm is None:
        notes.append("raising a flat fundamental needs removal near the ends, which moves little: "
                     "trimming the ends (shortening) is the usual fix")
    steps = [GrindStep(float(x[j]), float(d[j])) for j in np.nonzero(d >= min_step)[0]]
    return GrindPlan(steps, trim, left, err, notes)


def spectrum_db(x, rate, fmin=50.0, fmax=12000.0, points=500, seconds=2.0):
    """Log-frequency magnitude spectrum (dB re peak) of a strike, for display."""
    x = np.asarray(x, float)
    i0 = int(np.argmax(np.abs(x)))
    seg = x[i0: i0 + int(rate * seconds)]
    if len(seg) < 256:
        seg = x
    win = seg * np.hanning(len(seg))
    nfft = 1 << int(np.ceil(np.log2(len(win) * 4)))
    spec = np.abs(np.fft.rfft(win, nfft))
    fr = np.fft.rfftfreq(nfft, 1 / rate)
    fq = np.geomspace(fmin, min(fmax, rate / 2 * 0.98), points)
    mag = np.interp(fq, fr, spec)
    return fq, 20 * np.log10(mag / (mag.max() or 1) + 1e-9)
