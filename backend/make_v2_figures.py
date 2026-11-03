"""Figures and tables for paper_v2: steady simpleFoam + segmented plume vs
transient pimpleFoam + stochastic Lagrangian particles (three buildings,
westerly 4 m/s, one Valley Oak at (-330, 20) m).

Inputs (built and run by campus-pollen-app/cfd):
  ~/cfd_runs/paper_steady/three_270_4/umean_1200x480.npz    simpleFoam, U averaged over iterations 6000-9000
  ~/cfd_runs/paper_transient/three_270_4/umean_1200x480.npz pimpleFoam, U averaged over t = 300-1500 s
  ~/cfd_runs/paper_transient/three_270_4/series_5m.npz      pimpleFoam U, nu_t every 1 s
  ~/cfd_runs/paper_transient/three_270_4/lpt_oak.npz        lpt_transient.py output

Usage:  venv/bin/python make_v2_figures.py   (writes PNGs and v2_results.json to ../docs)
"""
import json
import os

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LogNorm, ListedColormap
from matplotlib.patches import Rectangle, Circle
from scipy.interpolate import RegularGridInterpolator

from engine.dispersion import gaussian_segmented_plume
from engine.phenology import settling_velocity
from sim_three_buildings_ns import draw_wind_compass

DOCS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs")
STEADY = os.path.expanduser("~/cfd_runs/paper_steady/three_270_4")
TRANS = os.path.expanduser("~/cfd_runs/paper_transient/three_270_4")
BLDGS = [(-150.0, 10.0, -30.0, 120.0), (30.0, 10.0, 150.0, 120.0), (-50.0, -150.0, 90.0, -50.0)]
NAMES = ["B1", "B2", "B3"]
TREE = (-330.0, 20.0)
HX, HY = 1200.0, 480.0
VIEW = (-560.0, 1200.0, -480.0, 480.0)
V_S = settling_velocity("valley_oak")
SITES = [("S1 upwind of B1", -200.0, 20.0), ("S2 B1-B3 gap", 0.0, -20.0),
         ("S3 lee of B2", 200.0, 60.0), ("S4 lee of B3", 150.0, -100.0),
         ("S5 near wake", 400.0, 0.0), ("S6 far wake", 900.0, 0.0)]
plt.rcParams.update({"font.size": 10})


def buildings(ax, labels=True, color="white"):
    for (x0, y0, x1, y1), n in zip(BLDGS, NAMES):
        ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, fc="#555555", ec=color, lw=0.8, zorder=5))
        if labels:
            ax.text(0.5 * (x0 + x1), 0.5 * (y0 + y1), n, color="white", ha="center", va="center",
                    fontsize=8, zorder=6)
    ax.add_patch(Circle(TREE, 10, fc="#2e8b3a", ec="white", lw=0.8, zorder=6))


def frame(ax, title):
    ax.set_xlim(VIEW[0], VIEW[1]); ax.set_ylim(VIEW[2], VIEW[3]); ax.set_aspect("equal")
    ax.set_title(title, fontsize=10, loc="left"); ax.set_xlabel("x (m)"); ax.set_ylabel("y (m)")


def wind_badge(ax, title):
    """Westerly compass badge in the top-left margin, as in the direction figures; title shifted right."""
    draw_wind_compass(ax, 4.0, 0.0, "W")
    ax.set_title(title, fontsize=10, x=0.59, pad=11)


def load_mean(path):
    d = np.load(path)
    xs = np.linspace(-HX, HX, d["u"].shape[1]); ys = np.linspace(-HY, HY, d["u"].shape[0])
    return xs, ys, d["u"].astype(float), d["v"].astype(float)


def solid_on(X, Y):
    s = np.zeros(X.shape, bool)
    for x0, y0, x1, y1 in BLDGS:
        s |= (X >= x0) & (X <= x1) & (Y >= y0) & (Y <= y1)
    return s


def fig_wind(xs, ys, us, vs, ut, vt):
    X, Y = np.meshgrid(xs, ys)
    sol = solid_on(X, Y)
    S, T = np.hypot(us, vs), np.hypot(ut, vt)
    S[sol] = np.nan; T[sol] = np.nan
    fig, axs = plt.subplots(1, 2, figsize=(12.5, 3.9), sharey=True, layout="constrained")
    for ax, F, u, v, t in [(axs[0], S, us, vs, "(a) Steady RANS (simpleFoam), iterations 6000-9000"),
                           (axs[1], T, ut, vt, "(b) URANS (pimpleFoam), t = 300-1500 s")]:
        im = ax.pcolormesh(xs, ys, F, cmap="viridis", vmin=0, vmax=6, shading="auto")
        ax.streamplot(xs, ys, np.where(sol, np.nan, u), np.where(sol, np.nan, v), density=1.1,
                      color="white", linewidth=0.5, arrowsize=0.6)
        buildings(ax); frame(ax, ""); wind_badge(ax, t)
    axs[1].set_ylabel("")
    fig.colorbar(im, ax=axs, label="|U| (m/s)", shrink=0.9, pad=0.01)
    fig.savefig(os.path.join(DOCS, "fig_v2_steady_vs_urans.png"), dpi=200)
    plt.close(fig)


def plume_maps(xs, ys, us, vs):
    X, Y = np.meshgrid(xs, ys)
    sol = solid_on(X, Y)
    kw = dict(u_field=us, v_field=vs, grid_extent_x=HX, grid_extent_y=HY, source_height=6.0,
              solid=sol, settling_velocity=V_S, max_s=1500.0, pad=400.0)
    layer = np.mean([gaussian_segmented_plume(X, Y, *TREE, 1.0, receptor_height=z, **kw)
                     for z in (0.5, 1.5, 2.5)], axis=0)
    c15 = gaussian_segmented_plume(X, Y, *TREE, 1.0, receptor_height=1.5, **kw)
    c0 = gaussian_segmented_plume(X, Y, *TREE, 1.0, receptor_height=0.0, **kw)
    c15_nos = gaussian_segmented_plume(X, Y, *TREE, 1.0, receptor_height=1.5,
                                       **dict(kw, settling_velocity=0.0))
    for a in (layer, c15, c0, c15_nos):
        a[sol] = 0.0
    return layer, c15, V_S * c0, c15_nos


def fig_plume(xs, ys, us, vs, c15, dep, c15_nos):
    X, Y = np.meshgrid(xs, ys)
    sol = solid_on(X, Y)
    fig, ax = plt.subplots(1, 1, figsize=(8.2, 3.7))
    im = ax.pcolormesh(xs, ys, np.where(c15 > 1e-9, c15, np.nan), cmap="inferno", norm=LogNorm(1e-7, 1e-3),
                       shading="auto")
    ax.streamplot(xs, ys, np.where(sol, np.nan, us), np.where(sol, np.nan, vs), density=0.9,
                  color="#9ab", linewidth=0.4, arrowsize=0.5)
    buildings(ax); frame(ax, "")
    wind_badge(ax, "C/Q at 1.5 m, with settling (v_s = %.1f cm/s)" % (100 * V_S))
    fig.colorbar(im, ax=ax, label="C/Q (s m$^{-3}$)", shrink=0.85)
    ax.set_facecolor("#10131a")
    fig.tight_layout()
    fig.savefig(os.path.join(DOCS, "fig_v2_plume_steady.png"), dpi=200)
    plt.close(fig)


def fig_lpt_snaps(lpt, series):
    t0 = float(lpt["t0"])
    snaps = [30, 180, 600, 1200]
    fig, axs = plt.subplots(2, 2, figsize=(11.0, 5.6), sharex=True, sharey=True)
    xs, ys = series["xs"], series["ys"]
    zc = ListedColormap(plt.get_cmap("turbo")(np.linspace(0.05, 0.95, 256)))
    for i, (ax, ts) in enumerate(zip(axs.ravel(), snaps)):
        k = int(round(ts))
        spd = RegularGridInterpolator((ys, xs), np.hypot(series["u"][k], series["v"][k]),
                                      bounds_error=False, fill_value=np.nan)
        p = lpt[f"snap_{ts}"]
        sc = ax.scatter(p[0], p[1], c=spd((p[1], p[0])), s=0.2, cmap=zc, vmin=0, vmax=7, lw=0,
                        zorder=4, rasterized=True)
        buildings(ax, color="black")
        frame(ax, f"({'abcd'[i]}) {ts} s after release, {p.shape[1]:,} grains")
        if i < 2:
            ax.set_xlabel("")
        if i % 2:
            ax.set_ylabel("")
    fig.tight_layout(rect=[0, 0, 0.92, 1])
    cax = fig.add_axes([0.93, 0.15, 0.012, 0.7])
    fig.colorbar(sc, cax=cax, label="grain transport speed (m/s)")
    fig.savefig(os.path.join(DOCS, "fig_v2_lpt_snapshots.png"), dpi=200)
    plt.close(fig)


def fig_compare(lpt, xs, ys, layer, dep_pl):
    lx, ly = lpt["xs"], lpt["ys"]
    conc, dep = lpt["conc"].astype(float), lpt["dep"].astype(float)
    LX, LY = np.meshgrid(lx, ly)
    sol = solid_on(LX, LY)
    conc[sol] = np.nan
    # plume on the LPT grid
    ix = np.searchsorted(xs, lx); iy = np.searchsorted(ys, ly)
    pl = layer[np.ix_(np.clip(iy, 0, ys.size - 1), np.clip(ix, 0, xs.size - 1))]
    pd = dep_pl[np.ix_(np.clip(iy, 0, ys.size - 1), np.clip(ix, 0, xs.size - 1))]
    fig = plt.figure(figsize=(8.2, 10.8))
    gs = fig.add_gridspec(3, 2, height_ratios=[1, 1, 0.9])
    ax1 = fig.add_subplot(gs[0, :]); ax2 = fig.add_subplot(gs[1, :])
    ax3 = fig.add_subplot(gs[2, 0]); ax4 = fig.add_subplot(gs[2, 1])
    norm = LogNorm(1e-7, 1e-3)
    sm = conc.copy()
    im = ax1.pcolormesh(lx, ly, np.where(sm > 0, sm, np.nan), cmap="inferno", norm=norm, shading="auto")
    buildings(ax1); frame(ax1, f"(a) Lagrangian particles: C/Q in the 0-3 m layer, mean of last {lpt['avg_t']:.0f} s")
    ax1.set_facecolor("#10131a"); fig.colorbar(im, ax=ax1, label="C/Q (s m$^{-3}$)", shrink=0.85)
    im = ax2.pcolormesh(lx, ly, np.where(pl > 1e-9, pl, np.nan), cmap="inferno", norm=norm, shading="auto")
    buildings(ax2); frame(ax2, "(b) Segmented plume on the steady field: C/Q in the 0-3 m layer")
    ax2.set_facecolor("#10131a"); fig.colorbar(im, ax=ax2, label="C/Q (s m$^{-3}$)", shrink=0.85)
    # crosswind-integrated concentration and deposition vs x
    dy = ly[1] - ly[0]
    ok = lx > TREE[0] + 20
    ax3.semilogy(lx[ok], np.nansum(conc, axis=0)[ok] * dy, label="particles (URANS)", color="#e07020")
    ax3.semilogy(lx[ok], np.nansum(pl, axis=0)[ok] * dy, label="plume (steady RANS)", color="#2060c0")
    ax3.set_xlabel("x (m)"); ax3.set_ylabel("crosswind-integrated C/Q (s m$^{-2}$)")
    ax3.set_title("(c) Crosswind-integrated concentration", fontsize=10, loc="left"); ax3.legend(fontsize=8)
    for x0, _, x1, _ in BLDGS:
        ax3.axvspan(x0, x1, color="0.85", zorder=0); ax4.axvspan(x0, x1, color="0.85", zorder=0)
    dx = lx[1] - lx[0]
    ax4.plot(lx[ok], np.cumsum(np.nansum(dep, axis=0)[ok] * dy * dx), color="#e07020", label="particles (URANS)")
    ax4.plot(lx[ok], np.cumsum(np.nansum(pd, axis=0)[ok] * dy * dx), color="#2060c0", label="plume (steady RANS)")
    ax4.set_xlabel("x (m)"); ax4.set_ylabel("fraction of emission deposited upwind of x")
    ax4.set_title("(d) Cumulative deposition", fontsize=10, loc="left"); ax4.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(os.path.join(DOCS, "fig_v2_plume_vs_lpt.png"), dpi=200)
    plt.close(fig)
    return conc, dep, pl, pd


def site_value(F, gx, gy, x, y, r=10.0):
    X, Y = np.meshgrid(gx, gy)
    m = (np.hypot(X - x, Y - y) <= r) & np.isfinite(F)
    return float(np.mean(F[m])) if m.any() else float("nan")


def main():
    xs, ys, us, vs = load_mean(os.path.join(STEADY, "umean_1200x480.npz"))
    _, _, ut, vt = load_mean(os.path.join(TRANS, "umean_1200x480.npz"))
    X, Y = np.meshgrid(xs, ys)
    near = (np.abs(X) < 250) & (np.abs(Y) < 250) & ~solid_on(X, Y)
    wake = (X > 250) & (X < 1000) & (np.abs(Y) < 300)
    rms = lambda m: float(np.sqrt(np.mean((us - ut)[m] ** 2 + (vs - vt)[m] ** 2)))
    fig_wind(xs, ys, us, vs, ut, vt)

    layer, c15, dep_pl, c15_nos = plume_maps(xs, ys, us, vs)
    fig_plume(xs, ys, us, vs, c15, dep_pl, c15_nos)

    lpt = np.load(os.path.join(TRANS, "lpt_oak.npz"))
    series = np.load(os.path.join(TRANS, "series_5m.npz"))
    fig_lpt_snaps(lpt, series)
    conc, dep, pl, pd = fig_compare(lpt, xs, ys, layer, dep_pl)

    lx, ly = lpt["xs"], lpt["ys"]
    sites = []
    for name, x, y in SITES:
        sites.append(dict(site=name, x=x, y=y,
                          plume_C=site_value(pl, lx, ly, x, y), lpt_C=site_value(conc, lx, ly, x, y),
                          plume_F=site_value(pd, lx, ly, x, y), lpt_F=site_value(dep, lx, ly, x, y)))
    dA = (lx[1] - lx[0]) ** 2
    dy = ly[1] - ly[0]
    h0, h1 = (np.nansum(np.where(solid_on(*np.meshgrid(lx, ly)), 0.0, h), axis=0) * dy
              for h in lpt["conc_halves"].astype(float))
    band = (lx > TREE[0] + 50) & (lx < 1000.0)
    stationarity = float(np.max(np.abs(h1[band] - h0[band]) / (0.5 * (h0[band] + h1[band]))))
    res = dict(
        v_s=V_S,
        rms_steady_vs_urans_near=rms(near), rms_steady_vs_urans_wake=rms(wake),
        lpt_halves_max_rel_diff_crosswind_integrated_x_lt_1000=stationarity,
        lpt=dict(released=int(lpt["released"]), deposited=int(lpt["deposited"]),
                 exported=int(lpt["exported"]), airborne=int(lpt["airborne"]),
                 avg_t=float(lpt["avg_t"]), dt=float(lpt["dt"]), sc_t=float(lpt["sc_t"])),
        deposited_within_grid=dict(lpt=float(np.nansum(dep) * dA),
                                   plume=float(np.nansum(pd) * dA)),
        sites=sites)
    with open(os.path.join(DOCS, "v2_results.json"), "w") as f:
        json.dump(res, f, indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
