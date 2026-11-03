"""
2D potential-flow wind simulation: three buildings, multiple directions and speeds.

Uses the same solver as the live CAM system (engine.potential_flow.solve_potential_flow).
Writes figures to docs/ and a JSON stats file for reporting.
"""

import json
import os
import importlib.util

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch

_HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location(
    "cam_potential_flow", os.path.join(_HERE, "engine", "potential_flow.py"))
_pf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_pf)
solve_potential_flow = _pf.solve_potential_flow

DOCS = os.path.abspath(os.path.join(_HERE, "..", "docs"))
os.makedirs(DOCS, exist_ok=True)

GRID_SIZE = 160
GRID_EXTENT_X = 280.0
GRID_EXTENT_Y = 240.0
_x_lin = np.linspace(-GRID_EXTENT_X, GRID_EXTENT_X, GRID_SIZE)
_y_lin = np.linspace(-GRID_EXTENT_Y, GRID_EXTENT_Y, GRID_SIZE)
GRID_X, GRID_Y = np.meshgrid(_x_lin, _y_lin)
DX = 2 * GRID_EXTENT_X / (GRID_SIZE - 1)
DY = 2 * GRID_EXTENT_Y / (GRID_SIZE - 1)

# Three rectangular footprints in meters (east, north), chosen so that
# B1--B2 form a north-south alley and B3 sits offset to the south,
# creating an east-west courtyard gap.
BUILDINGS = [
    {"name": "B1 west classroom", "rect": (-150.0, 10.0, -30.0, 120.0)},
    {"name": "B2 east classroom", "rect": (30.0, 10.0, 150.0, 120.0)},
    {"name": "B3 south gym", "rect": (-50.0, -150.0, 90.0, -50.0)},
]

# Probe regions (meters) used for quantitative reporting.
ALLEY_NS = dict(x0=-28, x1=28, y0=20, y1=110)          # gap between B1 and B2
COURTYARD_EW = dict(x0=-40, x1=80, y0=-45, y1=5)        # gap north of B3
WINDWARD_WEST_B1 = dict(x0=-165, x1=-152, y0=20, y1=110)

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
    """Meteorological wind (degrees FROM) -> (u east, v north) m/s."""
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


def physical_velocity(mask, speed, direction_deg):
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


def draw_buildings(ax, mask):
    ax.contourf(GRID_X, GRID_Y, mask.astype(float), levels=[0.5, 1.5],
                colors=["#d8d8d8"], alpha=1.0)
    ax.contour(GRID_X, GRID_Y, mask.astype(float), levels=[0.5],
               colors="black", linewidths=0.9)


def label_buildings(ax):
    labels = [
        ("B1", -90, 65),
        ("B2", 90, 65),
        ("B3", 20, -100),
    ]
    for name, x, y in labels:
        ax.text(x, y, name, ha="center", va="center", fontsize=9,
                color="#222", fontweight="bold")


def region_stats(spd, mask, box):
    m = region_mask(box) & (~mask) & np.isfinite(spd)
    if not m.any():
        return None
    vals = spd[m]
    return {
        "mean": float(np.mean(vals)),
        "max": float(np.max(vals)),
        "min": float(np.min(vals)),
        "n": int(m.sum()),
    }


def summarize(spd, mask, speed, direction_deg, label):
    fluid = (~mask) & np.isfinite(spd)
    alley = region_stats(spd, mask, ALLEY_NS)
    court = region_stats(spd, mask, COURTYARD_EW)
    windward = region_stats(spd, mask, WINDWARD_WEST_B1)
    rec = {
        "direction_deg": direction_deg,
        "direction": label,
        "U_inf_mps": speed,
        "fluid_mean_mps": float(np.mean(spd[fluid])),
        "fluid_max_mps": float(np.nanmax(spd)),
        "fluid_min_mps": float(np.nanmin(spd)),
        "speedup_max": float(np.nanmax(spd) / speed),
        "alley_ns_mean_mps": alley["mean"] if alley else None,
        "alley_ns_speedup": (alley["mean"] / speed) if alley else None,
        "courtyard_ew_mean_mps": court["mean"] if court else None,
        "courtyard_ew_speedup": (court["mean"] / speed) if court else None,
        "windward_b1_mean_mps": windward["mean"] if windward else None,
        "windward_b1_speedup": (windward["mean"] / speed) if windward else None,
    }
    return rec


def plot_field(ax, mask, u, v, spd, speed, title, show_colorbar=True, fig=None):
    vmax = 2.0 * speed
    spd_plot = np.clip(np.nan_to_num(spd, nan=0.0), 0, vmax)
    pcm = ax.pcolormesh(GRID_X, GRID_Y, spd_plot, cmap="turbo",
                        vmin=0, vmax=vmax, shading="auto")
    ax.streamplot(_x_lin, _y_lin, u, v, color="black", density=1.35,
                  linewidth=0.7, arrowsize=0.85)
    draw_buildings(ax, mask)
    label_buildings(ax)
    ax.set_title(title, fontsize=11)
    ax.set_xlabel("East (m)")
    ax.set_ylabel("North (m)")
    ax.set_xlim(-GRID_EXTENT_X, GRID_EXTENT_X)
    ax.set_ylim(-GRID_EXTENT_Y, GRID_EXTENT_Y)
    ax.set_aspect("equal")
    if show_colorbar and fig is not None:
        cb = fig.colorbar(pcm, ax=ax, fraction=0.046, pad=0.02)
        cb.set_label("wind speed (m/s)")
    return pcm


def make_direction_panel(mask):
    """Six wind directions at a fixed 4 m/s ambient speed."""
    speed = 4.0
    fig, axes = plt.subplots(2, 3, figsize=(14.5, 9.4))
    records = []
    for ax, (deg, short, phrase) in zip(axes.ravel(), DIRECTIONS):
        print(f"  solving {short} {speed} m/s ...")
        u, v, spd = physical_velocity(mask, speed, deg)
        rec = summarize(spd, mask, speed, deg, short)
        records.append(rec)
        plot_field(ax, mask, u, v, spd, speed,
                   f"{short}  ({deg:.0f}°, {phrase})\n"
                   f"max {rec['fluid_max_mps']:.2f} m/s  "
                   f"({rec['speedup_max']:.2f}×)",
                   show_colorbar=True, fig=fig)
        print(f"    max={rec['fluid_max_mps']:.2f} alley={rec['alley_ns_mean_mps']:.2f} "
              f"courtyard={rec['courtyard_ew_mean_mps']:.2f}")
    fig.suptitle("2D potential flow around three buildings — 4 m/s ambient, six directions",
                 fontsize=13, y=0.995)
    fig.tight_layout(rect=[0, 0, 1, 0.97])
    out = os.path.join(DOCS, "fig_windflow_3bldg_directions.png")
    fig.savefig(out, dpi=160)
    plt.close(fig)
    print("wrote", out)
    return records


def make_speed_panel(mask):
    """Three speeds, westerly wind — streamlines identical, scale changes."""
    direction = 270.0
    fig, axes = plt.subplots(1, 3, figsize=(14.2, 4.8))
    records = []
    for ax, speed in zip(axes, SPEEDS):
        print(f"  solving W {speed} m/s ...")
        u, v, spd = physical_velocity(mask, speed, direction)
        rec = summarize(spd, mask, speed, direction, "W")
        records.append(rec)
        plot_field(ax, mask, u, v, spd, speed,
                   f"Westerly  {speed:.0f} m/s\n"
                   f"max {rec['fluid_max_mps']:.2f} m/s  "
                   f"({rec['speedup_max']:.2f}×)",
                   show_colorbar=True, fig=fig)
        print(f"    max={rec['fluid_max_mps']:.2f} speedup={rec['speedup_max']:.3f}")
    fig.suptitle("Same three buildings, westerly wind — speed scale is linear in potential flow",
                 fontsize=12.5, y=1.01)
    fig.tight_layout()
    out = os.path.join(DOCS, "fig_windflow_3bldg_speeds.png")
    fig.savefig(out, dpi=160)
    plt.close(fig)
    print("wrote", out)
    return records


def sweep_all(mask):
    """Full 6 directions × 3 speeds matrix for the stats table."""
    rows = []
    for deg, short, _ in DIRECTIONS:
        for speed in SPEEDS:
            print(f"  sweep {short} {speed} m/s ...")
            u, v, spd = physical_velocity(mask, speed, deg)
            rows.append(summarize(spd, mask, speed, deg, short))
    return rows


def make_layout_figure(mask):
    fig, ax = plt.subplots(figsize=(6.4, 5.6))
    ax.pcolormesh(GRID_X, GRID_Y, np.zeros_like(GRID_X), cmap="Greys",
                  vmin=0, vmax=1, shading="auto")
    draw_buildings(ax, mask)
    label_buildings(ax)
    # alley and courtyard outlines
    for box, name, color in [
        (ALLEY_NS, "N–S alley", "#1f77b4"),
        (COURTYARD_EW, "E–W courtyard", "#d62728"),
    ]:
        ax.plot([box["x0"], box["x1"], box["x1"], box["x0"], box["x0"]],
                [box["y0"], box["y0"], box["y1"], box["y1"], box["y0"]],
                color=color, lw=1.4, ls="--", label=name)
    # compass / domain
    ax.annotate("", xy=(220, -200), xytext=(160, -200),
                arrowprops=dict(arrowstyle="-|>", color="#333", lw=1.4))
    ax.text(230, -200, "E", va="center", fontsize=9)
    ax.annotate("", xy=(160, -140), xytext=(160, -200),
                arrowprops=dict(arrowstyle="-|>", color="#333", lw=1.4))
    ax.text(160, -128, "N", ha="center", fontsize=9)
    ax.set_title("Three-building layout and probe regions")
    ax.set_xlabel("East (m)")
    ax.set_ylabel("North (m)")
    ax.set_xlim(-GRID_EXTENT_X, GRID_EXTENT_X)
    ax.set_ylim(-GRID_EXTENT_Y, GRID_EXTENT_Y)
    ax.set_aspect("equal")
    ax.legend(loc="upper left", fontsize=8, frameon=True)
    fig.tight_layout()
    out = os.path.join(DOCS, "fig_windflow_3bldg_layout.png")
    fig.savefig(out, dpi=160)
    plt.close(fig)
    print("wrote", out)


def main():
    rects = [b["rect"] for b in BUILDINGS]
    mask = rasterize_rects(rects)
    print(f"grid {GRID_SIZE}×{GRID_SIZE}, building cells {int(mask.sum())} / {mask.size}")
    print(f"cell size DX={DX:.2f} m  DY={DY:.2f} m")

    make_layout_figure(mask)
    dir_recs = make_direction_panel(mask)
    spd_recs = make_speed_panel(mask)
    all_recs = sweep_all(mask)

    payload = {
        "buildings": BUILDINGS,
        "speeds_mps": SPEEDS,
        "directions": [{"deg": d, "label": s, "phrase": p} for d, s, p in DIRECTIONS],
        "notes": (
            "Inviscid 2D potential flow (Laplace, no-penetration walls). "
            "No wakes or recirculation. Velocity field is linear in U_inf, "
            "so streamlines are independent of speed and speed-up ratios "
            "are constant for a given direction."
        ),
        "direction_panel_4mps": dir_recs,
        "speed_panel_westerly": spd_recs,
        "full_sweep": all_recs,
    }
    out_json = os.path.join(DOCS, "windflow_3bldg_stats.json")
    with open(out_json, "w") as f:
        json.dump(payload, f, indent=2)
    print("wrote", out_json)


if __name__ == "__main__":
    main()
