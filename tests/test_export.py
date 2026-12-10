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
    vol = gmsh.model.occ.getMass(3, gmsh.model.getEntities(3)[0][1])
    gmsh.finalize()
    assert vol == pytest.approx(BAR.volume(), rel=2e-3)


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
