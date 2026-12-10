"""Material properties (mm / tonne / s / N system: E in MPa, rho in t/mm^3)."""

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Material:
    name: str
    E: float      # Young's modulus, MPa
    nu: float     # Poisson's ratio
    rho: float    # density, t/mm^3

    @property
    def G(self) -> float:
        return self.E / (2.0 * (1.0 + self.nu))

    @property
    def wave_speed(self) -> float:
        """sqrt(E/rho) in mm/s. All frequencies of a given shape scale with it."""
        return (self.E / self.rho) ** 0.5

    def scaled(self, E=None, rho=None, name=None) -> "Material":
        return replace(self, E=E or self.E, rho=rho or self.rho, name=name or self.name)


# Nominal handbook values (ASM / MatWeb). Real stock varies a percent or two in
# E, which moves every partial by the same ratio: calibrate with a tap test of a
# blank (see calibrate.py) before final machining.
MATERIALS = {
    "6061-T6": Material("6061-T6", E=68.9e3, nu=0.33, rho=2.70e-9),
    "7075-T6": Material("7075-T6", E=71.7e3, nu=0.33, rho=2.81e-9),
    "2024-T3": Material("2024-T3", E=73.1e3, nu=0.33, rho=2.78e-9),
    "6063-T5": Material("6063-T5", E=68.9e3, nu=0.33, rho=2.70e-9),
    # 6061 bar stock as measured by Beaton & Scavone (JASA Express Lett. 2, 083201, 2022):
    # stiffer and lighter than the handbook, which alone moves every partial ~+6 cents
    "6061-measured": Material("6061-measured", E=69.39e3, nu=0.33, rho=2.693e-9),
}


def get_material(name_or_mat) -> Material:
    if isinstance(name_or_mat, Material):
        return name_or_mat
    try:
        return MATERIALS[name_or_mat]
    except KeyError:
        raise KeyError(f"unknown material {name_or_mat!r}; known: {', '.join(MATERIALS)}")
