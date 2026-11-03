"""Regenerate the Gunn campus wind figure with the Navier-Stokes default model.

Reuses the campus rasterization + grid from make_windflow_figures.py so the
geometry matches the rest of the manuscript, but drives the field with
engine.navier_stokes.solve_navier_stokes (the live default).
"""

import os
import sys
import json
import importlib.util

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

mwf = importlib.util.spec_from_file_location(
    "mwf", os.path.join(_HERE, "make_windflow_figures.py"))
_mwf = importlib.util.module_from_spec(mwf)
mwf.loader.exec_module(_mwf)

from engine.navier_stokes import solve_navier_stokes  # noqa: E402

GRID_X, GRID_Y = _mwf.GRID_X, _mwf.GRID_Y
_x_lin, _y_lin = _mwf._x_lin, _mwf._y_lin
GRID_EXTENT_X, GRID_EXTENT_Y = _mwf.GRID_EXTENT_X, _mwf.GRID_EXTENT_Y
DX, DY = _mwf.DX, _mwf.DY
DOCS = _mwf.DOCS


def ns_field(mask, speed, direction_deg):
    u_inf, v_inf = _mwf.wind_components(speed, direction_deg)
    u, v = solve_navier_stokes(mask, u_inf, v_inf, DX, DY)
    spd = np.hypot(u, v)
    spd[mask] = np.nan
    fluid = ~mask
    dot = u * u_inf + v * v_inf
    rev = float((fluid & (dot < 0)).sum()) / float(fluid.sum())
    return u, v, spd, rev


def main():
    cache = os.path.join(_HERE, "static", "gunn", "detect_cache.json")
    with open(cache) as f:
        data = json.load(f)
    buildings = data.get("buildings", [])
    center_lat, center_lon = 37.4033, -122.1289
    try:
        cd = importlib.util.spec_from_file_location(
            "cd", os.path.join(_HERE, "data", "campus_data.py"))
        m = importlib.util.module_from_spec(cd)
        cd.loader.exec_module(m)
        g = m.CAMPUSES.get("gunn") if hasattr(m, "CAMPUSES") else None
        if g:
            center_lat, center_lon = g["center_lat"], g["center_lon"]
    except Exception as e:
        print("(default center)", e)

    mask = _mwf.rasterize_campus(buildings, center_lat, center_lon)
    print("campus building cells:", int(mask.sum()), "/", mask.size)

    speed = 4.0
    scenarios = [(225.0, "SW wind (from 225\u00b0)"), (270.0, "W wind (from 270\u00b0)")]
    vmax = 2.0 * speed
    fig, axes = plt.subplots(1, 2, figsize=(13.5, 6.2))
    for ax, (direction, label) in zip(axes, scenarios):
        print("solving NS", label, "...")
        u, v, spd, rev = ns_field(mask, speed, direction)
        spd_plot = np.clip(np.nan_to_num(spd, nan=0.0), 0, vmax)
        pcm = ax.pcolormesh(GRID_X, GRID_Y, spd_plot, cmap="turbo",
                            vmin=0, vmax=vmax, shading="auto")
        ax.streamplot(_x_lin, _y_lin, u, v, color="black", density=2.0,
                      linewidth=0.6, arrowsize=0.8)
        _mwf.draw_buildings(ax, mask, color="#dddddd", alpha=1.0)
        cb = fig.colorbar(pcm, ax=ax, fraction=0.046, pad=0.02)
        cb.set_label("wind speed (m/s)")
        ax.set_title(f"{label}  (lee recirculation {rev*100:.0f}% of area)", fontsize=12)
        ax.set_xlabel("East (m)"); ax.set_ylabel("North (m)")
        ax.set_xlim(-GRID_EXTENT_X, GRID_EXTENT_X)
        ax.set_ylim(-GRID_EXTENT_Y, GRID_EXTENT_Y)
        ax.set_aspect("equal")
        print(f"  reversed-flow fraction={rev:.3f} max={np.nanmax(spd):.2f}")

    fig.suptitle("Simulated wind field over Gunn High School footprints "
                 "(4 m/s ambient, 2D Navier-Stokes)", fontsize=13, y=0.99)
    fig.tight_layout(rect=[0, 0, 1, 0.95])
    out = os.path.join(DOCS, "fig_windflow_campus.png")
    fig.savefig(out, dpi=170)
    plt.close(fig)
    print("wrote", out)


if __name__ == "__main__":
    main()
