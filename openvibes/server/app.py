"""FastAPI app: the project, live 1D evaluation, jobs, strike data, and files.

Everything the UI shows comes from the same engine functions the CLI uses, and
results live as plain files next to the project's TOML (out/<note>/<note>.json),
so the CLI and the UI always agree."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import analysis, config, design, strike
from ..beam import BeamModel
from ..materials import Material
from ..optimize import FAMILIES, Machining, tune
from ..targets import BarSpec, cents
from .jobs import JobQueue

STATIC = Path(__file__).parent / "static"


def _clean(o):
    return design._clean(o)


class ProfileIn(BaseModel):
    kind: str
    length: float
    width: float
    thickness: float
    params: dict[str, Any] = {}
    samples: dict[str, list[float]] | None = None


class EvaluateIn(BaseModel):
    note: str | None = None
    profile: ProfileIn
    n_partials: int = 3
    shapes: bool = True
    families: bool = False   # also return torsion / lateral shapes (mode viewer)


class StrikeIn(BaseModel):
    profile: ProfileIn
    note: str | None = None
    mallet: str = "medium"
    mass_g: float | None = None
    exponent: float | None = None
    contact_ms: float | None = None
    speed: float = 1.5
    at: float = 0.5
    offset_mm: float = 0.0
    use_saved_freqs: bool = True


class OptimizeIn(BaseModel):
    use_3d: bool = True
    family: str | None = None
    start: ProfileIn | None = None


class AnalyzeIn(BaseModel):
    rate: int
    samples_b64: str                # little-endian float32 PCM, mono
    weights: list[float] = [6, 2, 1]   # the fundamental first
    allow_trim: bool = True
    label: str | None = None        # e.g. "after grinding 0.2 mm at 150 mm"


class GrindIn(BaseModel):
    measured: list[float]
    weights: list[float] = [3, 2, 1]
    allow_trim: bool = True


class SaveIn(BaseModel):
    profile: ProfileIn


def create_app(project_path: str, workers: int = 2) -> FastAPI:
    app = FastAPI(title="Open Vibes AI", version="0.1.0",
                  description="Design and tune mallet-percussion bars. Interactive docs for every endpoint below.")
    state = {"project": config.load(project_path), "path": project_path}
    jobs = JobQueue(workers)

    @app.middleware("http")
    async def no_stale_page(request, call_next):
        # the page itself must always be fresh after an update; its assets have hashed names
        resp = await call_next(request)
        if not request.url.path.startswith(("/assets/", "/api/bars/")):
            resp.headers["Cache-Control"] = "no-cache"
        return resp

    def project() -> config.Project:
        return state["project"]

    def bar(note: str) -> BarSpec:
        try:
            return project().bar(note)
        except KeyError as e:
            raise HTTPException(404, str(e))

    def saved(note: str) -> dict | None:
        p = Path(project().out) / note / f"{note}.json"
        if not p.exists():
            return None
        return json.loads(p.read_text())

    def model() -> BeamModel:
        return BeamModel(project().material)

    def starting_profile(b: BarSpec) -> dict:
        fam = FAMILIES[project().family](b, project().machining, **project().family_kw)
        return design.profile_to_dict(fam.build(fam.default_start()))

    def bar_row(b: BarSpec) -> dict:
        d = saved(b.note)
        row = {"note": b.note, "length": b.length, "width": b.width, "thickness": b.thickness,
               "targets": b.targets, "ratios": b.ratios, "status": "not started"}
        if d:
            row |= {"status": "3D verified" if d["model"] == "3d" else "1D optimized", "freqs": d["freqs"],
                    "errors_cents": d["errors_cents"], "min_thickness": d["min_thickness"],
                    "nearby_modes": d["nearby_modes"], "kind": d["profile"]["kind"],
                    "warnings": d.get("warnings", []), "space_mapping": d.get("space_mapping", []),
                    "tunability": d.get("tunability")}
        return row

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    # ------------------------------------------------------------------ project
    @app.get("/api/project")
    def get_project():
        p = project()
        m = p.material
        return _clean({
            "path": state["path"], "out": p.out, "a4": p.a4, "family": p.family,
            "material": {"name": m.name, "E_MPa": m.E, "nu": m.nu, "density_kg_m3": m.rho * 1e12},
            "machining": vars(p.machining), "tolerance_cents": p.tolerance_cents, "use_3d": p.use_3d,
            "strike": {"mallet": p.mallet.name, "at": p.strike_at, "offset_mm": p.strike_offset},
            "mallets": {k: vars(v) for k, v in strike.MALLETS.items()},
            "bars": [bar_row(b) for b in p.bars],
        })

    @app.post("/api/project/reload")
    def reload_project():
        state["project"] = config.load(state["path"])
        return {"ok": True}

    @app.get("/api/bars/{note}")
    def get_bar(note: str):
        b = bar(note)
        d = saved(note)
        return _clean(bar_row(b) | {"profile": d["profile"] if d else starting_profile(b), "design": d})

    # --------------------------------------------------------------- evaluate
    @app.post("/api/evaluate")
    def evaluate(req: EvaluateIn):
        prof = design.profile_from_dict(req.profile.model_dump())
        # live path (called ~30x/s while dragging): a coarser 1D mesh, within
        # ~0.3 cent of the full one, and no axial modes (always far above)
        m = BeamModel(project().material, n_elements=120)
        from ..beam import BeamResult
        res = BeamResult(prof, m.material, m.bending(prof, req.n_partials + 1),
                         lateral=m.bending(prof, 2, lateral=True), torsion=m.torsion(prof, 3))
        f = res.partials(req.n_partials)
        out = {"freqs": f, "ratios": f / f[0], "min_thickness": prof.min_thickness(),
               "min_concave_radius": prof.min_concave_radius(), "nodes_mm": res.bending.nodes(0),
               "others": [{"family": fam, "index": i, "freq": fr} for fr, fam, i in res.all_modes() if fam != "bending"]}
        if req.note:
            b = bar(req.note)
            n = min(len(b.targets), req.n_partials)
            out["targets"] = b.targets[:n]
            # space-mapping correction from this bar's last 3D check, so the live
            # numbers estimate what CalculiX would say (exact at the checked design)
            d = saved(req.note)
            corr = np.ones(n)
            if d and d.get("model") == "3d" and len(d.get("freqs_1d", [])) >= n:
                f_live_saved = m.partials(design.profile_from_dict(d["profile"]), n)
                corr = np.asarray(d["freqs"][:n]) / f_live_saved
                out["correction"] = "3d"
            f = f.copy()
            f[:n] = f[:n] * corr
            out["freqs"], out["ratios"] = f, f / f[0]
            out["correction_cents"] = cents(corr, 1.0)
            out["errors_cents"] = cents(f[:n], b.targets[:n])
            out["nearby"] = analysis.nearby_modes(f[:n], res.all_modes())
        if req.shapes:
            xs = np.linspace(0, prof.length, 161)
            out["x"] = xs
            out["h"] = prof.h(xs)
            out["shapes"] = [np.interp(xs, res.bending.x, s / np.max(np.abs(s))) for s in res.bending.shapes[:req.n_partials]]
            if req.families:
                fs = {}
                for fam in (res.bending, res.torsion, res.lateral):
                    fs[fam.name] = [{"freq": float(fr) * (float(out["freqs"][k] / res.bending.freqs[k])
                                                          if fam.name == "bending" and k < len(out["freqs"]) else 1.0),
                                     "shape": np.interp(xs, fam.x, sh / np.max(np.abs(sh)))}
                                    for k, (fr, sh) in enumerate(zip(fam.freqs, fam.shapes))]
                out["family_shapes"] = fs
            mach = project().machining
            out["limits"] = {"min_thickness": mach.min_thickness, "tool_radius": mach.tool_radius}
        return _clean(out)

    # ----------------------------------------------------------------- strike
    @app.post("/api/strike")
    def do_strike(req: StrikeIn):
        prof = design.profile_from_dict(req.profile.model_dump())
        mal = strike.MALLETS.get(req.mallet, strike.MALLETS["medium"])
        if req.mass_g or req.exponent or req.contact_ms:
            mal = strike.Mallet("custom", req.mass_g or mal.mass_g, req.exponent or mal.exponent,
                                req.contact_ms or mal.contact_ms)
        override = None
        if req.note and req.use_saved_freqs:
            d = saved(req.note)
            if d and design.profile_to_dict(prof)["params"] == d["profile"]["params"]:
                override = {("bending", i): f for i, f in enumerate(d["freqs"])}
                for mm in d.get("other_modes", []):
                    if mm["family"] == "torsion":
                        override[("torsion", mm["index"])] = mm["freq"]
        s = strike.simulate(prof, project().material, mal, speed=req.speed, x_strike=req.at * prof.length,
                            y_offset=req.offset_mm, damping=project().damping, freqs_override=override)
        w = 2 * np.pi * s.freqs
        # everything the browser needs to synthesise the sound itself (Web Audio):
        # each mode's frequency, starting velocity amplitude at the pickup, decay rate and phase
        amp = s.pickup * s.amplitude * w
        modes = [{"freq": float(s.freqs[i]), "family": s.family[i], "index": s.index[i],
                  "level_db": float(s.energy_db[i]), "t60": float(s.t60[i]), "sigma": float(s.sigma[i]),
                  "amp": float(amp[i]), "phase": float(s.phase[i])} for i in np.argsort(s.freqs)]
        step = max(1, len(s.force_t) // 400)
        return _clean({"modes": modes, "contact_ms": s.contact_ms, "peak_force": s.peak_force,
                       "force_t_ms": s.force_t[::step] * 1e3, "force_N": s.force[::step],
                       "mallet": vars(mal), "x_mm": s.x_strike, "used_3d_freqs": override is not None,
                       "nodes": {f"partial {k + 1}": model().bending(prof, 3).nodes(k) for k in range(3)}})

    # ------------------------------------------------------------------- jobs
    def _optimize_job(note, req: OptimizeIn):
        def run(log):
            from ..pipeline import design_bar
            p = project()
            if req.family:
                p = config.Project(**(vars(p) | {"family": req.family}))
            if not req.use_3d:
                p = config.Project(**(vars(p) | {"use_3d": False}))
            d = design_bar(p, p.bar(note), log=log)
            return {"note": note, "errors_cents": d["errors_cents"], "model": d["model"]}
        return run

    @app.post("/api/bars/{note}/optimize")
    def optimize(note: str, req: OptimizeIn):
        bar(note)
        job = jobs.submit("optimize", f"Design {note}", _optimize_job(note, req))
        return {"job": job.id}

    @app.post("/api/bars/{note}/save")
    def save(note: str, req: SaveIn):
        """Accept a hand-edited profile: check it in 3D and write all its files."""
        bar(note)
        prof_d = req.profile.model_dump()

        def run(log):
            from .. import fem3d
            from ..pipeline import design_bar
            p = project()
            prof = design.profile_from_dict(prof_d)
            # reuse the pipeline with a fixed profile: stub out tuning
            import openvibes.pipeline as pl
            from ..optimize import TuneResult
            b = p.bar(note)
            m = BeamModel(p.material)
            f1 = m.partials(prof, len(b.targets))
            res = TuneResult(b, prof, np.zeros(0), f1, cents(f1, b.targets), "1d")
            if p.use_3d:
                log("checking in 3D ...")
                r3 = fem3d.solve(prof, p.material, n_modes=max(10, 3 * len(b.targets) + 4))
                res.freqs_3d = r3.partials(len(b.targets))
                res.errors_cents = cents(res.freqs_3d, b.targets)
                res.model, res.fem3d = "3d", r3
            orig = pl.tune
            pl.tune = lambda *a, **k: res
            try:
                d = design_bar(p, b, log=log)
            finally:
                pl.tune = orig
            return {"note": note, "errors_cents": d["errors_cents"], "model": d["model"]}

        job = jobs.submit("save", f"Save {note}", run)
        return {"job": job.id}

    @app.post("/api/batch")
    def batch(use_3d: bool = True):
        def run(log):
            from ..pipeline import design_all
            p = project()
            if not use_3d:
                p = config.Project(**(vars(p) | {"use_3d": False}))
            rows = design_all(p, log=log, jobs=max(1, (os.cpu_count() or 2) - 1))
            return {"bars": len(rows)}
        job = jobs.submit("batch", "Design every bar", run)
        return {"job": job.id}

    @app.get("/api/jobs")
    def list_jobs():
        return jobs.list()

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str, since: int = 0):
        j = jobs.get(job_id)
        if not j:
            raise HTTPException(404, "no such job")
        return _clean(j.view(since))

    @app.websocket("/api/jobs/{job_id}/ws")
    async def job_ws(ws: WebSocket, job_id: str):
        await ws.accept()
        j = jobs.get(job_id)
        if not j:
            await ws.close(code=4404)
            return
        sent = 0
        try:
            while True:
                view = j.view(sent)
                sent = view["log_len"]
                await ws.send_text(json.dumps(_clean(view)))
                if j.status in ("done", "failed"):
                    break
                await asyncio.sleep(0.3)
        except WebSocketDisconnect:
            return
        await ws.close()

    @app.post("/api/bars/{note}/grind")
    def grind(note: str, req: GrindIn):
        from .. import measure
        d = saved(note)
        if not d:
            raise HTTPException(409, "design this bar first")
        tm = d["tuning_map"]
        trim = measure.trim_sensitivity(design.profile_from_dict(d["profile"]), model(), len(req.measured)) \
            if req.allow_trim else None
        plan = measure.grind_plan(req.measured, d["targets"], tm["x_mm"], tm["cents_per_0.1mm"], weights=req.weights,
                                  trim_cents_per_mm=trim)
        return _clean({"steps": [vars(s) for s in plan.steps], "trim_mm": plan.trim_mm, "start_cents": plan.start_cents,
                       "predicted_cents": plan.predicted_cents, "notes": plan.notes, "text": plan.text()})

    def _log_path(note):
        return Path(project().out) / note / f"{note}_tuning_log.json"

    def _analyse(note, x, rate, weights=(6, 2, 1), allow_trim=True, label=None):
        import time as _t
        from .. import measure
        b = bar(note)
        targets = np.asarray(b.targets, float)
        parts = measure.analyse_recording(x, rate, expected=list(targets))
        rows = []
        for k, t in enumerate(targets):
            near = [p for p in parts if abs(1200 * np.log2(p.freq / t)) < 120]
            p = min(near, key=lambda p: abs(p.freq - t)) if near else None
            rows.append({"partial": k + 1, "target": t, "freq": p.freq if p else None,
                         "cents": float(cents(p.freq, t)) if p else None,
                         "level_db": p.level_db if p else None, "t60": p.t60 if p else None, "q": p.q if p else None})
        fq, db = measure.spectrum_db(x, rate)
        plan = None
        d = saved(note)
        measured = [r["freq"] for r in rows]
        if d and all(m is not None for m in measured):
            tm = d["tuning_map"]
            trim = measure.trim_sensitivity(design.profile_from_dict(d["profile"]), model(), len(measured)) \
                if allow_trim else None
            gp = measure.grind_plan(measured, targets, tm["x_mm"], tm["cents_per_0.1mm"], weights=list(weights),
                                    trim_cents_per_mm=trim)
            plan = {"steps": [vars(s_) for s_ in gp.steps], "trim_mm": gp.trim_mm,
                    "predicted_cents": gp.predicted_cents, "notes": gp.notes}
        entry = {"time": _t.time(), "label": label, "partials": rows, "plan": plan,
                 "rms": float(np.sqrt(np.mean(np.asarray(x, float) ** 2))), "seconds": len(x) / rate}
        lp = _log_path(note)
        lp.parent.mkdir(parents=True, exist_ok=True)
        log_ = json.loads(lp.read_text()) if lp.exists() else []
        log_.append(_clean(entry))
        lp.write_text(json.dumps(log_, indent=1))
        return _clean(entry | {"spectrum": {"f": fq, "db": db}, "designed": d is not None})

    @app.post("/api/bars/{note}/analyze")
    def analyze(note: str, req: AnalyzeIn):
        """A recorded strike in (from the browser's microphone), its partials and a grind plan out."""
        import base64
        x = np.frombuffer(base64.b64decode(req.samples_b64), dtype="<f4").astype(float)
        if len(x) < req.rate * 0.3:
            raise HTTPException(400, "recording too short")
        return _analyse(note, x, req.rate, req.weights, req.allow_trim, req.label)

    # ---- this computer's microphone (PortAudio): for the desktop app window
    @app.get("/api/mic/devices")
    def mic_devices():
        try:
            from .. import listen
            return {"available": True, "devices": listen.devices()}
        except Exception as e:
            return {"available": False, "error": str(e), "devices": []}

    @app.websocket("/api/mic/ws")
    async def mic_ws(ws: WebSocket, note: str, device: str | None = None, weights: str = "6,2,1",
                     trim: bool = True):
        """Open the local mic; stream level + spectrum ~10x/s, and an analysis per strike.
        The client may send {"label": "..."} to tag the next strike."""
        from .. import listen
        await ws.accept()
        loop = asyncio.get_running_loop()
        out: asyncio.Queue = asyncio.Queue()
        w = [float(v) for v in weights.split(",")]
        state = {"label": None}

        def on_strike(x, rate):
            loop.call_soon_threadsafe(out.put_nowait, {"type": "busy"})
            try:
                res = _analyse(note, x, rate, w, trim, state["label"])
                state["label"] = None
                loop.call_soon_threadsafe(out.put_nowait, {"type": "analysis", "analysis": res})
            except Exception as e:
                loop.call_soon_threadsafe(out.put_nowait, {"type": "error", "error": str(e)})

        dev = int(device) if device and device.isdigit() else (device or None)
        try:
            mic = listen.Microphone(on_strike, device=dev).start()
        except Exception as e:
            await ws.send_text(json.dumps({"type": "error", "error": f"couldn't open the microphone: {e}"}))
            await ws.close()
            return

        async def reader():
            while True:
                msg = json.loads(await ws.receive_text())
                if "label" in msg:
                    state["label"] = msg["label"] or None

        rd = asyncio.create_task(reader())
        try:
            await ws.send_text(json.dumps({"type": "open", "rate": mic.rate}))
            while not rd.done():
                try:
                    item = await asyncio.wait_for(out.get(), timeout=0.1)
                    await ws.send_text(json.dumps(item))
                except asyncio.TimeoutError:
                    sp = mic.spectrum()
                    if sp is not None:
                        await ws.send_text(json.dumps({"type": "level", "rms": mic.detector.level,
                                                       "f": np.round(sp[0], 1).tolist(),
                                                       "db": np.round(sp[1], 1).tolist()}))
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            rd.cancel()
            mic.stop()

    @app.get("/api/bars/{note}/tuning_log")
    def tuning_log(note: str):
        lp = _log_path(note)
        return json.loads(lp.read_text()) if lp.exists() else []

    @app.delete("/api/bars/{note}/tuning_log")
    def clear_tuning_log(note: str):
        lp = _log_path(note)
        if lp.exists():
            lp.unlink()
        return {"ok": True}

    @app.get("/api/set.zip")
    def set_zip():
        import io
        import zipfile
        from fastapi.responses import StreamingResponse
        out = Path(project().out)
        if not out.exists():
            raise HTTPException(404, "nothing designed yet")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(out.rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(out))
        buf.seek(0)
        return StreamingResponse(buf, media_type="application/zip",
                                 headers={"Content-Disposition": 'attachment; filename="openvibes-set.zip"'})

    # ------------------------------------------------------------------ files
    @app.get("/api/bars/{note}/modes3d")
    def modes3d(note: str):
        """Full 3D mode shapes of the saved design (CalculiX), cached next to it."""
        from .. import fem3d
        bar(note)
        d = saved(note)
        if not d:
            raise HTTPException(409, "design this bar first")
        folder = Path(project().out) / note
        cache = folder / f"{note}_modes3d.json"
        src = folder / f"{note}.json"
        if cache.exists() and cache.stat().st_mtime >= src.stat().st_mtime:
            return JSONResponse(json.loads(cache.read_text()))
        out = fem3d.mode_shapes(design.profile_from_dict(d["profile"]), project().material, n_modes=12)
        cache.write_text(json.dumps(out))
        return JSONResponse(out)

    @app.get("/api/bars/{note}/files")
    def list_files(note: str):
        d = Path(project().out) / note
        return sorted(f.name for f in d.iterdir()) if d.exists() else []

    @app.get("/api/bars/{note}/files/{name}")
    def get_file(note: str, name: str):
        d = (Path(project().out) / note).resolve()
        f = (d / name).resolve()
        if f.parent != d or not f.exists():
            raise HTTPException(404, "no such file")
        return FileResponse(f, filename=name)

    @app.get("/api/set/{name}")
    def set_file(name: str):
        f = (Path(project().out) / name).resolve()
        if f.parent != Path(project().out).resolve() or not f.exists():
            raise HTTPException(404, "no such file")
        return FileResponse(f, filename=name)

    # --------------------------------------------------------------- the UI
    if STATIC.exists() and (STATIC / "index.html").exists():
        app.mount("/", StaticFiles(directory=STATIC, html=True), name="ui")
    else:
        @app.get("/")
        def no_ui():
            return JSONResponse({"message": "UI not built: cd frontend && npm install && npm run build. API docs at /docs."})

    return app
