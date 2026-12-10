"""Design a bar end to end: tune it, check it, strike it, and write its files."""

from __future__ import annotations

import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed

import numpy as np

from . import analysis, design, export, report, strike
from .beam import BeamModel
from .config import Project
from .optimize import tune
from .targets import BarSpec, cents


def design_bar(project: Project, bar: BarSpec, out_dir: str | None = None, log=print, files: bool = True) -> dict:
    t0 = time.perf_counter()
    out_dir = out_dir or os.path.join(project.out, bar.note)
    os.makedirs(out_dir, exist_ok=True)
    if log:
        log(f"{bar.note}: targets " + ", ".join(f"{t:.2f}" for t in bar.targets) + " Hz")
    from . import tunability as tb
    budget, tols, aim = tb.from_config(project.tunability)
    res = tune(bar, project.material, project.family, project.machining, project.tolerance_cents,
               use_3d=project.use_3d, family_kw=project.family_kw, log=log, clear_cents=project.keep_clear_cents)
    prof = res.profile
    model = BeamModel(project.material)
    trep = tb.report(prof, model, len(bar.targets), budget, tols)
    cnc_targets = None
    if aim == "apply" and np.max(np.abs(trep.bias)) > 0.5:
        # make the CNC file a little off target on purpose, so the expected errors
        # land in the middle of what hand tuning can correct
        cnc_targets = bar.targets * 2.0 ** (trep.bias / 1200.0)
        if log:
            log(f"  aiming the CNC {', '.join(f'{b:+.0f}' for b in trep.bias)} c for hand-tuning room")
        from .targets import BarSpec
        aimed = BarSpec(bar.note, bar.length, bar.width, bar.thickness, cnc_targets, bar.weights)
        res2 = tune(aimed, project.material, project.family, project.machining, project.tolerance_cents,
                    use_3d=project.use_3d, family_kw=project.family_kw, log=log, clear_cents=project.keep_clear_cents)
        res2.warnings = res.warnings + res2.warnings
        res, prof = res2, res2.profile
    full = model.solve(prof, n_modes=max(6, len(bar.targets) + 3))
    nodes = analysis.fundamental_nodes(prof, model)
    freqs = res.freqs_3d if res.freqs_3d is not None else res.freqs_1d

    # other modes near the tuned partials: 3D families when we have them, else 1D
    if res.freqs_3d is not None:
        others = [(m.freq, m.family, m.index) for m in res.fem3d.modes]
    else:
        others = full.all_modes()
    near = analysis.nearby_modes(freqs, others)

    override = {("bending", i): f for i, f in enumerate(freqs)}
    if res.freqs_3d is not None:
        for m in res.fem3d.modes:
            if m.family in ("bending", "torsion"):
                override.setdefault((m.family, m.index), m.freq)
    st = strike.simulate(prof, project.material, project.mallet, x_strike=project.strike_at * prof.length,
                         y_offset=project.strike_offset, damping=project.damping, freqs_override=override)
    tmap = analysis.tuning_map(prof, model, len(bar.targets))

    data = {
        "note": bar.note,
        "material": {"name": project.material.name, "E_MPa": project.material.E, "nu": project.material.nu,
                     "density_kg_m3": project.material.rho * 1e12},
        "profile": design.profile_to_dict(prof),
        "targets": bar.targets,
        "freqs": freqs,
        "freqs_1d": res.freqs_1d,
        "errors_cents": res.errors_cents,
        "model": res.model,
        "space_mapping": res.history,
        "min_thickness": prof.min_thickness(),
        "min_concave_radius": prof.min_concave_radius(),
        "nodes_mm": nodes,
        "nearby_modes": near,
        "other_modes": [{"freq": f, "family": fam, "index": i} for f, fam, i in others if fam != "bending"],
        "strike": {"mallet": st.mallet.name, "x_mm": st.x_strike, "offset_mm": st.y_offset,
                   "contact_ms": st.contact_ms, "peak_force_N": st.peak_force,
                   "partial_levels_db": st.partial_levels(len(bar.targets)),
                   "t60_s": [float(st.t60[i]) for i, f in enumerate(st.family) if f == "bending"][:len(bar.targets)]},
        "tuning_map": {"x_mm": tmap.x, "cents_per_0.1mm": tmap.cents, "advice": tmap.advice()},
        "warnings": res.warnings,
        "tunability": {
            "envelope_down_cents": trep.envelope.down, "envelope_up_cents": trep.envelope.up,
            "budget": vars(budget), "tolerances": vars(tols),
            "expected_error_mean": trep.spread.mean, "expected_error_std": trep.spread.std,
            "expected_error_p05": trep.spread.p05, "expected_error_p95": trep.spread.p95,
            "suggested_aim_cents": trep.bias, "fixable_fraction": trep.fixable_fraction,
            "fixable_with_aim": trep.fixable_with_bias, "aim_applied": cnc_targets is not None,
            "cnc_targets": cnc_targets,
        },
        "seconds": time.perf_counter() - t0,
    }
    if files:
        stem = os.path.join(out_dir, bar.note)
        design.save(stem + ".json", data)
        export.write_profile_csv(prof, stem + "_profile.csv", nodes=nodes)
        export.write_dxf(prof, stem + "_side.dxf", nodes=nodes)
        export.write_step(prof, stem + ".step")
        st.write_wav(stem + "_strike.wav", seconds=min(6.0, float(np.max(st.t60[:1])) * 0.3 + 2))
        report.bar_figure(stem + "_report.png", data, prof, full.bending, st, tmap)
    if log:
        log(f"{bar.note}: done in {data['seconds']:.1f}s  ->  {out_dir}")
        log(f"   hand-tunable by -{trep.envelope.down[0]:.0f}/+{trep.envelope.up[0]:.0f} c on the fundamental; "
            f"expected CNC error ±{trep.spread.std[0]:.0f} c; {100 * trep.fixable_fraction:.0f}% of bars fixable by hand")
        for wmsg in res.warnings:
            log(f"   WARNING: {wmsg}")
        for n_ in near:
            log(f"   note: {n_['family']} mode {n_['index'] + 1} at {n_['freq']:.0f} Hz is "
                f"{n_['cents_from_partial']:+.0f} cents from partial {n_['partial']}")
    return data


def _worker(args):
    project, note = args
    lines = []
    d = design_bar(project, project.bar(note), log=lines.append)
    return note, d, lines


def design_all(project: Project, notes=None, jobs: int | None = None, log=print) -> list[dict]:
    notes = notes or [b.note for b in project.bars]
    jobs = jobs or max(1, (os.cpu_count() or 2))
    results = {}
    # one thread per worker: several BLAS threads per process fight each other
    # (and multi-threaded SPOOLES in ccx is unreliable anyway)
    for var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[var] = "1"
    import multiprocessing as mp
    with ProcessPoolExecutor(jobs, mp_context=mp.get_context("spawn")) as ex:
        futs = {ex.submit(_worker, (project, n)): n for n in notes}
        for fut in as_completed(futs):
            note, d, lines = fut.result()
            results[note] = d
            if log:
                for ln in lines:
                    log(ln)
    rows = [results[n] for n in notes]
    os.makedirs(project.out, exist_ok=True)
    report.set_figure(os.path.join(project.out, "set_overview.png"), rows)
    _summary_csv(os.path.join(project.out, "summary.csv"), rows)
    return rows


def _summary_csv(path, rows):
    import csv

    n = max(len(r["targets"]) for r in rows)
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["note", "model"] + [f"f{k + 1}_Hz" for k in range(n)] + [f"err{k + 1}_cents" for k in range(n)]
                   + ["min_thickness_mm", "node_mm", "nearby_modes"])
        for r in rows:
            w.writerow([r["note"], r["model"]] + [f"{v:.3f}" for v in r["freqs"]] + [f"{v:+.2f}" for v in r["errors_cents"]]
                       + [f"{r['min_thickness']:.2f}", f"{r['nodes_mm'][0]:.2f}",
                          "; ".join(f"{m['family']}{m['index'] + 1}@{m['freq']:.0f}Hz" for m in r["nearby_modes"])])
