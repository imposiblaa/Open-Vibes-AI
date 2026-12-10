"""3D modal analysis of a bar: gmsh builds a structured hexahedral mesh, CalculiX
(ccx) solves the free-free eigenproblem, and the modes are classified.

The side profile (x along the length, z up through the thickness) is meshed with
quadrilaterals and extruded across the width, giving 20-node quadratic bricks
(C3D20R). Brick elements of this kind are the standard choice for bending of
thick solids: they don't lock in bending the way linear tetrahedra do.

No FreeCAD: geometry goes straight from the Profile into gmsh's geometry kernel,
the mesh is written in Abaqus .inp format (which ccx reads), and results come
back from ccx's .dat file.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .geometry import Profile
from .materials import Material, get_material


@dataclass
class Mesh3DSettings:
    # defaults converge the first four bending partials of an undercut F3 bar
    # to ~0.02 cent of a 46k-node reference mesh (tests/test_fem3d.py) in ~2 s
    nx: int = 60          # elements along the length
    nz: int = 3           # through the thickness
    ny: int = 4           # across the width
    profile_points: int = 81  # points defining the undercut curve
    reduced: bool = True  # C3D20R (reduced integration) vs C3D20


@dataclass
class Mode3D:
    freq: float
    family: str          # bending | torsion | lateral | axial | other
    index: int           # order within its family (0 = lowest)
    nodes: int           # sign changes of the classifying displacement along the bar
    fractions: dict      # share of top-surface motion: bend, torsion, lateral, axial


@dataclass
class FEM3DResult:
    profile: Profile
    material: Material
    modes: list[Mode3D]
    n_nodes: int
    n_elements: int
    seconds: float
    workdir: str | None = None
    top_x: np.ndarray | None = None
    shapes: dict = field(default_factory=dict)   # (family, index) -> centreline uz along x

    def family(self, name: str) -> list[Mode3D]:
        return [m for m in self.modes if m.family == name]

    def partials(self, n: int = 3) -> np.ndarray:
        return np.array([m.freq for m in self.family("bending")[:n]])

    def table(self) -> str:
        lines = [f"{'Hz':>10}  {'family':<8} {'#':>2}  bend  tors   lat   axl"]
        for m in self.modes:
            fr = m.fractions
            lines.append(f"{m.freq:10.2f}  {m.family:<8} {m.index:>2}  {fr['bend']:.2f}  {fr['torsion']:.2f}  "
                         f"{fr['lateral']:.2f}  {fr['axial']:.2f}")
        return "\n".join(lines)


def ccx_path() -> str:
    env = os.environ.get("OPENVIBES_CCX")
    if env and os.path.exists(env):
        return env
    for name in ("ccx", "ccx_MT", "ccx_2.23", "ccx_2.22", "ccx_2.21", "ccx_2.20", "ccx_2.19", "ccx_static", "ccx.exe"):
        p = shutil.which(name)
        if p:
            return p
    raise FileNotFoundError("CalculiX 'ccx' not found: put it on PATH or set OPENVIBES_CCX to its full path "
                            "(Linux: apt install calculix-ccx / nix pkgs.calculix-ccx; Windows: a ccx.exe build, "
                            "e.g. from calculix.de or bConverged). The 1D model and everything else work without it.")


# ---------------------------------------------------------------------------
# meshing
# ---------------------------------------------------------------------------

def build_mesh(profile: Profile, inp_path: str, s: Mesh3DSettings) -> None:
    from ._gmsh import session

    L, b, H = profile.length, profile.width, profile.thickness
    xs = np.linspace(0.0, L, s.profile_points)
    zb = H - profile.h(xs)  # bottom surface height

    with session() as gmsh:
        gmsh.model.add("bar")
        g = gmsh.model.geo
        bottom_pts = [g.addPoint(x, 0.0, z) for x, z in zip(xs, zb)]
        p_tr = g.addPoint(L, 0.0, H)
        p_tl = g.addPoint(0.0, 0.0, H)
        c_bot = g.addSpline(bottom_pts) if np.ptp(zb) > 1e-9 else g.addLine(bottom_pts[0], bottom_pts[-1])
        c_right = g.addLine(bottom_pts[-1], p_tr)
        c_top = g.addLine(p_tr, p_tl)
        c_left = g.addLine(p_tl, bottom_pts[0])
        loop = g.addCurveLoop([c_bot, c_right, c_top, c_left])
        surf = g.addPlaneSurface([loop])
        g.mesh.setTransfiniteCurve(c_bot, s.nx + 1)
        g.mesh.setTransfiniteCurve(c_top, s.nx + 1)
        g.mesh.setTransfiniteCurve(c_right, s.nz + 1)
        g.mesh.setTransfiniteCurve(c_left, s.nz + 1)
        g.mesh.setTransfiniteSurface(surf)
        g.mesh.setRecombine(2, surf)
        out = g.extrude([(2, surf)], 0.0, b, 0.0, numElements=[s.ny], recombine=True)
        vol = [t for d, t in out if d == 3][0]
        g.synchronize()
        gmsh.model.addPhysicalGroup(3, [vol], name="BAR")
        gmsh.option.setNumber("Mesh.ElementOrder", 2)
        gmsh.option.setNumber("Mesh.SecondOrderIncomplete", 1)  # serendipity: 20-node bricks
        gmsh.option.setNumber("Mesh.SaveAll", 0)
        gmsh.option.setNumber("Mesh.SaveGroupsOfNodes", 0)
        gmsh.model.mesh.generate(3)
        gmsh.write(inp_path)


def _read_nodes(inp_text: str) -> tuple[np.ndarray, np.ndarray]:
    block = re.search(r"\*NODE[^\n]*\n(.*?)\n\*", inp_text, re.S | re.I).group(1)
    arr = np.array([[float(v) for v in line.split(",")] for line in block.strip().splitlines() if line.strip()])
    return arr[:, 0].astype(int), arr[:, 1:4]


def write_analysis(inp_path: str, profile: Profile, material: Material, n_modes: int,
                   s: Mesh3DSettings, low_hz: float = 10.0, all_nodes: bool = False) -> tuple[np.ndarray, np.ndarray, int]:
    text = Path(inp_path).read_text()
    etype = "C3D20R" if s.reduced else "C3D20"
    # gmsh names its elsets from the physical group; normalise element type and set name
    text = re.sub(r"\*ELEMENT, type=C3D20, ELSET=\w+", f"*ELEMENT, TYPE={etype}, ELSET=BAR", text, flags=re.I)
    n_el = len(re.findall(r"^\s*\d+,(?:\s*\d+,){19}\s*\d+\s*$", text, re.M)) or text.count("\n")
    ids, xyz = _read_nodes(text)
    top = ids[np.abs(xyz[:, 2] - profile.thickness) < 1e-6]
    top_lines = ",\n".join(", ".join(str(i) for i in top[k:k + 12]) for k in range(0, len(top), 12))
    text += f"""
*NSET, NSET=NTOP
{top_lines}
*MATERIAL, NAME=MAT
*ELASTIC
{material.E:.6g}, {material.nu:.6g}
*DENSITY
{material.rho:.6g}
*SOLID SECTION, ELSET=BAR, MATERIAL=MAT
*STEP
*FREQUENCY
{n_modes + 6}, {low_hz:.6g}
*NODE PRINT, NSET={"NALLNODES" if all_nodes else "NTOP"}
U
*END STEP
"""
    if all_nodes:
        all_lines = ",\n".join(", ".join(str(i) for i in ids[k:k + 12]) for k in range(0, len(ids), 12))
        text = text.replace("*MATERIAL, NAME=MAT", f"*NSET, NSET=NALLNODES\n{all_lines}\n*MATERIAL, NAME=MAT", 1)
    Path(inp_path).write_text(text)
    return ids, xyz, n_el


# ---------------------------------------------------------------------------
# results
# ---------------------------------------------------------------------------

_NUM = r"[-+]?\d*\.?\d+(?:[Ee][-+]?\d+)?"


def parse_dat(dat_text: str):
    """Frequencies (Hz) and top-surface displacements {node: (ux,uy,uz)} per mode."""
    head = dat_text.index("E I G E N V A L U E   O U T P U T")
    tail = dat_text.find("P A R T I C I P A T I O N", head)
    table = dat_text[head:tail if tail > 0 else None]
    freqs = [float(m.group(2)) for m in
             re.finditer(rf"^\s*(\d+)\s+{_NUM}\s+{_NUM}\s+({_NUM})\s+{_NUM}\s*$", table, re.M)]
    blocks = re.split(r"E I G E N V A L U E\s+N U M B E R", dat_text)[1:]
    disp = []
    for blk in blocks:
        rows = re.findall(rf"^\s*(\d+)\s+({_NUM})\s+({_NUM})\s+({_NUM})\s*$", blk, re.M)
        disp.append({int(r[0]): (float(r[1]), float(r[2]), float(r[3])) for r in rows})
    return np.array(freqs), disp


def classify(top_ids, top_xyz, width, disp_modes, freqs, length, rigid_cut=1.0):
    """Assign each mode a family by where its top-surface motion goes."""
    order = np.argsort(top_xyz[:, 0])
    xr = np.round(top_xyz[:, 0], 6)
    stations = np.unique(xr)
    yc = width / 2.0
    modes, shapes = [], {}
    counts = {}
    for f, d in zip(freqs, disp_modes):
        if f < rigid_cut:
            continue
        U = np.array([d.get(int(i), (0.0, 0.0, 0.0)) for i in top_ids])
        ux, uy, uz = U[:, 0], U[:, 1], U[:, 2]
        # split uz at each station into the across-width mean (bending) and the rest (twist)
        sym = np.zeros_like(uz)
        for sx in stations:
            m = xr == sx
            sym[m] = uz[m].mean()
        anti = uz - sym
        e = {"bend": float(np.sum(sym ** 2)), "torsion": float(np.sum(anti ** 2)),
             "lateral": float(np.sum(uy ** 2)), "axial": float(np.sum(ux ** 2))}
        tot = sum(e.values()) or 1.0
        fr = {k: v / tot for k, v in e.items()}
        fam = max(fr, key=fr.get)
        if fr[fam] < 0.5:
            fam = "other"
        family = {"bend": "bending"}.get(fam, fam)
        # centreline profile of the dominant component, for node counting
        comp = {"bending": sym, "torsion": anti, "lateral": uy, "axial": ux}.get(family, uz)
        prof = np.array([comp[xr == sx].mean() if family != "torsion" else
                         np.mean(anti[xr == sx] * np.sign(top_xyz[xr == sx, 1] - yc + 1e-12)) for sx in stations])
        tiny = 1e-6 * np.max(np.abs(prof)) if np.any(prof) else 0
        sgn = np.sign(np.where(np.abs(prof) < tiny, 0, prof))
        sgn = sgn[sgn != 0]
        n_nodes = int(np.sum(sgn[1:] != sgn[:-1]))
        idx = counts.get(family, 0)
        counts[family] = idx + 1
        modes.append(Mode3D(float(f), family, idx, n_nodes, fr))
        if family == "bending":
            p = prof / (prof[0] if prof[0] != 0 else 1.0)
            shapes[(family, idx)] = p
    return modes, stations, shapes


def read_hexes(inp_text: str) -> np.ndarray:
    """Corner nodes (n_el, 8) of the 20-node bricks in a gmsh-written .inp."""
    m = re.search(r"\*ELEMENT, TYPE=C3D20R?, ELSET=BAR\n(.*?)(?:\n\*|\Z)", inp_text, re.S | re.I)
    nums = [int(v) for v in re.split(r"[,\s]+", m.group(1).strip()) if v]
    arr = np.array(nums).reshape(-1, 21)
    return arr[:, 1:9]


_HEX_FACES = [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]


def surface(hexes: np.ndarray) -> np.ndarray:
    """Outer quads (n, 4) of a hex mesh: faces that belong to only one element."""
    seen: dict = {}
    for el in hexes:
        for f in _HEX_FACES:
            q = tuple(el[list(f)])
            k = tuple(sorted(q))
            seen[k] = None if k in seen else q
    return np.array([q for q in seen.values() if q is not None])


def mode_shapes(profile: Profile, material="6061-T6", n_modes: int = 12,
                settings: Mesh3DSettings | None = None) -> dict:
    """Full 3D mode shapes for viewing: surface vertices, quads, and per-mode
    displacement of every surface vertex (normalised to max 1)."""
    material = get_material(material)
    s = settings or Mesh3DSettings()
    tmp = tempfile.mkdtemp(prefix="openvibes3d-")
    try:
        job = os.path.join(tmp, "bar")
        build_mesh(profile, job + ".inp", s)
        ids, xyz, _ = write_analysis(job + ".inp", profile, material, n_modes, s, all_nodes=True)
        text = Path(job + ".inp").read_text()
        quads = surface(read_hexes(text))
        env = dict(os.environ, OMP_NUM_THREADS="1", CCX_NPROC_EQUATION_SOLVER="1")
        proc = subprocess.run([ccx_path(), "-i", "bar"], cwd=tmp, env=env, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(proc.stdout[-2000:])
        freqs, disp = parse_dat(Path(job + ".dat").read_text())
        freqs, disp = freqs[:n_modes], disp[:n_modes]
        top_mask = np.abs(xyz[:, 2] - profile.thickness) < 1e-6
        modes, _, _ = classify(ids[top_mask], xyz[top_mask], profile.width, disp, freqs, profile.length)
        used = np.unique(quads)
        index = {int(n): i for i, n in enumerate(used)}
        pos = xyz[np.searchsorted(ids, used)]
        faces = np.vectorize(index.get)(quads)
        out_modes = []
        for m, d in zip(modes, [dd for f, dd in zip(freqs, disp) if f >= 1.0]):
            U = np.array([d.get(int(n), (0.0, 0.0, 0.0)) for n in used])
            U /= np.max(np.abs(U)) or 1.0
            out_modes.append({"freq": m.freq, "family": m.family, "index": m.index,
                              "u": np.round(U, 4).ravel().tolist()})
        return {"vertices": np.round(pos, 4).ravel().tolist(), "quads": faces.ravel().tolist(), "modes": out_modes}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def solve(profile: Profile, material="6061-T6", n_modes: int = 14, settings: Mesh3DSettings | None = None,
          workdir: str | None = None, keep: bool = False, threads: int | None = None) -> FEM3DResult:
    material = get_material(material)
    s = settings or Mesh3DSettings()
    tmp = workdir or tempfile.mkdtemp(prefix="openvibes3d-")
    os.makedirs(tmp, exist_ok=True)
    job = os.path.join(tmp, "bar")
    t0 = time.perf_counter()
    build_mesh(profile, job + ".inp", s)
    ids, xyz, n_el = write_analysis(job + ".inp", profile, material, n_modes, s)
    # multi-threaded SPOOLES in common ccx builds is not reliable (wrong or missing modes
    # on some runs): solve single-threaded and run bars in parallel processes instead
    env = dict(os.environ, OMP_NUM_THREADS=str(threads or 1), CCX_NPROC_EQUATION_SOLVER=str(threads or 1))
    proc = subprocess.run([ccx_path(), "-i", "bar"], cwd=tmp, env=env, capture_output=True, text=True)
    if proc.returncode != 0 or not os.path.exists(job + ".dat"):
        raise RuntimeError(f"ccx failed ({proc.returncode}):\n{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}")
    freqs, disp = parse_dat(Path(job + ".dat").read_text())
    # the top few eigenpairs ARPACK returns are the least converged: keep only those asked for
    freqs, disp = freqs[:n_modes], disp[:n_modes]
    top_mask = np.abs(xyz[:, 2] - profile.thickness) < 1e-6
    modes, stations, shapes = classify(ids[top_mask], xyz[top_mask], profile.width, disp, freqs, profile.length)
    res = FEM3DResult(profile, material, modes, len(ids), n_el, time.perf_counter() - t0,
                      workdir=tmp if (keep or workdir) else None, top_x=stations, shapes=shapes)
    if not keep and workdir is None:
        shutil.rmtree(tmp, ignore_errors=True)
    return res
