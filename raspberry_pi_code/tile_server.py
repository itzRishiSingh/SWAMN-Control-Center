"""
tile_server.py — SWAMN Offline Satellite Map Tile Proxy/Cache Server
=====================================================================
Flask app running on port 5005.

Serves OSM tiles from local disk cache. On cache miss, fetches from
upstream OSM, saves locally, and serves the result. Supports background
tile preloading for a circular area around a GPS coordinate.

Tile storage path: /home/swamnctrl/map_tiles/{z}/{x}/{y}.png
"""

import argparse
import logging
import math
import os
import socket
import threading
import time
import uuid

import requests
from flask import Flask, jsonify, send_file, abort, request
from flask_cors import CORS

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

TILE_DIR        = os.environ.get("SWAMN_TILE_DIR") or os.path.join(os.path.expanduser("~"), "map_tiles")
UPSTREAM_URL    = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
USER_AGENT      = "SWAMNTileCache/1.0"
PRELOAD_DELAY_S = 0.1          # polite delay between upstream tile requests
TILE_TIMEOUT_S  = 10           # HTTP timeout when fetching upstream
PORT            = 5005
MOCK_MODE       = False

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("tile_server")

# ---------------------------------------------------------------------------
# Flask app
# ---------------------------------------------------------------------------

app = Flask(__name__)
CORS(app)

# ---------------------------------------------------------------------------
# Shared preload state  (guarded by RLock so status reads are always safe)
# ---------------------------------------------------------------------------

_preload_lock    = threading.RLock()
_preload_running = False          # True while a preload job is active
_preload_job_id  = None           # UUID of the current/last job

# ---------------------------------------------------------------------------
# Helper utilities
# ---------------------------------------------------------------------------

def _ensure_tile_dir(z: int, x: int) -> str:
    """Return the directory for a tile, creating it if necessary."""
    directory = os.path.join(TILE_DIR, str(z), str(x))
    os.makedirs(directory, exist_ok=True)
    return directory


def _tile_path(z: int, x: int, y: int) -> str:
    """Absolute path to a cached tile file."""
    return os.path.join(TILE_DIR, str(z), str(x), f"{y}.png")


def _fetch_and_cache_tile(z: int, x: int, y: int) -> bool:
    """
    Fetch a single tile from the upstream OSM server and save it to disk.
    Returns True on success, False on any error.
    """
    url = UPSTREAM_URL.format(z=z, x=x, y=y)
    try:
        resp = requests.get(
            url,
            headers={"User-Agent": USER_AGENT},
            timeout=TILE_TIMEOUT_S,
        )
        if resp.status_code == 200:
            path = _tile_path(z, x, y)
            _ensure_tile_dir(z, x)
            with open(path, "wb") as fh:
                fh.write(resp.content)
            log.debug("Cached tile z=%d x=%d y=%d", z, x, y)
            return True
        else:
            log.warning(
                "Upstream returned %d for tile z=%d x=%d y=%d",
                resp.status_code, z, x, y,
            )
            return False
    except requests.RequestException as exc:
        log.error("Failed to fetch tile z=%d x=%d y=%d: %s", z, x, y, exc)
        return False


def _count_cached_tiles() -> int:
    """Count the number of .png tile files on disk."""
    total = 0
    if not os.path.isdir(TILE_DIR):
        return 0
    for root, _dirs, files in os.walk(TILE_DIR):
        total += sum(1 for f in files if f.endswith(".png"))
    return total


def _disk_usage_mb() -> float:
    """Return total disk usage of the tile directory in megabytes."""
    total_bytes = 0
    if not os.path.isdir(TILE_DIR):
        return 0.0
    for root, _dirs, files in os.walk(TILE_DIR):
        for fname in files:
            fpath = os.path.join(root, fname)
            try:
                total_bytes += os.path.getsize(fpath)
            except OSError:
                pass
    return round(total_bytes / (1024 * 1024), 2)


def _local_ip() -> str:
    """Best-effort detection of the local LAN IP address."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


# ---------------------------------------------------------------------------
# OSM tile math
# ---------------------------------------------------------------------------

def _deg2tile(lat_deg: float, lon_deg: float, zoom: int) -> tuple[int, int]:
    """Convert latitude/longitude to OSM tile (x, y) at a given zoom level."""
    lat_rad = math.radians(lat_deg)
    n = 2 ** zoom
    x = int((lon_deg + 180.0) / 360.0 * n)
    y = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return x, y


def _tile_bbox(lat: float, lon: float, radius_km: float, zoom: int) -> tuple[int, int, int, int]:
    """
    Compute the tile bounding box (x_min, x_max, y_min, y_max) that covers
    a circle of radius_km around (lat, lon) at the given zoom level.

    Uses a simple equirectangular approximation — accurate enough for
    practical preload areas (< a few hundred km radius).
    """
    # Earth radius in km
    R = 6371.0

    # Latitude offset in degrees
    delta_lat = math.degrees(radius_km / R)

    # Longitude offset at this latitude
    delta_lon = math.degrees(radius_km / (R * math.cos(math.radians(lat))))

    # Corner coordinates
    lat_min = lat - delta_lat
    lat_max = lat + delta_lat
    lon_min = lon - delta_lon
    lon_max = lon + delta_lon

    # Tile coordinates (OSM y axis is inverted: higher lat -> lower y)
    x_min, y_max = _deg2tile(lat_max, lon_min, zoom)
    x_max, y_min = _deg2tile(lat_min, lon_max, zoom)

    # Clamp to valid OSM tile range
    max_tile = 2 ** zoom - 1
    x_min = max(0, x_min)
    x_max = min(max_tile, x_max)
    y_min = max(0, y_min)
    y_max = min(max_tile, y_max)

    return x_min, x_max, y_min, y_max


# ---------------------------------------------------------------------------
# Preload worker
# ---------------------------------------------------------------------------

def _preload_worker(job_id: str, lat: float, lon: float, radius_km: float, zoom: int) -> None:
    """
    Background thread: iterate over all tiles in the bounding box and
    download any that are not already cached. Marks _preload_running=False
    when done (or on error).
    """
    global _preload_running, _preload_job_id

    log.info(
        "[job %s] Preload started: lat=%.5f lon=%.5f radius_km=%.1f zoom=%d",
        job_id, lat, lon, radius_km, zoom,
    )

    try:
        x_min, x_max, y_min, y_max = _tile_bbox(lat, lon, radius_km, zoom)
        total = (x_max - x_min + 1) * (y_max - y_min + 1)
        log.info(
            "[job %s] Tile range x=[%d..%d] y=[%d..%d], total=%d tiles",
            job_id, x_min, x_max, y_min, y_max, total,
        )

        fetched = 0
        skipped = 0

        for x in range(x_min, x_max + 1):
            for y in range(y_min, y_max + 1):
                path = _tile_path(zoom, x, y)
                if os.path.exists(path):
                    skipped += 1
                    continue

                ok = _fetch_and_cache_tile(zoom, x, y)
                if ok:
                    fetched += 1
                time.sleep(PRELOAD_DELAY_S)

        log.info(
            "[job %s] Preload complete: %d fetched, %d already cached, %d total",
            job_id, fetched, skipped, total,
        )
    except Exception as exc:
        log.exception("[job %s] Preload failed: %s", job_id, exc)
    finally:
        with _preload_lock:
            _preload_running = False
            # Keep _preload_job_id so /tiles/status can report the last job
        log.info("[job %s] Preload thread exiting.", job_id)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/tiles/<int:z>/<int:x>/<int:y>.png")
def serve_tile(z: int, x: int, y: int):
    """
    GET /tiles/{z}/{x}/{y}.png

    Serves the tile from local cache. On a cache miss, fetches from the
    upstream OSM server, saves it, then serves it. Returns 404 / 502 on
    failure.
    """
    if not (0 <= z <= 19):
        abort(400, description="Invalid zoom level.")
    max_idx = 2 ** z
    if not (0 <= x < max_idx and 0 <= y < max_idx):
        abort(400, description="Tile coordinates out of range.")

    path = _tile_path(z, x, y)

    if os.path.exists(path):
        log.debug("Cache HIT  z=%d x=%d y=%d", z, x, y)
        return send_file(path, mimetype="image/png")

    if MOCK_MODE:
        abort(404, description="Tile not in local cache (mock offline mode).")

    # Cache miss -- fetch from upstream
    log.info("Cache MISS z=%d x=%d y=%d -- fetching upstream", z, x, y)
    ok = _fetch_and_cache_tile(z, x, y)

    if not ok:
        abort(502, description="Failed to fetch tile from upstream OSM server.")

    if not os.path.exists(path):
        abort(404, description="Tile not available.")

    return send_file(path, mimetype="image/png")


@app.route("/tiles/preload")
def preload_tiles():
    """
    GET /tiles/preload?lat=N&lon=N&radius_km=R&zoom=Z

    Starts a background preload job for all tiles within radius_km of
    (lat, lon) at the given zoom level (default 16). Returns immediately
    with a job ID. Only one preload job runs at a time.

    Query parameters:
      lat       -- center latitude  (required)
      lon       -- center longitude (required)
      radius_km -- radius in km     (required)
      zoom      -- zoom level       (optional, default 16)
    """
    global _preload_running, _preload_job_id

    # --- Parse and validate parameters ---
    try:
        lat       = float(request.args["lat"])
        lon       = float(request.args["lon"])
        radius_km = float(request.args["radius_km"])
        zoom      = int(request.args.get("zoom", 16))
    except (KeyError, ValueError) as exc:
        return jsonify({"error": f"Missing or invalid parameter: {exc}"}), 400

    if not (math.isfinite(lat) and -90.0 <= lat <= 90.0):
        return jsonify({"error": "lat must be in [-90, 90]"}), 400
    if not (math.isfinite(lon) and -180.0 <= lon <= 180.0):
        return jsonify({"error": "lon must be in [-180, 180]"}), 400
    if not (math.isfinite(radius_km) and radius_km > 0):
        return jsonify({"error": "radius_km must be > 0"}), 400
    if not (0 <= zoom <= 19):
        return jsonify({"error": "zoom must be in [0, 19]"}), 400

    with _preload_lock:
        if _preload_running:
            return jsonify({
                "status":  "busy",
                "message": "A preload job is already running.",
                "job_id":  _preload_job_id,
            }), 409

        job_id           = str(uuid.uuid4())
        _preload_running = True
        _preload_job_id  = job_id

    thread = threading.Thread(
        target=_preload_worker,
        args=(job_id, lat, lon, radius_km, zoom),
        daemon=True,
        name=f"preload-{job_id[:8]}",
    )
    thread.start()

    log.info(
        "Preload job %s started: lat=%.5f lon=%.5f r=%.1f km zoom=%d",
        job_id, lat, lon, radius_km, zoom,
    )

    return jsonify({
        "status":     "started",
        "job_id":     job_id,
        "lat":        lat,
        "lon":        lon,
        "radius_km":  radius_km,
        "zoom":       zoom,
        "message":    "Tile preload running in background.",
    }), 202


@app.route("/tiles/status")
def tiles_status():
    """
    GET /tiles/status

    Returns a JSON object with:
      cached_tiles    -- number of .png files currently on disk
      disk_mb         -- total disk usage of the tile cache in MB
      preload_running -- whether a background preload is active
    """
    with _preload_lock:
        running = _preload_running

    return jsonify({
        "cached_tiles":    _count_cached_tiles(),
        "disk_mb":         _disk_usage_mb(),
        "preload_running": running,
    })


@app.route("/ping")
@app.route("/status")
def ping():
    """
    GET /ping  or  GET /status

    Lightweight health-check endpoint. Returns device identity,
    cached tile count, and local IP.
    """
    return jsonify({
        "device":       "tile_server",
        "cached_tiles": _count_cached_tiles(),
        "ip":           _local_ip(),
    })


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="SWAMN Offline Map Tile Server")
    parser.add_argument("--port", type=int, default=PORT, help="HTTP server port")
    parser.add_argument("--tile-dir", type=str, default=TILE_DIR, help="Tile cache directory")
    parser.add_argument("--mock", action="store_true", help="Serve cached tiles only (no upstream requests)")
    args = parser.parse_args()

    TILE_DIR = args.tile_dir
    MOCK_MODE = args.mock

    # Ensure the root tile directory exists before handling any requests
    os.makedirs(TILE_DIR, exist_ok=True)
    log.info("SWAMN Tile Server starting on port %d (Mock=%s)", args.port, MOCK_MODE)
    log.info("Tile cache directory: %s", TILE_DIR)

    app.run(host="0.0.0.0", port=args.port, debug=False, threaded=True)
