"""1D finite-element models of a free-free bar with a varying thickness.

Vertical bending (the modes we tune) uses Timoshenko beam elements: cubic
Hermite interpolation with the shear-deformation parameter

    phi = 12 E I / (kappa G A Le^2)

and consistent translational plus rotary-inertia mass matrices (Friedman &
Kosmatka 1993; also Przemieniecki, "Theory of Matrix Structural Analysis").
With phi -> 0 and no rotary inertia these reduce exactly to the classical
Euler-Bernoulli element.

Also modelled, to catch modes that could land on top of a tuned partial:
 * lateral bending (side to side, across the width), same element,
 * torsion (St Venant), linear elements,
 * longitudinal (axial), linear elements.

Each element takes its section properties at its midpoint, so use enough
elements (the default 240 converges the first five bending modes to about 0.1
cent and solves in ~3 ms; see tests).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import scipy.sparse as sp
from scipy.linalg import eigh
from scipy.sparse.linalg import eigsh

from .geometry import Profile
from .materials import Material, get_material


def cowper_kappa(nu: float) -> float:
    """Shear correction factor of a rectangular section (Cowper 1966)."""
    return 10.0 * (1.0 + nu) / (12.0 + 11.0 * nu)


def rect_torsion_constant(b: np.ndarray, h: np.ndarray) -> np.ndarray:
    """St Venant torsion constant of a b x h rectangle (Roark), any aspect."""
    a = np.maximum(b, h)
    t = np.minimum(b, h)
    return a * t ** 3 * (1.0 / 3.0 - 0.21 * (t / a) * (1.0 - t ** 4 / (12.0 * a ** 4)))


# ---------------------------------------------------------------------------
# element matrices (vectorised over elements)
# ---------------------------------------------------------------------------

def timoshenko_matrices(Le, EI, GAk, rhoA, rhoI, rotary=True, shear=True):
    """Stiffness and mass (n_el, 4, 4) for dofs [w1, th1, w2, th2]."""
    Le = np.asarray(Le, float)
    phi = 12.0 * EI / (GAk * Le ** 2) if shear else np.zeros_like(Le)
    L = Le
    n = len(Le)
    k = np.zeros((n, 4, 4))
    c = EI / ((1.0 + phi) * L ** 3)
    k[:, 0, 0] = 12; k[:, 0, 1] = 6 * L; k[:, 0, 2] = -12; k[:, 0, 3] = 6 * L
    k[:, 1, 1] = (4 + phi) * L ** 2; k[:, 1, 2] = -6 * L; k[:, 1, 3] = (2 - phi) * L ** 2
    k[:, 2, 2] = 12; k[:, 2, 3] = -6 * L
    k[:, 3, 3] = (4 + phi) * L ** 2
    k *= c[:, None, None]

    p = phi
    mt = np.zeros((n, 4, 4))
    a1 = 13 / 35 + 7 * p / 10 + p ** 2 / 3
    a2 = (11 / 210 + 11 * p / 120 + p ** 2 / 24) * L
    a3 = 9 / 70 + 3 * p / 10 + p ** 2 / 6
    a4 = (13 / 420 + 3 * p / 40 + p ** 2 / 24) * L
    a5 = (1 / 105 + p / 60 + p ** 2 / 120) * L ** 2
    a6 = (1 / 140 + p / 60 + p ** 2 / 120) * L ** 2
    mt[:, 0, 0] = a1; mt[:, 0, 1] = a2; mt[:, 0, 2] = a3; mt[:, 0, 3] = -a4
    mt[:, 1, 1] = a5; mt[:, 1, 2] = a4; mt[:, 1, 3] = -a6
    mt[:, 2, 2] = a1; mt[:, 2, 3] = -a2
    mt[:, 3, 3] = a5
    mt *= (rhoA * L / (1 + p) ** 2)[:, None, None]

    m = mt
    if rotary:
        mr = np.zeros((n, 4, 4))
        b1 = 6 / 5
        b2 = (1 / 10 - p / 2) * L
        b3 = (2 / 15 + p / 6 + p ** 2 / 3) * L ** 2
        b4 = (1 / 30 + p / 6 - p ** 2 / 6) * L ** 2
        mr[:, 0, 0] = b1; mr[:, 0, 1] = b2; mr[:, 0, 2] = -b1; mr[:, 0, 3] = b2
        mr[:, 1, 1] = b3; mr[:, 1, 2] = -b2; mr[:, 1, 3] = -b4
        mr[:, 2, 2] = b1; mr[:, 2, 3] = -b2
        mr[:, 3, 3] = b3
        mr *= (rhoI / ((1 + p) ** 2 * L))[:, None, None]
        m = mt + mr

    # symmetrise the upper triangles we filled
    iu = np.triu_indices(4, 1)
    for M_ in (k, m):
        M_[:, iu[1], iu[0]] = M_[:, iu[0], iu[1]]
    return k, m


def bar_matrices(Le, stiff, mass):
    """Linear 2-node element for torsion / axial: stiff = GJ or EA, mass = rho*Ip or rho*A."""
    k = (stiff / Le)[:, None, None] * np.array([[1.0, -1.0], [-1.0, 1.0]])
    m = (mass * Le / 6.0)[:, None, None] * np.array([[2.0, 1.0], [1.0, 2.0]])
    return k, m


def assemble(ke, me, dofs_per_node):
    """Sparse global stiffness and mass from (n_el, s, s) element matrices."""
    n_el, s, _ = ke.shape
    nd = dofs_per_node
    N = (n_el + 1) * nd
    idx = (nd * np.arange(n_el))[:, None] + np.arange(s)[None, :]
    rows = np.repeat(idx, s, axis=1).ravel()
    cols = np.tile(idx, (1, s)).ravel()
    K = sp.csc_matrix((ke.ravel(), (rows, cols)), shape=(N, N))
    M = sp.csc_matrix((me.ravel(), (rows, cols)), shape=(N, N))
    return K, M


def lowest_modes(K, M, n):
    """Lowest n eigenpairs of K v = w^2 M v. Shift-invert just below zero, so the
    rigid-body (zero-frequency) modes of a free-free bar don't make the shifted
    matrix singular."""
    N = K.shape[0]
    if N <= 60:
        w2, V = eigh(K.toarray(), M.toarray(), subset_by_index=[0, min(n, N) - 1])
        return w2, V
    scale = abs(K.diagonal()).max() / abs(M.diagonal()).max()
    # fixed start vector: ARPACK's default is random, which makes results differ in
    # the last digits from run to run
    w2, V = eigsh(K, k=n, M=M, sigma=-1e-6 * scale, which="LM", v0=np.ones(N))
    order = np.argsort(w2)
    return w2[order], V[:, order]


# ---------------------------------------------------------------------------
# results
# ---------------------------------------------------------------------------

@dataclass
class ModeFamily:
    name: str
    freqs: np.ndarray          # Hz, rigid-body modes removed
    shapes: np.ndarray         # (n_modes, n_nodes) primary displacement, mass-normalised
    x: np.ndarray              # node positions

    def nodes(self, i: int) -> np.ndarray:
        """Zero crossings (nodal lines) of mode i along the bar, mm."""
        s = self.shapes[i]
        idx = np.where(np.sign(s[:-1]) * np.sign(s[1:]) < 0)[0]
        x0, x1 = self.x[idx], self.x[idx + 1]
        y0, y1 = s[idx], s[idx + 1]
        return x0 - y0 * (x1 - x0) / (y1 - y0)


@dataclass
class BeamResult:
    profile: Profile
    material: Material
    bending: ModeFamily
    lateral: ModeFamily | None = None
    torsion: ModeFamily | None = None
    axial: ModeFamily | None = None
    extras: dict = field(default_factory=dict)

    def partials(self, n: int = 3) -> np.ndarray:
        return self.bending.freqs[:n]

    def all_modes(self) -> list[tuple[float, str, int]]:
        """Every computed mode as (freq, family, index), sorted by frequency."""
        out = []
        for fam in (self.bending, self.lateral, self.torsion, self.axial):
            if fam is None:
                continue
            out += [(float(f), fam.name, i) for i, f in enumerate(fam.freqs)]
        return sorted(out)


# ---------------------------------------------------------------------------
# model
# ---------------------------------------------------------------------------

class BeamModel:
    """Free-free 1D model of a bar.

    >>> from openvibes import geometry, BeamModel
    >>> bar = geometry.uniform(365, 57.15, 12.7)
    >>> BeamModel("6061-T6").solve(bar).partials()
    """

    def __init__(self, material="6061-T6", n_elements: int = 240, kappa: float | None = None,
                 shear: bool = True, rotary: bool = True):
        self.material = get_material(material)
        self.n_elements = n_elements
        self.kappa = kappa if kappa is not None else cowper_kappa(self.material.nu)
        self.shear = shear
        self.rotary = rotary

    # -- helpers ----------------------------------------------------------
    def _mesh(self, profile: Profile):
        x = np.linspace(0.0, profile.length, self.n_elements + 1)
        xm = 0.5 * (x[:-1] + x[1:])
        Le = np.diff(x)
        # guard degenerate trial designs (an optimizer probing outside its box)
        h = np.clip(np.nan_to_num(profile.h(xm), nan=profile.thickness), 1e-3 * profile.thickness, None)
        b = np.full_like(h, profile.width)
        return x, Le, b, h

    @staticmethod
    def _eig(K, M, n_modes, n_rigid, dofs_per_node, primary=0):
        w2, V = lowest_modes(K, M, n_modes + n_rigid)
        w2 = w2[n_rigid:]
        V = V[:, n_rigid:]
        f = np.sqrt(np.maximum(w2, 0.0)) / (2.0 * np.pi)
        shapes = V[primary::dofs_per_node, :].T.copy()
        # fix sign so each shape starts positive at x=0 (stable plots/comparisons)
        sgn = np.sign(shapes[:, 0])
        sgn[sgn == 0] = 1.0
        shapes *= sgn[:, None]
        return f, shapes, V * sgn[None, :]

    # -- families ---------------------------------------------------------
    def bending_matrices(self, profile: Profile, lateral: bool = False):
        mat = self.material
        x, Le, b, h = self._mesh(profile)
        A = b * h
        I = h * b ** 3 / 12.0 if lateral else b * h ** 3 / 12.0
        ke, me = timoshenko_matrices(Le, mat.E * I, self.kappa * mat.G * A, mat.rho * A, mat.rho * I,
                                     rotary=self.rotary, shear=self.shear)
        K, M = assemble(ke, me, 2)
        return x, K, M

    def bending(self, profile: Profile, n_modes: int = 5, lateral: bool = False, full=False):
        x, K, M = self.bending_matrices(profile, lateral)
        f, shapes, V = self._eig(K, M, n_modes, 2, 2)
        fam = ModeFamily("lateral" if lateral else "bending", f, shapes, x)
        return (fam, K, M, V) if full else fam

    def torsion(self, profile: Profile, n_modes: int = 4) -> ModeFamily:
        mat = self.material
        x, Le, b, h = self._mesh(profile)
        J = rect_torsion_constant(b, h)
        Ip = b * h * (b ** 2 + h ** 2) / 12.0
        ke, me = bar_matrices(Le, mat.G * J, mat.rho * Ip)
        K, M = assemble(ke, me, 1)
        f, shapes, _ = self._eig(K, M, n_modes, 1, 1)
        return ModeFamily("torsion", f, shapes, x)

    def axial(self, profile: Profile, n_modes: int = 2) -> ModeFamily:
        mat = self.material
        x, Le, b, h = self._mesh(profile)
        A = b * h
        ke, me = bar_matrices(Le, mat.E * A, mat.rho * A)
        K, M = assemble(ke, me, 1)
        f, shapes, _ = self._eig(K, M, n_modes, 1, 1)
        return ModeFamily("axial", f, shapes, x)

    def solve(self, profile: Profile, n_modes: int = 5, others: bool = True) -> BeamResult:
        res = BeamResult(profile, self.material, self.bending(profile, n_modes))
        if others:
            res.lateral = self.bending(profile, 3, lateral=True)
            res.torsion = self.torsion(profile, 4)
            res.axial = self.axial(profile, 2)
        return res

    def partials(self, profile: Profile, n: int = 3) -> np.ndarray:
        """Just the first n vertical-bending frequencies (the fast path for optimizers)."""
        x, K, M = self.bending_matrices(profile)
        w2, _ = lowest_modes(K, M, n + 2)
        return np.sqrt(np.maximum(w2[2:], 0.0)) / (2.0 * np.pi)
