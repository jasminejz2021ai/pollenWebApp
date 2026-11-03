"""Campus pollen map on the steady RANS wind: docs/fig_campus_pollen_steady.png.

The Gunn academic core of Figure 4 (render_campus_labeled_ns.py) with the
iteration-averaged simpleFoam wind (cfd/build_paper_steady_cases.py) for the
southwesterly and westerly 4 m/s cases. Every detected campus tree emits per
the app's phenology model on DAY, and the app's segmented Gaussian plume
(superpose_sources_varwind) sums the trees' potency-weighted concentration at
1.5 m. Pass --urans to use the time-averaged pimpleFoam wind instead (check only).
"""
import json
import os
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patheffects as pe
from matplotlib.colors import LogNorm

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
import render_campus_labeled_ns as r4  # noqa: E402
from foam_fields import mean_uv, steady_uv, STEADY_RUNS, CFD  # noqa: E402
from engine.dispersion import superpose_sources_varwind  # noqa: E402
from engine.phenology import build_flora_matrix  # noqa: E402

URANS = "--urans" in sys.argv
DAY = 91                       # April 1, spring peak
HX, HY = 380.0, 330.0          # core of the CFD domain (m)
XS = np.linspace(-HX, HX, 507)
YS = np.linspace(-HY, HY, 441)
X, Y = np.meshgrid(XS, YS)
OUT = os.path.join(r4.DOCS, "fig_campus_pollen_urans_check.png" if URANS else "fig_campus_pollen_steady.png")


def rasterize(polys):
    from matplotlib.path import Path
    pts = np.column_stack([X.ravel(), Y.ravel()])
    inside = np.zeros(len(pts), bool)
    for p in polys:
        inside |= Path(np.asarray(p)).contains_points(pts)
    return inside.reshape(X.shape)


def case_solid(solid, wind_from):
    """The building mask of the steady case, including any notch filled for the solver."""
    if URANS:
        return solid
    meta = json.load(open(os.path.join(STEADY_RUNS, f"campus_{wind_from:03.0f}_4", "case_meta.json")))
    closing = meta.get("solid_closing")
    if not closing:
        return solid
    sys.path.insert(0, CFD)
    from build_paper_steady_cases import close_gaps
    return close_gaps(solid, X, Y, closing["cells"], closing["boxes"])


def campus_frame():
    """Figure 4's local frame: centred on the median of named building centroids."""
    buildings = r4.load_buildings()
    nc = [b for b in buildings if b.get("name") and b.get("polygon")]
    clat = float(np.median([np.mean([p[0] for p in b["polygon"]]) for b in nc]))
    clon = float(np.median([np.mean([p[1] for p in b["polygon"]]) for b in nc]))
    return buildings, clat, clon, r4.METERS_PER_DEG_LAT * np.cos(np.radians(clat))


def main():
    buildings, clat, clon, mplon = campus_frame()
    meta = json.load(open(os.path.join(STEADY_RUNS, "campus_270_4", "case_meta.json")))
    solid = rasterize(meta["polys"])

    with open(os.path.join(_HERE, "static", "gunn", "detect_cache.json")) as f:
        trees = json.load(f)["trees"]
    locs = []
    for t in trees:
        x, y = (t["lng"] - clon) * mplon, (t["lat"] - clat) * r4.METERS_PER_DEG_LAT
        if abs(x) < HX and abs(y) < HY:
            locs.append({"x": x, "y": y, "species_key": t.get("species_key", "coast_live_oak"),
                         "radius_m": t.get("radius_m")})
    n_all = len(locs)
    ix = np.clip(np.searchsorted(XS, [p["x"] for p in locs]), 0, len(XS) - 1)
    iy = np.clip(np.searchsorted(YS, [p["y"] for p in locs]), 0, len(YS) - 1)
    locs = [p for p, a, b in zip(locs, iy, ix) if not solid[a, b]]
    flora = build_flora_matrix(locs, DAY, campus_key="gunn")
    print(f"{len(locs)} trees in the domain ({n_all - len(locs)} inside building footprints dropped)")

    label_pts = {}
    for b in buildings:
        if b.get("name") and b.get("polygon"):
            xs, ys = r4.poly_local(b["polygon"], clat, clon, mplon)
            if abs(xs.mean()) <= r4.SEL_X and abs(ys.mean()) <= r4.SEL_Y:
                label_pts.setdefault(b["name"], []).append((xs.mean(), ys.mean()))

    scenarios = [(225.0, "SW", "Southwesterly wind (from 225\u00b0)"),
                 (270.0, "W", "Westerly wind (from 270\u00b0)")]
    norm = LogNorm(1, 1000)
    fig, axes = plt.subplots(1, 2, figsize=(13.5, 6.0), layout="constrained")
    stats = {}
    base_solid = solid
    for ax, (wd, short, label) in zip(axes, scenarios):
        solid = case_solid(base_solid, wd)
        u, v = (mean_uv if URANS else steady_uv)("campus", wd, 4.0, XS, YS)
        u[solid] = 0.0; v[solid] = 0.0
        uinf, vinf = r4.wind_components(4.0, wd)
        c = superpose_sources_varwind(X, Y, flora, u, v, HX, HY, DAY, "D", 1.5,
                                      solid=solid, ambient_uv=(uinf, vinf))
        c[solid] = 0.0
        win = (np.abs(X) <= r4.DISP_X) & (np.abs(Y) <= r4.DISP_Y) & ~solid
        stats[short] = {"max": float(c[win].max()), "median": float(np.median(c[win])),
                        "p95": float(np.percentile(c[win], 95))}
        print(short, stats[short])
        im = ax.pcolormesh(XS, YS, np.where(c >= 1, c, np.nan), cmap="YlOrRd", norm=norm,
                           shading="auto", rasterized=True)
        ax.contourf(X, Y, solid.astype(float), levels=[0.5, 1.5], colors=["#d0d0d0"])
        ax.contour(X, Y, solid.astype(float), levels=[0.5], colors="#555555", linewidths=0.6)
        tx = np.array([p["x"] for p in locs]); ty = np.array([p["y"] for p in locs])
        ax.scatter(tx, ty, s=3, c="#2e8b3a", lw=0, zorder=5)
        for name, pts in label_pts.items():
            px = np.mean([p[0] for p in pts]); py = np.mean([p[1] for p in pts])
            if abs(px) <= r4.DISP_X - 4 and abs(py) <= r4.DISP_Y - 4:
                t = ax.text(px, py, name, ha="center", va="center", fontsize=6.0,
                            color="#111111", fontweight="bold", zorder=6)
                t.set_path_effects([pe.withStroke(linewidth=1.5, foreground="white")])
        r4.draw_wind_compass(ax, uinf, vinf, short)
        ax.set_title(label, fontsize=11.5, x=0.61, pad=11)
        ax.set_xlabel("East (m)"); ax.set_ylabel("North (m)")
        ax.set_xlim(-r4.DISP_X, r4.DISP_X); ax.set_ylim(-r4.DISP_Y, r4.DISP_Y)
        ax.set_aspect("equal"); ax.set_facecolor("white")
    fig.colorbar(im, ax=axes, shrink=0.8, pad=0.01,
                 label="potency-weighted pollen at 1.5 m (grains/m$^3$)")
    fig.savefig(OUT, dpi=175)
    json.dump({"day": DAY, "n_trees": len(locs), "window": [r4.DISP_X, r4.DISP_Y], "stats": stats},
              open(OUT.replace(".png", ".json"), "w"), indent=1)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
