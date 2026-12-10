"""Mallet strike: what a bar sounds like when hit, from its modes.

The bar is a set of independent damped resonators (its modes). A mallet of mass
m hits it at speed v; while the felt or yarn is squashed by an amount d it
pushes back with the Hertz-type law F = K d^p (p > 1: the softer outer layer
gets stiffer the more it's squashed). That force drives every mode in
proportion to the mode's displacement at the strike point, and the mallet
bounces off after a contact time of the order of a millisecond. A longer
contact smears the impulse out in time, which filters out the high partials:
the reason soft mallets sound mellow. This follows the approach of Chaigne &
Doutaut (1997), "Numerical simulations of xylophones. I. Time-domain modeling
of the vibrating bars", J. Acoust. Soc. Am. 101(1), 539-557.

After contact each mode rings down at its own rate. Damping in aluminium bars
is mostly the air and the support cord, not the metal, so its numbers here are
estimates: fit them to a recording of a real bar (``fit_recording``) when you
have one.

Units: mm, s, tonnes, N. Mallet mass in grams and speed in m/s at the API.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .beam import BeamModel
from .geometry import Profile


# ---------------------------------------------------------------------------
# mallets
# ---------------------------------------------------------------------------

@dataclass
class Mallet:
    name: str = "medium"
    mass_g: float = 25.0          # effective head mass, grams
    exponent: float = 2.3         # p in F = K d^p
    contact_ms: float = 0.8       # contact time against a rigid surface at 1.5 m/s (sets K)
    stiffness: float | None = None  # K in N/mm^p; derived from contact_ms when None

    def K(self, speed: float = 1.5) -> float:
        if self.stiffness is not None:
            return self.stiffness
        return stiffness_for_contact_time(self.mass_g, self.exponent, self.contact_ms, speed)


def rigid_contact_time(mass_g, K, p, speed):
    """Contact time (ms) of a mass bouncing off a rigid wall with F = K d^p."""
    m = mass_g * 1e-6  # tonnes
    v = speed * 1e3    # mm/s
    # time scale and the dimensionless integral of the half-period
    dmax = ((p + 1) * m * v ** 2 / (2 * K)) ** (1 / (p + 1))
    s = np.linspace(0, 1, 4001)[:-1]
    integrand = 1 / np.sqrt(1 - s ** (p + 1))
    I = np.trapezoid(integrand, s) + 2 / (p + 1) * np.sqrt(1 - s[-1] ** (p + 1))  # tail of the singular end
    return 2 * dmax / v * I * 1e3


def stiffness_for_contact_time(mass_g, p, contact_ms, speed=1.5):
    # T scales as K^(-1/(p+1)): one evaluation gives K exactly
    T1 = rigid_contact_time(mass_g, 1.0, p, speed)
    return (T1 / contact_ms) ** (p + 1)


MALLETS = {
    "soft": Mallet("soft", 28.0, 2.5, 1.6),
    "medium": Mallet("medium", 25.0, 2.3, 0.8),
    "hard": Mallet("hard", 22.0, 2.0, 0.4),
    "rubber": Mallet("rubber", 20.0, 1.8, 0.25),
}


# ---------------------------------------------------------------------------
# damping
# ---------------------------------------------------------------------------

@dataclass
class Damping:
    """Loss factor eta = 1/Q of each mode: a constant part (metal + support)
    plus an air-radiation part that grows with frequency.

        eta(f) = eta0 + eta_air * (f / 1000 Hz)

    Defaults give T60 of ~35 s at 175 Hz falling to ~6 s at 2 kHz, the right
    order for a free aluminium vibraphone bar on cord, but they are estimates.
    Override per partial with ``q`` (Q factors in partial order) after
    measuring a bar."""

    eta0: float = 3.0e-4
    eta_air: float = 1.0e-4
    q: list[float] | None = None

    def eta(self, f: np.ndarray, family: list[str] | None = None) -> np.ndarray:
        f = np.asarray(f, float)
        eta = self.eta0 + self.eta_air * f / 1000.0
        if self.q is not None and family is not None:
            k = 0
            for i, fam in enumerate(family):
                if fam == "bending" and k < len(self.q):
                    eta[i] = 1.0 / self.q[k]
                    k += 1
        return eta


# ---------------------------------------------------------------------------
# simulation
# ---------------------------------------------------------------------------

@dataclass
class StrikeResult:
    freqs: np.ndarray            # Hz, every simulated mode
    family: list[str]            # bending / torsion per mode
    index: list[int]             # order within family
    amplitude: np.ndarray        # modal amplitude after contact (mass-normalised units)
    energy_db: np.ndarray        # vibrational energy per mode, dB re the fundamental
    t60: np.ndarray              # seconds
    contact_ms: float
    peak_force: float            # N
    x_strike: float
    y_offset: float
    mallet: Mallet
    force_t: np.ndarray = field(repr=False, default=None)
    force: np.ndarray = field(repr=False, default=None)
    sigma: np.ndarray = field(repr=False, default=None)
    phase: np.ndarray = field(repr=False, default=None)
    pickup: np.ndarray = field(repr=False, default=None)

    def table(self, n: int = 10) -> str:
        rows = [f"{'Hz':>9} {'mode':<11} {'level dB':>8} {'T60 s':>7}"]
        order = np.argsort(self.freqs)
        for i in order[:n]:
            rows.append(f"{self.freqs[i]:9.1f} {self.family[i] + ' ' + str(self.index[i] + 1):<11} "
                        f"{self.energy_db[i]:8.1f} {self.t60[i]:7.1f}")
        rows.append(f"contact {self.contact_ms:.2f} ms, peak force {self.peak_force:.0f} N")
        return "\n".join(rows)

    def partial_levels(self, n: int = 3) -> np.ndarray:
        idx = [i for i, f in enumerate(self.family) if f == "bending"][:n]
        return self.energy_db[idx]

    def render(self, seconds: float = 4.0, rate: int = 48000, fade: float = 0.02) -> np.ndarray:
        """Velocity at the pickup point after the strike, as audio in [-1, 1]."""
        t = np.arange(int(seconds * rate)) / rate
        w = 2 * np.pi * self.freqs
        wd = w * np.sqrt(np.maximum(1 - (self.sigma / w) ** 2, 0))
        sig = np.zeros_like(t)
        for A, s, om, ph, pk in zip(self.amplitude, self.sigma, wd, self.phase, self.pickup):
            if om * 1 / (2 * np.pi) > rate / 2:
                continue
            sig += pk * A * om * np.exp(-s * t) * np.cos(om * t + ph)
        sig /= np.max(np.abs(sig)) or 1.0
        n = int(fade * rate)
        if n:
            sig[-n:] *= np.linspace(1, 0, n)
        return sig

    def write_wav(self, path: str, seconds: float = 4.0, rate: int = 48000):
        from scipy.io import wavfile

        wavfile.write(path, rate, (self.render(seconds, rate) * 0.9 * 32767).astype(np.int16))


def simulate(profile: Profile, material="6061-T6", mallet: Mallet | str = "medium", speed: float = 1.5,
             x_strike: float | None = None, y_offset: float = 0.0, n_bending: int = 8, n_torsion: int = 4,
             damping: Damping | None = None, freqs_override: dict | None = None,
             pickup_x: float | None = None, model: BeamModel | None = None) -> StrikeResult:
    """Strike ``profile`` with ``mallet`` at ``x_strike`` (mm from the end; default the centre),
    ``y_offset`` mm off the centreline (excites twisting), at ``speed`` m/s.

    ``freqs_override`` maps ("bending", i) -> Hz to use better (3D) frequencies
    with the 1D mode shapes."""
    mallet = MALLETS[mallet] if isinstance(mallet, str) else mallet
    damping = damping or Damping()
    model = model or BeamModel(material)
    L = profile.length
    xs = L / 2 if x_strike is None else x_strike
    xp = xs if pickup_x is None else pickup_x

    bend, _, _, Vb = model.bending(profile, n_bending, full=True)
    tors = model.torsion(profile, n_torsion) if (n_torsion and abs(y_offset) > 0) else None

    def at(shapes_x, shapes, xq):
        return np.array([np.interp(xq, shapes_x, s) for s in shapes])

    phis = [at(bend.x, bend.shapes, xs)]
    picks = [at(bend.x, bend.shapes, xp)]
    freqs = [bend.freqs]
    fams = ["bending"] * len(bend.freqs)
    idx = list(range(len(bend.freqs)))
    if tors is not None:
        # a twist theta gives vertical motion theta * y at offset y; torsion shapes
        # from the 1D model are already normalised to the rotary mass
        phis.append(at(tors.x, tors.shapes, xs) * y_offset)
        picks.append(at(tors.x, tors.shapes, xp) * y_offset)
        freqs.append(tors.freqs)
        fams += ["torsion"] * len(tors.freqs)
        idx += list(range(len(tors.freqs)))
    phi = np.concatenate(phis)
    pick = np.concatenate(picks)
    f = np.concatenate(freqs).astype(float)
    if freqs_override:
        for i, (fam, k) in enumerate(zip(fams, idx)):
            if (fam, k) in freqs_override:
                f[i] = freqs_override[(fam, k)]
    w = 2 * np.pi * f
    eta = damping.eta(f, fams)
    sigma = 0.5 * eta * w  # decay rate, 1/s

    # --- contact phase: mallet + modes, explicit RK4 with a fine step ---
    m = mallet.mass_g * 1e-6
    K = mallet.K(speed)
    p = mallet.exponent
    v0 = speed * 1e3
    T_guess = mallet.contact_ms * 1e-3
    dt = min(T_guess / 400, 1 / (40 * f.max()))
    nm = len(f)

    def deriv(state):
        q, qd, y, yd = state[:nm], state[nm:2 * nm], state[-2], state[-1]
        d = y - phi @ q
        F = K * d ** p if d > 0 else 0.0
        qdd = phi * F - 2 * sigma * qd - w ** 2 * q
        return np.concatenate([qd, qdd, [yd, -F / m]]), F

    state = np.zeros(2 * nm + 2)
    state[-1] = v0
    ts, Fs = [0.0], [0.0]
    t, touched, n_steps = 0.0, False, 0
    while True:
        k1, F = deriv(state)
        k2, _ = deriv(state + 0.5 * dt * k1)
        k3, _ = deriv(state + 0.5 * dt * k2)
        k4, _ = deriv(state + dt * k3)
        state = state + dt / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
        t += dt
        n_steps += 1
        _, F = deriv(state)
        ts.append(t)
        Fs.append(F)
        if F > 0:
            touched = True
        elif touched and state[-1] < 0:
            break  # separated and moving away
        if n_steps > 200000:
            break
    q, qd = state[:nm], state[nm:2 * nm]
    # free ring-down from here: q = A e^{-s t'} cos(wd t' + ph)
    wd = w * np.sqrt(np.maximum(1 - (sigma / w) ** 2, 1e-12))
    A = np.sqrt(q ** 2 + ((qd + sigma * q) / wd) ** 2)
    ph = np.arctan2(-(qd + sigma * q) / wd, q)
    # refer the phase back to t=0 of the ring-down clock
    energy = 0.5 * w ** 2 * A ** 2
    ref = energy[0] if energy[0] > 0 else energy.max()
    energy_db = 10 * np.log10(np.maximum(energy, 1e-300) / ref)
    Fs = np.array(Fs)
    on = np.where(Fs > 0)[0]
    contact = (ts[on[-1]] - ts[on[0]]) * 1e3 if len(on) else 0.0
    return StrikeResult(f, fams, idx, A, energy_db, 3 * math.log(10) / sigma, contact, float(Fs.max()),
                        xs, y_offset, mallet, np.array(ts), Fs, sigma, ph, pick)
