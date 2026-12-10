"""openvibes command line.

  openvibes init [DIR]                 write an example project file
  openvibes tune F3 [G3 ...]           design bars from the project file
  openvibes batch [-j N]               design every bar, in parallel
  openvibes check out/F3/F3.json       3D modal check of a saved design
  openvibes strike out/F3/F3.json      simulate a mallet strike, write a WAV
  openvibes feasibility                which ratios each bar can reach; suggests a schedule
  openvibes calibrate ...              material stiffness from a tap test
  openvibes measure rec.wav --note F3  partials, T60 and Q from a recording
  openvibes grind out/F3/F3.json --measured 176.1 703.0 1961   where to grind
  openvibes app                        the desktop app (own window, microphone tuning)
  openvibes ui                         the same interface served to a browser (e.g. on a home server)
  openvibes resonators                 resonator tube lengths
  openvibes tunability out/F3/F3.json  hand-tuning range vs expected CNC error
  openvibes resize                     blank sizes for bars that can't reach their targets
  openvibes listen F3                  strike the bar at the mic; get partials and what to grind
  openvibes widths --inches --candidates 1.5 1.625 1.75   pick widths that keep stray modes clear
  openvibes materials                  list material presets
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

import numpy as np

EXAMPLES = Path(__file__).parent / "examples"


def _project(args):
    from . import config

    path = args.config
    if not os.path.exists(path):
        sys.exit(f"no project file {path!r}: run `openvibes init` to make one, or pass -c FILE")
    p = config.load(path)
    if getattr(args, "no_3d", False):
        p.use_3d = False
    if getattr(args, "out", None):
        p.out = os.path.abspath(args.out)
    if getattr(args, "thickness", None):
        for b in p.bars:
            b.thickness = args.thickness
    return p


def cmd_init(args):
    dest = Path(args.dir)
    dest.mkdir(parents=True, exist_ok=True)
    for f in EXAMPLES.glob("*.toml"):
        target = dest / f.name
        if target.exists() and not args.force:
            print(f"exists, left alone: {target}")
            continue
        shutil.copy(f, target)
        print(f"wrote {target}")
    print("edit openvibes.toml, then: openvibes tune F3")


def cmd_tune(args):
    from .pipeline import design_bar

    p = _project(args)
    for note in args.notes:
        design_bar(p, p.bar(note))


def cmd_batch(args):
    from .pipeline import design_all

    p = _project(args)
    rows = design_all(p, args.notes or None, args.jobs)
    worst = max(rows, key=lambda r: np.max(np.abs(r["errors_cents"])))
    print(f"\n{len(rows)} bars -> {p.out}/summary.csv, set_overview.png")
    print(f"worst bar: {worst['note']} ({np.max(np.abs(worst['errors_cents'])):.2f} cents)")


def cmd_check(args):
    from . import design, fem3d

    d = design.load(args.design)
    r = fem3d.solve(d["profile_obj"], args.material or d["material"]["name"].replace(" (calibrated)", ""),
                    n_modes=args.modes)
    print(r.table())
    print(f"{r.n_nodes} nodes, {r.n_elements} elements, {r.seconds:.1f} s")


def cmd_strike(args):
    from . import design, strike

    d = design.load(args.design)
    prof = d["profile_obj"]
    override = {("bending", i): f for i, f in enumerate(d["freqs"])}
    for m in d.get("other_modes", []):
        if m["family"] == "torsion":
            override[("torsion", m["index"])] = m["freq"]
    mat = d["material"]
    from .materials import Material
    material = Material(mat["name"], mat["E_MPa"], mat["nu"], mat["density_kg_m3"] * 1e-12)
    s = strike.simulate(prof, material, args.mallet, speed=args.speed, x_strike=args.at * prof.length,
                        y_offset=args.offset, freqs_override=override)
    print(s.table(args.modes))
    out = args.wav or os.path.splitext(args.design)[0] + f"_{args.mallet}_{args.at:.2f}.wav"
    s.write_wav(out, seconds=args.seconds)
    print(f"wrote {out}")


def cmd_calibrate(args):
    from . import calibrate

    if args.wav:
        print("strongest peaks (Hz, dB):")
        for f, db in calibrate.peaks_from_wav(args.wav):
            print(f"  {f:9.2f}  {db:6.1f}")
        if not args.freq:
            return
    m = calibrate.from_tap(args.length, args.width, args.thickness, args.freq, args.material, args.mass)
    print(f"effective E = {m.E:.0f} MPa, density = {m.rho * 1e12:.0f} kg/m^3, nu = {m.nu}")
    print("put these in [material] as E_MPa / density_kg_m3 in your project file")


def cmd_feasibility(args):
    from . import feasibility

    p = _project(args)
    rows = feasibility.survey(p, args.notes or None, args.jobs, use_3d=args.with_3d)
    os.makedirs(p.out, exist_ok=True)
    feasibility.figure(os.path.join(p.out, "feasibility.png"), rows)
    feasibility.write_schedule(os.path.join(p.out, "suggested_schedule.toml"), p, rows)
    print(f"wrote {p.out}/feasibility.png and {p.out}/suggested_schedule.toml")


def cmd_ui(args):
    try:
        import uvicorn
    except ImportError:
        sys.exit("the UI needs its extras: pip install 'openvibes[ui]'")
    from .server.app import create_app

    path = os.path.abspath(args.config)
    if not os.path.exists(path):
        sys.exit(f"no project file {path!r}: run `openvibes init` first, or pass -c FILE")
    app = create_app(path, workers=args.workers)
    url = f"http://{'localhost' if args.host in ('127.0.0.1', '0.0.0.0') else args.host}:{args.port}"
    print(f"Open Vibes UI at {url}   (API docs at {url}/docs; Ctrl-C to stop)")
    if not args.no_browser:
        import threading
        import webbrowser
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


def _targets_for(args):
    if args.design:
        from . import design
        d = design.load(args.design)
        return d, np.asarray(d["targets"], float)
    if args.note:
        p = _project(args)
        return None, p.bar(args.note).targets
    return None, None


def cmd_measure(args):
    from . import measure

    d, targets = _targets_for(args)
    parts = measure.analyse_recording(args.wav, expected=list(targets) if targets is not None else None)
    print(f"{'Hz':>10} {'level':>7} {'T60 s':>7} {'Q':>7}" + ("   vs target" if targets is not None else ""))
    for k, p in enumerate(parts):
        t60 = f"{p.t60:7.1f}" if p.t60 else "      –"
        q = f"{p.q:7.0f}" if p.q else "      –"
        line = f"{p.freq:10.2f} {p.level_db:6.1f}dB {t60} {q}"
        if targets is not None and k < len(targets):
            line += f"   {1200 * np.log2(p.freq / targets[k]):+7.1f} c from {targets[k]:.2f}"
        print(line)
    qs = [round(p.q) for p in parts if p.q]
    if qs and targets is not None:
        print(f"\nfor your project file:\n[damping]\nq = {qs}")


def cmd_grind(args):
    from . import design, measure

    d = design.load(args.design)
    measured = args.measured
    if args.wav:
        measured = [p.freq for p in measure.analyse_recording(args.wav, expected=d["targets"])]
        print("measured from the recording: " + ", ".join(f"{f:.2f}" for f in measured) + " Hz")
    if not measured:
        sys.exit("give --measured F1 F2 F3 (Hz) or --wav RECORDING")
    tm = d["tuning_map"]
    from .beam import BeamModel
    from .materials import Material
    m = d["material"]
    model = BeamModel(Material(m["name"], m["E_MPa"], m["nu"], m["density_kg_m3"] * 1e-12))
    trim = measure.trim_sensitivity(d["profile_obj"], model, len(measured)) if not args.no_trim else None
    plan = measure.grind_plan(measured, d["targets"], tm["x_mm"], tm["cents_per_0.1mm"], weights=args.weights,
                              trim_cents_per_mm=trim)
    print(plan.text())
    print("\nThe plan is linear: grind about half of it, re-measure, and run this again.")


def cmd_resonators(args):
    from . import resonators as rz

    p = _project(args)
    print(f"closed-bottom tubes at {args.temp:g} °C (c = {rz.speed_of_sound(args.temp):.1f} m/s; "
          f"{rz.cents_per_degree(args.temp):.1f} cents per °C)")
    print(f"{'bar':>4} {'Hz':>9} {'ID mm':>7} {'length mm':>10}")
    rows = []
    for b in p.bars:
        dia = args.diameter or round(args.diameter_ratio * b.width, 1)
        t = rz.tube_for(b.note, float(b.targets[0]), dia, args.temp, args.end_correction)
        rows.append(t)
        print(f"{t.note:>4} {t.freq:9.2f} {t.inner_diameter_mm:7.1f} {t.length_mm:10.1f}")
    if args.csv:
        import csv
        with open(args.csv, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["note", "freq_hz", "inner_diameter_mm", "length_mm", "end_correction_mm"])
            for t in rows:
                w.writerow([t.note, f"{t.freq:.3f}", t.inner_diameter_mm, f"{t.length_mm:.1f}", f"{t.end_correction_mm:.1f}"])
        print(f"wrote {args.csv}")
    print("Cut each tube ~10 mm long and tune it with a sliding plug: the bar above the mouth lowers its pitch a little.")


def cmd_widths(args):
    from . import widths as wd

    p = _project(args)
    ws = [w * 25.4 if args.inches else w for w in args.candidates]
    trials = wd.survey(p, ws, args.notes or None, args.jobs)
    best = wd.best_per_bar(trials)
    print(f"{'bar':>4} " + " ".join(f"{w:>15.2f}" for w in ws) + "   suggested")
    for note in best:
        row = [t for t in trials if t.note == note]
        cells = " ".join(f"{t.clearance:6.0f}c ({t.worst_cents:4.1f})" for t in row)
        b = best[note]
        print(f"{note:>4} {cells}   {b.width:.2f} mm  ({b.nearest})")
    print("\neach cell: clearance of the nearest twisting/side mode from a partial (worst tuning error, cents)")
    if args.out:
        import csv
        with open(args.out, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["note", "width_mm", "worst_cents", "clearance_cents", "nearest", "suggested"])
            for t in trials:
                w.writerow([t.note, f"{t.width:.3f}", f"{t.worst_cents:.2f}", f"{t.clearance:.1f}", t.nearest,
                            int(best[t.note] is t)])
        print(f"wrote {args.out}")


def cmd_tunability(args):
    from . import design, tunability as tb
    from .beam import BeamModel
    from .materials import Material

    d = design.load(args.design)
    m = d["material"]
    model = BeamModel(Material(m["name"], m["E_MPa"], m["nu"], m["density_kg_m3"] * 1e-12))
    budget = tb.Budget(args.max_grind, args.max_trim)
    tol = tb.Tolerances(thickness_mm=args.thickness_tol, cut_depth_mm=args.cut_tol,
                        stiffness_pct=0.0 if args.tap_tested else 1.0, reference=args.reference)
    r = tb.report(d["profile_obj"], model, len(d["targets"]), budget, tol)
    print(r.text())
    print("\nwhere the error comes from (std, cents, partials 1/2/3):")
    for k, v in tb.error_budget(d["profile_obj"], model, len(d["targets"]), tol).items():
        print(f"  {k:>14}: " + "  ".join(f"{x:5.1f}" for x in v))


def cmd_resize(args):
    from . import feasibility, resize

    p = _project(args)
    notes = args.notes
    if not notes:
        print("finding the bars that can't reach their targets ...")
        rows = feasibility.survey(p, None, args.jobs, log=None)
        notes = [r.note for r in rows if not resize.fits(r, 0.0)]
        if not notes:
            print("every bar can reach its targets as it is")
            return
    th = args.thickness or None
    for n in notes:
        b = p.bar(n)
        opts = resize.suggest(b, p.material, p.family, p.machining, p.family_kw, th, jobs=args.jobs)
        print(f"{n}: now {b.length:g} x {b.width:g} x {b.thickness:g} mm")
        for o in opts:
            if o.reachable:
                same = abs(o.change_pct) < 0.01
                print(f"   {o.thickness:6.3f} mm stock: {'reachable as is' if same else f'length {o.length:.0f} mm ({o.change_pct:+.0f}%)'}")
            else:
                print(f"   {o.thickness:6.3f} mm stock: not reachable within -25%..+6% length")
    print("\nshorter or thicker bars reach higher 2nd/3rd partial ratios; the fundamental is then met by a deeper cut."
          "\nre-check width for the stray modes afterwards: openvibes widths")


def cmd_listen(args):
    """Terminal tuning loop: strike the bar, read the partials and the next step."""
    import json as _json
    import time as _time
    from . import design, listen, measure

    p = _project(args)
    b = p.bar(args.note)
    dpath = os.path.join(p.out, b.note, f"{b.note}.json")
    d = design.load(dpath) if os.path.exists(dpath) else None
    if args.list_devices:
        for dv in listen.devices():
            print(f"{dv['index']:>3} {'*' if dv['default'] else ' '} {dv['name']} ({dv['rate']:.0f} Hz)")
        return
    targets = np.asarray(b.targets, float)
    trim = None
    if d is not None and not args.no_trim:
        from .beam import BeamModel
        trim = measure.trim_sensitivity(d["profile_obj"], BeamModel(p.material), len(targets))
    logp = os.path.join(p.out, b.note, f"{b.note}_tuning_log.json")
    os.makedirs(os.path.dirname(logp), exist_ok=True)
    done = {"n": 0}

    def on_strike(x, rate):
        parts = measure.analyse_recording(x, rate, expected=list(targets))
        rows = []
        print(f"\nstrike {done['n'] + 1}:")
        measured = []
        for k, t in enumerate(targets):
            near = [q for q in parts if abs(1200 * np.log2(q.freq / t)) < 120]
            q = min(near, key=lambda q: abs(q.freq - t)) if near else None
            measured.append(q.freq if q else None)
            c = 1200 * np.log2(q.freq / t) if q else None
            rows.append({"partial": k + 1, "target": t, "freq": q.freq if q else None, "cents": c,
                         "t60": q.t60 if q else None})
            print(f"  partial {k + 1}: " + (f"{q.freq:9.2f} Hz  {c:+6.1f} c" if q else "    not heard"))
        plan = None
        if d is not None and all(m is not None for m in measured):
            tm = d["tuning_map"]
            gp = measure.grind_plan(measured, targets, tm["x_mm"], tm["cents_per_0.1mm"], weights=[6, 2, 1],
                                    trim_cents_per_mm=trim)
            plan = {"steps": [vars(s_) for s_ in gp.steps], "trim_mm": gp.trim_mm, "predicted_cents": list(gp.predicted_cents)}
            if gp.trim_mm:
                print(f"  -> trim {gp.trim_mm:.2f} mm off each end")
            for st in gp.steps:
                print(f"  -> grind {st.depth_mm:.2f} mm at {st.x_mm:.0f} mm from each end")
            if not gp.steps and not gp.trim_mm:
                print("  -> nothing to remove")
        log_ = _json.load(open(logp)) if os.path.exists(logp) else []
        log_.append({"time": _time.time(), "label": None, "partials": rows, "plan": plan})
        _json.dump(design._clean(log_), open(logp, "w"), indent=1)
        done["n"] += 1

    mic = listen.Microphone(on_strike, device=args.device, seconds=args.seconds).start()
    print(f"listening on {mic.rate} Hz input; strike {b.note} (targets {', '.join(f'{t:.2f}' for t in targets)} Hz)."
          + (" Ctrl-C to stop." if not args.strikes else ""))
    try:
        while not args.strikes or done["n"] < args.strikes:
            _time.sleep(0.1)
    except KeyboardInterrupt:
        pass
    mic.stop()


def cmd_app(args):
    from . import desktop

    path = os.path.abspath(args.config)
    if not os.path.exists(path):
        here = os.path.dirname(path)
        print(f"no project file at {path}: writing the example project there")
        cmd_init(argparse.Namespace(dir=here, force=False))
    desktop.run(path, workers=args.workers, browser=args.browser)


def cmd_materials(args):
    from .materials import MATERIALS

    for m in MATERIALS.values():
        print(f"{m.name:<10} E {m.E:>8.0f} MPa   nu {m.nu:.2f}   density {m.rho * 1e12:>6.0f} kg/m^3")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="openvibes", description="Design and tune mallet-percussion bars.")
    ap.add_argument("-c", "--config", default="openvibes.toml", help="project file (default openvibes.toml)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="write example project files")
    s.add_argument("dir", nargs="?", default=".")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_init)

    for name, fn, hlp in (("tune", cmd_tune, "design the named bars"), ("batch", cmd_batch, "design every bar")):
        s = sub.add_parser(name, help=hlp)
        s.add_argument("notes", nargs="+" if name == "tune" else "*")
        s.add_argument("--no-3d", action="store_true", help="1D model only (seconds, ~10-25 cents less accurate)")
        s.add_argument("--out", help="output folder (default from the project file)")
        if name == "batch":
            s.add_argument("-j", "--jobs", type=int, default=None)
        s.set_defaults(fn=fn)

    s = sub.add_parser("check", help="3D modal analysis of a saved design")
    s.add_argument("design")
    s.add_argument("--modes", type=int, default=14)
    s.add_argument("--material")
    s.set_defaults(fn=cmd_check)

    s = sub.add_parser("strike", help="simulate a mallet strike on a saved design")
    s.add_argument("design")
    s.add_argument("--mallet", default="medium", choices=["soft", "medium", "hard", "rubber"])
    s.add_argument("--at", type=float, default=0.5, help="strike position, fraction of length (0.5 = centre)")
    s.add_argument("--offset", type=float, default=0.0, help="mm off the centreline (excites twisting)")
    s.add_argument("--speed", type=float, default=1.5, help="mallet speed, m/s")
    s.add_argument("--seconds", type=float, default=4.0)
    s.add_argument("--modes", type=int, default=10)
    s.add_argument("--wav")
    s.set_defaults(fn=cmd_strike)

    s = sub.add_parser("calibrate", help="effective stiffness from a tap test of an uncut blank")
    s.add_argument("--length", type=float, required=True)
    s.add_argument("--width", type=float, required=True)
    s.add_argument("--thickness", type=float, required=True)
    s.add_argument("--freq", type=float, help="measured lowest partial, Hz")
    s.add_argument("--mass", type=float, help="blank mass, g (sets density)")
    s.add_argument("--material", default="6061-T6")
    s.add_argument("--wav", help="recording of the tap, to read its peaks")
    s.set_defaults(fn=cmd_calibrate)

    s = sub.add_parser("feasibility", help="which partial ratios each bar can reach")
    s.add_argument("notes", nargs="*")
    s.add_argument("-j", "--jobs", type=int, default=None)
    s.add_argument("--with-3d", action="store_true", help="check the range's ends in 3D (slower, more exact)")
    s.add_argument("--thickness", type=float, help="try a different stock thickness for every bar, mm")
    s.add_argument("--out")
    s.set_defaults(fn=cmd_feasibility)

    s = sub.add_parser("ui", help="open the graphical interface in your browser")
    s.add_argument("--host", default="127.0.0.1", help="address to listen on (e.g. your tailnet IP)")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--workers", type=int, default=2, help="3D jobs at once")
    s.add_argument("--no-browser", action="store_true")
    s.set_defaults(fn=cmd_ui)

    s = sub.add_parser("measure", help="partials, decay times and Q from a recording of a struck bar")
    s.add_argument("wav")
    s.add_argument("--design", help="compare with a saved design's targets")
    s.add_argument("--note", help="compare with this bar's targets in the project file")
    s.set_defaults(fn=cmd_measure)

    s = sub.add_parser("grind", help="where to grind a machined bar to bring it onto pitch")
    s.add_argument("design", help="the bar's saved design (out/<note>/<note>.json)")
    s.add_argument("--measured", type=float, nargs="+", help="measured partials, Hz")
    s.add_argument("--wav", help="or a recording of the bar")
    s.add_argument("--weights", type=float, nargs="+", default=[3, 2, 1])
    s.add_argument("--no-trim", action="store_true", help="don't suggest shortening the bar")
    s.set_defaults(fn=cmd_grind)

    s = sub.add_parser("resonators", help="resonator tube lengths for every bar")
    s.add_argument("--diameter", type=float, help="inner diameter for every tube, mm (default: a fraction of the bar width)")
    s.add_argument("--diameter-ratio", type=float, default=0.85, help="tube ID as a fraction of bar width (default 0.85)")
    s.add_argument("--temp", type=float, default=21.0, help="air temperature, °C")
    s.add_argument("--end-correction", type=float, default=0.61, help="end correction, in tube radii")
    s.add_argument("--csv")
    s.set_defaults(fn=cmd_resonators)

    s = sub.add_parser("widths", help="pick bar widths that keep untuned modes clear of the partials")
    s.add_argument("notes", nargs="*")
    s.add_argument("--candidates", type=float, nargs="+", required=True, help="stock widths to try (mm, or inches with --inches)")
    s.add_argument("--inches", action="store_true")
    s.add_argument("--thickness", type=float, help="try a different stock thickness, mm")
    s.add_argument("-j", "--jobs", type=int)
    s.add_argument("--out", help="write every trial to this CSV")
    s.set_defaults(fn=cmd_widths)

    s = sub.add_parser("tunability", help="how far a design can be hand-tuned, and how far off the CNC will leave it")
    s.add_argument("design")
    s.add_argument("--max-grind", type=float, default=0.6, help="deepest grind at one spot, mm")
    s.add_argument("--max-trim", type=float, default=2.0, help="most trimmed off each end, mm")
    s.add_argument("--thickness-tol", type=float, default=0.05, help="stock thickness tolerance (1 sigma), mm")
    s.add_argument("--cut-tol", type=float, default=0.03, help="cut depth error (1 sigma), mm")
    s.add_argument("--reference", choices=["cut-face", "top"], default="cut-face",
                   help="CNC zeroed on the face being cut (stock error goes into the centre) or on the playing surface")
    s.add_argument("--tap-tested", action="store_true", help="stock stiffness measured (no batch spread)")
    s.set_defaults(fn=cmd_tunability)

    s = sub.add_parser("resize", help="suggest blank sizes for bars that can't reach their targets")
    s.add_argument("notes", nargs="*", help="bars to check (default: every bar that's out of reach)")
    s.add_argument("--thickness", type=float, nargs="+", help="stock thicknesses to consider, mm")
    s.add_argument("-j", "--jobs", type=int)
    s.set_defaults(fn=cmd_resize)

    s = sub.add_parser("listen", help="listen to a struck bar through the mic and say what to grind")
    s.add_argument("note", nargs="?", default="F3")
    s.add_argument("--device", type=lambda v: int(v) if v.isdigit() else v, help="input device index or name (see --list-devices)")
    s.add_argument("--list-devices", action="store_true")
    s.add_argument("--seconds", type=float, default=3.0, help="how long to record after each strike")
    s.add_argument("--strikes", type=int, default=0, help="stop after this many strikes (0 = until Ctrl-C)")
    s.add_argument("--no-trim", action="store_true")
    s.set_defaults(fn=cmd_listen)

    s = sub.add_parser("app", help="the desktop app: everything, including tuning by microphone, in its own window")
    s.add_argument("--browser", action="store_true", help="use your browser instead of a desktop window")
    s.add_argument("--workers", type=int, default=2, help="3D jobs at once")
    s.set_defaults(fn=cmd_app)

    s = sub.add_parser("materials", help="list material presets")
    s.set_defaults(fn=cmd_materials)

    args = ap.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
