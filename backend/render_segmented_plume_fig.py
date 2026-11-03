"""
Illustrate the segmented Gaussian plume model used by CAM.

Two panels, identical source and identical 2D pimpleFoam wind field:

  (a) Classical straight-axis Gaussian plume. The plume axis is fixed by the
      single wind vector sampled at the source, so it drives straight through
      the downwind building - unphysical.

  (b) Segmented Gaussian plume (CAM default). The plume centerline follows the
      streamline traced from the source through the wind field, so it bends
      around the building and lingers in the sheltered lee.

Uses the real engine.dispersion functions on the time-averaged pimpleFoam wind
of this scene (k-omega SST; foam_fields.py). Writes docs/fig_segmented_plume.png.
"""

import os
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LogNorm

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

from foam_fields import mean_uv                                 # noqa: E402
from engine.dispersion import (                                 # noqa: E402
    gaussian_plume,
    gaussian_segmented_plume,
    trace_streamline,
    _sample_uv,
    _wind_speed_dir_from_uv,
)
from engine.phenology import settling_velocity                  # noqa: E402

DOCS = os.path.abspath(os.path.join(_HERE, "..", "docs"))

# --- Grid --------------------------------------------------------------------
# The wind field is solved on a domain ~2x the plotted window so the free stream
# expands around the blocks instead of being confined by the lateral walls
# (which would inflate the whole field); the plot is cropped to DISP_X/DISP_Y.
DISP_X, DISP_Y = 300.0, 220.0
PAD = 2.0
GRID_SIZE = 300
GEX = DISP_X * PAD   # solve half-extent east (m)
GEY = DISP_Y * PAD   # solve half-extent north (m)
_x = np.linspace(-GEX, GEX, GRID_SIZE)
_y = np.linspace(-GEY, GEY, GRID_SIZE)
GX, GY = np.meshgrid(_x, _y)
DX = 2 * GEX / (GRID_SIZE - 1)
DY = 2 * GEY / (GRID_SIZE - 1)

# --- Scene -------------------------------------------------------------------
# One building block downwind of the source; a westerly wind pushes the plume
# toward it. The source sits upwind and offset north of the block centerline so
# its streamline curves around the north face.
BUILDINGS = [
    (10.0, -60.0, 150.0, 60.0),    # main obstacle
    (10.0, 95.0, 150.0, 175.0),    # a second block north, to form a channel
]
SOURCE = (-160.0, 35.0)
SPEED = 4.0
DIRECTION = 270.0   # from the west -> blows east (+x)
EMISSION = 1.0e6
STAB = "D"
SRC_H = 6.0
REC_H = 1.5
V_S = settling_velocity("valley_oak")


def wind_components(speed, direction_deg):
    theta = np.radians(270.0 - direction_deg)
    return speed * np.cos(theta), speed * np.sin(theta)


def rasterize(rects):
    mask = np.zeros_like(GX, dtype=bool)
    for x0, y0, x1, y1 in rects:
        mask |= (GX >= x0) & (GX <= x1) & (GY >= y0) & (GY <= y1)
    return mask


def draw_buildings(ax, mask):
    ax.contourf(GX, GY, mask.astype(float), levels=[0.5, 1.5],
                colors=["#cfcfcf"], alpha=1.0)
    ax.contour(GX, GY, mask.astype(float), levels=[0.5],
               colors="#555555", linewidths=0.9)


def main():
    mask = rasterize(BUILDINGS)
    u_inf, v_inf = wind_components(SPEED, DIRECTION)
    u, v = mean_uv("plume", DIRECTION, SPEED, _x, _y)
    u[mask] = 0.0
    v[mask] = 0.0

    sx, sy = SOURCE

    # (a) Straight-axis plume: source-local wind direction (old coupling).
    su, sv = _sample_uv(sx, sy, u, v, GEX, GEY)
    s_speed, s_dir = _wind_speed_dir_from_uv(su, sv)
    if s_speed < 0.5:
        s_speed = 0.5
    C_straight = gaussian_plume(
        GX, GY, sx, sy, EMISSION, s_speed, s_dir, SRC_H, REC_H, STAB, V_S)
    C_straight = np.where(mask, np.nan, C_straight)

    # (b) Segmented plume: centerline follows the streamline.
    C_seg = gaussian_segmented_plume(
        GX, GY, sx, sy, EMISSION, u, v, GEX, GEY, SRC_H, REC_H, STAB,
        settling_velocity=V_S)
    C_seg = np.where(mask, np.nan, C_seg)

    # Streamline (plume axis) traced from the source for panel (b).
    px, py, ps, pU = trace_streamline(sx, sy, u, v, GEX, GEY)

    # Straight axis segment for panel (a): from source along source-local wind.
    ang = np.radians(270.0 - s_dir)  # met-from -> vector direction
    ax_dx, ax_dy = np.cos(ang), np.sin(ang)
    L = 460.0
    straight_x = np.array([sx, sx + ax_dx * L])
    straight_y = np.array([sy, sy + ax_dy * L])

    # Shared color scale (log) from the combined positive concentrations.
    both = np.concatenate([
        C_straight[np.isfinite(C_straight) & (C_straight > 0)].ravel(),
        C_seg[np.isfinite(C_seg) & (C_seg > 0)].ravel(),
    ])
    vmax = np.percentile(both, 99.7)
    vmin = vmax * 1e-3
    norm = LogNorm(vmin=vmin, vmax=vmax)

    fig, axes = plt.subplots(1, 2, figsize=(13.2, 5.6))
    titles = [
        "(a) Classical straight-axis Gaussian plume",
        "(b) Segmented plume: axis follows the streamline",
    ]
    fields = [C_straight, C_seg]
    for k, (ax, C, title) in enumerate(zip(axes, fields, titles)):
        Cpos = np.clip(np.nan_to_num(C, nan=0.0), vmin, vmax)
        pcm = ax.pcolormesh(GX, GY, Cpos, cmap="magma", norm=norm,
                            shading="auto")
        # faint wind streamlines for context
        ax.streamplot(_x, _y, u, v, color="#9fd3ff", density=1.1,
                      linewidth=0.5, arrowsize=0.6)
        draw_buildings(ax, mask)
        if k == 0:
            ax.plot(straight_x, straight_y, color="#00e0d0", lw=2.0, ls="--",
                    label="plume axis (fixed at source)")
        else:
            ax.plot(px, py, color="#00e0d0", lw=2.0, ls="--",
                    label="plume axis = streamline")
        ax.plot([sx], [sy], marker="*", markersize=15, color="white",
                markeredgecolor="black", markeredgewidth=0.8, label="source tree")
        ax.set_title(title, fontsize=11.5)
        ax.set_xlabel("East (m)")
        ax.set_ylabel("North (m)")
        ax.set_xlim(-DISP_X, DISP_X)
        ax.set_ylim(-DISP_Y, DISP_Y)
        ax.set_aspect("equal")
        ax.legend(loc="lower left", fontsize=8, framealpha=0.85)
        cb = fig.colorbar(pcm, ax=ax, fraction=0.046, pad=0.02)
        cb.set_label("relative pollen concentration")

    fig.suptitle("Straight vs. streamline-following (segmented) Gaussian plume "
                 "on the same time-averaged pimpleFoam wind field\n(4 m/s westerly; "
                 f"Valley Oak source, $v_s$ = {100 * V_S:.1f} cm/s)",
                 fontsize=12.5, y=0.99)
    fig.tight_layout(rect=[0, 0, 1, 0.92])
    out = os.path.join(DOCS, "fig_segmented_plume.png")
    fig.savefig(out, dpi=170)
    plt.close(fig)
    print("wrote", out)
    print(f"  streamline length {ps[-1]:.0f} m, {px.size} vertices")


if __name__ == "__main__":
    main()
