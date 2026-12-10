# Open Vibes AI

Design tools for vibraphone bars, and for marimba, xylophone and other mallet-percussion bars. You pick a material and the partials you want. It finds an undercut that hits them, checks the result in 3D, simulates a mallet strike, and writes files for CAM.

It's built on plain, standard tools, with no FreeCAD:

| piece | tool |
|---|---|
| fast model (~3 ms per design) | a 1D Timoshenko beam finite-element model, NumPy/SciPy |
| ground truth (~2 s per design) | [gmsh](https://gmsh.info) hex mesh → [CalculiX](http://www.calculix.de) `ccx` 3D modal solve |
| optimizer | SciPy least squares, corrected against 3D by space mapping |
| outputs | CSV, DXF (R12), STEP (ISO 10303), WAV, PNG reports |

## Install

You need Python 3.11+ and CalculiX on your `PATH` as `ccx`:

- Debian/Ubuntu: `sudo apt install calculix-ccx`
- Nix: `nix develop`, using the flake in this repo

Then, from a clone:

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e '.[fem3d,dev]'
pytest            # ~1.5 min; the 3D tests are skipped if ccx is missing
```

## Use

```bash
mkdir mybars && cd mybars
openvibes init                 # writes openvibes.toml (+ legacy-schedule.toml)
openvibes feasibility          # which partial ratios each bar can reach; suggests a schedule
openvibes tune F3              # design one bar: ~10 s
openvibes batch -j 4           # every bar in the file, in parallel
openvibes strike out/F3/F3.json --mallet soft --at 0.4   # hit it, write a WAV
openvibes check out/F3/F3.json # full 3D mode table for a saved design
openvibes calibrate --length 365 --width 57.15 --thickness 12.7 --freq 492.1 --mass 712
```

Each bar writes `out/<note>/`:

- `<note>.json`: everything (profile, partials 1D/3D, nodes, nearby modes, strike, hand-tuning map)
- `<note>_profile.csv`: thickness along the bar
- `<note>_side.dxf`: the side outline, plus the fundamental's nodes on a NODES layer
- `<note>.step`: the solid, for CAM
- `<note>_strike.wav`: the simulated strike
- `<note>_report.png`: the cut, the mode shapes, the strike spectrum and decay, and where to grind to move each partial

`batch` also writes `summary.csv` and `set_overview.png`.

### The desktop app (tuning by microphone)

```bash
pip install -e '.[app]'        # Linux also needs a web view: PyQt6-WebEngine (pip install 'pywebview[qt]') or GTK WebKit
openvibes app                  # opens its own window; nothing leaves your computer
```

The **Tune** screen listens to the bar through your computer's microphone: PortAudio on Linux (ALSA, PulseAudio, PipeWire) and Windows.
1. Hang the bar on cords at its nodes, put the mic under its centre, and strike it.
2. The app detects the strike, measures each partial, and shows how many cents sharp or flat it is.
3. It draws where to grind the underside and whether to trim the ends, with the fundamental first, and predicts where that leaves each partial.
4. Every strike goes into a tuning log with a note of what you just did, so you can repeat the strike–grind–measure loop until the bar is done.

Without the window there's the same loop in a terminal: `openvibes listen F3`.

**Windows:** everything works except the 3D check, which needs a `ccx.exe` (a CalculiX Windows build) on `PATH` or named in `OPENVIBES_CCX`. Without it, use `--no-3d` or run the 3D step on Linux. CI runs the full test suite on Windows.

### Planning for hand tuning

Bars never come off the CNC exactly in tune, so every design also reports:
- **Tuning envelope:** how far each partial can be moved by hand, by grinding (mostly lowers) and trimming the ends (raises), within a grinding budget.
- **Expected error:** a Monte Carlo of stock thickness, length, cut-depth and material tolerances, with a breakdown of where the error comes from. The biggest lever is how the CNC is zeroed. Cutting to a remaining thickness from the playing surface (`cnc_reference = "top"`) roughly halves the expected error, because stock-thickness error then stays out of the thin centre. Tap-testing your stock removes most of the rest.
- **Aim:** how far to deliberately aim the CNC off target (`aim = "apply"`), so the expected error lands where hand tuning can correct it.

`openvibes tunability out/F3/F3.json` prints all of it. `openvibes resize` suggests the smallest change of length or stock for bars that can't reach their targets.

### The graphical interface

```bash
pip install -e '.[fem3d,ui]'
openvibes ui            # opens http://localhost:8765
```

It has five screens:

- **All bars:** every bar's partial errors, status, and the modes that sit near its partials, plus a chart of target and achieved ratios across the set. *Design every bar* runs the batch with a live log.
- **Bar editor:** the cut drawn to scale, with draggable control points. The partials update live as you drag, because the 1D model answers in milliseconds, and once a bar has had a 3D check they include its 3D correction. From here you can optimize, or check a hand-edited shape in 3D and save it.
- **Strike lab:** mallet presets or your own mass, felt and contact time, and where to strike, along the bar and off its centreline. It shows the partial levels, the contact pulse and its spectrum, and the decay times. *Play* synthesises the strike in your browser.
- **Modes:** an animated 3D view of each bending, twisting and side-to-side mode.
- **Files:** downloads, node positions and the hand-tuning advice.

The API's interactive docs are at `/docs`.

### On a home server (Dockge + Tailscale)

CI publishes `ghcr.io/imposiblaa/open-vibes-ai:latest` on every push to main. [compose.yaml](compose.yaml) runs it next to a Tailscale sidecar, so the UI is at **http://vibes** on your tailnet, with no ports opened and no login screen. The tailnet is the access control.

1. In Dockge, create a stack named `openvibes` and paste in `compose.yaml`.
2. In the stack's `.env`, set `TS_AUTHKEY=` to a key from the Tailscale admin console (Settings › Keys).
3. Deploy. On first start it writes the example project files into the stack's `data/` folder; edit `data/openvibes.toml` there to change material, targets or bars.
4. Open http://vibes. If Watchtower runs with `--label-enable`, it picks up new images by itself.

The container runs as UID 1000, so `data/` must be writable by that user. Any CLI command also works through the container, e.g. `docker compose run --rm app batch -j 4`.

### The project file

Everything lives in one TOML file (see [openvibes/examples/openvibes.toml](openvibes/examples/openvibes.toml)):

- `[material]`: a preset (`openvibes materials`) or your own `E_MPa`, `density_kg_m3`, `nu`
- `[tuning]`: `a4`, `ratios` (e.g. `[1, 4, 10]` or `[1, 3, 6]`), `weights`, `tolerance_cents`
- `[stock]`, `[machining]`: stock thickness, minimum thickness, ball-end mill radius, uncut end margin
- `[cut]`: `family = "spline"` (free-form, the most capable), `"flat_fillet"` (the original OpenVibes S1 cut) or `"arc"`
- `[strike]`, `[damping]`: mallet preset, strike position and offset, loss model or measured Q values
- `[[bars]]`: `note`, `length`, `width`, and optionally `thickness`, `ratios`, `weights`, or explicit `targets` in Hz

## What it found so far (6061-T6, 12.7 mm stock, the original bar lengths)

- **On 1/2" stock, 15 of the 37 bars can't fully reach the original schedule** (Bb4, D5–E5, Gb5–E6), checked in 3D. **On 5/8" (15.9 mm) stock, every bar can**, with margin: a full batch tunes 31 of 37 bars within 1 cent and all within 3.5 cents in 3D. The limit is the stock thickness, not the machining limits: a looser cutter, a thinner minimum or more spline points barely move it.
- **1:4:10 is reachable up to about Gb4.** Above that, the third partial can't get to 10× while the second stays at 4×: the reachable ceiling falls to about 9× by C5 and about 7× by C6. Above about Db6, even a 4× second partial is out of reach. The original OpenVibes schedule (third partial falling from 11× to 6.7×, second from 4× to 3.5×) sits just inside these limits. `openvibes feasibility` draws the whole picture.
- **Width matters for the untuned modes.** On the upper bars (1.5" wide) the first side-to-side mode sits 45–90 cents above partial 2 on 1/2" stock. On 5/8" stock it lands right on partial 2 (G5: +5 cents), which would beat. The undercut can't move it, but the width can: G5 on 5/8" stock has 12 cents of clearance at 1.5" wide, 122 at 1.625" and 219 at 1.75". `openvibes widths --inches --candidates 1.5 1.625 1.75` tunes each bar at each width in 3D and suggests one.
- **The 3D model reads 8–25 cents higher than the 1D model** on a deep undercut, because the bar is wide enough to act partly like a plate. Space mapping closes that gap in two or three 3D solves.
- **The three-number flat-with-fillets cut can't reach a true 1:4:10 on F3** (about 47 cents off at its largest fillet). The free-form spline can.
- **On F3 the first twisting mode sits about a semitone below the second partial** (around 660 Hz vs 702 Hz in 3D), and the first side-to-side mode sits about 90 cents below the third. Strikes off the centreline will excite the twisting mode. The reports flag every mode like this within 150 cents of a tuned partial.

## How it works

The design is explained from first principles in the project's technical write-up, including beam theory, the finite element method, 3D FEA, space mapping, the mallet model and damping. The code is organised the same way:

```
openvibes/
  geometry.py     bar = width + thickness profile h(x); spline / flat_fillet / arc families
  beam.py         1D FE: Timoshenko bending (vertical, lateral), torsion, axial
  fem3d.py        gmsh hex20 mesh -> CalculiX -> classified 3D modes
  optimize.py     least squares on 1D, space mapping against 3D
  feasibility.py  reachable ratio ranges per bar, suggested schedule
  widths.py       per-bar width that keeps twisting / side modes clear of the partials
  measure.py      partials and decay from a recording; grind plan for a machined bar
  resonators.py   quarter-wave resonator tube lengths
  strike.py       Hertz-contact mallet + modal superposition + damping -> levels, T60, WAV
  analysis.py     nodes, nearby-mode flags, hand-tuning map
  export.py       CSV, DXF, STEP
  calibrate.py    material stiffness from a tap test
  config.py       the project file
  pipeline.py     one bar end to end, or the whole set in parallel
  cli.py          the openvibes command
  server/         FastAPI app + job queue; static/ holds the built web UI
frontend/         the web UI's source (Svelte + TypeScript + Vite)
```

### Accuracy, honestly

- **1D model:** checked against the exact Euler–Bernoulli and Timoshenko free-free solutions (within 0.05 cents). On a real undercut bar it's 8–25 cents from 3D, which is what the 3D stage is for.
- **3D model:** mesh-converged to about 0.02 cents on the partials. What remains is how well the material constants match your stock: one tap test of a blank with `openvibes calibrate` fixes the overall scale. Ratios barely depend on E.
- **Your stock vs the handbook:** measured 6061 bar stock has come in at E = 69.39 GPa and 2693 kg/m³ against the handbook's 68.9 GPa and 2700 (preset `6061-measured`), about +6 cents on every partial. Tap-test your own blank.
- **Machined bars vs their designs:** published CNC-machined aluminium bars landed 2–38 cents from their models (Kirkland & Moradi 2016; Bestle 2017; Soares et al. 2021; Beaton & Scavone 2022). Tolerances, residual stresses from milling (which bend the bar and are why the top face gets re-planed) and the material all contribute. Plan on hand-tuning: `openvibes measure` then `openvibes grind`.
- **Damping and loudness:** the strike's partial balance and contact physics come from the model. The decay times come from an estimated loss model until you measure a bar and put its Q values in `[damping]`. Resonator tubes and radiation into the room aren't modelled.
- **CalculiX note:** multi-threaded SPOOLES in common `ccx` builds sometimes returns wrong modes, so `ccx` runs single-threaded and bars run in parallel processes instead.

## References

- A. Chaigne, V. Doutaut, "Numerical simulations of xylophones. I. Time-domain modeling of the vibrating bars", J. Acoust. Soc. Am. 101(1), 1997.
- J. Petrolito, K. A. Legge, "Optimal undercuts for the tuning of percussive beams", J. Acoust. Soc. Am. 102(4), 1997.
- F. Orduña-Bustamante, "Nonuniform beams with harmonically related overtones for use in percussion instruments", J. Acoust. Soc. Am. 90(6), 1991.
- D. Beaton, G. Scavone, "Three-dimensional tuning of idiophone bar modes via finite element analysis", J. Acoust. Soc. Am. 149(6), 2021.
- D. Beaton, G. Scavone, "Experimental measurements of a prototype vibraphone bar with three-dimensional cutaway geometry", JASA Express Lett. 2, 083201, 2022.
- Z. Friedman, J. B. Kosmatka, "An improved two-node Timoshenko beam finite element", Computers & Structures 47(3), 1993.
- G. R. Cowper, "The shear coefficient in Timoshenko's beam theory", J. Appl. Mech. 33(2), 1966.
- T. D. Rossing, *Science of Percussion Instruments*, World Scientific, 2000.
- J. W. Bandler et al., "Space mapping technique for electromagnetic optimization", IEEE Trans. MTT 42(12), 1994.
