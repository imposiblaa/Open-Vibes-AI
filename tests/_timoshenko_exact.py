"""Independent reference: exact free-free Timoshenko frequencies of a uniform beam,
from the governing ODEs via the matrix exponential and a 2x2 boundary determinant."""

import numpy as np
from scipy.linalg import expm
from scipy.optimize import brentq


def _det(omega, mat, L, b, h, kappa):
    A, I = b * h, b * h ** 3 / 12
    E, G, rho = mat.E, mat.G, mat.rho
    kGA = kappa * G * A
    # state y = [w, w', th, th']
    S = np.array([
        [0, 1, 0, 0],
        [-rho * A * omega ** 2 / kGA, 0, 0, 1],
        [0, 0, 0, 1],
        [0, -kGA / (E * I), (kGA - rho * I * omega ** 2) / (E * I), 0],
    ])
    P = expm(S * L)
    # free at x=0: th'=0, w'=th; unknowns w(0)=a, th(0)=c
    y_a = np.array([1.0, 0.0, 0.0, 0.0])
    y_c = np.array([0.0, 1.0, 1.0, 0.0])
    ya, yc = P @ y_a, P @ y_c
    # at x=L need th'=0 and w'-th=0
    return np.linalg.det(np.array([[ya[3], yc[3]], [ya[1] - ya[2], yc[1] - yc[2]]]))


def free_free_timoshenko(mat, L, b, h, kappa, n=3):
    A, I = b * h, b * h ** 3 / 12
    bl = np.array([4.730040745, 7.853204624, 10.99560784, 14.13716549, 17.27875966])
    eb = bl[:n] ** 2 / L ** 2 * np.sqrt(mat.E * I / (mat.rho * A))  # rad/s
    out = []
    for w in eb:
        grid = np.linspace(0.6 * w, 1.0001 * w, 400)
        d = np.array([_det(g, mat, L, b, h, kappa) for g in grid])
        idx = np.where(np.sign(d[:-1]) != np.sign(d[1:]))[0]
        root = brentq(_det, grid[idx[-1]], grid[idx[-1] + 1], args=(mat, L, b, h, kappa), xtol=1e-10)
        out.append(root / (2 * np.pi))
    return np.array(out)
