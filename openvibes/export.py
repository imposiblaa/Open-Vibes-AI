"""Files for making the bar: profile CSV, a DXF of the side outline, a STEP solid."""

from __future__ import annotations

import csv

import numpy as np

from .geometry import Profile


def outline(profile: Profile, n: int = 401) -> np.ndarray:
    """Closed side outline (x, z), z = 0 at the bottom of the stock, struck face at z = H."""
    x, h = profile.sample(n)
    H = profile.thickness
    bottom = np.column_stack([x, H - h])
    return np.vstack([bottom, [[profile.length, H], [0.0, H]], bottom[:1]])


def write_profile_csv(profile: Profile, path: str, n: int = 401, nodes=None):
    x, h = profile.sample(n)
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["# " + profile.describe()])
        if nodes is not None:
            w.writerow(["# fundamental nodes (mm from left end): " + ", ".join(f"{v:.2f}" for v in nodes)])
        w.writerow(["x_mm", "thickness_mm", "cut_depth_mm"])
        for xi, hi in zip(x, h):
            w.writerow([f"{xi:.4f}", f"{hi:.4f}", f"{profile.thickness - hi:.4f}"])


def write_dxf(profile: Profile, path: str, n: int = 401, nodes=None):
    """AutoCAD R12 ASCII DXF (readable by every CAM package): the side outline as
    one closed polyline on layer PROFILE, and fundamental nodes as short vertical
    lines on layer NODES."""
    pts = outline(profile, n)[:-1]
    out = ["0", "SECTION", "2", "HEADER", "9", "$INSUNITS", "70", "4", "0", "ENDSEC",
           "0", "SECTION", "2", "ENTITIES",
           "0", "POLYLINE", "8", "PROFILE", "66", "1", "70", "1", "10", "0.0", "20", "0.0", "30", "0.0"]
    for x, z in pts:
        out += ["0", "VERTEX", "8", "PROFILE", "10", f"{x:.5f}", "20", f"{z:.5f}", "30", "0.0"]
    out += ["0", "SEQEND", "8", "PROFILE"]
    for xn in (nodes if nodes is not None else []):
        out += ["0", "LINE", "8", "NODES", "10", f"{xn:.5f}", "20", f"{-3:.1f}", "30", "0.0",
                "11", f"{xn:.5f}", "21", f"{profile.thickness + 3:.5f}", "31", "0.0"]
    out += ["0", "ENDSEC", "0", "EOF"]
    with open(path, "w") as fh:
        fh.write("\n".join(out) + "\n")


def write_step(profile: Profile, path: str, n: int = 81, hole_diameter: float | None = None, nodes=None):
    """STEP (ISO 10303) solid of the bar via gmsh's OpenCASCADE kernel: the
    bottom is a B-spline through the profile, extruded across the width.
    Optionally drills cord holes across the width at the nodes, at mid-height of
    the remaining material."""
    import gmsh

    L, b, H = profile.length, profile.width, profile.thickness
    x = np.linspace(0, L, n)
    zb = H - profile.h(x)
    gmsh.initialize(["-noenv"])
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.Verbosity", 0)
        gmsh.model.add("bar")
        o = gmsh.model.occ
        pts = [o.addPoint(xi, 0, zi) for xi, zi in zip(x, zb)]
        ptr, ptl = o.addPoint(L, 0, H), o.addPoint(0, 0, H)
        curves = [o.addSpline(pts) if np.ptp(zb) > 1e-9 else o.addLine(pts[0], pts[-1]),
                  o.addLine(pts[-1], ptr), o.addLine(ptr, ptl), o.addLine(ptl, pts[0])]
        face = o.addPlaneSurface([o.addCurveLoop(curves)])
        vol = [t for d, t in o.extrude([(2, face)], 0, b, 0) if d == 3]
        if hole_diameter and nodes is not None:
            cyls = []
            for xn in nodes:
                zc = H - profile.h(np.array([xn]))[0] / 2.0
                cyls.append((3, o.addCylinder(xn, -1, zc, 0, b + 2, 0, hole_diameter / 2)))
            o.cut([(3, vol[0])], cyls)
        o.synchronize()
        gmsh.write(path)
    finally:
        gmsh.finalize()
