"""One-page figure per bar: the cut, the tuned mode shapes, the strike, and the hand-tuning map."""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker
import numpy as np

COLORS = ["#2a7ab0", "#d9822b", "#3c9a5f", "#9b59b6", "#c0392b"]


def bar_figure(path, design: dict, profile, bending, strike_res, tmap):
    fig = plt.figure(figsize=(12, 8.5), constrained_layout=True)
    gs = fig.add_gridspec(3, 2, height_ratios=[1.0, 1.2, 1.2])
    note = design["note"]
    L, H = profile.length, profile.thickness
    x, h = profile.sample(801)
    nodes = np.asarray(design["nodes_mm"])

    # 1. the cut
    ax = fig.add_subplot(gs[0, :])
    ax.fill_between(x, H - h, H, color="#b8c4cc", lw=0)
    ax.plot(x, H - h, color="#33414a", lw=1.2)
    ax.plot([0, L], [H, H], color="#33414a", lw=1.2)
    for xn in nodes:
        ax.axvline(xn, color="#c0392b", lw=0.8, ls="--")
        ax.text(xn, H + 0.6, f"node {xn:.1f} mm", ha="center", va="bottom", fontsize=8, color="#c0392b")
    ax.set_xlim(-2, L + 2)
    ax.set_ylim(-0.5, H + 3)
    ax.set_ylabel("mm")
    f = design["freqs"]
    t = design["targets"]
    errs = "   ".join(f"{fi:.2f} Hz ({e:+.2f} c)" for fi, e in zip(f, design["errors_cents"]))
    ax.set_title(f"{note}: {profile.kind} cut, thinnest {profile.min_thickness():.2f} mm   |   "
                 f"{design['model'].upper()} partials {errs}", fontsize=10, loc="left")
    ax.set_aspect("auto")

    # 2. mode shapes
    ax = fig.add_subplot(gs[1, 0])
    for k in range(min(3, len(bending.freqs))):
        s = bending.shapes[k]
        s = s / np.max(np.abs(s))
        ax.plot(bending.x, s, color=COLORS[k], lw=1.5, label=f"partial {k + 1}: {f[k]:.1f} Hz (target {t[k]:.1f})")
    ax.axhline(0, color="k", lw=0.5)
    ax.set_xlim(0, L)
    ax.set_xlabel("position along bar, mm")
    ax.set_title("Tuned bending modes (vertical motion)", fontsize=10, loc="left")
    ax.legend(fontsize=8, loc="lower center")

    # 3. strike spectrum
    ax = fig.add_subplot(gs[1, 1])
    order = np.argsort(strike_res.freqs)
    fr = strike_res.freqs[order]
    lv = strike_res.energy_db[order]
    fams = [strike_res.family[i] for i in order]
    for fi, li, fam in zip(fr, lv, fams):
        if li < -80:
            continue
        c = "#2a7ab0" if fam == "bending" else "#999999"
        ax.vlines(fi, -80, li, color=c, lw=3)
    ax.set_xscale("log")
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}"))
    ax.xaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
    ax.set_ylim(-80, 10)
    ax.set_xlabel("Hz")
    ax.set_ylabel("dB re fundamental")
    m = strike_res.mallet
    ax.set_title(f"Strike: {m.name} mallet at {strike_res.x_strike / L:.2f} L, contact {strike_res.contact_ms:.2f} ms",
                 fontsize=10, loc="left")
    ax2 = ax.twinx()
    b_idx = [i for i in order if strike_res.family[i] == "bending" and strike_res.energy_db[i] > -80]
    ax2.plot(strike_res.freqs[b_idx], strike_res.t60[b_idx], "o-", color="#d9822b", ms=4, lw=1)
    ax2.set_ylabel("T60, s", color="#d9822b")
    ax2.set_yscale("log")

    # 4. tuning map
    ax = fig.add_subplot(gs[2, :])
    for k in range(tmap.cents.shape[0]):
        ax.plot(tmap.x, tmap.cents[k], "o-", ms=3, color=COLORS[k], label=f"partial {k + 1}")
    ax.axhline(0, color="k", lw=0.5)
    ax.set_xlim(0, L / 2)
    ax.set_xlabel("grinding position from the end, mm (mirror on the other half)")
    ax.set_ylabel(f"cents per {tmap.depth} mm")
    ax.set_title(f"Hand tuning: change from removing {tmap.depth} mm over a {tmap.spot:.0f} mm patch on both halves",
                 fontsize=10, loc="left")
    ax.legend(fontsize=8)
    fig.savefig(path, dpi=110)
    plt.close(fig)


def set_figure(path, rows: list[dict]):
    """Whole-set overview: every bar's partial errors and thinnest point."""
    fig, axes = plt.subplots(2, 1, figsize=(12, 7), constrained_layout=True, sharex=True)
    notes = [r["note"] for r in rows]
    xi = np.arange(len(rows))
    n = max(len(r["errors_cents"]) for r in rows)
    for k in range(n):
        e = [r["errors_cents"][k] if k < len(r["errors_cents"]) else np.nan for r in rows]
        axes[0].plot(xi, e, "o-", color=COLORS[k], ms=4, label=f"partial {k + 1}")
    axes[0].axhline(0, color="k", lw=0.5)
    axes[0].set_ylabel("error, cents")
    axes[0].legend(fontsize=8)
    axes[0].set_title("Tuning error per bar (3D model where run)", loc="left", fontsize=10)
    axes[1].bar(xi, [r["min_thickness"] for r in rows], color="#b8c4cc")
    axes[1].set_ylabel("thinnest point, mm")
    axes[1].set_xticks(xi, notes, rotation=90)
    fig.savefig(path, dpi=110)
    plt.close(fig)
