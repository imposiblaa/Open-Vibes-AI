"""Saving and loading finished designs (one JSON file per bar)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from . import geometry
from .geometry import Profile


def profile_to_dict(p: Profile) -> dict:
    d = {"kind": p.kind, "length": p.length, "width": p.width, "thickness": p.thickness, "params": p.params}
    if p.kind not in ("uniform", "arc", "flat_fillet", "spline"):
        x, h = p.sample(801)
        d["samples"] = {"x": x.tolist(), "h": h.tolist()}
    return d


def profile_from_dict(d: dict) -> Profile:
    L, b, H, k, pr = d["length"], d["width"], d["thickness"], d["kind"], d.get("params", {})
    if k == "uniform":
        return geometry.uniform(L, b, H)
    if k == "arc":
        return geometry.arc(L, b, H, pr["depth"], pr["chord"])
    if k == "flat_fillet":
        return geometry.flat_fillet(L, b, H, pr["flat"], pr["radius"], pr["floor"])
    if k == "spline":
        return geometry.spline(L, b, H, pr["start"], pr["knots"])
    s = d["samples"]
    return geometry.from_samples(L, b, H, s["x"], s["h"])


def _clean(o):
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, np.ndarray):
        return _clean(o.tolist())
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    return o


def save(path: str, data: dict):
    Path(path).write_text(json.dumps(_clean(data), indent=2))


def load(path: str) -> dict:
    d = json.loads(Path(path).read_text())
    d["profile_obj"] = profile_from_dict(d["profile"])
    return d
