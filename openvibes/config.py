"""Project configuration: one TOML file describes the material, the tuning, the
machining limits, and the bars. See examples/ for complete files."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .materials import MATERIALS, Material
from .optimize import Machining
from .strike import MALLETS, Damping, Mallet
from .targets import BarSpec, load_legacy_csv, note_freq


@dataclass
class Project:
    material: Material
    bars: list[BarSpec]
    machining: Machining
    family: str = "spline"
    family_kw: dict = field(default_factory=dict)
    tolerance_cents: float = 1.0
    a4: float = 440.0
    mallet: Mallet = field(default_factory=lambda: MALLETS["medium"])
    strike_at: float = 0.5          # fraction of the length from the end
    strike_offset: float = 0.0      # mm off the centreline
    damping: Damping = field(default_factory=Damping)
    use_3d: bool = True
    keep_clear_cents: float = 0.0   # push twisting / side modes at least this far from the partials
    tunability: dict = field(default_factory=dict)   # [tunability] table: budget, tolerances, aim
    out: str = "out"
    source: str | None = None

    def bar(self, note: str) -> BarSpec:
        for b in self.bars:
            if b.note.lower() == note.lower():
                return b
        raise KeyError(f"no bar {note!r} in the project ({', '.join(b.note for b in self.bars)})")


def _material(cfg: dict) -> Material:
    m = cfg.get("material", {})
    base = MATERIALS[m.get("preset", "6061-T6")]
    E = m.get("E_MPa", m.get("E"))
    rho = m.get("density_kg_m3", m.get("rho"))
    return Material(m.get("name", base.name if not (E or rho or "nu" in m) else "custom"),
                    E=float(E) if E else base.E, nu=float(m.get("nu", base.nu)),
                    rho=float(rho) * 1e-12 if rho else base.rho)


def load(path: str) -> Project:
    path = Path(path)
    cfg = tomllib.loads(path.read_text())
    tun = cfg.get("tuning", {})
    a4 = float(tun.get("a4", 440.0))
    ratios = tun.get("ratios", [1, 4, 10])
    weights = tun.get("weights")
    H = float(cfg.get("stock", {}).get("thickness", 12.7))

    bars: list[BarSpec] = []
    if "bars_csv" in cfg:
        bars += load_legacy_csv(str((path.parent / cfg["bars_csv"]).resolve()), H)
    for b in cfg.get("bars", []):
        if "targets" in b:
            t = np.asarray(b["targets"], float)
        else:
            r = np.asarray(b.get("ratios", ratios), float)
            t = note_freq(b["note"], a4) * r
        w = b.get("weights", weights)
        bars.append(BarSpec(b["note"], float(b["length"]), float(b["width"]), float(b.get("thickness", H)), t,
                            None if w is None else np.asarray(w[:len(t)], float)))
    if weights is not None:
        for b in bars:
            if b.weights is None:
                b.weights = np.asarray(weights[:len(b.targets)], float)

    mc = cfg.get("machining", {})
    mach = Machining(**{k: float(v) for k, v in mc.items()})
    cut = dict(cfg.get("cut", {}))
    family = cut.pop("family", "spline")
    st = cfg.get("strike", {})
    mal = MALLETS[st.get("mallet", "medium")]
    if any(k in st for k in ("mass_g", "exponent", "contact_ms")):
        mal = Mallet("custom", float(st.get("mass_g", mal.mass_g)), float(st.get("exponent", mal.exponent)),
                     float(st.get("contact_ms", mal.contact_ms)))
    dm = cfg.get("damping", {})
    damping = Damping(float(dm.get("eta0", Damping.eta0)), float(dm.get("eta_air", Damping.eta_air)), dm.get("q"))
    return Project(_material(cfg), bars, mach, family, cut, float(tun.get("tolerance_cents", 1.0)), a4, mal,
                   float(st.get("position", 0.5)), float(st.get("offset_mm", 0.0)), damping,
                   bool(cfg.get("solver", {}).get("use_3d", True)), float(tun.get("keep_clear_cents", 0.0)),
                   dict(cfg.get("tunability", {})),
                   str((path.parent / cfg.get("output", "out")).resolve()), str(path))
