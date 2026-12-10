"""openvibes: fast modal modelling and undercut optimization for vibraphone bars.

Units throughout: millimetres, seconds, tonnes, newtons (so MPa for stress,
t/mm^3 for density). Frequencies are in Hz.
"""

from .materials import Material, MATERIALS, get_material
from .geometry import Profile
from .beam import BeamModel, BeamResult
from . import geometry

__all__ = ["Material", "MATERIALS", "get_material", "Profile", "BeamModel", "BeamResult"]
