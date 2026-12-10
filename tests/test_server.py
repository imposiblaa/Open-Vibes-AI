import shutil
import time

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from openvibes.server.app import create_app  # noqa: E402

TOML = """
output = "out"
[tuning]
a4 = 442
ratios = [1, 4, 10]
[cut]
family = "spline"
[[bars]]
note = "F3"
length = 365
width = 57.15
[[bars]]
note = "C5"
length = 257
width = 44.45
"""


@pytest.fixture()
def client(tmp_path):
    (tmp_path / "p.toml").write_text(TOML)
    return TestClient(create_app(str(tmp_path / "p.toml")))


def test_project_and_bar(client):
    p = client.get("/api/project").json()
    assert [b["note"] for b in p["bars"]] == ["F3", "C5"] and p["bars"][0]["status"] == "not started"
    b = client.get("/api/bars/F3").json()
    assert b["profile"]["kind"] == "spline" and b["design"] is None
    assert client.get("/api/bars/Z9").status_code == 404


def test_evaluate_and_strike(client):
    prof = client.get("/api/bars/F3").json()["profile"]
    e = client.post("/api/evaluate", json={"note": "F3", "profile": prof, "families": True}).json()
    assert len(e["freqs"]) == 3 and len(e["errors_cents"]) == 3 and len(e["shapes"]) == 3
    assert set(e["family_shapes"]) == {"bending", "torsion", "lateral"}
    s = client.post("/api/strike", json={"note": "F3", "profile": prof, "at": 0.4}).json()
    assert s["modes"][0]["level_db"] == pytest.approx(0.0) and s["contact_ms"] > 0


@pytest.mark.skipif(shutil.which("ccx") is None, reason="CalculiX not installed")
def test_optimize_job_writes_files(client):
    job = client.post("/api/bars/F3/optimize", json={"use_3d": True}).json()["job"]
    for _ in range(240):
        v = client.get(f"/api/jobs/{job}").json()
        if v["status"] in ("done", "failed"):
            break
        time.sleep(0.5)
    assert v["status"] == "done", v
    assert max(abs(c) for c in v["result"]["errors_cents"]) <= 1.0
    files = client.get("/api/bars/F3/files").json()
    assert {"F3.json", "F3.step", "F3_side.dxf", "F3_strike.wav"} <= set(files)
    assert client.get("/api/bars/F3/files/F3.json").status_code == 200
    assert client.get("/api/bars/F3/files/..%2F..%2Fp.toml").status_code == 404
    assert client.get("/api/project").json()["bars"][0]["status"] == "3D verified"


@pytest.mark.skipif(shutil.which("ccx") is None, reason="CalculiX not installed")
def test_modes3d_after_design(client):
    assert client.get("/api/bars/F3/modes3d").status_code == 409
    job = client.post("/api/bars/F3/optimize", json={"use_3d": False}).json()["job"]
    for _ in range(240):
        if client.get(f"/api/jobs/{job}").json()["status"] in ("done", "failed"):
            break
        time.sleep(0.5)
    m = client.get("/api/bars/F3/modes3d").json()
    assert len(m["vertices"]) % 3 == 0 and len(m["quads"]) % 4 == 0
    fams = [x["family"] for x in m["modes"]]
    assert fams[0] == "bending" and "torsion" in fams
    assert len(m["modes"][0]["u"]) == len(m["vertices"])
