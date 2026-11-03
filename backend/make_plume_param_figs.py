"""
Regenerate the single-tree Gaussian plume figures with the engine's settling model.

  docs/fig1_wind_stability.png      wind speed (class D) and stability (3.5 m/s)
                                    sweeps for a Valley Oak source
  docs/fig2_species_comparison.png  Oak / Pine / Redwood plumes on one color
                                    scale plus their ground-level centerlines

Uniform wind from the west, no buildings, so the straight-axis plume applies.
"""

import os
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

from engine.dispersion import gaussian_plume                    # noqa: E402
from engine.phenology import GRAIN_PROPERTIES, settling_velocity  # noqa: E402

DOCS = os.path.abspath(os.path.join(_HERE, "..", "docs"))
Q = 1000.0
H = 6.0
Z = 1.5

_x = np.linspace(-50.0, 300.0, 701)
_y = np.linspace(-80.0, 80.0, 321)
GX, GY = np.meshgrid(_x, _y)


def plume(speed, stab, v_s):
    return gaussian_plume(GX, GY, 0.0, 0.0, Q, speed, 270.0, H, Z, stab, v_s)


def draw(ax, fig, C, title, vmax=None):
    pcm = ax.contourf(GX, GY, C, levels=np.linspace(0, vmax or C.max(), 21),
                      cmap="YlOrRd", extend="max")
    ax.plot(0, 0, "^", color="green", ms=11, label="Tree source")
    ax.set_title(title, fontsize=11, fontweight="bold")
    ax.set_xlabel("Downwind distance (m)")
    ax.set_ylabel("Crosswind distance (m)")
    ax.set_aspect("equal")
    ax.legend(loc="upper right", fontsize=8)
    return pcm


def wind_stability():
    v_s = settling_velocity("valley_oak")
    cases = [
        (1.5, "D", "Light wind (1.5 m/s)"),
        (3.5, "D", "Moderate wind (3.5 m/s)"),
        (7.0, "D", "Strong wind (7.0 m/s)"),
        (3.5, "A", "Very Unstable (A)\nSunny afternoon"),
        (3.5, "D", "Neutral (D)\nOvercast"),
        (3.5, "F", "Very Stable (F)\nCalm night"),
    ]
    fig, axes = plt.subplots(2, 3, figsize=(15, 8.2))
    for ax, (U, stab, title) in zip(axes.ravel(), cases):
        pcm = draw(ax, fig, plume(U, stab, v_s), title)
        fig.colorbar(pcm, ax=ax, fraction=0.046, pad=0.03).set_label("C (grains/m³)")
    fig.suptitle("Gaussian plume dispersion under varying conditions "
                 f"(Valley Oak, $v_s$ = {100 * v_s:.1f} cm/s; Q = {Q:.0f} grains/s, "
                 f"H = {H:.0f} m, z = {Z} m, wind from west)", fontsize=12.5)
    fig.tight_layout(rect=[0, 0, 1, 0.95])
    out = os.path.join(DOCS, "fig1_wind_stability.png")
    fig.savefig(out, dpi=150)
    plt.close(fig)
    print("wrote", out)


def species_comparison(speed=2.0, stab="D"):
    species = [("valley_oak", "Oak"), ("pine", "Pine"), ("redwood", "Redwood")]
    fields = {k: plume(speed, stab, settling_velocity(k)) for k, _ in species}
    vmax = max(C.max() for C in fields.values())

    fig = plt.figure(figsize=(15, 7.6))
    gs = fig.add_gridspec(2, 4, height_ratios=[1.0, 1.1], width_ratios=[1, 1, 1, 0.04])
    for col, (k, name) in enumerate(species):
        ax = fig.add_subplot(gs[0, col])
        d, _ = GRAIN_PROPERTIES[k]
        pcm = draw(ax, fig, fields[k],
                   f"{name} ({d:.0f} µm, $v_s$ = {100 * settling_velocity(k):.1f} cm/s)", vmax)
    fig.colorbar(pcm, cax=fig.add_subplot(gs[0, 3])).set_label("C (grains/m³)")

    ax = fig.add_subplot(gs[1, :3])
    iy = np.argmin(np.abs(_y))
    ax.plot(_x, plume(speed, stab, 0.0)[iy], color="gray", ls="--", lw=1.6,
            label="Non-settling tracer ($v_s$ = 0)")
    for (k, name), c in zip(species, ["#1f77b4", "#d62728", "#2ca02c"]):
        ax.plot(_x, fields[k][iy], color=c, lw=2.0, label=name)
    ax.set_xlim(0, _x.max())
    ax.set_xlabel("Downwind distance (m)")
    ax.set_ylabel("Ground-level centerline C (grains/m³)")
    ax.set_title("Centerline concentration at breathing height (z = 1.5 m)", fontsize=11)
    ax.grid(alpha=0.3)
    ax.legend()

    fig.suptitle(f"Species-dependent plume shapes ({speed:g} m/s, class {stab}): "
                 "heavier grains settle faster, raising concentration near the source "
                 "and depositing sooner", fontsize=12.5)
    fig.subplots_adjust(left=0.06, right=0.95, top=0.92, bottom=0.08, hspace=0.3, wspace=0.28)
    out = os.path.join(DOCS, "fig2_species_comparison.png")
    fig.savefig(out, dpi=150)
    plt.close(fig)
    print("wrote", out)


if __name__ == "__main__":
    wind_stability()
    species_comparison()
