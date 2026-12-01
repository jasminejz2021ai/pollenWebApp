"""
Campus AeroAllergen Mapping (CAM) - Flask Application Server

REST API providing:
- Real-time pollen concentration grid calculations
- Student path exposure analysis
- Weather and pollen forecast data
- Flora and building campus data
"""

import ctypes
import gc
import os
import json
import sys
import threading
from collections import OrderedDict
import numpy as np
from datetime import date, timedelta
from flask import Flask, jsonify, request
from flask_cors import CORS

from engine.dispersion import superpose_sources, superpose_sources_varwind, wind_components, trace_streamline
from engine.potential_flow import solve_potential_flow
from engine.navier_stokes import solve_navier_stokes_cached, load_ns_fields
from engine.openfoam_wind import sample_openfoam_wind
from engine.phenology import (
    BOTANICAL_CATALOG,
    build_flora_matrix,
    day_of_year,
    get_active_species,
)
from engine.shadow import compute_full_shadow_matrix
from engine.path_integration import (
    path_exposure_dose,
    find_lowest_exposure_path,
    dose_to_risk_level,
)
from api.weather_service import fetch_current_wind, build_wind_override
from api.pollen_service import fetch_pollen_forecast, get_current_upi, upi_to_clinical_level
from api import feedback_store
from data.campus_data import get_campus, CAMPUSES, DEFAULT_CAMPUS

app = Flask(__name__, static_folder='static', static_url_path='/static')
CORS(app)

try:
    _malloc_trim = ctypes.CDLL("libc.so.6").malloc_trim if sys.platform.startswith("linux") else None
except (OSError, AttributeError):
    _malloc_trim = None
_HEAVY_ROUTES = ("/api/heatmap", "/api/advisory", "/api/wind-field", "/api/concentration",
                 "/api/path-exposure", "/api/optimal-route")


@app.after_request
def _release_freed_memory(response):
    # Render's free tier kills the instance at 512 MB; hand freed heap pages
    # from grid-sized temporaries back to the OS after each heavy request.
    if _malloc_trim is not None and request.path.startswith(_HEAVY_ROUTES):
        gc.collect()
        _malloc_trim(0)
    return response

# Grid configuration: covers the FULL map area for each campus.
# Concentration / building mask / path dose use a 600×600 campus grid
# (~1.1 m cells). Navier-Stokes is solved on a coarser wind mesh and
# interpolated up: a 600×600 viscous solve is ~100× slower (25× cells and
# a 5× smaller CFL step) and would freeze the interactive map.
GRID_SIZE = 600
WIND_GRID_SIZE = 200
GRID_EXTENT_X = 320.0  # meters E-W from center
GRID_EXTENT_Y = 280.0  # meters N-S from center


def _make_grid(n: int):
    x = np.linspace(-GRID_EXTENT_X, GRID_EXTENT_X, n)
    y = np.linspace(-GRID_EXTENT_Y, GRID_EXTENT_Y, n)
    return np.meshgrid(x, y)


GRID_X, GRID_Y = _make_grid(GRID_SIZE)
WIND_X, WIND_Y = _make_grid(WIND_GRID_SIZE)
GRID_DX = 2.0 * GRID_EXTENT_X / (GRID_SIZE - 1)
GRID_DY = 2.0 * GRID_EXTENT_Y / (GRID_SIZE - 1)
WIND_DX = 2.0 * GRID_EXTENT_X / (WIND_GRID_SIZE - 1)
WIND_DY = 2.0 * GRID_EXTENT_Y / (WIND_GRID_SIZE - 1)

# Fixed scale: peak spring concentration (April with all oaks active)
# This ensures summer shows as low relative to spring peak
FIXED_MAX_CONCENTRATION = 500.0  # grains/m³ (spring peak reference)

# Meters per degree latitude (approx constant)
METERS_PER_DEG_LAT = 111320.0


def resolve_campus():
    """Read the ?campus= query param and return the campus record."""
    return get_campus(request.args.get("campus", DEFAULT_CAMPUS))


def resolve_receptor_height():
    """Read the ?height= query param (breathing-zone height, m). Default 1.5,
    clamped to a sensible 0.5-3.0 m range."""
    h = request.args.get("height", 1.5, type=float)
    if h is None:
        h = 1.5
    return max(0.5, min(3.0, h))


def resolve_flow_mode():
    """Read the ?flow= query param.

    ns        (default) — OpenFOAM pimpleFoam (2D k-omega SST URANS) when a
              cached Gunn field exists and the live wind is near the solved
              direction; otherwise the in-house projection NS solver.
    openfoam  — force the pimpleFoam cache (ignore direction tolerance).
    python-ns — force the in-house projection solver.
    potential — inviscid Laplace / potential flow (fast, no eddies).
    uniform   — one campus-wide wind + empirical building-downwash.
    """
    raw = (request.args.get("flow") or "ns").strip().lower()
    if raw in ("uniform", "off", "none"):
        return "uniform"
    if raw in ("potential", "potential-flow", "laplace"):
        return "potential"
    if raw in ("openfoam", "pimple", "pimplefoam", "of"):
        return "openfoam"
    if raw in ("python-ns", "inhouse", "projection"):
        return "python-ns"
    return "ns"


def resolve_potential_flow():
    """Back-compat wrapper: True unless the caller asked for uniform wind."""
    return resolve_flow_mode() != "uniform"


def resolve_wind(campus, body=None):
    """Return wind conditions. In test mode (explicit wind params supplied via
    query string or JSON body) build the wind from those values; otherwise fetch
    live conditions for the campus. Test params: wind_speed, wind_dir,
    stability (optional), temperature (optional), humidity (optional)."""
    src = body if body else request.args

    def _get(key, cast=float):
        if body is not None:
            return body.get(key)
        v = request.args.get(key)
        return cast(v) if v is not None else None

    speed = _get("wind_speed")
    direction = _get("wind_dir")
    if speed is not None and direction is not None:
        stability = _get("stability", str)
        temperature = _get("temperature")
        humidity = _get("humidity")
        return build_wind_override(
            float(speed), float(direction),
            stability_class=stability if stability else None,
            temperature=float(temperature) if temperature is not None else None,
            humidity=float(humidity) if humidity is not None else None,
        )
    return fetch_current_wind(campus["center_lat"], campus["center_lon"])


def campus_static_path(campus_key: str, filename: str) -> str:
    """Path to a per-campus static file, falling back to the legacy top-level file."""
    base = os.path.dirname(__file__)
    campus_path = os.path.join(base, 'static', campus_key, filename)
    if os.path.exists(campus_path):
        return campus_path
    return os.path.join(base, 'static', filename)


NS_FIELDS_FILE = "ns_fields.npz"

for _key in CAMPUSES:
    load_ns_fields(campus_static_path(_key, NS_FIELDS_FILE))


# /heatmap and /advisory are requested together on every page load and need the
# same field; on Render's shared CPU one evaluation takes seconds, so compute it
# once per condition and let concurrent requests wait for that result.
_CONC_CACHE: "OrderedDict[tuple, tuple]" = OrderedDict()   # key -> (field, flow model)
_CONC_LOCKS: dict = {}
_CONC_GUARD = threading.Lock()
_CONC_CACHE_SIZE = 12
_FIELD_COMPUTE = threading.Lock()


def compute_concentration_field(campus: dict, wind_data: dict, current_day: int,
                                receptor_height: float = 1.5,
                                use_potential_flow: bool = False,
                                flow_mode: str = None) -> np.ndarray:
    cache_path = campus_static_path(campus["key"], 'detect_cache.json')
    mtime = os.path.getmtime(cache_path) if os.path.exists(cache_path) else 0.0
    key = (campus["key"], round(float(wind_data["speed"]), 2),
           round(float(wind_data["direction"]), 1), wind_data.get("stability_class", "D"),
           current_day, round(float(receptor_height), 2), use_potential_flow, flow_mode, mtime)
    with _CONC_GUARD:
        if key in _CONC_CACHE:
            _CONC_CACHE.move_to_end(key)
            field, compute_concentration_field.last_flow_model = _CONC_CACHE[key]
            return field.astype(float)
        lock = _CONC_LOCKS.setdefault(key, threading.Lock())
    with lock:
        with _CONC_GUARD:
            if key in _CONC_CACHE:
                field, compute_concentration_field.last_flow_model = _CONC_CACHE[key]
                return field.astype(float)
        # One field at a time: each holds several grid-sized arrays, and the
        # free tier's fractional CPU gains nothing from computing them in parallel.
        with _FIELD_COMPUTE:
            field = _compute_concentration_field(campus, wind_data, current_day, receptor_height,
                                                 use_potential_flow, flow_mode)
        with _CONC_GUARD:
            _CONC_CACHE[key] = (field.astype(np.float32),
                                getattr(compute_concentration_field, "last_flow_model", flow_mode))
            while len(_CONC_CACHE) > _CONC_CACHE_SIZE:
                _CONC_CACHE.popitem(last=False)
            _CONC_LOCKS.pop(key, None)
    return field


def _compute_concentration_field(campus: dict, wind_data: dict, current_day: int,
                                 receptor_height: float = 1.5,
                                 use_potential_flow: bool = False,
                                 flow_mode: str = None) -> np.ndarray:
    """Run the full dispersion simulation for a campus.

    Uses SAM-detected trees and SAM-detected building rooftops from the campus
    detection cache when available. Detected buildings carry a footprint
    (width_m x length_m) but no measured height (satellite imagery is top-down),
    so a default average height of 5 m is assumed for wake effects.
    receptor_height is the breathing-zone height (m) at which concentration is
    evaluated (default 1.5 m).
    """
    if flow_mode is None:
        flow_mode = "ns" if use_potential_flow else "uniform"
    center_lat = campus["center_lat"]
    center_lon = campus["center_lon"]
    mplat = METERS_PER_DEG_LAT
    mplon = 111320.0 * np.cos(np.radians(center_lat))

    cache_path = campus_static_path(campus["key"], 'detect_cache.json')
    mask_path = campus_static_path(campus["key"], 'building_mask.npy')

    # Use detected trees if available; otherwise fall back to the campus flora set
    detected_trees = []
    detected_buildings = []
    if os.path.exists(cache_path):
        with open(cache_path) as f:
            detect_data = json.load(f)
            detected_trees = detect_data.get("trees", [])
            detected_buildings = detect_data.get("buildings", [])

    if detected_trees:
        tree_locations = []
        for dt in detected_trees:
            species_key = dt.get("species_key", "coast_live_oak")
            x = (dt["lng"] - center_lon) * mplon
            y = (dt["lat"] - center_lat) * mplat
            tree_locations.append({
                "x": x, "y": y, "species_key": species_key,
                "radius_m": dt.get("radius_m"),
            })
        flora_matrix = build_flora_matrix(tree_locations, current_day, campus_key=campus["key"])
    else:
        flora_matrix = build_flora_matrix(campus["trees"], current_day, campus_key=campus["key"])

    if flora_matrix.shape[0] == 0:
        return np.zeros_like(GRID_X)

    # Buildings for the wake model: prefer SAM-detected rooftops (converted from
    # lat/lng + footprint to local meters). Height is floors x 3 m when the
    # building carries a floor count or explicit height, else a 5 m default.
    DEFAULT_BUILDING_HEIGHT_M = 5.0
    METERS_PER_FLOOR = 3.0
    if detected_buildings:
        buildings = []
        for b in detected_buildings:
            bx = (b["lng"] - center_lon) * mplon
            by = (b["lat"] - center_lat) * mplat
            width = b.get("width_m", 15.0)
            length = b.get("length_m", b.get("height_m", 15.0))
            if b.get("floors"):
                height = float(b["floors"]) * METERS_PER_FLOOR
            elif b.get("height"):
                height = float(b["height"])
            else:
                height = DEFAULT_BUILDING_HEIGHT_M
            buildings.append({
                "x": bx, "y": by,
                "width": width,
                "length": length,
                "height": height,
            })
    else:
        buildings = [
            {"x": b["local_x"], "y": b["local_y"],
             "width": b["width"], "height": b["height"], "length": b["length"]}
            for b in campus["buildings"]
        ]

    if flow_mode != "uniform" and detected_buildings:
        # Building-resolving wind field, then a segmented Gaussian plume
        # whose centerline follows the local streamline from each tree.
        # Default wind is OpenFOAM pimpleFoam when a cached field exists;
        # otherwise the in-house projection NS on WIND_GRID, upsampled to 600.
        building_mask = _rasterize_buildings(
            detected_buildings, center_lat, center_lon, mplat, mplon)
        u_field, v_field, used = _wind_on_grid(
            campus, wind_data, flow_mode, GRID_X, GRID_Y, building_mask)
        compute_concentration_field.last_flow_model = used
        concentration = superpose_sources_varwind(
            GRID_X, GRID_Y, flora_matrix, u_field, v_field,
            GRID_EXTENT_X, GRID_EXTENT_Y, current_day,
            wind_data.get("stability_class", "D"), receptor_height,
            solid=building_mask,
            ambient_uv=wind_components(wind_data["speed"], wind_data["direction"]),
        )
    else:
        building_mask = None
        compute_concentration_field.last_flow_model = "uniform"
        concentration = superpose_sources(
            GRID_X, GRID_Y,
            flora_matrix,
            wind_data["speed"],
            wind_data["direction"],
            buildings,
            current_day,
            wind_data.get("stability_class", "D"),
            receptor_height,
        )

    # Zero out concentration over building footprints: at breathing height
    # inside a building there is no outdoor pollen exposure. Reuse the mask from
    # the potential-flow step when available, else build it from the detected
    # polygons (or fall back to a legacy .npy mask).
    if building_mask is None and detected_buildings:
        building_mask = _rasterize_buildings(detected_buildings, center_lat, center_lon, mplat, mplon)
    if building_mask is not None:
        concentration[building_mask] = 0.0
    elif os.path.exists(mask_path):
        legacy_mask = np.load(mask_path)
        if legacy_mask.shape == concentration.shape:
            concentration[legacy_mask] = 0.0

    return concentration


def _wind_on_grid(campus, wind_data, flow_mode, grid_x, grid_y, building_mask=None):
    """Return (u, v, model_name) on grid_x/grid_y.

    Prefers the OpenFOAM pimpleFoam cache. The in-house solver still runs on
    the 200×200 wind mesh and is resampled if the cache cannot be used.
    """
    u_inf, v_inf = wind_components(wind_data["speed"], wind_data["direction"])
    if flow_mode == "potential":
        mask = building_mask if building_mask is not None and building_mask.shape == grid_x.shape else None
        if mask is None:
            mask = _rasterize_on_wind_mesh(campus)
            u_w, v_w = solve_potential_flow(mask, u_inf, v_inf)
            return _resample_field(u_w, grid_x.shape[0]), _resample_field(v_w, grid_x.shape[0]), "potential"
        return (*solve_potential_flow(mask, u_inf, v_inf), "potential")

    if flow_mode != "python-ns":
        of = sample_openfoam_wind(
            grid_x, grid_y, u_inf, v_inf,
            campus["center_lat"], campus["center_lon"],
            campus_key=campus.get("key", "gunn"),
            require_direction=(flow_mode != "openfoam"),
        )
        if of is not None:
            u_of, v_of = of
            if building_mask is not None and building_mask.shape == u_of.shape:
                u_of = u_of.copy(); v_of = v_of.copy()
                u_of[building_mask] = 0.0
                v_of[building_mask] = 0.0
            return u_of, v_of, "openfoam-pimpleFoam"

    mask = _rasterize_on_wind_mesh(campus) if building_mask is None or building_mask.shape != (WIND_GRID_SIZE, WIND_GRID_SIZE) else building_mask
    u_w, v_w = solve_navier_stokes_cached(mask, u_inf, v_inf, WIND_DX, WIND_DY)
    if grid_x.shape == u_w.shape:
        u_out, v_out = u_w, v_w
    else:
        u_out = _resample_field(u_w, grid_x.shape[0])
        v_out = _resample_field(v_w, grid_x.shape[0])
    if building_mask is not None and building_mask.shape == u_out.shape:
        u_out = u_out.copy(); v_out = v_out.copy()
        u_out[building_mask] = 0.0
        v_out[building_mask] = 0.0
    return u_out, v_out, "ns"


_WIND_MASKS: dict = {}


def _rasterize_on_wind_mesh(campus):
    center_lat = campus["center_lat"]
    center_lon = campus["center_lon"]
    mplat = METERS_PER_DEG_LAT
    mplon = 111320.0 * np.cos(np.radians(center_lat))
    cache_path = campus_static_path(campus["key"], "detect_cache.json")
    mtime = os.path.getmtime(cache_path) if os.path.exists(cache_path) else 0.0
    key = (campus["key"], mtime)
    hit = _WIND_MASKS.get(key)
    if hit is not None:
        return hit.copy()
    buildings = []
    if os.path.exists(cache_path):
        with open(cache_path) as f:
            buildings = json.load(f).get("buildings", [])
    mask = _rasterize_buildings(
        buildings, center_lat, center_lon, mplat, mplon,
        grid_x=WIND_X, grid_y=WIND_Y)
    _WIND_MASKS[key] = mask
    return mask.copy()


def _resample_field(field: np.ndarray, n: int) -> np.ndarray:
    """Bilinear-resample a 2D field onto an n×n grid."""
    if field.shape == (n, n):
        return field
    from scipy.ndimage import zoom
    return zoom(field, (n / field.shape[0], n / field.shape[1]), order=1)


def _rasterize_buildings(detected_buildings, center_lat, center_lon, mplat, mplon,
                         grid_x=None, grid_y=None):
    """Return a boolean grid mask that is True inside any detected building
    footprint. Polygons (lat/lng) are converted to local meters and tested
    against the concentration grid with a vectorized point-in-polygon test."""
    if grid_x is None:
        grid_x = GRID_X
    if grid_y is None:
        grid_y = GRID_Y
    mask = np.zeros_like(grid_x, dtype=bool)
    gx = grid_x.ravel()
    gy = grid_y.ravel()
    inside = np.zeros(gx.shape, dtype=bool)

    for b in detected_buildings:
        poly = b.get("polygon")
        if not poly or len(poly) < 3:
            continue
        # Convert polygon corners (lat, lng) to local meters (x=E, y=N).
        xs = np.array([(pt[1] - center_lon) * mplon for pt in poly])
        ys = np.array([(pt[0] - center_lat) * mplat for pt in poly])
        # Quick bounding-box reject for speed.
        in_bbox = (gx >= xs.min()) & (gx <= xs.max()) & (gy >= ys.min()) & (gy <= ys.max())
        if not np.any(in_bbox):
            continue
        idx = np.where(in_bbox)[0]
        px, py = gx[idx], gy[idx]
        # Ray-casting point-in-polygon, vectorized over candidate points.
        n = len(xs)
        hit = np.zeros(px.shape, dtype=bool)
        j = n - 1
        for i in range(n):
            xi, yi, xj, yj = xs[i], ys[i], xs[j], ys[j]
            cond = ((yi > py) != (yj > py)) & (
                px < (xj - xi) * (py - yi) / (yj - yi + 1e-12) + xi)
            hit ^= cond
            j = i
        inside[idx] |= hit

    mask = inside.reshape(grid_x.shape)
    return mask


@app.route("/api/health", methods=["GET"])
def health():
    body = {"status": "ok", "service": "CAM Backend"}
    try:
        with open("/proc/self/status") as f:
            rss_kb = next(int(line.split()[1]) for line in f if line.startswith("VmRSS:"))
        body["rss_mb"] = round(rss_kb / 1024)
    except (OSError, StopIteration):
        pass
    return jsonify(body)


@app.route("/api/feedback", methods=["GET"])
def get_feedback():
    """List visitor comments, newest first."""
    limit = max(1, min(request.args.get("limit", 200, type=int), 500))
    return jsonify({"comments": feedback_store.list_feedback(limit),
                    "storage": feedback_store.storage_kind()})


@app.route("/api/feedback", methods=["POST"])
def post_feedback():
    """Add a visitor comment: JSON {name?, topic?, message}."""
    fields, error = feedback_store.validate(request.get_json(silent=True))
    if error:
        return jsonify({"error": error}), 400
    client = (request.headers.get("X-Forwarded-For") or request.remote_addr or "?").split(",")[0].strip()
    if feedback_store.rate_limited(client):
        return jsonify({"error": "Too many comments in a short time. Please try again later."}), 429
    return jsonify({"comment": feedback_store.add_feedback(fields)}), 201


@app.route("/api/campuses", methods=["GET"])
def list_campuses():
    """List available campuses with their display metadata and map config."""
    out = []
    for key, c in CAMPUSES.items():
        out.append({
            "key": key,
            "name": c["name"],
            "subtitle": c["subtitle"],
            "center_lat": c["center_lat"],
            "center_lon": c["center_lon"],
            "bounds": c["bounds"],
            "boundary": [{"lat": pt[0], "lng": pt[1]} for pt in c["boundary"]],
        })
    return jsonify({"campuses": out, "default": DEFAULT_CAMPUS})


@app.route("/api/static/<path:filename>", methods=["GET"])
def serve_static(filename):
    """Serve a per-campus static file (e.g. satellite.png). Use ?campus=."""
    from flask import send_from_directory
    campus_key = get_campus(request.args.get("campus", DEFAULT_CAMPUS))["key"]
    campus_dir = os.path.join(os.path.dirname(__file__), 'static', campus_key)
    if os.path.exists(os.path.join(campus_dir, filename)):
        resp = send_from_directory(campus_dir, filename)
    else:
        resp = send_from_directory('static', filename)
    if filename.endswith((".jpg", ".png")):
        resp.cache_control.public = True
        resp.cache_control.max_age = 7 * 24 * 3600
        resp.cache_control.no_cache = None
    return resp


@app.route("/api/concentration", methods=["GET"])
def get_concentration():
    """
    Get current pollen concentration grid.
    Query params: day (optional, Julian day override)
    """
    campus = resolve_campus()
    current_day = request.args.get("day", day_of_year(), type=int)
    wind_data = resolve_wind(campus)

    concentration = compute_concentration_field(campus, wind_data, current_day,
                                                resolve_receptor_height(),
                                                flow_mode=resolve_flow_mode())

    # Downsample for JSON transfer (~100×100 preview)
    step = max(1, GRID_SIZE // 100)
    sampled_c = concentration[::step, ::step]
    sampled_x = GRID_X[::step, ::step]
    sampled_y = GRID_Y[::step, ::step]

    return jsonify({
        "concentration": sampled_c.tolist(),
        "grid_x": sampled_x.tolist(),
        "grid_y": sampled_y.tolist(),
        "max_concentration": float(np.max(concentration)),
        "mean_concentration": float(np.mean(concentration)),
        "wind": wind_data,
        "current_day": current_day,
        "grid_size": GRID_SIZE,
        "grid_resolution_m": round(GRID_DX, 2),
    })


def _solve_campus_wind(campus, wind_data, flow_mode="ns"):
    """Return (u_field, v_field, building_mask) for the campus, or (None, None, None)."""
    center_lat = campus["center_lat"]
    center_lon = campus["center_lon"]
    mplat = METERS_PER_DEG_LAT
    mplon = 111320.0 * np.cos(np.radians(center_lat))
    cache_path = campus_static_path(campus["key"], "detect_cache.json")
    detected_buildings = []
    if os.path.exists(cache_path):
        with open(cache_path) as f:
            detected_buildings = json.load(f).get("buildings", [])
    if not detected_buildings:
        return None, None, None
    building_mask = _rasterize_buildings(
        detected_buildings, center_lat, center_lon, mplat, mplon,
        grid_x=WIND_X, grid_y=WIND_Y)
    u_field, v_field, used = _wind_on_grid(
        campus, wind_data, flow_mode, WIND_X, WIND_Y, building_mask)
    _solve_campus_wind.last_flow_model = used
    return u_field, v_field, building_mask


@app.route("/api/wind-field", methods=["GET"])
def get_wind_field():
    """Downsampled NS (or potential-flow) velocity field for map visualization.

    Returns quiver arrows and a few streamlines in lat/lng. Query: campus,
    flow, wind_speed, wind_dir (test-mode overrides).
    """
    campus = resolve_campus()
    wind_data = resolve_wind(campus)
    flow_mode = resolve_flow_mode()
    if flow_mode == "uniform":
        flow_mode = "ns"
    u_field, v_field, building_mask = _solve_campus_wind(campus, wind_data, flow_mode)
    if u_field is None:
        return jsonify({"arrows": [], "streamlines": [], "wind": wind_data, "flow_model": flow_mode})

    center_lat = campus["center_lat"]
    center_lon = campus["center_lon"]
    mplat = METERS_PER_DEG_LAT
    mplon = 111320.0 * np.cos(np.radians(center_lat))

    arrows = []
    ny, nx = u_field.shape
    step = max(1, ny // 18)
    for i in range(step // 2, ny, step):
        for j in range(step // 2, nx, step):
            if building_mask is not None and building_mask[i, j]:
                continue
            u = float(u_field[i, j]); v = float(v_field[i, j])
            speed = float(np.hypot(u, v))
            if speed < 0.2:
                continue
            # Don't draw an arrow whose shaft immediately enters a building.
            if building_mask is not None:
                ni = min(max(i + int(round(v / speed)), 0), ny - 1)
                nj = min(max(j + int(round(u / speed)), 0), nx - 1)
                if building_mask[ni, nj]:
                    continue
            lat = center_lat + WIND_Y[i, j] / mplat
            lng = center_lon + WIND_X[i, j] / mplon
            arrows.append({
                "lat": round(lat, 6), "lng": round(lng, 6),
                "u": round(u, 3), "v": round(v, 3),
                "speed": round(speed, 3),
            })

    streamlines = []
    seed_step = max(1, ny // 8)
    for i in range(seed_step // 2, ny, seed_step):
        for j in range(seed_step // 2, nx, seed_step):
            if building_mask is not None and building_mask[i, j]:
                continue
            sx, sy = float(WIND_X[i, j]), float(WIND_Y[i, j])
            px, py, _, _ = trace_streamline(
                sx, sy, u_field, v_field, GRID_EXTENT_X, GRID_EXTENT_Y,
                ds=8.0, max_s=280.0, min_speed=0.2, solid=building_mask,
            )
            if px.size < 4:
                continue
            line = []
            for x, y in zip(px, py):
                line.append({
                    "lat": round(center_lat + y / mplat, 6),
                    "lng": round(center_lon + x / mplon, 6),
                })
            streamlines.append(line)

    return jsonify({
        "arrows": arrows,
        "streamlines": streamlines,
        "wind": wind_data,
        "flow_model": getattr(_solve_campus_wind, "last_flow_model", flow_mode),
    })


@app.route("/api/heatmap", methods=["GET"])
def get_heatmap():
    """
    Get concentration data formatted for frontend heatmap overlay.
    Returns lat/lng weighted points for Google Maps HeatmapLayer.
    """
    current_day = request.args.get("day", day_of_year(), type=int)
    campus = resolve_campus()
    wind_data = resolve_wind(campus)
    flow_mode = resolve_flow_mode()
    concentration = compute_concentration_field(campus, wind_data, current_day,
                                                resolve_receptor_height(),
                                                flow_mode=flow_mode)

    center_lat = campus["center_lat"]
    center_lon = campus["center_lon"]
    meters_per_deg_lat = METERS_PER_DEG_LAT
    meters_per_deg_lon = 111320.0 * np.cos(np.radians(center_lat))

    # Use FIXED scale so spring peak = 1.0, summer shows as proportionally low
    max_c = FIXED_MAX_CONCENTRATION
    # Every 2nd cell → 300×300 display grid (~2.1 m). Fine enough to show the
    # 600×600 solve without sending 360k JSON weights.
    step = 2
    sampled = concentration[::step, ::step]
    weights = np.clip(sampled / max_c, 0.0, 1.0)
    weights[sampled <= 0.5] = 0.0

    heatmap_points = []
    point_step = max(step, GRID_SIZE // 75)
    for i in range(0, GRID_SIZE, point_step):
        for j in range(0, GRID_SIZE, point_step):
            c = concentration[i, j]
            if c > 0.5:
                heatmap_points.append({
                    "lat": round(center_lat + GRID_Y[i, j] / meters_per_deg_lat, 7),
                    "lng": round(center_lon + GRID_X[i, j] / meters_per_deg_lon, 7),
                    "weight": round(min(c / max_c, 1.0), 4),
                })

    actual_max = float(np.max(concentration))
    return jsonify({
        "points": heatmap_points,
        "grid": {
            "weights": np.round(weights, 4).tolist(),
            "west": round(center_lon - GRID_EXTENT_X / meters_per_deg_lon, 7),
            "east": round(center_lon + GRID_EXTENT_X / meters_per_deg_lon, 7),
            "south": round(center_lat - GRID_EXTENT_Y / meters_per_deg_lat, 7),
            "north": round(center_lat + GRID_EXTENT_Y / meters_per_deg_lat, 7),
        },
        "grid_size": GRID_SIZE,
        "grid_resolution_m": round(GRID_DX, 2),
        "max_concentration": round(actual_max, 2),
        "fixed_scale_max": FIXED_MAX_CONCENTRATION,
        "pct_of_peak": round(actual_max / FIXED_MAX_CONCENTRATION * 100, 1),
        "wind": wind_data,
        "active_species": get_active_species(current_day),
        "flow_model": getattr(compute_concentration_field, "last_flow_model", flow_mode),
    })


@app.route("/api/flora", methods=["GET"])
def get_flora():
    """Get all campus flora with current emission status. Query param: campus"""
    campus = resolve_campus()
    current_day = request.args.get("day", day_of_year(), type=int)
    active = get_active_species(current_day)
    active_keys = {s["species_key"] for s in active}

    flora_data = []
    for tree in campus["trees"]:
        profile = BOTANICAL_CATALOG.get(tree["species_key"], {})
        is_active = tree["species_key"] in active_keys
        flora_data.append({
            "x": tree["x"],
            "y": tree["y"],
            "lat": tree.get("lat", campus["center_lat"]),
            "lng": tree.get("lng", campus["center_lon"]),
            "species_key": tree["species_key"],
            "common_name": profile.get("common_name", "Unknown"),
            "scientific_name": profile.get("scientific_name", ""),
            "family": profile.get("family", ""),
            "potency_weight": profile.get("potency_weight", 0),
            "is_active": is_active,
            "symptoms": profile.get("symptoms", ""),
        })

    return jsonify({"flora": flora_data, "active_species": active, "current_day": current_day})


@app.route("/api/buildings", methods=["GET"])
def get_buildings():
    """Get campus building data for wake visualization. Query param: campus"""
    campus = resolve_campus()
    return jsonify({"buildings": campus["buildings"]})


@app.route("/api/boundary", methods=["GET"])
def get_boundary():
    """Get campus boundary polygon. Query param: campus"""
    campus = resolve_campus()
    return jsonify({"boundary": [{"lat": pt[0], "lng": pt[1]} for pt in campus["boundary"]]})


@app.route("/api/detect", methods=["GET"])
def detect_features():
    """Return cached tree/building detection for the campus. Query param: campus"""
    campus = resolve_campus()
    cache_path = campus_static_path(campus["key"], 'detect_cache.json')

    if os.path.exists(cache_path):
        with open(cache_path) as f:
            return jsonify(json.load(f))

    # No cache: try live detection (requires Pillow/scikit-image). We ship a
    # pre-generated cache so this path is not normally hit in production.
    try:
        from engine.detect import run_detection
        results = run_detection(bounds=campus["bounds"], use_position_classifier=(campus["key"] == "gunn"))
        campus_dir = os.path.join(os.path.dirname(__file__), 'static', campus["key"])
        os.makedirs(campus_dir, exist_ok=True)
        with open(os.path.join(campus_dir, 'detect_cache.json'), 'w') as f:
            json.dump(results, f)
        return jsonify(results)
    except Exception as e:
        return jsonify({"trees": [], "buildings": [], "error": str(e)})


@app.route("/api/detect/update", methods=["POST"])
def update_detection():
    """Update cached detection results (trees and/or buildings). Query param: campus.

    Body may include "trees" and/or "buildings" arrays. Whichever is provided is
    replaced; the other is preserved from the existing cache. This backs the
    interactive delete/edit workflow so corrections persist in the cache that
    the deployed server serves (no ML model needed in production).
    """
    campus = resolve_campus()
    campus_dir = os.path.join(os.path.dirname(__file__), 'static', campus["key"])
    os.makedirs(campus_dir, exist_ok=True)
    cache_path = os.path.join(campus_dir, 'detect_cache.json')

    body = request.get_json()
    if not body or ("trees" not in body and "buildings" not in body):
        return jsonify({"error": "Must include 'trees' and/or 'buildings' array"}), 400

    data = {"trees": [], "buildings": [], "image_size": [1398, 1600]}
    if os.path.exists(cache_path):
        with open(cache_path) as f:
            existing = json.load(f)
            data["trees"] = existing.get("trees", [])
            data["buildings"] = existing.get("buildings", [])
            data["image_size"] = existing.get("image_size", [1398, 1600])

    if "trees" in body:
        data["trees"] = body["trees"]
    if "buildings" in body:
        data["buildings"] = body["buildings"]

    with open(cache_path, 'w') as f:
        json.dump(data, f)

    return jsonify({
        "status": "ok",
        "trees_count": len(data["trees"]),
        "buildings_count": len(data["buildings"]),
    })


@app.route("/api/weather", methods=["GET"])
def get_weather():
    """Get current weather conditions. Query param: campus"""
    campus = resolve_campus()
    return jsonify(resolve_wind(campus))


@app.route("/api/pollen-forecast", methods=["GET"])
def get_pollen_forecast():
    """5-day campus bloom outlook from the phenology model (not regional T/G/W UPI).

    Query: campus, days, day (optional Julian-day start, used in test mode).
    """
    days = request.args.get("days", 5, type=int)
    days = max(1, min(int(days or 5), 10))
    start_doy = request.args.get("day", day_of_year(), type=int)
    today = date.today()
    start_date = date(today.year, 1, 1) + timedelta(days=int(start_doy) - 1)

    outlook = []
    for i in range(days):
        doy = ((int(start_doy) - 1 + i) % 365) + 1
        when = start_date + timedelta(days=i)
        active = get_active_species(doy)
        names = [s["common_name"] for s in active if s.get("gamma", 0) > 0.05]
        max_gamma = max((s.get("gamma", 0) for s in active), default=0.0)
        if max_gamma >= 0.7:
            intensity = "peak bloom"
        elif max_gamma >= 0.3:
            intensity = "active"
        elif max_gamma > 0:
            intensity = "waning"
        else:
            intensity = "off-season"
        outlook.append({
            "date": when.strftime("%b %d"),
            "active_species": names,
            "dominant_species": names[0] if names else None,
            "bloom_index": round(float(max_gamma), 3),
            "intensity": intensity,
        })

    return jsonify({"forecasts": outlook})


@app.route("/api/path-exposure", methods=["POST"])
def calculate_path_exposure():
    """
    Calculate exposure dose along a student walking path.
    Body: { "path": [[x1,y1], [x2,y2], ...] }
    """
    campus = resolve_campus()
    body = request.get_json()
    if not body or "path" not in body:
        return jsonify({"error": "Request body must include 'path' array"}), 400

    path_points = [tuple(p) for p in body["path"]]
    current_day = body.get("day", day_of_year())
    wind_data = resolve_wind(campus, body)

    height = body.get("height", resolve_receptor_height())
    concentration = compute_concentration_field(campus, wind_data, current_day, height,
                                                flow_mode=resolve_flow_mode())
    result = path_exposure_dose(path_points, concentration, GRID_X, GRID_Y)
    result["wind"] = wind_data
    result["current_day"] = current_day

    return jsonify(result)


@app.route("/api/optimal-route", methods=["POST"])
def get_optimal_route():
    """
    Find lowest-exposure path between two points.
    Body: { "start": [x, y], "end": [x, y] }
    """
    campus = resolve_campus()
    body = request.get_json()
    if not body or "start" not in body or "end" not in body:
        return jsonify({"error": "Body must include 'start' and 'end'"}), 400

    start = tuple(body["start"])
    end = tuple(body["end"])
    current_day = body.get("day", day_of_year())
    wind_data = resolve_wind(campus, body)

    height = body.get("height", resolve_receptor_height())
    concentration = compute_concentration_field(campus, wind_data, current_day, height,
                                                flow_mode=resolve_flow_mode())

    direct_path = [start, end]
    direct_dose = path_exposure_dose(direct_path, concentration, GRID_X, GRID_Y)

    optimized_path = find_lowest_exposure_path(start, end, concentration, GRID_X, GRID_Y)
    optimized_dose = path_exposure_dose(optimized_path, concentration, GRID_X, GRID_Y)

    return jsonify({
        "direct_route": {
            "path": direct_path,
            "exposure": direct_dose,
        },
        "optimized_route": {
            "path": [(round(p[0], 1), round(p[1], 1)) for p in optimized_path],
            "exposure": optimized_dose,
        },
        "dose_reduction_pct": round(
            (1 - optimized_dose["total_dose"] / max(direct_dose["total_dose"], 0.001)) * 100, 1
        ),
        "wind": wind_data,
    })


@app.route("/api/advisory", methods=["GET"])
def get_advisory():
    """
    Get pre-commute clinical advisory for current conditions.
    Returns personalized risk assessment and routing recommendations.
    """
    campus = resolve_campus()
    current_day = request.args.get("day", day_of_year(), type=int)
    wind_data = resolve_wind(campus)
    pollen_upi = get_current_upi(campus["center_lat"], campus["center_lon"])
    active = get_active_species(current_day)

    max_upi = max(pollen_upi.get("tree_upi", 0), pollen_upi.get("grass_upi", 0), pollen_upi.get("weed_upi", 0))
    clinical = upi_to_clinical_level(max_upi)

    concentration = compute_concentration_field(campus, wind_data, current_day,
                                                resolve_receptor_height(),
                                                flow_mode=resolve_flow_mode())

    # Evaluate all standard paths
    path_advisories = []
    for sp in campus["paths"]:
        waypoints = [(w["x"], w["y"]) for w in sp["waypoints"]]
        dose = path_exposure_dose(waypoints, concentration, GRID_X, GRID_Y)
        path_advisories.append({
            "path_name": sp["name"],
            "risk_level": dose["risk_level"],
            "total_dose": dose["total_dose"],
            "max_concentration": dose["max_concentration"],
        })

    high_risk_paths = [p for p in path_advisories if p["risk_level"] in ("high", "very_high")]

    # Find named detected buildings sitting in the highest-concentration areas,
    # so the advisory can refer to them by name (e.g. "near Bow Gym").
    hotspot_buildings = _named_building_hotspots(campus, concentration)

    advisory_message = ""
    if high_risk_paths:
        worst = max(high_risk_paths, key=lambda p: p["total_dose"])
        wind_dir_text = _wind_direction_text(wind_data["direction"])
        active_names = ", ".join(s["common_name"] for s in active[:2])
        advisory_message = (
            f"The route '{worst['path_name']}' currently has high pollen concentration "
            f"due to {wind_dir_text} winds during peak {active_names} season. "
            f"Consider an alternate route to reduce exposure."
        )
        if hotspot_buildings:
            names = ", ".join(hotspot_buildings)
            advisory_message += (
                f" Elevated pollen was detected near {names}; sensitive students "
                f"should minimize time in these areas."
            )
    elif hotspot_buildings:
        # Even without a high-risk standard path, flag named building hotspots.
        names = ", ".join(hotspot_buildings)
        advisory_message = (
            f"Pollen is currently elevated near {names}. Sensitive students may "
            f"wish to limit time in these areas."
        )

    return jsonify({
        "clinical_level": clinical,
        "regional_upi": pollen_upi,
        "active_species": active,
        "wind": wind_data,
        "path_advisories": path_advisories,
        "advisory_message": advisory_message,
        "timestamp": wind_data.get("timestamp"),
    })


def _wind_direction_text(deg: float) -> str:
    """Convert wind direction degrees to cardinal text."""
    directions = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
    idx = int((deg + 22.5) / 45.0) % 8
    return directions[idx]


def _named_building_hotspots(campus, concentration, max_names=3, threshold=50.0):
    """Return up to max_names named detected buildings that sit in the highest
    pollen-concentration areas, so advisories can reference them by name.

    Samples the concentration grid at each named building's location and keeps
    those above `threshold` (grains/m^3), sorted by concentration descending.
    """
    cache_path = campus_static_path(campus["key"], 'detect_cache.json')
    if not os.path.exists(cache_path):
        return []
    with open(cache_path) as f:
        buildings = json.load(f).get("buildings", [])

    center_lat = campus["center_lat"]
    center_lon = campus["center_lon"]
    mplat = METERS_PER_DEG_LAT
    mplon = 111320.0 * np.cos(np.radians(center_lat))
    ny, nx = concentration.shape

    scored = []
    for b in buildings:
        name = (b.get("name") or "").strip()
        # Skip unnamed and default placeholder names.
        if not name or name.lower() == "new building":
            continue
        bx = (b["lng"] - center_lon) * mplon
        by = (b["lat"] - center_lat) * mplat
        gx = int(round((bx + GRID_EXTENT_X) / (2 * GRID_EXTENT_X) * (nx - 1)))
        gy = int(round((by + GRID_EXTENT_Y) / (2 * GRID_EXTENT_Y) * (ny - 1)))
        if not (0 <= gx < nx and 0 <= gy < ny):
            continue
        # Sample the max concentration in a small neighborhood around the building.
        y0, y1 = max(0, gy - 2), min(ny, gy + 3)
        x0, x1 = max(0, gx - 2), min(nx, gx + 3)
        c = float(np.max(concentration[y0:y1, x0:x1]))
        if c >= threshold:
            scored.append((c, name))

    scored.sort(reverse=True)
    # De-duplicate names while preserving order.
    seen, out = set(), []
    for _, name in scored:
        if name not in seen:
            seen.add(name)
            out.append(name)
        if len(out) >= max_names:
            break
    return out


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5001))
    app.run(host="0.0.0.0", port=port, debug=True)
