"""Figure 4: NS wind field over a labeled fraction of the Gunn campus.

Crops to the named academic-core buildings, rasterizes only that subset onto a
finer grid, draws the time-averaged pimpleFoam wind (k-omega SST; foam_fields.py)
for a southwesterly and a westerly wind, and labels each named building once
(merging duplicate footprints that share a name). Overwrites docs/fig_windflow_campus.png.
"""

import os
import sys
import json

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patheffects as pe
from matplotlib.patches import FancyBboxPatch

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
from foam_fields import mean_uv  # noqa: E402

DOCS = os.path.abspath(os.path.join(_HERE, "..", "docs"))

# --- Crop + grid -------------------------------------------------------------
SEL_X, SEL_Y = 175.0, 150.0      # keep buildings whose centroid is within this
DISP_X, DISP_Y = 190.0, 165.0    # plotted half-extent (m)
# Solve the wind field on a domain ~2x the plotted window so the free stream can
# expand around the academic core rather than being confined by the lateral
# walls (which would inflate the whole field by ~1.5x - a finite-domain blockage
# artifact). The plot and all statistics are then restricted to the display
# window (the near field around the labeled buildings).
PAD = 2.0
GEX, GEY = DISP_X * PAD, DISP_Y * PAD   # solved half-extent (m)
GRID = 280
_x = np.linspace(-GEX, GEX, GRID)
_y = np.linspace(-GEY, GEY, GRID)
GX, GY = np.meshgrid(_x, _y)
DX = 2 * GEX / (GRID - 1)
DY = 2 * GEY / (GRID - 1)
METERS_PER_DEG_LAT = 111320.0


def _display_mask():
    return (np.abs(GX) <= DISP_X) & (np.abs(GY) <= DISP_Y)


def wind_components(speed, direction_deg):
    theta = np.radians(270.0 - direction_deg)
    return speed * np.cos(theta), speed * np.sin(theta)


def load_buildings():
    with open(os.path.join(_HERE, "static", "gunn", "detect_cache.json")) as f:
        data = json.load(f)
    return data.get("buildings", [])


def poly_local(poly, clat, clon, mplon):
    xs = np.array([(p[1] - clon) * mplon for p in poly])
    ys = np.array([(p[0] - clat) * METERS_PER_DEG_LAT for p in poly])
    return xs, ys


def rasterize(polys):
    gx = GX.ravel(); gy = GY.ravel()
    inside = np.zeros(gx.shape, dtype=bool)
    for xs, ys in polys:
        in_bbox = (gx >= xs.min()) & (gx <= xs.max()) & (gy >= ys.min()) & (gy <= ys.max())
        idx = np.where(in_bbox)[0]
        if idx.size == 0:
            continue
        px, py = gx[idx], gy[idx]
        n = len(xs); hit = np.zeros(px.shape, dtype=bool); j = n - 1
        for i in range(n):
            cond = ((ys[i] > py) != (ys[j] > py)) & (
                px < (xs[j] - xs[i]) * (py - ys[i]) / (ys[j] - ys[i] + 1e-12) + xs[i])
            hit ^= cond; j = i
        inside[idx] |= hit
    return inside.reshape(GX.shape)


def draw_buildings(ax, mask):
    ax.contourf(GX, GY, mask.astype(float), levels=[0.5, 1.5],
                colors=["#dcdcdc"], alpha=1.0)
    ax.contour(GX, GY, mask.astype(float), levels=[0.5],
               colors="#555555", linewidths=0.7)


def ns_field(mask, speed, direction_deg):
    u_inf, v_inf = wind_components(speed, direction_deg)
    u, v = mean_uv("campus", direction_deg, speed, _x, _y)
    u[mask] = 0.0; v[mask] = 0.0
    spd = np.hypot(u, v); spd[mask] = np.nan
    # Lee-recirculation fraction over the display window (near field) only.
    fluid = (~mask) & _display_mask()
    rev = float((fluid & (u * u_inf + v * v_inf < 0)).sum()) / float(fluid.sum())
    return u, v, spd, rev


def draw_wind_compass(ax, u_inf, v_inf, wind_from):
    """Compact compass in the title margin; arrow points downwind."""
    norm = max(float(np.hypot(u_inf, v_inf)), 1e-12)
    dx, dy = 0.045 * u_inf / norm, 0.045 * v_inf / norm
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
        arrowprops=dict(arrowstyle="-|>", color="white", lw=2.3,
                        mutation_scale=12),
        zorder=13, annotation_clip=False,
    )
    ann.arrow_patch.set_path_effects(
        [pe.withStroke(linewidth=3.6, foreground="black")]
    )
    ax.text(
        0.092, 1.025, f"FROM {wind_from}",
        transform=ax.transAxes, ha="center", va="bottom", fontsize=6.0,
        color="white", fontweight="bold", zorder=13, clip_on=False,
    )


def main():
    buildings = load_buildings()
    # Center on the median of named buildings (academic core).
    nc = [b for b in buildings if b.get("name") and b.get("polygon")]
    clat = float(np.median([np.mean([p[0] for p in b["polygon"]]) for b in nc]))
    clon = float(np.median([np.mean([p[1] for p in b["polygon"]]) for b in nc]))
    mplon = METERS_PER_DEG_LAT * np.cos(np.radians(clat))

    # Select buildings whose centroid falls inside the crop.
    sel_polys = []
    label_pts = {}   # name -> list of (x, y) vertices for centroid
    n_named = 0
    for b in buildings:
        poly = b.get("polygon")
        if not poly or len(poly) < 3:
            continue
        xs, ys = poly_local(poly, clat, clon, mplon)
        cx, cy = xs.mean(), ys.mean()
        if abs(cx) <= SEL_X and abs(cy) <= SEL_Y:
            sel_polys.append((xs, ys))
            name = b.get("name")
            if name:
                label_pts.setdefault(name, []).append((cx, cy))
    print(f"selected {len(sel_polys)} buildings; {len(label_pts)} unique names")

    mask = rasterize(sel_polys)
    print("building cells:", int(mask.sum()), "/", mask.size)

    speed = 4.0
    scenarios = [(225.0, "SW", "Southwesterly wind (from 225\u00b0)"),
                 (270.0, "W", "Westerly wind (from 270\u00b0)")]
    vmax = 2.0 * speed
    fig, axes = plt.subplots(1, 2, figsize=(15.0, 7.4))
    revs = []
    for ax, (direction, short, label) in zip(axes, scenarios):
        print("solving NS", label, "...")
        u, v, spd, rev = ns_field(mask, speed, direction)
        u_inf, v_inf = wind_components(speed, direction)
        revs.append(rev)
        spd_plot = np.clip(np.nan_to_num(spd, nan=0.0), 0, vmax)
        pcm = ax.pcolormesh(GX, GY, spd_plot, cmap="turbo",
                            vmin=0, vmax=vmax, shading="auto")
        ax.streamplot(_x, _y, u, v, color="black", density=2.4,
                      linewidth=0.5, arrowsize=0.7)
        draw_buildings(ax, mask)
        # one label per unique name, at the mean of its footprint centroids
        for name, pts in label_pts.items():
            px = np.mean([p[0] for p in pts]); py = np.mean([p[1] for p in pts])
            if abs(px) <= DISP_X - 4 and abs(py) <= DISP_Y - 4:
                t = ax.text(px, py, name, ha="center", va="center",
                            fontsize=6.2, color="#111111", fontweight="bold",
                            zorder=6)
                t.set_path_effects([pe.withStroke(linewidth=1.6, foreground="white")])
        draw_wind_compass(ax, u_inf, v_inf, short)
        cb = fig.colorbar(pcm, ax=ax, fraction=0.032, pad=0.012,
                          shrink=0.72, aspect=27)
        cb.set_label("wind speed (m/s)", fontsize=8.5)
        cb.ax.tick_params(labelsize=7.5)
        ax.set_title(label, fontsize=11.5, x=0.61, pad=11)
        ax.set_xlabel("East (m)"); ax.set_ylabel("North (m)")
        ax.set_xlim(-DISP_X, DISP_X); ax.set_ylim(-DISP_Y, DISP_Y)
        ax.set_aspect("equal")
        dmax = np.nanmax(np.where(_display_mask(), spd, np.nan))
        print(f"  reversed-flow fraction={rev:.3f}  max(display)={dmax:.2f}")

    fig.suptitle("Time-averaged pimpleFoam (k-\u03c9 SST) wind over the Gunn High School "
                 "academic core (4 m/s ambient)", fontsize=13, y=0.99)
    fig.tight_layout(rect=[0, 0, 1, 0.95])
    out = os.path.join(DOCS, "fig_windflow_campus.png")
    fig.savefig(out, dpi=175)
    plt.close(fig)
    print("wrote", out)
    print(f"reversed fractions: SW={revs[0]*100:.0f}%  W={revs[1]*100:.0f}%")


if __name__ == "__main__":
    main()
