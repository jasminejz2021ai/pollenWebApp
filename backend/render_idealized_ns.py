"""Regenerate fig_windflow_idealized.png with the Navier-Stokes default model.

Panel (a) keeps the conventional uniform-wind assumption; panel (b) shows the
2D incompressible Navier-Stokes field (engine.navier_stokes) with its lee-side
recirculation.

The Navier-Stokes field is solved on a domain roughly twice the plotted window
so the free stream can expand around the building cluster instead of being
confined by the lateral walls; the plot is then cropped back to the display
window. Solving on the plotted window alone makes the whole channel read ~1.5x
the ambient speed purely from blockage, which is a finite-domain artifact rather
than campus physics.
"""

import os
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

from engine.navier_stokes import solve_navier_stokes  # noqa: E402

DOCS = os.path.abspath(os.path.join(_HERE, "..", "docs"))

# Display window (what the reader sees) and the larger solve domain.
DISP_X, DISP_Y = 320.0, 280.0
PAD = 2.0
GEX, GEY = DISP_X * PAD, DISP_Y * PAD
GRID = 240
_x = np.linspace(-GEX, GEX, GRID)
_y = np.linspace(-GEY, GEY, GRID)
GX, GY = np.meshgrid(_x, _y)
DX = 2 * GEX / (GRID - 1)
DY = 2 * GEY / (GRID - 1)


def wind_components(speed, direction_deg):
    theta = np.radians(270.0 - direction_deg)
    return speed * np.cos(theta), speed * np.sin(theta)


def rasterize_rects(rects):
    mask = np.zeros_like(GX, dtype=bool)
    for x0, y0, x1, y1 in rects:
        mask |= (GX >= x0) & (GX <= x1) & (GY >= y0) & (GY <= y1)
    return mask


def draw_buildings(ax, mask, color="#444", alpha=0.9):
    ax.contourf(GX, GY, mask.astype(float), levels=[0.5, 1.5],
                colors=[color], alpha=alpha)
    ax.contour(GX, GY, mask.astype(float), levels=[0.5],
               colors="black", linewidths=0.8)


def main():
    # Identical idealized layout to the original figure.
    rects = [
        (-180, 40, -60, 150),
        (-30, 40, 90, 150),
        (-180, -150, -60, -40),
        (-30, -150, 90, -40),
        (150, -30, 240, 60),
    ]
    mask = rasterize_rects(rects)

    speed = 4.0
    direction = 270.0  # westerly
    u_inf, v_inf = wind_components(speed, direction)
    u, v = solve_navier_stokes(mask, u_inf, v_inf, DX, DY)
    spd = np.hypot(u, v)
    spd[mask] = np.nan
    fluid = ~mask
    # Statistics reported over the display window (near field), not the padded
    # solve domain, so they describe the campus rather than the outer buffer.
    disp = (np.abs(GX) <= DISP_X) & (np.abs(GY) <= DISP_Y) & fluid
    rev = float((disp & (u * u_inf + v * v_inf < 0)).sum()) / float(disp.sum())
    print("reversed-flow fraction (NS, W):", round(rev, 4),
          " max %.2f m/s (display window)" % np.nanmax(spd[disp]))

    vmax = 2.0 * speed
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.4))

    # (a) Uniform wind.
    ax = axes[0]
    step = max(1, int(GRID / 15))
    ax.quiver(GX[::step, ::step], GY[::step, ::step],
              np.full_like(GX[::step, ::step], u_inf),
              np.full_like(GY[::step, ::step], v_inf),
              color="#1f77b4", scale=110, width=0.004, alpha=0.85)
    draw_buildings(ax, mask)
    ax.set_title("(a) Uniform wind (conventional assumption)", fontsize=12)
    ax.set_xlabel("East (m)"); ax.set_ylabel("North (m)")
    ax.set_xlim(-DISP_X, DISP_X)
    ax.set_ylim(-DISP_Y, DISP_Y)
    ax.set_aspect("equal")

    # (b) Navier-Stokes: speed heatmap + streamlines with lee eddies.
    ax = axes[1]
    spd_plot = np.clip(np.nan_to_num(spd, nan=0.0), 0, vmax)
    pcm = ax.pcolormesh(GX, GY, spd_plot, cmap="turbo",
                        vmin=0, vmax=vmax, shading="auto")
    ax.streamplot(_x, _y, u, v, color="black", density=1.5,
                  linewidth=0.8, arrowsize=0.9)
    draw_buildings(ax, mask, color="#dddddd", alpha=1.0)
    cb = fig.colorbar(pcm, ax=ax, fraction=0.046, pad=0.02)
    cb.set_label("wind speed (m/s)")
    ax.set_title("(b) Navier-Stokes: diverted, channeled, with lee eddies",
                 fontsize=12)
    ax.set_xlabel("East (m)"); ax.set_ylabel("North (m)")
    ax.set_xlim(-DISP_X, DISP_X)
    ax.set_ylim(-DISP_Y, DISP_Y)
    ax.set_aspect("equal")

    fig.suptitle("Ambient 4 m/s westerly wind in a school micro-environment",
                 fontsize=13, y=0.99)
    fig.tight_layout(rect=[0, 0, 1, 0.96])
    out = os.path.join(DOCS, "fig_windflow_idealized.png")
    fig.savefig(out, dpi=170)
    plt.close(fig)
    print("wrote", out)


if __name__ == "__main__":
    main()
