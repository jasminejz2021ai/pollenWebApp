"""Sample a precomputed OpenFOAM pimpleFoam wind field onto the CAM grid.

The live Python Navier-Stokes solver is a first-order projection method at
an *effective* Re ~ 280. The Gunn campus wind used here is instead the
time-averaged 2D URANS field from OpenFOAM's pimpleFoam (k-omega SST) on a
1 m mesh, endTime = 300 s, averaged from 60 s, one run per wind direction:
~/cfd_runs/gunn_ns2d_campus (315°) and ~/cfd_runs/gunn_campus_dirs/from_DDD
(0, 45, ..., 270°). Each is cached as static/<campus>/openfoam_uv_DDD.npz.

OpenFOAM frame (geometry.py): x=east, y=north, origin (37.40035, -122.13325).
CAM frame: same axes, origin = campus center. This module converts between them.
"""

from __future__ import annotations

import json
import os
import re
import struct
from pathlib import Path

import numpy as np

# OpenFOAM / geometry.py origin (not the CAM campus center).
OF_LAT0 = 37.40035
OF_LON0 = -122.13325
OF_MLAT = 111320.0
OF_MLON = 111320.0 * np.cos(np.radians(OF_LAT0))

DEFAULT_CASE = Path(os.path.expanduser("~/cfd_runs/gunn_ns2d_campus"))
DIRS_ROOT = Path(os.path.expanduser("~/cfd_runs/gunn_campus_dirs"))
CACHE_NAME = "openfoam_uv.npz"
CACHE_GLOB = "openfoam_uv*.npz"

# Use the nearest solved pimpleFoam direction when it is within this angle of
# the requested met direction (8 directions at 45° spacing are at most 22.5°
# away). Wider than that, buildings see a different approach flow and we fall
# back to the in-house solver.
DIR_TOL_DEG = 25.0

_CACHE = {}


def _static_dir(campus_key: str = "gunn") -> Path:
    here = Path(__file__).resolve().parent.parent
    return here / "static" / campus_key


def _static_cache_path(campus_key: str = "gunn", wind_from_deg: float | None = None) -> Path:
    if wind_from_deg is None:
        return _static_dir(campus_key) / CACHE_NAME
    return _static_dir(campus_key) / f"openfoam_uv_{int(round(wind_from_deg)) % 360:03d}.npz"


def _read_foam_list(path: Path, components: int):
    """Read a binary OpenFOAM volScalar/volVector internalField."""
    raw = path.read_bytes()
    header, _, rest = raw.partition(b"internalField")
    if not rest:
        raise ValueError(f"no internalField in {path}")
    if rest.lstrip().startswith(b"uniform"):
        nums = re.findall(rb"[-+0-9.eE]+", rest.split(b";", 1)[0])
        vals = [float(x) for x in nums[:components]]
        return np.array(vals, dtype=np.float64)
    m = re.search(rb"(\d+)\s*\(", rest)
    if not m:
        raise ValueError(f"cannot parse list in {path}")
    n = int(m.group(1))
    blob = rest[m.end(): m.end() + n * components * 8]
    arr = np.frombuffer(blob, dtype="<f8", count=n * components)
    if components == 1:
        return arr.copy()
    return arr.reshape(n, components).copy()


def extract_uv_npz(
    case_dir: Path = DEFAULT_CASE,
    out_path: Path | None = None,
    time: str = "300",
    dx: float = 2.0,
) -> Path:
    """Rasterize UMean onto a regular north-up grid and write a .npz cache."""
    case = Path(case_dir)
    meta = json.loads((case / "case_meta.json").read_text())
    field_dir = case / "ns" / time
    C = _read_foam_list(field_dir / "C", 3)
    U = _read_foam_list(field_dir / "UMean", 3)
    xy = C[:, :2]
    x0, x1, y0, y1 = meta["domain"]
    xs = np.arange(x0, x1 + 0.5 * dx, dx)
    ys = np.arange(y0, y1 + 0.5 * dx, dx)
    nx, ny = xs.size, ys.size
    from scipy.spatial import cKDTree
    tree = cKDTree(xy)
    gx, gy = np.meshgrid(xs, ys)
    dist, idx = tree.query(np.column_stack([gx.ravel(), gy.ravel()]), workers=-1)
    near = dist <= 1.6 * dx
    u = np.full(gx.size, np.nan, dtype=np.float32)
    v = np.full(gx.size, np.nan, dtype=np.float32)
    u[near] = U[idx[near], 0]
    v[near] = U[idx[near], 1]
    u = u.reshape(ny, nx)
    v = v.reshape(ny, nx)
    if out_path is None:
        out_path = _static_cache_path("gunn", meta.get("wind_from_deg", 315.0))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_path,
        u=u, v=v,
        x0=np.float64(xs[0]), y0=np.float64(ys[0]),
        dx=np.float64(dx), dy=np.float64(dx),
        wind_from_deg=np.float64(meta.get("wind_from_deg", 315.0)),
        U_inf=np.float64(meta.get("U_inf", 3.5)),
        of_lat0=np.float64(OF_LAT0), of_lon0=np.float64(OF_LON0),
        model=np.asarray("openfoam-pimpleFoam-kOmegaSST"),
    )
    return out_path


def _load_npz(path: Path) -> dict:
    hit = _CACHE.get(str(path))
    if hit is not None:
        return hit
    data = np.load(path, allow_pickle=False)
    pack = {k: data[k] for k in data.files}
    _CACHE[str(path)] = pack
    return pack


def _available_fields(campus_key: str) -> dict:
    """Map solved wind-from angle -> cache path for every cached direction."""
    found = {}
    for path in sorted(_static_dir(campus_key).glob(CACHE_GLOB)):
        try:
            deg = float(_load_npz(path)["wind_from_deg"]) % 360.0
        except (OSError, KeyError, ValueError):
            continue
        if path.name != CACHE_NAME or deg not in found:
            found[deg] = path
    return found


def cam_xy_to_openfoam(x, y, center_lat: float, center_lon: float):
    """Convert CAM local metres (origin = campus center) to OpenFOAM metres."""
    cam_mlon = 111320.0 * np.cos(np.radians(center_lat))
    lat = center_lat + np.asarray(y) / OF_MLAT
    lng = center_lon + np.asarray(x) / cam_mlon
    return (lng - OF_LON0) * OF_MLON, (lat - OF_LAT0) * OF_MLAT


def _bilinear(field, fx, fy):
    ny, nx = field.shape
    j = np.clip(np.floor(fx).astype(int), 0, nx - 2)
    i = np.clip(np.floor(fy).astype(int), 0, ny - 2)
    tx = np.clip(fx - j, 0.0, 1.0)
    ty = np.clip(fy - i, 0.0, 1.0)
    v00 = field[i, j]
    v10 = field[i, j + 1]
    v01 = field[i + 1, j]
    v11 = field[i + 1, j + 1]
    return (1 - tx) * (1 - ty) * v00 + tx * (1 - ty) * v10 + (1 - tx) * ty * v01 + tx * ty * v11


def _circ_diff(a, b):
    return abs((a - b + 180.0) % 360.0 - 180.0)


def sample_openfoam_wind(
    x_grid: np.ndarray,
    y_grid: np.ndarray,
    u_inf: float,
    v_inf: float,
    center_lat: float,
    center_lon: float,
    campus_key: str = "gunn",
    require_direction: bool = True,
):
    """Return (u, v) on x_grid/y_grid from the pimpleFoam cache, or None.

    Uses the cached direction nearest the requested one; velocities are scaled
    from the solved 3.5 m/s run to the requested speed. If require_direction
    is True, return None when no cached direction is within DIR_TOL_DEG.
    """
    fields = _available_fields(campus_key)
    if not fields:
        return None
    speed = float(np.hypot(u_inf, v_inf))
    if speed < 1e-6:
        z = np.zeros_like(x_grid, dtype=float)
        return z, z
    # Met "from" direction matching CAM's wind_components convention.
    toward = float(np.degrees(np.arctan2(v_inf, u_inf))) % 360.0
    met_from = (270.0 - toward) % 360.0
    solved_from = min(fields, key=lambda d: _circ_diff(met_from, d))
    if require_direction and _circ_diff(met_from, solved_from) > DIR_TOL_DEG:
        return None
    path = fields[solved_from]
    pack = _load_npz(path)
    key = (str(path), x_grid.shape, float(x_grid.flat[0]), float(x_grid.flat[-1]),
           float(y_grid.flat[0]), float(y_grid.flat[-1]), center_lat, center_lon)
    sampled = _SAMPLED.get(key)
    if sampled is None:
        sampled = _sample_pack(pack, x_grid, y_grid, center_lat, center_lon)
        _SAMPLED[key] = sampled
    scale = speed / max(float(pack["U_inf"]), 1e-6)
    return np.multiply(sampled[0], scale, dtype=float), np.multiply(sampled[1], scale, dtype=float)


_SAMPLED = {}


def _sample_pack(pack, x_grid, y_grid, center_lat, center_lon, rows=64):
    """Solved-speed (u, v) of one cache on the grid, as float32.

    Done in row blocks: the bilinear lookup needs ~20 grid-sized temporaries.
    """
    u_src = pack["u"].astype(float)
    v_src = pack["v"].astype(float)
    u_fill = np.nan_to_num(u_src, nan=0.0)
    v_fill = np.nan_to_num(v_src, nan=0.0)
    u = np.empty(x_grid.shape, dtype=np.float32)
    v = np.empty(x_grid.shape, dtype=np.float32)
    for r0 in range(0, x_grid.shape[0], rows):
        x_of, y_of = cam_xy_to_openfoam(
            x_grid[r0:r0 + rows], y_grid[r0:r0 + rows], center_lat, center_lon)
        fx = (x_of - float(pack["x0"])) / float(pack["dx"])
        fy = (y_of - float(pack["y0"])) / float(pack["dy"])
        # Nearest cache cell: NaN means an OpenFOAM building (cut from the mesh).
        jn = np.clip(np.rint(fx).astype(int), 0, u_src.shape[1] - 1)
        in_ = np.clip(np.rint(fy).astype(int), 0, u_src.shape[0] - 1)
        inside_of_building = ~np.isfinite(u_src[in_, jn])
        ub = _bilinear(u_fill, fx, fy)
        vb = _bilinear(v_fill, fx, fy)
        ub[inside_of_building] = 0.0
        vb[inside_of_building] = 0.0
        u[r0:r0 + rows] = np.nan_to_num(ub, nan=0.0)
        v[r0:r0 + rows] = np.nan_to_num(vb, nan=0.0)
    return u, v


if __name__ == "__main__":
    cases = [DEFAULT_CASE] + sorted(DIRS_ROOT.glob("from_*"))
    for case in cases:
        if not (case / "ns" / "300" / "UMean").exists():
            print(f"skip {case} (no UMean at 300 s)")
            continue
        print(f"wrote {extract_uv_npz(case)}")
