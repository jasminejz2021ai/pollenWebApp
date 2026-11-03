"""
Navier-Stokes wind simulation: three buildings, multiple directions and speeds.

The velocity is the time-averaged pimpleFoam field (k-omega SST URANS at the
viscosity of air; see foam_fields.py and cfd/build_paper_foam_cases.py),
gridded onto this script's display grid. Draws the direction and speed panels
and writes the gap speeds and wake fractions to docs/windflow_3bldg_ns_stats.json.
With --steady it uses the iteration-averaged simpleFoam fields on the extended
domain (cfd/build_paper_steady_cases.py) and writes *_steady outputs instead.
make_comparison (potential flow vs the old in-house solver) is kept but no
longer run.
"""

import json
import os
import importlib.util

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patheffects as pe
from matplotlib.patches import FancyBboxPatch

_HERE = os.path.dirname(os.path.abspath(__file__))


def _load(mod_name, rel):
    spec = importlib.util.spec_from_file_location(mod_name, os.path.join(_HERE, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

_pf = _load("cam_potential_flow", "engine/potential_flow.py")
solve_potential_flow = _pf.solve_potential_flow
# navier_stokes imports "from engine.potential_flow import solve_potential_flow",
# so make the package importable normally.
import sys
sys.path.insert(0, _HERE)
from engine.navier_stokes import solve_navier_stokes  # noqa: E402
from foam_fields import mean_uv, steady_uv  # noqa: E402

DOCS = os.path.abspath(os.path.join(_HERE, "..", "docs"))

STEADY = "--steady" in sys.argv
WIND_UV = steady_uv if STEADY else mean_uv
SUFFIX = "_steady" if STEADY else ""
MODEL_LABEL = ("Steady 2D RANS (simpleFoam, k-\u03c9 SST, iteration-averaged)" if STEADY
               else "Time-averaged 2D Navier-Stokes (pimpleFoam, k-\u03c9 SST)")

# Display window (plotted) and the larger domain the wind is actually solved on.
# Solving only over the display window confines the free stream between the
# lateral walls and the building cluster, inflating the whole field by ~1.5x
# (a finite-domain blockage artifact). Solving on ~2x the window lets the flow
# expand around the cluster; the plot is cropped back to the display window and
# all reported statistics are taken over that window (the near field).
DISP_X, DISP_Y = 280.0, 240.0
PAD = 2.0
GRID_EXTENT_X = DISP_X * PAD
GRID_EXTENT_Y = DISP_Y * PAD
GRID_SIZE = 260
_x_lin = np.linspace(-GRID_EXTENT_X, GRID_EXTENT_X, GRID_SIZE)
_y_lin = np.linspace(-GRID_EXTENT_Y, GRID_EXTENT_Y, GRID_SIZE)
GRID_X, GRID_Y = np.meshgrid(_x_lin, _y_lin)
DX = 2 * GRID_EXTENT_X / (GRID_SIZE - 1)
DY = 2 * GRID_EXTENT_Y / (GRID_SIZE - 1)

# Near-field (display-window) mask used to restrict statistics to the campus.
def _display_mask():
    return (np.abs(GRID_X) <= DISP_X) & (np.abs(GRID_Y) <= DISP_Y)

BUILDINGS = [
    {"name": "B1 west classroom", "rect": (-150.0, 10.0, -30.0, 120.0)},
    {"name": "B2 east classroom", "rect": (30.0, 10.0, 150.0, 120.0)},
    {"name": "B3 south gym", "rect": (-50.0, -150.0, 90.0, -50.0)},
]

ALLEY_NS = dict(x0=-28, x1=28, y0=20, y1=110)
COURTYARD_EW = dict(x0=-40, x1=80, y0=-45, y1=5)

DIRECTIONS = [
    (0.0, "N", "from the north"),
    (45.0, "NE", "from the northeast"),
    (90.0, "E", "from the east"),
    (180.0, "S", "from the south"),
    (225.0, "SW", "from the southwest"),
    (270.0, "W", "from the west"),
]
SPEEDS = [2.0, 4.0, 8.0]


def wind_components(speed, direction_deg):
    theta = np.radians(270.0 - direction_deg)
    return speed * np.cos(theta), speed * np.sin(theta)


def rasterize_rects(rects):
    mask = np.zeros_like(GRID_X, dtype=bool)
    for x0, y0, x1, y1 in rects:
        mask |= (GRID_X >= x0) & (GRID_X <= x1) & (GRID_Y >= y0) & (GRID_Y <= y1)
    return mask


def region_mask(box):
    return ((GRID_X >= box["x0"]) & (GRID_X <= box["x1"])
            & (GRID_Y >= box["y0"]) & (GRID_Y <= box["y1"]))


def ns_velocity(mask, speed, direction_deg):
    u, v = WIND_UV("three", direction_deg, speed, _x_lin, _y_lin)
    u[mask] = 0.0
    v[mask] = 0.0
    spd = np.hypot(u, v)
    spd = np.where(mask, np.nan, spd)
    return u, v, spd


def pf_velocity(mask, speed, direction_deg):
    u_inf, v_inf = wind_components(speed, direction_deg)
    u, v = solve_potential_flow(mask, u_inf, v_inf, iterations=800, tol=1e-5)
    u = u / DX
    v = v / DY
    fluid = ~mask
    finite = fluid & np.isfinite(u) & np.isfinite(v)
    cur = float(np.mean(np.hypot(u[finite], v[finite]))) if finite.any() else 0.0
    if np.isfinite(cur) and cur > 1e-9:
        s = speed / cur
        u *= s
        v *= s
    spd = np.hypot(u, v)
    spd = np.where(mask, np.nan, spd)
    return u, v, spd


def region_mean(spd, mask, box):
    m = region_mask(box) & (~mask) & np.isfinite(spd)
    return float(np.mean(spd[m])) if m.any() else None


def reversed_fraction(u, v, mask, u_inf, v_inf):
    """Fraction of near-field fluid cells whose velocity opposes the free stream
    (a signature of recirculation), measured over the display window only so the
    outer solve buffer does not dilute the statistic."""
    fluid = (~mask) & np.isfinite(u) & np.isfinite(v) & _display_mask()
    dot = u * u_inf + v * v_inf
    rev = fluid & (dot < 0)
    return float(rev.sum()) / float(fluid.sum()) if fluid.any() else 0.0


def draw_buildings(ax, mask):
    ax.contourf(GRID_X, GRID_Y, mask.astype(float), levels=[0.5, 1.5],
                colors=["#d8d8d8"], alpha=1.0)
    ax.contour(GRID_X, GRID_Y, mask.astype(float), levels=[0.5],
               colors="black", linewidths=0.9)


def label_buildings(ax):
    for name, x, y in [("B1", -90, 65), ("B2", 90, 65), ("B3", 20, -100)]:
        ax.text(x, y, name, ha="center", va="center", fontsize=9,
                color="#222", fontweight="bold")


def draw_wind_compass(ax, u_inf, v_inf, wind_from):
    """Compact compass in the title margin; arrow points downwind."""
    norm = max(float(np.hypot(u_inf, v_inf)), 1e-12)
    dx, dy = 0.045 * u_inf / norm, 0.045 * v_inf / norm
    # Keep the badge outside the data rectangle so it cannot hide or be confused
    # with simulated flow features.
    badge = FancyBboxPatch(
        (0.005, 1.015), 0.175, 0.150,
        boxstyle="round,pad=0.008,rounding_size=0.014",
        transform=ax.transAxes, facecolor="black", edgecolor="white",
        linewidth=0.7, alpha=0.76, zorder=11, clip_on=False,
    )
    ax.add_patch(badge)
    cx, cy = 0.075, 1.100
    ax.plot([cx - 0.050, cx + 0.050], [cy, cy], transform=ax.transAxes,
            color="white", alpha=0.35, lw=0.6, zorder=12, clip_on=False)
    ax.plot([cx, cx], [cy - 0.044, cy + 0.044], transform=ax.transAxes,
            color="white", alpha=0.35, lw=0.6, zorder=12, clip_on=False)
    ax.text(cx, 1.151, "N", transform=ax.transAxes, ha="center", va="center",
            fontsize=5.7, color="white", fontweight="bold", zorder=13,
            clip_on=False)
    ax.text(0.137, cy, "E", transform=ax.transAxes, ha="center", va="center",
            fontsize=5.7, color="white", fontweight="bold", zorder=13,
            clip_on=False)
    ann = ax.annotate(
        "", xy=(cx + dx, cy + dy), xytext=(cx - dx, cy - dy),
        xycoords="axes fraction",
        arrowprops=dict(arrowstyle="-|>", color="white", lw=2.2,
                        mutation_scale=12),
        zorder=13, annotation_clip=False,
    )
    ann.arrow_patch.set_path_effects(
        [pe.withStroke(linewidth=3.5, foreground="black")]
    )
    ax.text(
        0.092, 1.025, f"FROM {wind_from}",
        transform=ax.transAxes, ha="center", va="bottom", fontsize=6.0,
        color="white", fontweight="bold", zorder=13, clip_on=False,
    )


def plot_field(
    ax, mask, u, v, spd, speed, title, fig, u_inf, v_inf, wind_from,
    vmax=None, add_colorbar=True,
):
    if vmax is None:
        vmax = 2.0 * speed
    spd_plot = np.clip(np.nan_to_num(spd, nan=0.0), 0, vmax)
    pcm = ax.pcolormesh(GRID_X, GRID_Y, spd_plot, cmap="turbo",
                        vmin=0, vmax=vmax, shading="auto")
    ax.streamplot(_x_lin, _y_lin, u, v, color="black", density=1.35,
                  linewidth=0.7, arrowsize=0.85)
    draw_buildings(ax, mask)
    label_buildings(ax)
    draw_wind_compass(ax, u_inf, v_inf, wind_from)
    ax.set_title(title, fontsize=11, x=0.61, pad=11)
    ax.set_xlabel("East (m)")
    ax.set_ylabel("North (m)")
    ax.set_xlim(-DISP_X, DISP_X)
    ax.set_ylim(-DISP_Y, DISP_Y)
    ax.set_aspect("equal")
    if add_colorbar:
        cb = fig.colorbar(pcm, ax=ax, fraction=0.032, pad=0.012,
                          shrink=0.70, aspect=25)
        cb.set_label("wind speed (m/s)", fontsize=8)
        cb.ax.tick_params(labelsize=7)
    return pcm


def make_comparison(mask):
    """Potential flow vs Navier-Stokes, westerly 4 m/s."""
    speed, direction = 4.0, 270.0
    u_inf, v_inf = wind_components(speed, direction)
    print("  solving potential flow (W) ...")
    upf, vpf, spf = pf_velocity(mask, speed, direction)
    print("  solving Navier-Stokes (W) ...")
    uns, vns, sns = ns_velocity(mask, speed, direction)

    rev_pf = reversed_fraction(upf, vpf, mask, u_inf, v_inf)
    rev_ns = reversed_fraction(uns, vns, mask, u_inf, v_inf)
    print(f"    reversed-flow fraction: potential={rev_pf:.4f}  NS={rev_ns:.4f}")

    fig, axes = plt.subplots(1, 2, figsize=(13.2, 5.6))
    plot_field(axes[0], mask, upf, vpf, spf, speed,
               "(a) Potential flow (inviscid): no wake", fig, u_inf, v_inf, "W")
    plot_field(axes[1], mask, uns, vns, sns, speed,
               f"(b) Navier-Stokes (viscous): lee eddies\n"
               f"reversed-flow area {rev_ns*100:.1f}% vs {rev_pf*100:.1f}%",
               fig, u_inf, v_inf, "W")
    fig.suptitle("Three buildings, 4 m/s westerly wind: inviscid vs viscous model",
                 fontsize=13, y=0.99)
    fig.tight_layout(rect=[0, 0, 1, 0.96])
    out = os.path.join(DOCS, "fig_windflow_3bldg_compare.png")
    fig.savefig(out, dpi=160)
    plt.close(fig)
    print("wrote", out)
    return {"reversed_fraction_pf": rev_pf, "reversed_fraction_ns": rev_ns}


def make_direction_panel(mask):
    speed = 4.0
    fig, axes = plt.subplots(2, 3, figsize=(14.5, 9.4))
    records = []
    for ax, (deg, short, phrase) in zip(axes.ravel(), DIRECTIONS):
        print(f"  NS solving {short} {speed} m/s ...")
        u, v, spd = ns_velocity(mask, speed, deg)
        u_inf, v_inf = wind_components(speed, deg)
        rec = {
            "direction_deg": deg, "direction": short, "U_inf_mps": speed,
            "alley_mps": region_mean(spd, mask, ALLEY_NS),
            "courtyard_mps": region_mean(spd, mask, COURTYARD_EW),
            "reversed_fraction": reversed_fraction(u, v, mask, u_inf, v_inf),
            "fluid_max_mps": float(np.nanmax(np.where(_display_mask(), spd, np.nan))),
        }
        records.append(rec)
        plot_field(ax, mask, u, v, spd, speed,
                   f"{short} wind ({deg:.0f}°, {phrase})",
                   fig, u_inf, v_inf, short)
        print(f"    alley={rec['alley_mps']:.2f} courtyard={rec['courtyard_mps']:.2f} "
              f"wake={rec['reversed_fraction']*100:.1f}%")
    fig.suptitle(f"{MODEL_LABEL} around three buildings - 4 m/s ambient, six directions",
                 fontsize=13, y=0.995)
    fig.tight_layout(rect=[0, 0, 1, 0.97])
    out = os.path.join(DOCS, f"fig_windflow_3bldg_directions{SUFFIX}.png")
    fig.savefig(out, dpi=160)
    plt.close(fig)
    print("wrote", out)
    return records


def make_speed_panel(mask):
    scenarios = [
        (270.0, "W", "Westerly"),
        (0.0, "N", "Northerly"),
    ]
    fig, axes = plt.subplots(2, 3, figsize=(14.2, 8.6))
    common_vmax = 2.0 * max(SPEEDS)
    records = {}
    pcm = None
    for row, (direction, short, label) in enumerate(scenarios):
        row_records = []
        for ax, speed in zip(axes[row], SPEEDS):
            print(f"  NS solving {short} {speed} m/s ...")
            u, v, spd = ns_velocity(mask, speed, direction)
            u_inf, v_inf = wind_components(speed, direction)
            rec = {
                "direction_deg": direction,
                "direction": short,
                "U_inf_mps": speed,
                "alley_mps": region_mean(spd, mask, ALLEY_NS),
                "courtyard_mps": region_mean(spd, mask, COURTYARD_EW),
            }
            row_records.append(rec)
            pcm = plot_field(
                ax, mask, u, v, spd, speed,
                f"{label} wind: {speed:.0f} m/s",
                fig, u_inf, v_inf, short,
                vmax=common_vmax, add_colorbar=False,
            )
            print(
                f"    B1-B2={rec['alley_mps']:.2f} "
                f"B1/B2-B3={rec['courtyard_mps']:.2f}"
            )
        records[short] = row_records
    fig.suptitle(
        f"{MODEL_LABEL}: westerly and northerly wind at 2, 4, and 8 m/s",
        fontsize=12.5, y=0.985,
    )
    fig.subplots_adjust(left=0.055, right=0.925, bottom=0.08, top=0.88,
                        wspace=0.28, hspace=0.42)
    cax = fig.add_axes([0.942, 0.20, 0.012, 0.60])
    cb = fig.colorbar(pcm, cax=cax)
    cb.set_label("wind speed (m/s)", fontsize=8.5)
    cb.ax.tick_params(labelsize=7.5)
    out = os.path.join(DOCS, f"fig_windflow_3bldg_speeds{SUFFIX}.png")
    fig.savefig(out, dpi=160)
    plt.close(fig)
    print("wrote", out)
    return records


def main():
    rects = [b["rect"] for b in BUILDINGS]
    mask = rasterize_rects(rects)
    print(f"grid {GRID_SIZE}x{GRID_SIZE}, building cells {int(mask.sum())}")
    print(f"cell size DX={DX:.2f} m DY={DY:.2f} m")

    dir_recs = make_direction_panel(mask)
    spd_recs = make_speed_panel(mask)

    payload = {
        "model": ("2D steady RANS, OpenFOAM simpleFoam with k-omega SST, nu = 1.5e-5 m2/s, "
                  "extended downstream domain, U averaged over iterations 6000-9000" if STEADY else
                  "2D incompressible URANS, OpenFOAM pimpleFoam with k-omega SST, "
                  "nu = 1.5e-5 m2/s, freestream boundary, U time-averaged after spin-up"),
        "buildings": BUILDINGS,
        "direction_panel_4mps_ns": dir_recs,
        "speed_panel_two_directions_ns": spd_recs,
        "notes": (
            "No-slip building walls generate vorticity and lee-side recirculation "
            "(reversed-flow fraction > 0). Each speed is a separate solve; the "
            "time-averaged field is close to, but not exactly, linear in U_inf."
        ),
    }
    out_json = os.path.join(DOCS, f"windflow_3bldg{SUFFIX or '_ns'}_stats.json")
    with open(out_json, "w") as f:
        json.dump(payload, f, indent=2)
    print("wrote", out_json)


if __name__ == "__main__":
    main()
