import numpy as np
import pytest

from openvibes import BeamModel, analysis, export, geometry

BAR = geometry.spline(365, 57.15, 12.7, 80, [9.5, 8.0, 6.5, 4.5, 5.0, 5.5])


def test_step_solid_matches_profile(tmp_path):
    gmsh = pytest.importorskip("gmsh")
    p = tmp_path / "bar.step"
    export.write_step(BAR, str(p))
    gmsh.initialize(["-noenv"])
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.open(str(p))
    # compare the side face's area with the profile's (OCC's volume integral of
    # spline-bounded solids is only ~0.2% accurate; its face areas are exact)
    sides = [gmsh.model.occ.getMass(2, t) for _, t in gmsh.model.getEntities(2)
             if abs(gmsh.model.getBoundingBox(2, t)[4] - gmsh.model.getBoundingBox(2, t)[1]) < 1e-3]
    zmin = gmsh.model.getBoundingBox(3, gmsh.model.getEntities(3)[0][1])[2]
    gmsh.finalize()
    assert len(sides) == 2
    assert sides[0] * BAR.width == pytest.approx(BAR.volume(20001), rel=1e-4)
    assert zmin > -1e-4  # never cuts outside the stock


def test_dxf_and_csv(tmp_path):
    nodes = analysis.fundamental_nodes(BAR, BeamModel())
    export.write_dxf(BAR, str(tmp_path / "bar.dxf"), nodes=nodes)
    export.write_profile_csv(BAR, str(tmp_path / "bar.csv"), nodes=nodes)
    dxf = (tmp_path / "bar.dxf").read_text()
    assert dxf.count("VERTEX") == 403 and dxf.strip().endswith("EOF") and dxf.count("\nLINE\n") == 2
    rows = (tmp_path / "bar.csv").read_text().splitlines()
    assert rows[2].startswith("x_mm") and len(rows) == 3 + 401


def test_tuning_map_signs():
    tm = analysis.tuning_map(BAR, BeamModel())
    # grinding near the centre lowers the fundamental; at the very ends it raises it
    assert tm.cents[0, -1] < 0 < tm.cents[0, 0]
