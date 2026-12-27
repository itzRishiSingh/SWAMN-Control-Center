"""
SWAMN Web Control Server  v3.1 (PC Command Center)
===================================================
Gives full control of the SWAMN vessel from any browser on the same Wi-Fi
(PC desktop, tablet, phone) — no app install required.

Usage:
    pip install flask flask-cors
    python pc_controller\\swamn_webserver.py

Then open  http://localhost:5000  or  http://<YOUR-PC-IP>:5000

This server:
  • Reads / writes the same swamn_config.json as the desktop app
  • Proxies all commands to the 4 boards/services (motor, net, GPS, camera)
  • Gracefully handles 404/502 when connected to older motor_server builds
  • Streams the MJPEG camera feed + optional YOLO detections to any browser
  • Pushes live GPS, motor/failsafe & board status via Server-Sent Events (SSE)
  • Serves an advanced single-page PC & mobile Command Center (no build step)
"""

from __future__ import annotations

import json
import math
import os
import queue
import shutil
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_file, stream_with_context
from flask_cors import CORS

# ─────────────────────────────────────────────────────────────────────────────
#  Paths  (sibling to swamn_control_center.py; frozen-exe safe)
# ─────────────────────────────────────────────────────────────────────────────
def _resolve_paths() -> tuple[Path, Path, Path]:
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        bundle_dir = Path(getattr(sys, "_MEIPASS", exe_dir))
        local_app = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        data_dir = (
            Path(local_app) / "SWAMN_Control_Center"
            if local_app else Path.home() / ".swamn_control_center"
        )
        if (exe_dir / "swamn_config.json").exists() and os.access(exe_dir, os.W_OK):
            data_dir = exe_dir
    else:
        exe_dir = Path(__file__).resolve().parent
        bundle_dir = exe_dir
        data_dir = exe_dir
    return exe_dir, bundle_dir, data_dir


APP_DIR, BUNDLE_DIR, DATA_DIR = _resolve_paths()
CONFIG_PATH  = DATA_DIR / "swamn_config.json"
PATHS_DIR    = DATA_DIR / "saved_paths"
CAPTURES_DIR = DATA_DIR / "captures"
PRESETS_PATH = DATA_DIR / "mission_presets.json"
LOGO_PATH    = BUNDLE_DIR / "swamn_logo.jpg"
if not LOGO_PATH.exists():
    LOGO_PATH = APP_DIR / "swamn_logo.jpg"

DEFAULT_CONFIG: dict = {
    "motor_url":          "http://192.168.1.10:5001",
    "net_url":            "http://192.168.1.10:5002",
    "gps_url":            "http://192.168.1.10:5003",
    "camera_url":         "http://192.168.1.10:5004",
    "remote_url":         "http://192.168.1.10:5005",
    "ap_url":             "http://192.168.1.10:5006",
    "camera_interval_s":  2.0,
    "manual_speed":       40,
    "manual_speed_left":  40,
    "manual_speed_right": 40,
    "auto_speed":         28,
    "waypoint_radius_m":  5.0,
    "avoidance_speed":    35,
    "avoidance_turn_s":   2.5,
    "home_lat":           0.0,
    "home_lon":           0.0,
}


def load_config() -> dict:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_PATH.exists():
        bundled_cfg = BUNDLE_DIR / "swamn_config.json"
        if bundled_cfg.exists() and bundled_cfg != CONFIG_PATH:
            try:
                shutil.copy2(bundled_cfg, CONFIG_PATH)
            except Exception:
                pass
    if not CONFIG_PATH.exists():
        return DEFAULT_CONFIG.copy()
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
        cfg = DEFAULT_CONFIG.copy()
        cfg.update(data)
        return cfg
    except Exception:
        return DEFAULT_CONFIG.copy()


def save_config(cfg: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


# ─────────────────────────────────────────────────────────────────────────────
#  Global mutable state
# ─────────────────────────────────────────────────────────────────────────────
_cfg_lock = threading.Lock()
cfg: dict = load_config()
_mode_lock = threading.Lock()
mode: str = "manual"          # manual | record | replay

_board_status: dict = {}
_board_lock   = threading.Lock()

_geofence_cache: dict = {"active": False, "inside": True, "radius_m": 50.0}

_sse_clients: list[queue.Queue] = []
_sse_lock = threading.Lock()
_sse_wake_event = threading.Event()
_last_status_req: float = 0.0

_drive_seq_lock = threading.Lock()
_last_drive_sid = 0
_last_drive_seq = 0

_presets_lock = threading.Lock()

# ─────────────────────────────────────────────────────────────────────────────
#  Flask app
# ─────────────────────────────────────────────────────────────────────────────
app = Flask(__name__)
CORS(app)


# ─────────────────────────────────────────────────────────────────────────────
#  HTTP helpers
# ─────────────────────────────────────────────────────────────────────────────
def _http_request(
    base: str,
    path: str,
    method: str = "GET",
    params: dict | None = None,
    json_body: object | None = None,
    timeout: float = 3.0,
) -> tuple[int, bytes, str]:
    """Send HTTP request to upstream board/service.
    Returns (status_code, body_bytes, content_type).
    Uses status 502 on network/connection errors and preserves upstream HTTP codes (e.g. 404/405).
    """
    base_clean = (base or "").strip().rstrip("/")
    if not base_clean:
        return 502, b'{"error":"board URL not configured"}', "application/json"

    url = base_clean + path
    if params:
        clean = {k: v for k, v in params.items() if v is not None}
        if clean:
            sep = "&" if "?" in url else "?"
            url += sep + urllib.parse.urlencode(clean)

    headers = {"Connection": "close", "User-Agent": "SWAMN-WebServer/3.1"}
    data = None
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            ctype = r.headers.get("Content-Type", "application/json")
            return r.status, r.read(), ctype
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read()
        except Exception:
            body = json.dumps({"error": str(exc)}).encode("utf-8")
        ctype = exc.headers.get("Content-Type", "application/json") if exc.headers else "application/json"
        return exc.code, body, ctype
    except Exception as exc:
        print(f"HTTP ERROR [{method} {url}]: {exc}")
        return 502, json.dumps({"error": str(exc)}).encode("utf-8"), "application/json"


def _http_raw(base: str, path: str, params: dict | None = None,
              timeout: float = 3.0) -> tuple[bool, bytes]:
    status, raw, _ = _http_request(base, path, method="GET", params=params, timeout=timeout)
    return (200 <= status < 300), raw


def _http_json(base: str, path: str, params: dict | None = None,
               timeout: float = 2.0) -> tuple[bool, dict | str]:
    ok, raw = _http_raw(base, path, params, timeout)
    if ok:
        try:
            return True, json.loads(raw.decode("utf-8", errors="replace"))
        except Exception:
            return False, "invalid json"
    return False, raw.decode("utf-8", errors="replace")


def _parse_json_bytes(raw: bytes) -> dict:
    try:
        val = json.loads(raw.decode("utf-8", errors="replace"))
        return val if isinstance(val, dict) else {"data": val}
    except Exception:
        txt = raw.decode("utf-8", errors="replace").strip()
        return {"message": txt} if txt else {}


def _req_payload() -> tuple[dict, dict]:
    """Extract (query_params_dict, json_body_dict) from current Flask request."""
    q = {k: v for k, v in request.args.items()}
    j = {}
    if request.method in ("POST", "PUT", "PATCH"):
        parsed = request.get_json(force=False, silent=True)
        if parsed is None and request.data:
            try:
                parsed = json.loads(request.data.decode("utf-8"))
            except Exception:
                parsed = {}
        if isinstance(parsed, dict):
            j = parsed
    return q, j


def _to_query_dict(d: dict) -> dict:
    """Convert JSON-like dict into URL query param friendly scalar values."""
    out = {}
    for k, v in d.items():
        if v is None:
            continue
        if isinstance(v, bool):
            out[k] = "1" if v else "0"
        elif isinstance(v, (int, float, str)):
            out[k] = v
    return out


def _proxy_board(
    board_key: str,
    path: str,
    method: str = "GET",
    params: dict | None = None,
    json_body: dict | list | None = None,
    timeout: float = 3.0,
    fallback_get_on_405: bool = True,
    defaults_on_unsupported: dict | None = None,
):
    """Forward request to configured board URL and handle 404/405/502 gracefully."""
    with _cfg_lock:
        base = cfg.get(f"{board_key}_url", "")

    status, raw, _ = _http_request(
        base, path, method=method, params=params, json_body=json_body, timeout=timeout
    )

    if status == 405 and method.upper() == "POST" and fallback_get_on_405:
        merged_q = {}
        if isinstance(json_body, dict):
            merged_q.update(_to_query_dict(json_body))
        if params:
            merged_q.update(params)
        status, raw, _ = _http_request(
            base, path, method="GET", params=merged_q or None, timeout=timeout
        )

    parsed = _parse_json_bytes(raw)

    if 200 <= status < 300:
        if parsed.get("status") == "error" or (parsed.get("error") and parsed.get("ok") is not True):
            parsed["ok"] = False
        else:
            parsed.setdefault("ok", True)
        parsed.setdefault("supported", True)
        return jsonify(parsed), 200

    if status == 400:
        parsed.setdefault("ok", False)
        parsed.setdefault("supported", True)
        parsed.setdefault("upstream_status", 400)
        return jsonify(parsed), 400

    if status in (404, 405, 501):
        res = dict(defaults_on_unsupported or {})
        res.update({
            "ok": False,
            "supported": False,
            "upstream_status": status,
            "error": parsed.get("error") or parsed.get("message") or f"{path} not supported by {board_key}_server (HTTP {status})",
        })
        return jsonify(res), 200

    res = dict(defaults_on_unsupported or {})
    res.update({
        "ok": False,
        "supported": True,
        "offline": status == 502,
        "upstream_status": status,
        "error": parsed.get("error") or parsed.get("message") or f"{board_key}_server unavailable (HTTP {status})",
    })
    return jsonify(res), 200


# ─────────────────────────────────────────────────────────────────────────────
#  Background: board status poller
# ─────────────────────────────────────────────────────────────────────────────
def _poll_boards() -> None:
    """Continuously ping all boards (3s active, 15s idle when no clients)."""
    global _board_status, _geofence_cache
    while True:
        with _sse_lock:
            has_sse = bool(_sse_clients)
        recently_polled = (time.monotonic() - _last_status_req) <= 15.0
        if not has_sse and not recently_polled:
            _sse_wake_event.wait(timeout=15.0)
            _sse_wake_event.clear()
            continue

        with _cfg_lock:
            c = cfg.copy()
        result: dict = {}
        for key, path in [
            ("motor",  "/status"),
            ("net",    "/status"),
            ("gps",    "/gps"),
            ("camera", "/status"),
        ]:
            url = c.get(f"{key}_url", "")
            if url:
                ok, data = _http_json(url, path, timeout=2.5)
                result[key] = {"online": ok, "data": data if ok else {}}
            else:
                result[key] = {"online": False, "data": {}}

        gf_ok, gf_data = False, {}
        motor_url = c.get("motor_url", "")
        if motor_url and result.get("motor", {}).get("online"):
            gf_ok, gf_data = _http_json(motor_url, "/geofence/status", timeout=2.0)
        if not gf_ok:
            gps_url = c.get("gps_url", "")
            if gps_url and result.get("gps", {}).get("online"):
                gf_ok, gf_data = _http_json(gps_url, "/geofence/status", timeout=2.0)
        with _board_lock:
            if gf_ok and isinstance(gf_data, dict):
                _geofence_cache = gf_data
            _board_status = result
        _sse_wake_event.wait(timeout=3.0)


threading.Thread(target=_poll_boards, daemon=True, name="board-poller").start()


# ─────────────────────────────────────────────────────────────────────────────
#  SSE helpers
# ─────────────────────────────────────────────────────────────────────────────
def _broadcast(event: str, data: object) -> None:
    msg = f"event: {event}\ndata: {json.dumps(data)}\n\n"
    with _sse_lock:
        dead = []
        for q in _sse_clients:
            try:
                q.put_nowait(msg)
            except queue.Full:
                dead.append(q)
        for q in dead:
            _sse_clients.remove(q)


def _gps_sse_poller() -> None:
    """Push GPS, motor/failsafe state, and board status to SSE clients every 2 s (idle when none)."""
    while True:
        with _sse_lock:
            has_clients = bool(_sse_clients)
        if not has_clients:
            _sse_wake_event.wait(timeout=5.0)
            _sse_wake_event.clear()
            continue

        with _cfg_lock:
            gps_url = cfg.get("gps_url", "")
        ok, data = _http_json(gps_url, "/gps", timeout=2.0) if gps_url else (False, {})
        if ok:
            _broadcast("gps", data)
        with _board_lock:
            bs = dict(_board_status)
            gf = dict(_geofence_cache)
        _broadcast("status", {
            k: {"online": v["online"], "ip": (v.get("data") or {}).get("ip", "")}
            for k, v in bs.items()
        })
        motor_data = bs.get("motor", {}).get("data", {})
        if isinstance(motor_data, dict) and motor_data:
            _broadcast("motor", {**motor_data, "geofence": gf})
        elif gf:
            _broadcast("motor", {"geofence": gf})
        with _mode_lock:
            cur_mode = mode
        _broadcast("mode", {"mode": cur_mode})
        time.sleep(2)


threading.Thread(target=_gps_sse_poller, daemon=True, name="gps-sse").start()


# ─────────────────────────────────────────────────────────────────────────────
#  Static logo route
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/swamn_logo.jpg")
def serve_logo():
    if LOGO_PATH.exists():
        return send_file(LOGO_PATH, mimetype="image/jpeg")
    return Response(b"Logo not found", status=404)


# ─────────────────────────────────────────────────────────────────────────────
#  API — config
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/config", methods=["GET"])
def api_get_config():
    with _cfg_lock:
        return jsonify(cfg)


@app.route("/api/config", methods=["POST"])
def api_set_config():
    global cfg
    data = request.get_json(force=True, silent=True) or {}
    with _cfg_lock:
        cfg.update(data)
        save_config(cfg)
    return jsonify({"ok": True})


# ─────────────────────────────────────────────────────────────────────────────
#  API — board status
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/status")
def api_status():
    global _last_status_req
    _last_status_req = time.monotonic()
    _sse_wake_event.set()
    with _board_lock:
        bs = dict(_board_status)
        gf = dict(_geofence_cache)
    payload = {k: {"online": v["online"], "data": v["data"]} for k, v in bs.items()}
    payload["geofence"] = gf
    return jsonify(payload)


# ─────────────────────────────────────────────────────────────────────────────
#  API — mode
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/mode", methods=["GET"])
def api_get_mode():
    with _mode_lock:
        cur_mode = mode
    return jsonify({"mode": cur_mode})


@app.route("/api/mode", methods=["POST"])
def api_set_mode():
    global mode
    new_mode = (request.get_json(force=True, silent=True) or {}).get("mode", "manual")
    if new_mode not in ("manual", "record", "replay"):
        return jsonify({"error": "invalid mode"}), 400
    with _cfg_lock:
        c = cfg.copy()
    with _mode_lock:
        old_mode = mode
        mode = new_mode
    # Handle recording transitions
    if new_mode == "record":
        _http_raw(c.get("gps_url", ""), "/record/start", {"clear": "1"})
    elif old_mode == "record" and new_mode != "record":
        _http_raw(c.get("gps_url", ""), "/record/stop")
    # Always stop motors on mode change
    _http_raw(c.get("motor_url", ""), "/stop")
    _broadcast("mode", {"mode": new_mode})
    return jsonify({"ok": True, "mode": new_mode})


# ─────────────────────────────────────────────────────────────────────────────
#  API — drive & stop
# ─────────────────────────────────────────────────────────────────────────────
def _accept_drive_seq(seq_val, sid_val, allow_lower: bool = False) -> bool:
    global _last_drive_sid, _last_drive_seq
    if seq_val is None:
        return True
    try:
        seq = int(seq_val)
        sid = int(sid_val or 0)
    except Exception:
        return True
    if seq <= 0:
        return True
    with _drive_seq_lock:
        if sid and sid != _last_drive_sid:
            _last_drive_sid = sid
            _last_drive_seq = 0
        if not allow_lower and seq < _last_drive_seq and (_last_drive_seq - seq) < 1000:
            return False
        if seq > _last_drive_seq:
            _last_drive_seq = seq
        return True


@app.route("/api/drive", methods=["POST"])
def api_drive():
    with _cfg_lock:
        c = cfg.copy()
    data = request.get_json(force=True, silent=True) or {}
    if not _accept_drive_seq(data.get("seq", request.args.get("seq")),
                             data.get("sid", request.args.get("sid")),
                             allow_lower=False):
        return jsonify({"ok": True, "status": "stale_ignored"})
    try:
        left  = max(-100, min(100, int(round(float(data.get("left",  0))))))
        right = max(-100, min(100, int(round(float(data.get("right", 0))))))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "invalid left/right value"}), 400
    ok, _ = _http_raw(c.get("motor_url", ""), "/drive", {"left": left, "right": right})
    return jsonify({"ok": ok, "left": left, "right": right})


@app.route("/api/stop", methods=["POST", "GET"])
def api_stop():
    global mode
    with _cfg_lock:
        c = cfg.copy()
    q, j = _req_payload()
    _accept_drive_seq(j.get("seq", q.get("seq")),
                      j.get("sid", q.get("sid")),
                      allow_lower=True)
    estop_raw = q.get("estop", j.get("estop"))
    params = {"estop": "1"} if str(estop_raw).lower() in ("1", "true", "yes") else None
    ok, _ = _http_raw(c.get("motor_url", ""), "/stop", params=params)
    with _mode_lock:
        if mode == "replay":
            mode = "manual"
            _broadcast("mode", {"mode": mode})
    return jsonify({"ok": ok})


@app.route("/api/estop", methods=["POST", "GET"])
def api_estop():
    global mode
    with _cfg_lock:
        c = cfg.copy()
    ok, _ = _http_raw(c.get("motor_url", ""), "/estop")
    with _mode_lock:
        if mode == "replay":
            mode = "manual"
            _broadcast("mode", {"mode": mode})
    return jsonify({"ok": ok, "estop_latched": True})


@app.route("/api/estop/clear", methods=["POST", "GET"])
def api_estop_clear():
    return _proxy_board(
        "motor", "/estop/clear",
        method="POST" if request.method == "POST" else "GET",
        timeout=2.5, fallback_get_on_405=True,
    )


# ─────────────────────────────────────────────────────────────────────────────
#  API — failsafe, home, RTH, loiter & command controls
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/failsafe", methods=["GET", "POST"])
def api_failsafe():
    q, j = _req_payload()
    defaults = {
        "idle_rth_s": 300,
        "link_rth_s": 60,
        "auto_home": True,
        "mission_rth": True,
        "geofence_rth": True,
        "trim": 0,
        "cruise_speed": 45,
    }
    if request.method == "GET":
        return _proxy_board(
            "motor", "/failsafe", method="GET",
            params=q or None, timeout=2.5,
            defaults_on_unsupported=defaults,
        )
    merged_q = _to_query_dict(j)
    merged_q.update(q)
    return _proxy_board(
        "motor", "/failsafe", method="POST",
        params=merged_q or None, json_body=j if j else None,
        timeout=2.5, fallback_get_on_405=True,
        defaults_on_unsupported=defaults,
    )


@app.route("/api/failsafe/ping", methods=["POST", "GET"])
def api_failsafe_ping():
    return _proxy_board(
        "motor", "/failsafe/ping", method="POST" if request.method == "POST" else "GET",
        timeout=2.0, fallback_get_on_405=True,
    )


@app.route("/api/patrol", methods=["POST"])
def api_patrol():
    body = request.get_json(force=True, silent=True) or {}
    if "waypoints" in body:
        pts_key = "waypoints"
        pts = body.get("waypoints")
        if not isinstance(pts, list) or len(pts) < 2:
            return jsonify({"ok": False, "error": "Need at least 2 waypoints"}), 400
    elif "corners" in body:
        pts_key = "corners"
        pts = body.get("corners")
        if not isinstance(pts, list) or len(pts) < 2:
            return jsonify({"ok": False, "error": "Need at least 2 corners"}), 400
    else:
        return jsonify({"ok": False, "error": "Provide 'waypoints' or 'corners'"}), 400

    for idx, pt in enumerate(pts):
        if not isinstance(pt, dict) or "lat" not in pt or "lon" not in pt:
            return jsonify({"ok": False, "error": f"Invalid {pts_key}[{idx}]"}), 400
        try:
            lat_f = float(pt["lat"])
            lon_f = float(pt["lon"])
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": f"Non-numeric {pts_key}[{idx}]"}), 400
        if not (math.isfinite(lat_f) and math.isfinite(lon_f)) or abs(lat_f) > 90.0 or abs(lon_f) > 180.0:
            return jsonify({"ok": False, "error": f"Out-of-range {pts_key}[{idx}]"}), 400

    return _proxy_board(
        "motor", "/patrol", method="POST",
        json_body=body, timeout=5.0, fallback_get_on_405=False,
    )


@app.route("/api/patrol/cancel", methods=["POST", "GET"])
def api_patrol_cancel():
    return _proxy_board(
        "motor", "/patrol/cancel",
        method="POST" if request.method == "POST" else "GET",
        timeout=3.0, fallback_get_on_405=True,
    )


@app.route("/api/patrol/status", methods=["GET"])
def api_patrol_status():
    return _proxy_board(
        "motor", "/patrol/status", method="GET", timeout=2.0,
        defaults_on_unsupported={"patrol_active": False, "waypoint_index": 0, "total_waypoints": 0, "percent_done": 0},
    )


@app.route("/api/cruise", methods=["GET", "POST"])
def api_cruise():
    q, j = _req_payload()
    merged = {}
    merged.update(_to_query_dict(j))
    merged.update(q)
    # Handle cancel/off alias gracefully
    if (
        str(merged.get("off", "")).lower() in ("1", "true", "yes")
        or str(merged.get("cancel", "")).lower() in ("1", "true", "yes")
        or j.get("active") is False
        or j.get("stop") is True
    ):
        with _cfg_lock:
            murl = cfg.get("motor_url", "")
        st, raw, _ = _http_request(murl, "/cruise", method="GET", params={"cancel": "1", "off": "1"}, timeout=2.5)
        if 200 <= st < 300:
            d = _parse_json_bytes(raw)
            d.setdefault("ok", True)
            return jsonify(d), 200
        ok, _ = _http_raw(murl, "/stop", timeout=2.5)
        return jsonify({"ok": ok, "stopped": True, "supported": st not in (404, 405, 501)}), 200

    return _proxy_board(
        "motor", "/cruise",
        method="POST" if request.method == "POST" else "GET",
        params=merged or None,
        json_body=j if (request.method == "POST" and j) else None,
        timeout=2.5, fallback_get_on_405=True,
    )


@app.route("/api/heading_hold", methods=["GET", "POST"])
def api_heading_hold():
    q, j = _req_payload()
    merged = {}
    merged.update(_to_query_dict(j))
    merged.update(q)
    if (
        str(merged.get("off", "")).lower() in ("1", "true", "yes")
        or str(merged.get("cancel", "")).lower() in ("1", "true", "yes")
        or j.get("active") is False
        or j.get("stop") is True
    ):
        with _cfg_lock:
            murl = cfg.get("motor_url", "")
        st, raw, _ = _http_request(murl, "/heading_hold", method="GET", params={"cancel": "1", "off": "1"}, timeout=2.5)
        if 200 <= st < 300:
            d = _parse_json_bytes(raw)
            d.setdefault("ok", True)
            return jsonify(d), 200
        ok, _ = _http_raw(murl, "/stop", timeout=2.5)
        return jsonify({"ok": ok, "stopped": True, "supported": st not in (404, 405, 501)}), 200

    # Treat negative deg (-1) as "current heading" by omitting deg if motor_server uses omitted=current
    if "deg" in merged:
        try:
            if float(merged["deg"]) < 0:
                merged.pop("deg", None)
                if isinstance(j, dict):
                    j = {k: v for k, v in j.items() if k != "deg"}
        except Exception:
            pass

    return _proxy_board(
        "motor", "/heading_hold",
        method="POST" if request.method == "POST" else "GET",
        params=merged or None,
        json_body=j if (request.method == "POST" and j) else None,
        timeout=2.5, fallback_get_on_405=True,
    )


@app.route("/api/orbit", methods=["GET", "POST"])
def api_orbit():
    q, j = _req_payload()
    merged = {}
    merged.update(_to_query_dict(j))
    merged.update(q)
    if (
        str(merged.get("off", "")).lower() in ("1", "true", "yes")
        or str(merged.get("cancel", "")).lower() in ("1", "true", "yes")
        or j.get("active") is False
        or j.get("stop") is True
    ):
        with _cfg_lock:
            murl = cfg.get("motor_url", "")
        st, raw, _ = _http_request(murl, "/orbit", method="GET", params={"cancel": "1", "off": "1"}, timeout=2.5)
        if 200 <= st < 300:
            d = _parse_json_bytes(raw)
            d.setdefault("ok", True)
            return jsonify(d), 200
        ok, _ = _http_raw(murl, "/stop", timeout=2.5)
        return jsonify({"ok": ok, "stopped": True, "supported": st not in (404, 405, 501)}), 200

    return _proxy_board(
        "motor", "/orbit",
        method="POST" if request.method == "POST" else "GET",
        params=merged or None,
        json_body=j if (request.method == "POST" and j) else None,
        timeout=3.0, fallback_get_on_405=True,
    )


@app.route("/api/trim", methods=["GET", "POST"])
def api_trim():
    q, j = _req_payload()
    raw_val = q.get("val", j.get("val", q.get("trim", j.get("trim"))))
    if raw_val is not None:
        try:
            clamped = max(-20, min(20, int(round(float(raw_val)))))
        except Exception:
            return jsonify({"ok": False, "error": "invalid trim value"}), 400
        params = {"val": clamped}
        body = {"val": clamped}
    else:
        params = None
        body = None

    return _proxy_board(
        "motor", "/trim",
        method="POST" if request.method == "POST" else "GET",
        params=params,
        json_body=body if (request.method == "POST" and body is not None) else None,
        timeout=2.5, fallback_get_on_405=True,
        defaults_on_unsupported={"trim": 0},
    )


@app.route("/api/geofence/set", methods=["GET", "POST"])
def api_geofence_set():
    global _geofence_cache
    q, j = _req_payload()
    lat = q.get("lat", j.get("lat"))
    lon = q.get("lon", j.get("lon"))
    radius = q.get("radius", j.get("radius", 50.0))

    with _cfg_lock:
        c = cfg.copy()

    if lat is None or lon is None:
        ok_gps, gps_data = _http_json(c.get("gps_url", ""), "/gps", timeout=2.0)
        if ok_gps and isinstance(gps_data, dict) and gps_data.get("lat") and gps_data.get("lon"):
            lat = gps_data["lat"]
            lon = gps_data["lon"]
        else:
            ok_home, home_data = _http_json(c.get("motor_url", ""), "/home/get", timeout=2.0)
            if ok_home and isinstance(home_data, dict) and home_data.get("set"):
                lat = home_data.get("lat")
                lon = home_data.get("lon")

    if lat is None or lon is None:
        return jsonify({"ok": False, "error": "Missing lat/lon and no live GPS fix or home position"}), 400

    try:
        lat_f = float(lat)
        lon_f = float(lon)
        rad_f = max(5.0, float(radius))
        if not (math.isfinite(lat_f) and math.isfinite(lon_f) and math.isfinite(rad_f)):
            raise ValueError("non-finite")
        if abs(lat_f) > 90.0 or abs(lon_f) > 180.0:
            raise ValueError("out of range")
    except Exception:
        return jsonify({"ok": False, "error": "Invalid geofence coordinates or radius"}), 400

    params = {"lat": lat_f, "lon": lon_f, "radius": rad_f}
    m_st, m_raw, _ = _http_request(c.get("motor_url", ""), "/geofence/set", method="POST", params=params, json_body=params, timeout=2.5)
    if m_st == 405:
        m_st, m_raw, _ = _http_request(c.get("motor_url", ""), "/geofence/set", method="GET", params=params, timeout=2.5)
    if 200 <= m_st < 300:
        if c.get("gps_url"):
            _http_request(c.get("gps_url", ""), "/geofence/set", method="GET", params=params, timeout=1.5)
        gf_snap = {
            "active": True,
            "inside": True,
            "center_lat": lat_f,
            "center_lon": lon_f,
            "radius_m": rad_f,
        }
        with _board_lock:
            _geofence_cache = gf_snap
        return jsonify({"ok": True, "supported": True, **gf_snap}), 200

    g_st, g_raw, _ = _http_request(c.get("gps_url", ""), "/geofence/set", method="GET", params=params, timeout=2.5)
    if 200 <= g_st < 300:
        gf_snap = {
            "active": True,
            "inside": True,
            "center_lat": lat_f,
            "center_lon": lon_f,
            "radius_m": rad_f,
        }
        with _board_lock:
            _geofence_cache = gf_snap
        return jsonify({"ok": True, "supported": True, **gf_snap}), 200

    supported = not (g_st in (404, 405, 501) and m_st in (404, 405, 501))
    return jsonify({
        "ok": False,
        "supported": supported,
        "upstream_status": m_st if m_st != 404 else g_st,
        "error": _parse_json_bytes(m_raw).get("error") or _parse_json_bytes(g_raw).get("error") or "Could not arm geofence",
    }), 200


@app.route("/api/geofence/off", methods=["GET", "POST"])
def api_geofence_off():
    global _geofence_cache
    with _cfg_lock:
        c = cfg.copy()

    m_st, m_raw, _ = _http_request(c.get("motor_url", ""), "/geofence/off", method="POST" if request.method == "POST" else "GET", timeout=2.0)
    if m_st == 405:
        m_st, m_raw, _ = _http_request(c.get("motor_url", ""), "/geofence/off", method="GET", timeout=2.0)
    g_st, g_raw, _ = _http_request(c.get("gps_url", ""), "/geofence/off", method="GET", timeout=2.0)

    if 200 <= m_st < 300 or 200 <= g_st < 300:
        with _board_lock:
            _geofence_cache["active"] = False
        return jsonify({"ok": True, "supported": True, "active": False}), 200

    # Graceful fallback on motor_server if /geofence/off isn't implemented separately
    fs_st, _, _ = _http_request(
        c.get("motor_url", ""), "/failsafe", method="POST",
        json_body={"geofence_rth": False}, timeout=2.0
    )
    if 200 <= fs_st < 300:
        with _board_lock:
            _geofence_cache["active"] = False
        return jsonify({"ok": True, "supported": True, "active": False, "note": "geofence_rth disabled via /failsafe"}), 200

    supported = not (m_st in (404, 405, 501) and g_st in (404, 405, 501))
    return jsonify({
        "ok": False,
        "supported": supported,
        "upstream_status": m_st if m_st != 404 else g_st,
        "error": _parse_json_bytes(m_raw).get("error") or _parse_json_bytes(g_raw).get("error") or "Geofence disable not supported on upstream server",
    }), 200


@app.route("/api/geofence/status", methods=["GET"])
def api_geofence_status():
    with _cfg_lock:
        c = cfg.copy()
    m_st, m_raw, _ = _http_request(c.get("motor_url", ""), "/geofence/status", method="GET", timeout=2.0)
    if 200 <= m_st < 300:
        d = _parse_json_bytes(m_raw)
        d.setdefault("ok", True)
        d.setdefault("supported", True)
        return jsonify(d), 200
    return _proxy_board(
        "gps", "/geofence/status", method="GET", timeout=2.0,
        defaults_on_unsupported={"active": False, "inside": True, "distance_m": 0.0, "radius_m": 50.0},
    )


@app.route("/api/home/set", methods=["GET", "POST"])
def api_home_set():
    q, j = _req_payload()
    lat = q.get("lat", j.get("lat"))
    lon = q.get("lon", j.get("lon"))
    heading = q.get("heading", j.get("heading"))
    params = {}
    if lat is not None and lon is not None:
        params["lat"] = lat
        params["lon"] = lon
    if heading is not None and heading != "":
        params["heading"] = heading
    resp, code = _proxy_board("motor", "/home/set", method="GET", params=params or None, timeout=3.0)
    data = resp.get_json(silent=True) or {}
    if data.get("lat") is not None and data.get("lon") is not None and code == 200:
        with _cfg_lock:
            cfg["home_lat"] = float(data["lat"])
            cfg["home_lon"] = float(data["lon"])
            if data.get("heading") is not None:
                cfg["home_heading"] = float(data["heading"])
            save_config(cfg)
    return resp, code


@app.route("/api/home/get", methods=["GET"])
def api_home_get():
    return _proxy_board(
        "motor", "/home/get", method="GET", timeout=2.0,
        defaults_on_unsupported={"lat": None, "lon": None, "set": False},
    )


@app.route("/api/rth", methods=["GET", "POST"])
def api_rth():
    return _proxy_board("motor", "/rth", method="GET", timeout=3.0)


@app.route("/api/rth/cancel", methods=["GET", "POST"])
def api_rth_cancel():
    return _proxy_board("motor", "/rth/cancel", method="GET", timeout=3.0)


@app.route("/api/loiter", methods=["GET", "POST"])
def api_loiter():
    q, j = _req_payload()
    merged = {}
    merged.update(_to_query_dict(j))
    merged.update(q)
    return _proxy_board("motor", "/loiter", method="GET", params=merged or None, timeout=6.0)


@app.route("/api/loiter/cancel", methods=["GET", "POST"])
def api_loiter_cancel():
    return _proxy_board("motor", "/loiter/cancel", method="GET", timeout=3.0)


@app.route("/api/link", methods=["GET", "POST"])
def api_link():
    q, j = _req_payload()
    merged = {}
    merged.update(_to_query_dict(j))
    merged.update(q)
    return _proxy_board("motor", "/api/link", method="GET", params=merged or None, timeout=3.5)


@app.route("/api/telemetry", methods=["GET"])
def api_telemetry():
    return _proxy_board(
        "motor", "/telemetry", method="GET", timeout=3.0,
        defaults_on_unsupported={"commands": []},
    )


@app.route("/api/telemetry/export", methods=["GET"])
def api_telemetry_export():
    with _cfg_lock:
        murl = cfg.get("motor_url", "")
    st, raw, ctype = _http_request(murl, "/telemetry/export", method="GET", timeout=5.0)
    if 200 <= st < 300:
        return Response(
            raw, status=200, content_type=ctype or "text/csv",
            headers={"Content-Disposition": "attachment; filename=swamn_telemetry.csv"},
        )
    return jsonify({"ok": False, "supported": st not in (404, 405, 501), "upstream_status": st, "error": "Telemetry export unavailable"}), 200


# ─────────────────────────────────────────────────────────────────────────────
#  API — net winch
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/net", methods=["POST"])
def api_net():
    with _cfg_lock:
        c = cfg.copy()
    cmd = (request.get_json(force=True, silent=True) or {}).get("cmd", "stop")
    if cmd not in ("expand", "contract", "expand1", "contract1", "expand2", "contract2", "stop"):
        return jsonify({"error": "invalid cmd"}), 400
    ok, _ = _http_raw(c.get("net_url", ""), "/net", {"cmd": cmd})
    return jsonify({"ok": ok})


# ─────────────────────────────────────────────────────────────────────────────
#  API — camera flash, YOLO detect & capture
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/flash", methods=["POST"])
def api_flash():
    with _cfg_lock:
        c = cfg.copy()
    state = (request.get_json(force=True, silent=True) or {}).get("state", "off")
    ok, _ = _http_raw(c.get("camera_url", ""), "/flash", {"state": state})
    return jsonify({"ok": ok})


@app.route("/api/camera/detect", methods=["GET"])
def api_camera_detect():
    with _cfg_lock:
        camera_url = cfg.get("camera_url", "")
    st, raw, _ = _http_request(camera_url, "/detect", method="GET", timeout=2.0)
    if 200 <= st < 300:
        data = _parse_json_bytes(raw)
        data.setdefault("ok", True)
        return jsonify(data), 200
    return jsonify({
        "ok": False,
        "available": False,
        "detections": [],
        "upstream_status": st,
        "error": _parse_json_bytes(raw).get("error") or f"YOLO detect unavailable (HTTP {st})",
    }), 200


@app.route("/api/camera/capture", methods=["POST"])
def api_camera_capture():
    with _cfg_lock:
        camera_url = cfg.get("camera_url", "")
    ok, data = _http_raw(camera_url, "/capture", timeout=5.0)
    if not ok or not data:
        return jsonify({"ok": False, "error": "Camera snapshot failed"}), 200
    CAPTURES_DIR.mkdir(exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:19]
    fname = f"web_cap_{ts}.jpg"
    (CAPTURES_DIR / fname).write_bytes(data)
    return jsonify({"ok": True, "filename": fname, "bytes": len(data)})


# ─────────────────────────────────────────────────────────────────────────────
#  API — GPS & Compass
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/gps")
def api_gps():
    with _cfg_lock:
        c = cfg.copy()
    ok, data = _http_json(c.get("gps_url", ""), "/gps", timeout=2.0)
    return jsonify(data if ok else {"error": str(data)})


@app.route("/api/compass", methods=["GET"])
def api_compass():
    return _proxy_board(
        "gps", "/compass", method="GET", timeout=2.0,
        defaults_on_unsupported={"compass_ok": False, "heading_deg": 0.0, "calibrating": False},
    )


@app.route("/api/compass/calibrate", methods=["GET", "POST"])
def api_compass_calibrate():
    q, j = _req_payload()
    params = {}
    params.update(_to_query_dict(j))
    params.update(q)
    if "cmd" not in params:
        params["cmd"] = "status"
    return _proxy_board(
        "gps", "/compass/calibrate", method="GET", params=params, timeout=3.0,
    )


@app.route("/api/path")
def api_path():
    with _cfg_lock:
        c = cfg.copy()
    ok, data = _http_json(c.get("gps_url", ""), "/path", timeout=3.0)
    return jsonify(data if ok else {"error": str(data)})


@app.route("/api/path/record/start", methods=["POST"])
def api_record_start():
    with _cfg_lock:
        c = cfg.copy()
    ok, _ = _http_raw(c.get("gps_url", ""), "/record/start", {"clear": "1"})
    return jsonify({"ok": ok})


@app.route("/api/path/record/stop", methods=["POST"])
def api_record_stop():
    with _cfg_lock:
        c = cfg.copy()
    ok, _ = _http_raw(c.get("gps_url", ""), "/record/stop")
    return jsonify({"ok": ok})


@app.route("/api/path/clear", methods=["POST", "GET"])
def api_path_clear():
    return _proxy_board("gps", "/path/clear", method="GET", timeout=2.5)


@app.route("/api/waypoints", methods=["GET", "POST"])
def api_waypoints():
    if request.method == "GET":
        return _proxy_board("gps", "/path", method="GET", timeout=3.0, defaults_on_unsupported={"points": []})
    body = request.get_json(force=True, silent=True)
    if isinstance(body, dict) and "waypoints" in body and "points" not in body:
        body = {"points": body["waypoints"]}
    pts = body.get("points") if isinstance(body, dict) else body
    if not isinstance(pts, list):
        return jsonify({"ok": False, "error": "Provide a list of waypoints or {\"points\": [...]}"}), 400
    for idx, pt in enumerate(pts):
        if not isinstance(pt, dict) or "lat" not in pt or "lon" not in pt:
            return jsonify({"ok": False, "error": f"Invalid waypoint[{idx}]"}), 400
        try:
            lat_f, lon_f = float(pt["lat"]), float(pt["lon"])
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": f"Non-numeric waypoint[{idx}]"}), 400
        if not (math.isfinite(lat_f) and math.isfinite(lon_f)) or abs(lat_f) > 90.0 or abs(lon_f) > 180.0:
            return jsonify({"ok": False, "error": f"Out-of-range waypoint[{idx}]"}), 400
    return _proxy_board("gps", "/waypoints", method="POST", json_body=body, timeout=3.0, fallback_get_on_405=False)


@app.route("/api/waypoints/clear", methods=["POST", "GET"])
def api_waypoints_clear():
    return _proxy_board("gps", "/waypoints/clear", method="GET", timeout=2.5)


@app.route("/api/export/gpx", methods=["GET"])
def api_export_gpx():
    with _cfg_lock:
        gps_url = cfg.get("gps_url", "")
    st, raw, _ = _http_request(gps_url, "/export/gpx", method="GET", timeout=4.0)
    if 200 <= st < 300:
        return Response(
            raw, status=200, mimetype="application/gpx+xml",
            headers={"Content-Disposition": "attachment; filename=swamn_track.gpx"},
        )
    return jsonify({"ok": False, "upstream_status": st, "error": "GPX export unavailable"}), 200


# ─────────────────────────────────────────────────────────────────────────────
#  API — saved paths & mission presets (on PC)
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/paths")
def api_list_paths():
    PATHS_DIR.mkdir(exist_ok=True)
    results = []
    for f in sorted(PATHS_DIR.glob("*.json"),
                    key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            results.append({
                "filename": f.name,
                "name":     data.get("name", f.stem),
                "count":    data.get("point_count", len(data.get("points", []))),
                "saved_at": data.get("saved_at", ""),
            })
        except Exception:
            pass
    return jsonify(results)


@app.route("/api/paths/save", methods=["POST"])
def api_save_path():
    body = request.get_json(force=True, silent=True) or {}
    raw_points = body.get("points")
    if isinstance(raw_points, list) and len(raw_points) > 0:
        try:
            points = [(float(p["lat"]), float(p["lon"])) for p in raw_points if isinstance(p, dict) and "lat" in p and "lon" in p]
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "invalid waypoint coordinates"}), 400
        if not points:
            return jsonify({"ok": False, "error": "no valid waypoints provided"}), 400
    else:
        with _cfg_lock:
            c = cfg.copy()
        ok, data = _http_json(c.get("gps_url", ""), "/path", timeout=3.0)
        if not ok:
            return jsonify({"error": "could not fetch path from GPS ESP"}), 500
        points = [(p["lat"], p["lon"]) for p in data.get("points", [])]

    raw_name = str(body.get("name") or "path")
    safe_name = "".join(ch if (ch.isalnum() or ch in "-_") else "_" for ch in raw_name).strip("_") or "path"
    PATHS_DIR.mkdir(exist_ok=True)
    ts    = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = f"{safe_name}_{ts}.json"
    fdata = {
        "name":        f"{safe_name}_{ts}",
        "saved_at":    datetime.now().isoformat(),
        "point_count": len(points),
        "points":      [{"lat": lat, "lon": lon} for lat, lon in points],
    }
    (PATHS_DIR / fname).write_text(json.dumps(fdata, indent=2), encoding="utf-8")
    return jsonify({"ok": True, "filename": fname, "count": len(points)})


@app.route("/api/paths/load", methods=["POST"])
def api_load_path():
    filename = Path(str((request.get_json(force=True, silent=True) or {}).get("filename", ""))).name
    if not filename:
        return jsonify({"error": "invalid filename"}), 400
    fpath = PATHS_DIR / filename
    if not fpath.exists():
        return jsonify({"error": "file not found"}), 404
    try:
        data = json.loads(fpath.read_text(encoding="utf-8-sig"))
    except Exception:
        return jsonify({"error": "invalid path file"}), 400
    return jsonify(data)


def _load_presets_store() -> list[dict]:
    if not PRESETS_PATH.exists():
        return []
    try:
        data = json.loads(PRESETS_PATH.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_presets_store(items: list[dict]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PRESETS_PATH.write_text(json.dumps(items, indent=2), encoding="utf-8")


@app.route("/api/presets", methods=["GET", "POST", "DELETE"])
def api_presets():
    with _presets_lock:
        items = _load_presets_store()
        if request.method == "GET":
            return jsonify({"ok": True, "presets": items})

        body = request.get_json(force=True, silent=True) or {}
        name = str(body.get("name") or request.args.get("name") or "").strip()
        if request.method == "DELETE":
            if not name:
                return jsonify({"ok": False, "error": "missing preset name"}), 400
            items = [p for p in items if p.get("name") != name]
            _save_presets_store(items)
            return jsonify({"ok": True, "presets": items})

        wps = body.get("waypoints") or []
        if not name:
            name = f"Mission_{datetime.now().strftime('%m%d_%H%M')}"
        if not isinstance(wps, list) or len(wps) == 0:
            return jsonify({"ok": False, "error": "no waypoints to save"}), 400

        try:
            parsed_wps = [{"lat": float(w["lat"]), "lon": float(w["lon"])} for w in wps if isinstance(w, dict) and "lat" in w and "lon" in w]
            if not parsed_wps:
                return jsonify({"ok": False, "error": "no valid waypoints to save"}), 400
            entry = {
                "name": name,
                "saved_at": datetime.now().isoformat(timespec="seconds"),
                "waypoints": parsed_wps,
                "loop": bool(body.get("loop", False)),
                "rth_after": bool(body.get("rth_after", True)),
                "speed": float(body.get("speed", 35)),
                "arrival_radius": float(body.get("arrival_radius", 4.0)),
            }
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "invalid preset parameters"}), 400
        items = [p for p in items if p.get("name") != name]
        items.insert(0, entry)
        _save_presets_store(items[:30])
        return jsonify({"ok": True, "preset": entry, "presets": items[:30]})


# ─────────────────────────────────────────────────────────────────────────────
#  Camera — MJPEG stream proxy + single snapshot
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/camera/stream")
def camera_stream():
    with _cfg_lock:
        camera_url = (cfg.get("camera_url", "") or "").strip()
    if not camera_url:
        return Response("Camera URL not configured", status=503)
    try:
        req  = urllib.request.Request(camera_url.rstrip("/") + "/stream")
        resp = urllib.request.urlopen(req, timeout=10.0)
        ctype = resp.headers.get("Content-Type", "multipart/x-mixed-replace; boundary=frame")

        def _gen(r):
            try:
                while True:
                    chunk = r.read(4096)
                    if not chunk:
                        break
                    yield chunk
            except Exception:
                pass
            finally:
                try:
                    r.close()
                except Exception:
                    pass

        return Response(
            stream_with_context(_gen(resp)),
            content_type=ctype,
            headers={"Cache-Control": "no-cache"},
        )
    except Exception as exc:
        return Response(f"Camera unavailable: {exc}", status=503)


@app.route("/camera/snapshot")
def camera_snapshot():
    with _cfg_lock:
        camera_url = cfg.get("camera_url", "")
    ok, data = _http_raw(camera_url, "/capture", timeout=5.0)
    if ok:
        return Response(data, content_type="image/jpeg",
                        headers={"Cache-Control": "no-store"})
    return Response(b"", status=503)


# ─────────────────────────────────────────────────────────────────────────────
#  SSE — live GPS + motor/failsafe + status stream
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/events")
def api_events():
    q: queue.Queue = queue.Queue(maxsize=40)
    with _sse_lock:
        _sse_clients.append(q)
    _sse_wake_event.set()

    def _gen():
        try:
            while True:
                try:
                    msg = q.get(timeout=25)
                    yield msg
                except queue.Empty:
                    yield ": keepalive\n\n"
        except GeneratorExit:
            pass
        finally:
            with _sse_lock:
                if q in _sse_clients:
                    _sse_clients.remove(q)

    return Response(
        stream_with_context(_gen()),
        content_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ─────────────────────────────────────────────────────────────────────────────
#  Frontend — SWAMN Ocean Vortex Command Center (Desktop + Mobile)
# ─────────────────────────────────────────────────────────────────────────────
_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<meta name="theme-color" content="#030A16">
<meta name="apple-mobile-web-app-capable" content="yes">
<title>SWAMN Command Center</title>
<link rel="icon" type="image/jpeg" href="/swamn_logo.jpg">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" onerror="this.onerror=null;">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" onerror="window.LEAFLET_FAILED=true;"></script>
<style>
:root{
  --bg:#030A16;
  --bg2:#051022;
  --panel:rgba(7,18,36,.94);
  --card:rgba(10,24,46,.88);
  --card2:#0D203D;
  --card3:#11294E;
  --border:#153663;
  --border2:#1F4D89;
  --cobalt:#0052B4;
  --azure:#007AD9;
  --accent:#14C8F7;
  --accent2:#2CE0FF;
  --success:#00E5A0;
  --warn:#F59E0B;
  --danger:#EF4444;
  --text:#EAF4FF;
  --dim:#6C92B8;
}
*{box-sizing:border-box;margin:0;padding:0;-webkit-tap-highlight-color:transparent}
html,body{height:100%;overflow:hidden}
body{
  background:
    radial-gradient(1200px 600px at 85% -10%, rgba(0,122,217,.16), transparent 60%),
    radial-gradient(900px 500px at 10% 110%, rgba(20,200,247,.10), transparent 60%),
    var(--bg);
  color:var(--text);
  font-family:'Segoe UI',system-ui,-apple-system,sans-serif;
  display:flex;flex-direction:column;
}

/* ── Top Navbar ─────────────────────────────────────────── */
header{
  background:linear-gradient(180deg, rgba(6,18,36,.98), rgba(4,12,26,.94));
  border-bottom:1px solid var(--border);
  box-shadow:0 4px 20px rgba(0,0,0,.45), inset 0 -1px 0 rgba(20,200,247,.15);
  padding:8px 14px;
  display:flex;align-items:center;gap:10px;flex-shrink:0;flex-wrap:wrap;
}
.brand-wrap{display:flex;align-items:center;gap:10px;min-width:0}
.brand-sub{font-size:9px;letter-spacing:1.8px;color:var(--dim);text-transform:uppercase;margin-top:1px}
.hdr-right{margin-left:auto;display:flex;align-items:center;gap:7px;flex-wrap:wrap}

.hud-pill{
  display:inline-flex;align-items:center;gap:6px;
  padding:5px 10px;border-radius:20px;
  background:rgba(13,32,61,.9);
  border:1px solid var(--border2);
  font-size:10px;font-weight:700;letter-spacing:.6px;
  color:var(--accent2);white-space:nowrap;cursor:pointer;
  transition:all .18s;
}
.hud-pill:hover{border-color:var(--accent);box-shadow:0 0 12px rgba(20,200,247,.25)}
.hud-pill.warn{color:var(--warn);border-color:var(--warn);background:rgba(245,158,11,.14)}
.hud-pill.danger{color:#fff;border-color:var(--danger);background:rgba(239,68,68,.28);animation:pulseAlert 1.1s infinite}
.hud-pill.off{color:var(--dim);border-color:var(--border)}
@keyframes pulseAlert{0%,100%{box-shadow:0 0 0 0 rgba(20,200,247,.5)}50%{box-shadow:0 0 16px 2px rgba(239,68,68,.55)}}

.mode-badge{
  padding:5px 11px;border-radius:20px;font-size:10px;
  font-weight:800;letter-spacing:1.2px;border:1px solid var(--border2);
  color:var(--accent2);background:rgba(0,122,217,.16);white-space:nowrap;
}
.mode-badge.manual{color:var(--accent2);border-color:var(--border2);background:rgba(13,32,61,.85)}
.mode-badge.record{color:var(--warn);border-color:var(--warn);background:rgba(245,158,11,.16)}
.mode-badge.replay,.mode-badge.patrol{color:var(--accent2);border-color:var(--accent);background:rgba(20,200,247,.16)}
.mode-badge.rth{color:#fff;border-color:var(--danger);background:rgba(239,68,68,.28)}
.mode-badge.loiter,.mode-badge.hdg_hold,.mode-badge.cruise,.mode-badge.orbit{
  color:var(--success);border-color:var(--success);background:rgba(0,229,160,.14)
}

.hdr-estop{
  padding:5px 12px;border-radius:20px;border:1px solid rgba(239,68,68,.8);
  background:linear-gradient(135deg, rgba(239,68,68,.28), rgba(185,28,28,.35));
  color:#fecaca;font-size:10px;font-weight:800;letter-spacing:1px;cursor:pointer;
}
.hdr-estop:hover{background:rgba(239,68,68,.45);color:#fff}

/* ── Failsafe Alert Banner ──────────────────────────────── */
.fs-banner{
  display:none;align-items:center;justify-content:space-between;gap:10px;
  padding:7px 14px;background:linear-gradient(90deg, rgba(239,68,68,.24), rgba(245,158,11,.18));
  border-bottom:1px solid rgba(239,68,68,.55);color:#ffe4e6;
  font-size:11px;font-weight:700;flex-shrink:0;
}
.fs-banner.show{display:flex}

/* ── Tabs ────────────────────────────────────────────────── */
.tabs{
  display:flex;background:rgba(6,18,36,.92);border-bottom:1px solid var(--border);
  flex-shrink:0;overflow-x:auto;scrollbar-width:none;padding:0 6px;gap:4px;
}
.tabs::-webkit-scrollbar{display:none}
.tab{
  flex:1;min-width:86px;padding:9px 8px;background:none;border:none;
  border-bottom:2px solid transparent;color:var(--dim);font-size:11px;
  font-weight:700;cursor:pointer;white-space:nowrap;text-align:center;
  letter-spacing:.5px;transition:all .15s;
}
.tab.active{
  color:var(--accent2);
  border-bottom-color:var(--accent);
  background:linear-gradient(180deg, transparent, rgba(20,200,247,.10));
}
.tab:hover:not(.active){color:var(--text);background:rgba(255,255,255,.03)}

/* ── Content & Responsive Grid ───────────────────────────── */
.content{flex:1;overflow:hidden;position:relative}
.page{
  display:none;height:100%;overflow-y:auto;overflow-x:hidden;
  padding:10px 12px;flex-direction:column;gap:10px;
}
.page.active{display:flex}
.grid-2{display:grid;grid-template-columns:1fr;gap:10px}
@media(min-width:960px){
  .grid-2{grid-template-columns:1.15fr .85fr;align-items:start}
  .mission-split{display:grid;grid-template-columns:1.2fr .8fr;gap:10px;align-items:start}
}
.col-stack{display:flex;flex-direction:column;gap:10px}

/* ── Glass Cards ─────────────────────────────────────────── */
.card{
  background:linear-gradient(165deg, rgba(12,30,58,.92), rgba(7,18,36,.94));
  border:1px solid var(--border);
  border-radius:14px;padding:12px 14px;flex-shrink:0;
  box-shadow:0 8px 24px rgba(0,0,0,.32), inset 0 1px 0 rgba(44,224,255,.08);
  backdrop-filter:blur(8px);
}
.ct{
  color:var(--accent);font-size:9.5px;font-weight:800;letter-spacing:1.8px;
  text-transform:uppercase;margin-bottom:9px;display:flex;align-items:center;
  justify-content:space-between;gap:8px;
}
.ct-sub{font-size:9px;color:var(--dim);letter-spacing:.6px;text-transform:none;font-weight:600}

/* ── Camera & YOLO ───────────────────────────────────────── */
.cam-wrap{position:relative;border-radius:10px;overflow:hidden;border:1px solid var(--border)}
#cam{width:100%;background:#02060e;display:block;min-height:175px;max-height:330px;object-fit:contain}
#cam-yolo{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
#cam-err{
  display:none;position:absolute;inset:0;background:#040A15;
  align-items:center;justify-content:center;flex-direction:column;gap:8px;
  color:var(--dim);font-size:12px;text-align:center;
}
#cam-err.show{display:flex}
.cam-overlay-bar{
  position:absolute;top:8px;right:8px;display:flex;gap:6px;flex-wrap:wrap;z-index:4;
}
.cam-pill{
  background:rgba(3,10,22,.78);border:1px solid var(--border2);border-radius:7px;
  padding:4px 9px;color:var(--text);font-size:10.5px;font-weight:700;cursor:pointer;
  backdrop-filter:blur(4px);
}
.cam-pill.on{color:var(--warn);border-color:var(--warn);background:rgba(245,158,11,.18)}
.cam-pill.yolo-on{color:var(--accent2);border-color:var(--accent);background:rgba(20,200,247,.2)}
.yolo-strip{
  margin-top:7px;font-size:10px;color:var(--dim);display:flex;align-items:center;
  justify-content:space-between;gap:8px;flex-wrap:wrap;
}

/* ── Mode buttons ────────────────────────────────────────── */
.mode-row{display:flex;gap:7px}
.mode-btn{
  flex:1;padding:9px 4px;border-radius:9px;border:1px solid var(--border2);
  background:var(--card2);color:var(--dim);font-size:10.5px;font-weight:700;
  cursor:pointer;text-align:center;transition:all .15s;
}
.mode-btn.act-manual{color:#fff;border-color:var(--accent);background:linear-gradient(135deg,rgba(0,82,180,.55),rgba(20,200,247,.22))}
.mode-btn.act-record{color:var(--warn);border-color:var(--warn);background:rgba(245,158,11,.15)}
.mode-btn.act-replay{color:var(--accent2);border-color:var(--accent2);background:rgba(44,224,255,.15)}

/* ── Drive layout & Joystick ─────────────────────────────── */
.drive-grid{display:grid;grid-template-columns:auto 1fr auto;gap:10px;align-items:center}
.joy-wrap{display:flex;flex-direction:column;align-items:center;gap:6px}
#jzone{
  width:152px;height:152px;border-radius:50%;touch-action:none;
  background:radial-gradient(circle,#0F264A 50%,#071429 85%,#040B18 100%);
  border:2px solid var(--border2);position:relative;cursor:crosshair;flex-shrink:0;
  box-shadow:inset 0 0 24px rgba(0,82,180,.4), 0 0 18px rgba(20,200,247,.12);
}
#jknob{
  width:52px;height:52px;border-radius:50%;
  background:radial-gradient(circle at 35% 30%, var(--accent2), var(--azure) 55%, var(--cobalt));
  border:2px solid #9beeff;position:absolute;
  box-shadow:0 0 18px rgba(20,200,247,.65);pointer-events:none;
}
.jcross{position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);
  width:2px;height:36px;background:rgba(44,224,255,.22)}
.jcross::after{content:'';position:absolute;top:50%;left:50%;
  transform:translate(-50%,-50%);width:36px;height:2px;background:rgba(44,224,255,.22)}
.joy-hint{font-size:9px;color:var(--dim);text-align:center;letter-spacing:.5px}

.wasd-keys{display:flex;gap:4px;align-items:center;justify-content:center;flex-wrap:wrap}
.kcap{
  display:inline-flex;align-items:center;justify-content:center;
  min-width:22px;height:22px;padding:0 5px;border-radius:5px;
  border:1px solid var(--border2);background:var(--card2);
  font-size:9.5px;font-weight:800;color:var(--dim);
}
.kcap.lit{color:#fff;border-color:var(--accent2);background:var(--azure);box-shadow:0 0 10px rgba(20,200,247,.5)}

/* ── Net & Motor readout ─────────────────────────────────── */
.net-col{display:flex;flex-direction:column;gap:6px;align-items:stretch}
.net-lbl{font-size:9px;color:var(--dim);text-align:center;letter-spacing:1px;text-transform:uppercase;margin-bottom:2px}
.net-btn{
  padding:10px 8px;border-radius:8px;border:1px solid var(--border2);
  background:var(--card2);color:var(--text);font-size:10px;font-weight:700;
  cursor:pointer;text-align:center;user-select:none;
}
.net-btn:active{transform:scale(.95)}
.net-btn.exp:hover,.net-btn.exp:active{border-color:var(--success);color:var(--success);background:rgba(0,229,160,.12)}
.net-btn.con:hover,.net-btn.con:active{border-color:var(--danger);color:var(--danger);background:rgba(239,68,68,.12)}
.net-btn.stp:hover{border-color:var(--warn);color:var(--warn)}

.motor-col{display:flex;flex-direction:column;gap:8px;align-items:center;min-width:58px}
.mot-item{text-align:center}
.mot-lbl{font-size:9px;color:var(--dim);text-transform:uppercase;letter-spacing:1px}
.mot-val{font-size:24px;font-weight:800;color:var(--accent2);line-height:1.1}

#stop-btn{
  width:100%;padding:12px;border-radius:10px;
  border:2px solid var(--danger);background:linear-gradient(90deg, rgba(239,68,68,.18), rgba(185,28,28,.24));
  color:#fecaca;font-size:13px;font-weight:800;letter-spacing:2px;cursor:pointer;
}
#stop-btn:hover{background:rgba(239,68,68,.35);color:#fff}

/* ── Telemetry / GPS Grid ────────────────────────────────── */
.gps-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:7px}
.gm{background:var(--card2);border:1px solid var(--border);border-radius:9px;padding:7px 5px;text-align:center}
.gm-val{font-size:14px;font-weight:700;color:var(--accent2)}
.gm-lbl{font-size:8px;color:var(--dim);letter-spacing:1px;text-transform:uppercase;margin-top:2px}
.gm.wide{grid-column:span 2}

/* ── Dual Map + Vector Radar ─────────────────────────────── */
.map-shell{position:relative;border-radius:10px;overflow:hidden;border:1px solid var(--border);background:#030A16}
#map{height:320px;width:100%;background:#040d1d}
#radar-wrap{display:none;position:relative;height:320px;width:100%;background:#030A16}
#radar-wrap.show{display:block}
#map.hide{display:none}
#radar-canvas{width:100%;height:100%;display:block;touch-action:none;cursor:crosshair}
.radar-hud{
  position:absolute;top:8px;left:8px;right:8px;display:flex;justify-content:space-between;
  pointer-events:none;font-size:10px;color:var(--accent2);font-weight:700;
}
.radar-chip{background:rgba(3,10,22,.78);border:1px solid var(--border);padding:3px 8px;border-radius:6px}
.map-toolbar{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;align-items:center}

/* ── Waypoint Table / Mission List ───────────────────────── */
.wp-list{max-height:220px;overflow-y:auto;display:flex;flex-direction:column;gap:5px}
.wp-row{
  display:grid;grid-template-columns:28px 1fr 1fr auto;gap:5px;align-items:center;
  padding:6px 8px;border-radius:8px;background:var(--card2);border:1px solid var(--border);
}
.wp-row.selected{border-color:var(--accent);background:rgba(20,200,247,.10)}
.wp-num{
  width:24px;height:24px;border-radius:50%;background:linear-gradient(135deg,var(--cobalt),var(--azure));
  color:#fff;font-size:10px;font-weight:800;display:flex;align-items:center;justify-content:center;
}
.wp-in{
  background:#061326;border:1px solid var(--border);border-radius:6px;
  color:var(--text);padding:4px 6px;font-size:11px;font-family:monospace;width:100%;
}
.wp-in:focus{outline:none;border-color:var(--accent)}
.wp-acts{display:flex;gap:3px}
.ico-btn{
  padding:4px 6px;border-radius:6px;border:1px solid var(--border2);background:#081931;
  color:var(--text);font-size:10px;cursor:pointer;
}
.ico-btn:hover{border-color:var(--accent);color:var(--accent2)}

/* ── Failsafe / Countdown Meter ──────────────────────────── */
.meter-track{
  width:100%;height:9px;border-radius:99px;background:#040d1d;
  border:1px solid var(--border);overflow:hidden;margin:6px 0;
}
.meter-fill{
  height:100%;width:100%;
  background:linear-gradient(90deg, var(--cobalt), var(--accent), var(--accent2));
  transition:width .4s ease, background .4s ease;
}
.meter-fill.warn{background:linear-gradient(90deg,#d97706,#f59e0b)}
.meter-fill.danger{background:linear-gradient(90deg,#b91c1c,#ef4444)}

.seg-row{display:flex;gap:5px;flex-wrap:wrap}
.seg-btn{
  flex:1;min-width:44px;padding:7px 6px;border-radius:8px;border:1px solid var(--border2);
  background:var(--card2);color:var(--dim);font-size:11px;font-weight:700;cursor:pointer;
}
.seg-btn.active{
  color:#fff;border-color:var(--accent);
  background:linear-gradient(135deg,var(--cobalt),var(--azure));
  box-shadow:0 0 10px rgba(20,200,247,.25);
}

.toggle-row{
  display:flex;align-items:center;justify-content:space-between;gap:10px;
  padding:7px 9px;border-radius:8px;background:var(--card2);border:1px solid var(--border);
  font-size:11.5px;
}
.switch{position:relative;display:inline-block;width:40px;height:22px;flex-shrink:0}
.switch input{opacity:0;width:0;height:0}
.slider{
  position:absolute;cursor:pointer;inset:0;background:#09172d;border:1px solid var(--border2);
  border-radius:22px;transition:.2s;
}
.slider:before{
  content:'';position:absolute;height:16px;width:16px;left:2px;bottom:2px;
  background:var(--dim);border-radius:50%;transition:.2s;
}
input:checked + .slider{background:linear-gradient(90deg,var(--cobalt),var(--azure));border-color:var(--accent)}
input:checked + .slider:before{transform:translateX(18px);background:#fff}

/* ── Path list ───────────────────────────────────────────── */
.path-item{display:flex;align-items:center;gap:8px;padding:8px 10px;
  background:var(--card2);border:1px solid var(--border);border-radius:8px;margin-bottom:5px}
.pi{flex:1;min-width:0}
.pi-name{font-size:11.5px;font-weight:700;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pi-meta{font-size:9px;color:var(--dim);margin-top:2px}

/* ── Status page ─────────────────────────────────────────── */
.board-grid{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.board-card{background:var(--card2);border:1px solid var(--border);
  border-radius:10px;padding:12px;display:flex;gap:10px;align-items:flex-start}
.dot{width:11px;height:11px;border-radius:50%;background:var(--dim);
  flex-shrink:0;margin-top:3px;transition:background .4s,box-shadow .4s}
.dot.on{background:var(--success);box-shadow:0 0 8px rgba(0,229,160,.5)}
.dot.off{background:var(--danger)}
.board-name{font-size:12px;font-weight:700}
.board-ip{font-size:10px;color:var(--dim);margin-top:2px}
.board-extra{font-size:9.5px;color:var(--accent2);margin-top:4px;line-height:1.5}

/* ── Forms & Buttons ─────────────────────────────────────── */
.form-g{display:flex;flex-direction:column;gap:4px}
.form-l{font-size:9.5px;color:var(--dim);font-weight:700;letter-spacing:.9px;text-transform:uppercase}
.form-i{
  background:var(--card2);border:1px solid var(--border2);border-radius:8px;
  color:var(--text);padding:7px 10px;font-size:12px;width:100%;
}
.form-i:focus{outline:none;border-color:var(--accent)}
.form-2{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.form-3{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}
input[type=range]{accent-color:var(--accent);width:100%;cursor:pointer}

.btn{
  padding:8px 13px;border-radius:8px;border:1px solid var(--border2);
  background:var(--card2);color:var(--text);font-size:11.5px;font-weight:700;
  cursor:pointer;transition:all .15s;white-space:nowrap;
}
.btn:hover{border-color:var(--accent);color:var(--accent2)}
.btn:active{transform:scale(.97)}
.btn-sm{padding:5px 9px;font-size:10.5px}
.btn-p{background:linear-gradient(90deg,var(--cobalt),var(--azure),var(--accent));border:none;color:#fff}
.btn-p:hover{color:#fff;filter:brightness(1.08)}
.btn-s{border-color:rgba(0,229,160,.55);color:var(--success);background:rgba(0,229,160,.10)}
.btn-d{border-color:rgba(239,68,68,.60);color:#fca5a5;background:rgba(239,68,68,.12)}
.btn-w{border-color:rgba(245,158,11,.60);color:var(--warn);background:rgba(245,158,11,.12)}
.btn-row{display:flex;gap:7px;flex-wrap:wrap;align-items:center}

/* ── Log ─────────────────────────────────────────────────── */
.log{
  background:#020812;border:1px solid var(--border);border-radius:8px;
  padding:8px 10px;font-family:'Cascadia Code',Consolas,monospace;font-size:10px;
  color:var(--accent2);max-height:115px;overflow-y:auto;line-height:1.55;
}

/* ── Modal (Compass Cal & Bow Align) ─────────────────────── */
.modal-bg{
  display:none;position:fixed;inset:0;background:rgba(2,7,18,.78);
  backdrop-filter:blur(6px);z-index:2000;align-items:center;justify-content:center;padding:14px;
}
.modal-bg.open{display:flex}
.modal-card{
  width:100%;max-width:480px;max-height:90vh;overflow-y:auto;
  background:linear-gradient(170deg,#0C1F3E,#061326);
  border:1px solid var(--border2);border-radius:16px;padding:16px;
  box-shadow:0 20px 60px rgba(0,0,0,.65), 0 0 30px rgba(20,200,247,.16);
}
.modal-hdr{display:flex;align-items:center;justify-content:space-between;margin-bottom:12px}

/* ── Bottom status bar ───────────────────────────────────── */
.sbar{
  background:#030A16;border-top:1px solid var(--border);
  padding:6px 14px;display:flex;gap:14px;align-items:center;
  flex-shrink:0;overflow-x:auto;scrollbar-width:none;
}
.sbar::-webkit-scrollbar{display:none}
.sb-i{display:flex;align-items:center;gap:5px;white-space:nowrap;flex-shrink:0}
.sb-d{width:7px;height:7px;border-radius:50%;background:var(--dim)}
.sb-d.on{background:var(--success);box-shadow:0 0 6px rgba(0,229,160,.6)}
.sb-d.off{background:var(--danger)}
.sb-l{font-size:10px;font-weight:700;color:var(--text)}
#sb-mode{margin-left:auto;font-size:10px;font-weight:800;letter-spacing:1px;color:var(--accent2);flex-shrink:0}

@media(min-width:480px){
  #jzone{width:176px;height:176px}
  #jknob{width:60px;height:60px}
  .mot-val{font-size:26px}
}
</style>
</head>
<body>

<header>
  <div class="brand-wrap">
    <!-- Crisp inline SVG of SWAMN Ocean Vortex Wave Crest + Wordmark with cyan droplet in 'A' -->
    <svg width="178" height="40" viewBox="0 0 356 80" xmlns="http://www.w3.org/2000/svg" aria-label="SWAMN Logo">
      <defs>
        <linearGradient id="swVortex1" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stop-color="#053282"/>
          <stop offset="100%" stop-color="#007AD9"/>
        </linearGradient>
        <linearGradient id="swVortex2" x1="15%" y1="100%" x2="85%" y2="0%">
          <stop offset="0%" stop-color="#0066CC"/>
          <stop offset="55%" stop-color="#14C8F7"/>
          <stop offset="100%" stop-color="#2CE0FF"/>
        </linearGradient>
        <linearGradient id="swVortex3" x1="0%" y1="0%" x2="100%" y2="85%">
          <stop offset="0%" stop-color="#14C8F7"/>
          <stop offset="100%" stop-color="#0052B4"/>
        </linearGradient>
      </defs>
      <!-- Circular Ocean Vortex Emblem -->
      <g transform="translate(4,4)">
        <!-- Top deep cobalt crest sweeping right -->
        <path d="M18,16 C31,2 56,5 64,24 C67,32 65,42 59,48 C61,36 53,21 37,16 C30,14 23,14 18,16 Z" fill="url(#swVortex1)"/>
        <!-- Upper-left azure ribbon -->
        <path d="M6,34 C7,18 22,10 38,14 C46,16 53,21 56,26 C45,20 31,21 21,29 C14,34 9,41 7,47 C5,43 5,38 6,34 Z" fill="url(#swVortex2)"/>
        <!-- Left-inner aqua wave blade -->
        <path d="M12,57 C4,44 9,26 26,20 C33,18 40,19 45,22 C33,24 23,33 21,45 C19,54 22,62 27,68 C20,66 15,62 12,57 Z" fill="url(#swVortex2)"/>
        <!-- Bottom deep navy blade -->
        <path d="M46,69 C28,74 14,61 17,42 C18,34 23,26 28,22 C24,33 25,47 34,56 C41,63 50,65 59,63 C55,66 51,68 46,69 Z" fill="url(#swVortex1)"/>
        <!-- Bottom-right sweeping aqua-azure arc -->
        <path d="M68,48 C64,64 46,72 30,64 C24,61 20,56 17,50 C25,58 38,61 50,55 C59,51 64,43 66,35 C68,39 69,44 68,48 Z" fill="url(#swVortex2)"/>
        <!-- Splash droplets breaking out right -->
        <ellipse cx="64" cy="8" rx="4.2" ry="2.4" fill="#007AD9"/>
        <ellipse cx="70" cy="14" rx="4.5" ry="2.6" fill="#14C8F7"/>
        <path d="M74,21 C77,23 78,29 75,32 C72,30 71,24 74,21 Z" fill="#14C8F7"/>
        <path d="M69,28 C73,31 73,39 69,43 C66,39 66,32 69,28 Z" fill="#0088EB"/>
        <path d="M63,40 C68,43 68,51 62,55 C57,57 52,55 49,53 C56,51 60,46 63,40 Z" fill="url(#swVortex3)"/>
        <path d="M76,34 C79,37 79,43 75,46 C72,43 72,37 76,34 Z" fill="#2CE0FF"/>
        <path d="M78,47 C80,51 78,57 74,59 C72,55 74,50 78,47 Z" fill="#14C8F7"/>
      </g>
      <!-- Custom SWAMN Wordmark with bright cyan droplet inside 'A' -->
      <g transform="translate(94, 21)" fill="#EAF4FF">
        <!-- S -->
        <path d="M4,29 L23,29 C27,29 29,27 29,24 C29,21 27,19 23,19 L11,19 C5,19 2,16 2,11 C2,5 6,2 12,2 L32,2 L32,7 L12,7 C9,7 7,8.5 7,11 C7,13.5 9,14.5 12,14.5 L24,14.5 C30,14.5 34,18 34,23.5 C34,30 30,34 23,34 L4,34 Z"/>
        <!-- W -->
        <path d="M44,2 L50,2 L57,26 L65,6 L70,6 L78,26 L85,2 L91,2 L81,34 L75,34 L67.5,14 L60,34 L54,34 Z"/>
        <!-- A (open chevron, no crossbar) -->
        <path d="M98,34 L112,2 L119,2 L133,34 L126.5,34 L115.5,8.5 L104.5,34 Z"/>
        <!-- Bright cyan water droplet inside A -->
        <circle cx="115.5" cy="27.5" r="4.6" fill="#14C8F7"/>
        <circle cx="114.2" cy="26.1" r="1.5" fill="#9CF0FF"/>
        <!-- M -->
        <path d="M142,34 L142,2 L149,2 L161,21 L173,2 L180,2 L180,34 L174.5,34 L174.5,11.5 L163,29 L159,29 L147.5,11.5 L147.5,34 Z"/>
        <!-- N -->
        <path d="M192,34 L192,2 L198.5,2 L219,26 L219,2 L224.5,2 L224.5,34 L218,34 L197.5,10 L197.5,34 Z"/>
      </g>
      <text x="96" y="71" fill="#6C92B8" font-family="Segoe UI,system-ui,sans-serif" font-size="10.5" font-weight="700" letter-spacing="2.8">PC COMMAND CENTER</text>
    </svg>
  </div>

  <div class="hdr-right">
    <button id="hdr-link-pill" class="hud-pill" onclick="switchPage('settings')" title="Active Radio Link (click to switch LoRa / ESP-NOW)">
      📡 <span id="hdr-link-val">--</span>
    </button>
    <button id="hdr-idle-pill" class="hud-pill" onclick="pingIdleFailsafe()" title="Click to reset 5-minute Idle Auto-RTH timer">
      ⏱ IDLE <span id="hdr-idle-val">05:00</span>
    </button>
    <button class="hud-pill" onclick="openCalModal()" title="Quick Compass Calibration & Bow Alignment">
      🧭 <span id="hdr-hdg">---°</span>
    </button>
    <div id="mode-badge" class="mode-badge manual">MANUAL</div>
    <button class="hdr-estop" onclick="stopMotors()">⛔ E-STOP</button>
  </div>
</header>

<div id="fs-banner" class="fs-banner">
  <div>🚨 <span id="fs-banner-txt">FAILSAFE ACTIVE — Returning to Home</span></div>
  <div class="btn-row">
    <button class="btn btn-sm btn-d" onclick="cancelRTH()">Cancel RTH</button>
    <button class="btn btn-sm btn-p" onclick="pingIdleFailsafe()">I'm Here</button>
  </div>
</div>

<div class="tabs">
  <button class="tab active" data-page="live">🎮 Command</button>
  <button class="tab" data-page="path">🗺️ Mission &amp; Radar</button>
  <button class="tab" data-page="failsafe">🛡️ Failsafe &amp; RTH</button>
  <button class="tab" data-page="status">📡 Telemetry &amp; Boards</button>
  <button class="tab" data-page="settings">⚙️ Settings</button>
</div>

<div class="content">

<!-- ═══════════════ LIVE COMMAND ═════════════════════════════ -->
<div id="page-live" class="page active">
  <div class="grid-2">
    <div class="col-stack">
      <div class="card">
        <div class="ct">
          <span>📷 Camera &amp; YOLO Vision</span>
          <span class="ct-sub" id="yolo-stat">YOLO: standby</span>
        </div>
        <div class="cam-wrap">
          <img id="cam" src="/camera/stream" alt="Camera feed">
          <canvas id="cam-yolo"></canvas>
          <div id="cam-err" class="cam-err">
            <div>📷 Camera stream offline</div>
            <button class="btn btn-sm" onclick="retryCam()">Retry Stream</button>
          </div>
          <div class="cam-overlay-bar">
            <button class="cam-pill" id="yolo-btn" onclick="toggleYolo()">🎯 YOLO</button>
            <button class="cam-pill" onclick="captureSnapshot()">📸 Snap</button>
            <button class="cam-pill" id="flash-btn" onclick="toggleFlash()">⚡ Flash</button>
          </div>
        </div>
        <div class="yolo-strip">
          <span id="yolo-dets">Detections: none</span>
          <button class="btn btn-sm" onclick="retryCam()">↻ Reconnect Video</button>
        </div>
      </div>

      <div class="card">
        <div class="ct">
          <span>🚦 Operating Mode &amp; Path Recording</span>
          <span class="ct-sub" id="rec-stat">Idle</span>
        </div>
        <div class="mode-row" style="margin-bottom:8px">
          <button class="mode-btn act-manual" id="btn-manual" onclick="setMode('manual')">MANUAL</button>
          <button class="mode-btn" id="btn-record" onclick="setMode('record')">⏺ RECORD</button>
          <button class="mode-btn" id="btn-replay" onclick="setMode('replay')">▶ REPLAY</button>
        </div>
        <div class="btn-row">
          <button class="btn btn-sm btn-w" onclick="recStart()">⏺ Start Track Rec</button>
          <button class="btn btn-sm" onclick="recStop()">⏹ Stop Rec</button>
          <button class="btn btn-sm btn-s" onclick="savePathToPC()">💾 Save Track</button>
          <button class="btn btn-sm btn-p" onclick="openCalModal()">🧭 Compass Cal / Bow Align</button>
        </div>
      </div>

      <div class="card">
        <div class="ct">
          <span>🧭 Useful Command Controls</span>
          <span class="ct-sub" id="extra-mode-lbl">Mode: Normal</span>
        </div>
        <div class="form-g" style="margin-bottom:9px">
          <div style="display:flex;justify-content:space-between;align-items:center">
            <label class="form-l">Steering Trim (-20 Left … +20 Right)</label>
            <span id="trim-val-lbl" style="font-size:11px;font-weight:800;color:var(--accent2)">0</span>
          </div>
          <div style="display:flex;gap:8px;align-items:center">
            <input type="range" id="trim-slider" min="-20" max="20" step="1" value="0"
              oninput="onTrimInput(this.value)" onchange="applyTrim(this.value)">
            <button class="btn btn-sm" onclick="setTrimZero()">Center 0</button>
          </div>
        </div>

        <div class="form-2" style="margin-bottom:8px">
          <div class="form-g">
            <label class="form-l">Heading Hold (blank = current)</label>
            <div style="display:flex;gap:5px">
              <input class="form-i" id="hdg-target-in" type="number" min="0" max="359" placeholder="Current">
              <button class="btn btn-sm btn-p" onclick="engageHeadingHold()">🧭 Lock</button>
            </div>
          </div>
          <div class="form-g">
            <label class="form-l">Straight Cruise Speed (%)</label>
            <div style="display:flex;gap:5px">
              <input class="form-i" id="cruise-spd-in" type="number" min="10" max="100" value="35">
              <button class="btn btn-sm btn-p" onclick="engageCruise()">🚢 Cruise</button>
            </div>
          </div>
        </div>

        <div class="btn-row">
          <button class="btn btn-sm btn-s" onclick="engageOrbitHere()">🌀 Orbit Here (<span id="orbit-r-lbl">10</span>m)</button>
          <button class="btn btn-sm" onclick="engageLoiterHere()">⚓ Anchor Hold</button>
          <button class="btn btn-sm btn-w" onclick="triggerRTH()">🏠 Return Home</button>
          <button class="btn btn-sm btn-d" onclick="stopMotors()">⏹ Release / Stop</button>
        </div>
      </div>
    </div>

    <div class="col-stack">
      <div class="card">
        <div class="ct">
          <span>🕹️ Drive Controls</span>
          <span class="ct-sub">WASD / Arrows + Space = Stop</span>
        </div>

        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px">
          <span class="form-l">Drive Throttle Cap: <strong id="thr-lbl" style="color:var(--accent2)">100%</strong></span>
          <div class="seg-row" style="max-width:210px">
            <button class="seg-btn" onclick="setThrottle(35,this)">35%</button>
            <button class="seg-btn" onclick="setThrottle(60,this)">60%</button>
            <button class="seg-btn" onclick="setThrottle(80,this)">80%</button>
            <button class="seg-btn active" onclick="setThrottle(100,this)">100%</button>
          </div>
        </div>

        <div class="drive-grid">
          <div class="net-col">
            <div class="net-lbl">Net Winch</div>
            <button class="net-btn exp"
              onpointerdown="netCmd('expand')" onpointerup="netCmd('stop')" onpointercancel="netCmd('stop')" onpointerleave="netCmd('stop')">
              ↕ EXPAND
            </button>
            <button class="net-btn con"
              onpointerdown="netCmd('contract')" onpointerup="netCmd('stop')" onpointercancel="netCmd('stop')" onpointerleave="netCmd('stop')">
              ↕ CONTRACT
            </button>
            <button class="net-btn stp" onclick="netCmd('stop')">⏹ STOP</button>
          </div>

          <div class="joy-wrap">
            <div id="jzone">
              <div class="jcross"></div>
              <div id="jknob"></div>
            </div>
            <div class="joy-hint">drag to steer · pointer locked</div>
            <div class="wasd-keys">
              <span class="kcap" id="k-w">W</span>
              <span class="kcap" id="k-a">A</span>
              <span class="kcap" id="k-s">S</span>
              <span class="kcap" id="k-d">D</span>
              <span class="kcap" id="k-q">Q:Net+</span>
              <span class="kcap" id="k-e">E:Net-</span>
            </div>
          </div>

          <div class="motor-col">
            <div class="mot-item">
              <div class="mot-lbl">Left</div>
              <div class="mot-val" id="lv">0</div>
            </div>
            <div class="mot-item">
              <div class="mot-lbl">Right</div>
              <div class="mot-val" id="rv">0</div>
            </div>
          </div>
        </div>

        <div style="margin-top:10px">
          <button id="stop-btn" onclick="stopMotors()">⛔ EMERGENCY STOP ALL</button>
        </div>
      </div>

      <div class="card">
        <div class="ct">
          <span>🛡️ 5-Min Idle Auto-RTH &amp; Quick Telemetry</span>
          <button class="btn btn-sm btn-p" onclick="pingIdleFailsafe()">👋 I'm Here</button>
        </div>
        <div style="display:flex;justify-content:space-between;font-size:11px;font-weight:700">
          <span id="live-fs-label" style="color:var(--accent2)">Idle Auto-RTH Countdown</span>
          <span id="live-idle-time" style="color:var(--text)">05:00</span>
        </div>
        <div class="meter-track"><div id="live-idle-bar" class="meter-fill"></div></div>
        <div class="gps-grid" style="margin-top:8px">
          <div class="gm"><div class="gm-val" id="live-sats">--</div><div class="gm-lbl">GPS Sats</div></div>
          <div class="gm"><div class="gm-val" id="live-spd">--</div><div class="gm-lbl">km/h</div></div>
          <div class="gm"><div class="gm-val" id="live-home-d">--</div><div class="gm-lbl">Home Dist</div></div>
        </div>
      </div>

      <div class="card">
        <div class="ct"><span>📋 Command Log</span></div>
        <div class="log" id="log"></div>
      </div>
    </div>
  </div>
</div>

<!-- ═══════════════ MISSION & RADAR PLANNER ══════════════════ -->
<div id="page-path" class="page">
  <div class="mission-split">
    <div class="col-stack">
      <div class="card">
        <div class="ct">
          <span>📍 Live Navigation Telemetry</span>
          <span class="ct-sub" id="patrol-live-stat">Patrol: Idle</span>
        </div>
        <div class="gps-grid">
          <div class="gm"><div class="gm-val" id="gfix">--</div><div class="gm-lbl">Fix</div></div>
          <div class="gm"><div class="gm-val" id="gsats">--</div><div class="gm-lbl">Sats</div></div>
          <div class="gm"><div class="gm-val" id="gspd">--</div><div class="gm-lbl">km/h</div></div>
          <div class="gm wide"><div class="gm-val" id="glat" style="font-size:12px">--</div><div class="gm-lbl">Latitude</div></div>
          <div class="gm"><div class="gm-val" id="glon" style="font-size:12px">--</div><div class="gm-lbl">Longitude</div></div>
        </div>
      </div>

      <div class="card">
        <div class="ct">
          <span>🗺️ Interactive Mission Map &amp; Offline Vector Radar</span>
          <span class="ct-sub" id="mission-summary">0 WPs · 0 m</span>
        </div>
        <div class="map-toolbar">
          <button class="btn btn-sm btn-p" id="view-map-btn" onclick="setCanvasMode('map')">🛰️ Map</button>
          <button class="btn btn-sm" id="view-radar-btn" onclick="setCanvasMode('radar')">📡 Vector Radar</button>
          <button class="btn btn-sm btn-s" id="tap-wp-btn" onclick="toggleTapAddWP()">➕ Tap WP: ON</button>
          <select class="form-i" id="radar-range-sel" style="width:auto;padding:4px 8px;font-size:10.5px" onchange="setRadarRange(this.value)">
            <option value="30">Range: 30m</option>
            <option value="60" selected>Range: 60m</option>
            <option value="120">Range: 120m</option>
            <option value="250">Range: 250m</option>
            <option value="500">Range: 500m</option>
          </select>
          <button class="btn btn-sm" onclick="centerMapOnBoat()">🎯 Center Boat</button>
        </div>

        <div class="map-shell">
          <div id="map"></div>
          <div id="radar-wrap">
            <canvas id="radar-canvas"></canvas>
            <div class="radar-hud">
              <span class="radar-chip" id="radar-hud-left">RADAR 60m</span>
              <span class="radar-chip" id="radar-hud-right">Tap to add WP · Drag WP to move</span>
            </div>
          </div>
        </div>

        <div class="btn-row" style="margin-top:8px">
          <button class="btn btn-sm" onclick="addBoatWP()">📍 + Boat Pos</button>
          <button class="btn btn-sm" onclick="addHomeWP()">🏠 + Home</button>
          <button class="btn btn-sm" onclick="addPhoneWP()">📱 + Phone GPS</button>
          <button class="btn btn-sm" onclick="undoWP()">↩ Undo</button>
          <button class="btn btn-sm btn-d" onclick="clearWPs()">🗑 Clear WPs</button>
        </div>
      </div>

      <div class="card">
        <div class="ct"><span>📐 Pattern Generator (Grid / Out-and-Back / Orbit)</span></div>
        <div class="form-3" style="margin-bottom:8px">
          <div class="form-g">
            <label class="form-l">Pattern Type</label>
            <select class="form-i" id="pat-type" onchange="syncPatternFields()">
              <option value="grid">Grid / Survey Box</option>
              <option value="outback">Out-and-Back</option>
              <option value="orbit">Orbit Circle</option>
            </select>
          </div>
          <div class="form-g">
            <label class="form-l">Origin</label>
            <select class="form-i" id="pat-origin">
              <option value="boat">Boat Pos</option>
              <option value="home">Home Pos</option>
              <option value="center">Map/Radar Center</option>
            </select>
          </div>
          <div class="form-g">
            <label class="form-l" id="pat-p1-lbl">Width / Radius (m)</label>
            <input class="form-i" id="pat-p1" type="number" value="40" min="5">
          </div>
        </div>
        <div class="form-3" style="margin-bottom:8px">
          <div class="form-g">
            <label class="form-l" id="pat-p2-lbl">Height / Bearing (°)</label>
            <input class="form-i" id="pat-p2" type="number" value="30">
          </div>
          <div class="form-g">
            <label class="form-l" id="pat-p3-lbl">Spacing (m) / Points</label>
            <input class="form-i" id="pat-p3" type="number" value="8" min="2">
          </div>
          <div class="form-g">
            <label class="form-l">Rotation (°)</label>
            <input class="form-i" id="pat-rot" type="number" value="0">
          </div>
        </div>
        <div class="btn-row">
          <button class="btn btn-sm btn-p" onclick="generatePattern(false)">✨ Generate (Replace)</button>
          <button class="btn btn-sm" onclick="generatePattern(true)">➕ Append Pattern</button>
        </div>
      </div>
    </div>

    <div class="col-stack">
      <div class="card">
        <div class="ct">
          <span>📋 Waypoint Mission Builder</span>
          <span class="ct-sub" id="mission-eta">ETA: --</span>
        </div>
        <div class="form-2" style="margin-bottom:8px">
          <div class="form-g"><label class="form-l">Manual Lat</label>
            <input class="form-i" id="wp-man-lat" type="number" step="0.000001" placeholder="e.g. 12.971600"></div>
          <div class="form-g"><label class="form-l">Manual Lon</label>
            <div style="display:flex;gap:5px">
              <input class="form-i" id="wp-man-lon" type="number" step="0.000001" placeholder="e.g. 77.594600">
              <button class="btn btn-sm btn-s" onclick="addManualWP()">Add</button>
            </div>
          </div>
        </div>

        <div id="wp-list" class="wp-list">
          <div style="color:var(--dim);font-size:11px;padding:6px">Tap Map/Radar or use Pattern Generator to add waypoints.</div>
        </div>

        <div style="display:flex;flex-direction:column;gap:6px;margin-top:9px">
          <div class="toggle-row">
            <span>🔁 Loop Patrol Continuously</span>
            <label class="switch"><input type="checkbox" id="mis-loop"><span class="slider"></span></label>
          </div>
          <div class="toggle-row">
            <span>🏠 Auto-RTH on Mission Finish</span>
            <label class="switch"><input type="checkbox" id="mis-rth" checked><span class="slider"></span></label>
          </div>
        </div>

        <div class="form-2" style="margin:8px 0">
          <div class="form-g"><label class="form-l">Patrol Speed (%)</label>
            <input class="form-i" id="mis-spd" type="number" min="15" max="100" value="40"></div>
          <div class="form-g"><label class="form-l">Arrival Radius (m)</label>
            <input class="form-i" id="mis-rad" type="number" min="1" step="0.5" value="3.5"></div>
        </div>

        <div class="meter-track"><div id="patrol-bar" class="meter-fill" style="width:0%"></div></div>
        <div class="btn-row" style="margin-top:8px">
          <button class="btn btn-p" style="flex:1" onclick="launchPatrol()">🚀 Send &amp; Launch Patrol</button>
          <button class="btn btn-d" onclick="cancelPatrol()">⛔ Cancel</button>
        </div>
      </div>

      <div class="card">
        <div class="ct"><span>💾 Mission Presets &amp; Recorded Paths</span></div>
        <div style="display:flex;gap:6px;margin-bottom:8px">
          <input class="form-i" id="preset-name" placeholder="Preset name (e.g. Lake Survey North)">
          <button class="btn btn-sm btn-p" onclick="saveMissionPreset()">Save Preset</button>
        </div>
        <div style="display:flex;gap:6px;margin-bottom:10px">
          <select class="form-i" id="preset-select"><option value="">-- Select Saved Preset --</option></select>
          <button class="btn btn-sm btn-s" onclick="loadMissionPreset()">Load</button>
          <button class="btn btn-sm btn-d" onclick="deleteMissionPreset()">Del</button>
        </div>

        <div class="btn-row" style="margin-bottom:8px">
          <button class="btn btn-sm btn-s" onclick="loadPathFromBot()">⬇ Load Bot Track</button>
          <button class="btn btn-sm" onclick="savePathToPC()">💾 Save Track to PC</button>
          <button class="btn btn-sm" onclick="exportGPX()">⬇ GPX</button>
          <button class="btn btn-sm" onclick="refreshPaths()">🔄</button>
        </div>
        <div id="path-info" style="font-size:10.5px;color:var(--dim);margin-bottom:6px">No track loaded.</div>
        <div id="path-list" style="max-height:130px;overflow-y:auto"><div style="color:var(--dim);font-size:11px">Loading…</div></div>
      </div>
    </div>
  </div>
</div>

<!-- ═══════════════ FAILSAFE & RETURN-TO-HOME CENTER ═════════ -->
<div id="page-failsafe" class="page">
  <div class="grid-2">
    <div class="col-stack">
      <div class="card">
        <div class="ct">
          <span>⏱️ 5-Minute Command-Idle Auto-RTH</span>
          <span class="ct-sub" id="fs-reason-badge">Status: Nominal</span>
        </div>
        <div style="display:flex;align-items:baseline;justify-content:space-between;margin-bottom:4px">
          <span style="font-size:28px;font-weight:900;color:var(--accent2)" id="fs-idle-big">05:00</span>
          <span style="font-size:11px;color:var(--dim)" id="fs-idle-cfg-lbl">Configured: 5 min</span>
        </div>
        <div class="meter-track"><div id="fs-idle-bar" class="meter-fill"></div></div>
        <div style="font-size:10.5px;color:var(--dim);margin:6px 0 10px">
          Counts down only when no real user control command is received. Passive telemetry polls never reset it.
        </div>

        <div class="form-l" style="margin-bottom:5px">Idle Auto-RTH Timeout</div>
        <div class="seg-row" style="margin-bottom:10px" id="idle-rth-segs">
          <button class="seg-btn" data-sec="60" onclick="setIdleTimeout(60)">1m</button>
          <button class="seg-btn" data-sec="180" onclick="setIdleTimeout(180)">3m</button>
          <button class="seg-btn active" data-sec="300" onclick="setIdleTimeout(300)">5m</button>
          <button class="seg-btn" data-sec="600" onclick="setIdleTimeout(600)">10m</button>
          <button class="seg-btn" data-sec="0" onclick="setIdleTimeout(0)">OFF</button>
        </div>

        <div class="btn-row">
          <button class="btn btn-p" style="flex:1" onclick="pingIdleFailsafe()">👋 I'm Here / Reset Idle Timer</button>
          <button class="btn btn-w" onclick="triggerRTH()">🏠 Return Home Now</button>
          <button class="btn btn-d" onclick="cancelRTH()">⏹ Cancel RTH</button>
        </div>
      </div>

      <div class="card">
        <div class="ct"><span>🛡️ Autonomous Failsafe Policies</span></div>
        <div style="display:flex;flex-direction:column;gap:8px">
          <div class="toggle-row">
            <div>
              <div style="font-weight:700">Auto-Home on Solid GPS Fix</div>
              <div style="font-size:9.5px;color:var(--dim)">Automatically capture Home once when GPS locks</div>
            </div>
            <label class="switch"><input type="checkbox" id="fs-auto-home" checked onchange="pushFailsafePolicy()"><span class="slider"></span></label>
          </div>
          <div class="toggle-row">
            <div>
              <div style="font-weight:700">Mission-Complete Auto-RTH</div>
              <div style="font-size:9.5px;color:var(--dim)">Return to Home automatically after finishing waypoints</div>
            </div>
            <label class="switch"><input type="checkbox" id="fs-mission-rth" checked onchange="pushFailsafePolicy()"><span class="slider"></span></label>
          </div>
          <div class="toggle-row">
            <div>
              <div style="font-weight:700">Geofence Breach Auto-RTH</div>
              <div style="font-size:9.5px;color:var(--dim)">Return Home automatically if vessel exits boundary</div>
            </div>
            <label class="switch"><input type="checkbox" id="fs-gf-rth" checked onchange="pushFailsafePolicy()"><span class="slider"></span></label>
          </div>
          <div class="form-2">
            <div class="form-g">
              <label class="form-l">Link-Loss RTH (sec, 0=OFF)</label>
              <input class="form-i" id="fs-link-s" type="number" min="0" step="10" value="60">
            </div>
            <div class="form-g">
              <label class="form-l">Default Cruise Speed (%)</label>
              <input class="form-i" id="fs-cruise-spd" type="number" min="15" max="100" value="35">
            </div>
          </div>
          <div class="btn-row">
            <button class="btn btn-p" onclick="pushFailsafePolicy()">💾 Apply Failsafe Settings</button>
            <button class="btn" onclick="loadFailsafeState()">↻ Sync from Boat</button>
          </div>
        </div>
      </div>
    </div>

    <div class="col-stack">
      <div class="card">
        <div class="ct">
          <span>🚧 Geofence Boundary Control</span>
          <span class="ct-sub" id="gf-stat-lbl">Geofence: OFF</span>
        </div>
        <div class="form-2" style="margin-bottom:9px">
          <div class="form-g">
            <label class="form-l">Geofence Radius (m)</label>
            <input class="form-i" id="gf-radius" type="number" min="10" step="5" value="60">
          </div>
          <div class="form-g">
            <label class="form-l">Anchor Center</label>
            <select class="form-i" id="gf-center">
              <option value="home">Home Position</option>
              <option value="boat">Current Boat GPS</option>
            </select>
          </div>
        </div>
        <div class="btn-row">
          <button class="btn btn-s" onclick="armGeofence()">🛡️ Arm Geofence</button>
          <button class="btn btn-d" onclick="disarmGeofence()">🔓 Disarm Geofence</button>
        </div>
      </div>

      <div class="card">
        <div class="ct"><span>🏠 Home Position &amp; Orbit Target</span></div>
        <div style="font-size:11.5px;color:var(--accent2);margin-bottom:8px" id="home-coords-lbl">Home: Not Set</div>
        <div class="btn-row" style="margin-bottom:10px">
          <button class="btn btn-p" onclick="setHomeHere()">🏠 Set Home to Boat GPS</button>
          <button class="btn" onclick="refreshHome()">↻ Read Home</button>
        </div>
        <div class="form-2" style="margin-bottom:8px">
          <div class="form-g">
            <label class="form-l">Orbit Radius (m)</label>
            <input class="form-i" id="orbit-radius-in" type="number" min="4" step="1" value="10" oninput="document.getElementById('orbit-r-lbl').textContent=this.value">
          </div>
          <div class="form-g">
            <label class="form-l">Orbit Speed (%)</label>
            <input class="form-i" id="orbit-spd-in" type="number" min="15" max="100" value="35">
          </div>
        </div>
        <div class="btn-row">
          <button class="btn btn-s" onclick="engageOrbitHere()">🌀 Orbit Here</button>
          <button class="btn" onclick="engageOrbitHome()">🌀 Orbit Home</button>
          <button class="btn btn-d" onclick="stopMotors()">⏹ Stop Orbit</button>
        </div>
      </div>
    </div>
  </div>
</div>

<!-- ═══════════════ TELEMETRY & BOARD STATUS ════════════════ -->
<div id="page-status" class="page">
  <div class="card">
    <div class="ct"><span>📡 Board Connectivity</span></div>
    <div class="board-grid">
      <div class="board-card">
        <div id="dot-motor" class="dot"></div>
        <div>
          <div class="board-name">Motor Controller</div>
          <div class="board-ip" id="ip-motor">--</div>
          <div class="board-extra" id="ex-motor"></div>
        </div>
      </div>
      <div class="board-card">
        <div id="dot-net" class="dot"></div>
        <div>
          <div class="board-name">Net Winch</div>
          <div class="board-ip" id="ip-net">--</div>
          <div class="board-extra" id="ex-net"></div>
        </div>
      </div>
      <div class="board-card">
        <div id="dot-gps" class="dot"></div>
        <div>
          <div class="board-name">GPS + Compass</div>
          <div class="board-ip" id="ip-gps">--</div>
          <div class="board-extra" id="ex-gps"></div>
        </div>
      </div>
      <div class="board-card">
        <div id="dot-camera" class="dot"></div>
        <div>
          <div class="board-name">Camera / YOLO</div>
          <div class="board-ip" id="ip-camera">--</div>
          <div class="board-extra" id="ex-camera"></div>
        </div>
      </div>
    </div>
  </div>

  <div class="btn-row">
    <button class="btn btn-p" onclick="refreshStatus()">🔄 Refresh Status</button>
    <button class="btn btn-s" onclick="refreshTelemetry()">📊 Load Motor Telemetry</button>
    <a class="btn" href="/api/telemetry/export" target="_blank" style="text-decoration:none">⬇ Export Telemetry CSV</a>
    <button class="btn" onclick="openCalModal()">🧭 Compass Cal &amp; Bow Align</button>
  </div>

  <div class="card">
    <div class="ct"><span>📊 Recent Motor Telemetry Log</span></div>
    <div class="log" id="tele-raw" style="max-height:170px">Click "Load Motor Telemetry" to fetch recent logs…</div>
  </div>

  <div class="card">
    <div class="ct"><span>📋 Raw Board Status JSON</span></div>
    <div class="log" id="board-raw" style="max-height:200px">Fetching…</div>
  </div>

  <div class="card">
    <div class="ct"><span>🔗 Quick Endpoint Reference</span></div>
    <div class="log" style="font-size:9px;max-height:140px;white-space:pre">Motor:  /drive?left=N&right=N  /stop  /status  /failsafe  /failsafe/ping  /patrol  /cruise  /heading_hold  /orbit  /trim
Net:    /net?cmd=expand|contract|stop  /status
GPS:    /gps  /compass  /compass/calibrate  /record/start  /record/stop  /path  /geofence/set  /export/gpx
CAM:    /stream  /capture  /detect  /status  /flash?state=on|off</div>
  </div>
</div>

<!-- ═══════════════ SETTINGS ════════════════════════════════ -->
<div id="page-settings" class="page">
  <div class="grid-2">
    <div class="card">
      <div class="ct"><span>🔧 Board URLs</span></div>
      <div style="display:flex;flex-direction:column;gap:10px">
        <div class="form-g"><label class="form-l">Motor Controller URL</label>
          <input class="form-i" id="s-motor" placeholder="http://192.168.4.101"></div>
        <div class="form-g"><label class="form-l">Net Controller URL</label>
          <input class="form-i" id="s-net" placeholder="http://192.168.4.102"></div>
        <div class="form-g"><label class="form-l">GPS + Compass URL</label>
          <input class="form-i" id="s-gps" placeholder="http://192.168.4.103"></div>
        <div class="form-g"><label class="form-l">Camera / YOLO URL</label>
          <input class="form-i" id="s-camera" placeholder="http://192.168.4.104"></div>
      </div>
    </div>

    <div class="col-stack">
      <div class="card">
        <div class="ct"><span>⚡ Speed &amp; Navigation Defaults</span></div>
        <div class="form-2">
          <div class="form-g"><label class="form-l">Manual Speed (0-100)</label>
            <input class="form-i" id="s-mspd" type="number" min="0" max="100"></div>
          <div class="form-g"><label class="form-l">Auto Speed (0-100)</label>
            <input class="form-i" id="s-aspd" type="number" min="0" max="100"></div>
          <div class="form-g"><label class="form-l">Waypoint Radius (m)</label>
            <input class="form-i" id="s-wpr" type="number" step="0.5" min="1"></div>
          <div class="form-g"><label class="form-l">Camera Interval (s)</label>
            <input class="form-i" id="s-ci" type="number" step="0.5" min="0.5"></div>
        </div>
        <div class="btn-row" style="margin-top:12px">
          <button class="btn btn-p" onclick="saveSettings()">💾 Save &amp; Apply</button>
          <button class="btn" onclick="loadSettings()">↩ Reload</button>
        </div>
        <div id="set-msg" style="font-size:11px;color:var(--success);display:none;padding-top:6px">
          ✓ Settings saved and applied to swamn_config.json.
        </div>
      </div>

      <div class="card">
        <div class="ct"><span>📡 Radio Link (LoRa &harr; ESP-NOW)</span></div>
        <div style="font-size:12px;margin-bottom:8px">Active Link: <b id="s-link-lbl" style="color:var(--accent2)">Unknown</b></div>
        <div class="btn-row" style="margin-bottom:8px">
          <button class="btn btn-p" onclick="switchRadioLink('lora', false)">Switch Both &rarr; LoRa</button>
          <button class="btn btn-ok" onclick="switchRadioLink('espnow', false)">Switch Both &rarr; ESP-NOW</button>
        </div>
        <div class="btn-row">
          <button class="btn btn-sm" onclick="switchRadioLink('lora', true)">Remote Only &rarr; LoRa</button>
          <button class="btn btn-sm" onclick="switchRadioLink('espnow', true)">Remote Only &rarr; ESP-NOW</button>
        </div>
        <div id="s-link-msg" style="font-size:11px;color:var(--dim);margin-top:8px">
          Switch Both commands Boat over the active link first, then Shore Remote. Use Remote Only if out of sync.
        </div>
      </div>

      <div class="card">
        <div class="ct"><span>📱 Remote Browser Access</span></div>
        <div style="font-size:11px;color:var(--dim);line-height:1.8">
          Open this URL on any phone/tablet on the same Wi-Fi:<br>
          <span id="srv-url" style="color:var(--accent2);font-family:monospace;font-size:12px"></span>
        </div>
      </div>
    </div>
  </div>
</div>

</div><!-- /content -->

<!-- ═══════════════ COMPASS CAL & BOW ALIGN MODAL ════════════ -->
<div id="cal-modal" class="modal-bg" onclick="if(event.target===this)closeCalModal()">
  <div class="modal-card">
    <div class="modal-hdr">
      <div style="font-size:14px;font-weight:800;color:var(--accent2)">🧭 Compass Calibration &amp; Bow Alignment</div>
      <button class="btn btn-sm" onclick="closeCalModal()">✕ Close</button>
    </div>

    <div class="gps-grid" style="margin-bottom:10px">
      <div class="gm"><div class="gm-val" id="cal-hdg">---°</div><div class="gm-lbl">Heading</div></div>
      <div class="gm"><div class="gm-val" id="cal-card">--</div><div class="gm-lbl">Cardinal</div></div>
      <div class="gm"><div class="gm-val" id="cal-samp">0</div><div class="gm-lbl">Samples</div></div>
    </div>

    <div id="cal-info" style="font-size:11px;color:var(--dim);margin-bottom:10px;line-height:1.5">
      1) Click Start 360° Cal and slowly spin the boat horizontally one full turn.<br>
      2) Click Finish &amp; Save Mag Cal.<br>
      3) Point the boat bow toward North (0°) or a known compass bearing and click Align Bow.
    </div>

    <div class="btn-row" style="margin-bottom:10px">
      <button class="btn btn-s" onclick="calCmd('start')">▶ Start 360° Mag Cal</button>
      <button class="btn btn-p" onclick="calCmd('stop')">💾 Finish &amp; Save</button>
      <button class="btn btn-sm" onclick="calCmd('status')">↻ Refresh</button>
    </div>

    <div class="form-2" style="margin-bottom:10px">
      <div class="form-g">
        <label class="form-l">Bow Align Target (°)</label>
        <div style="display:flex;gap:5px">
          <input class="form-i" id="cal-align-deg" type="number" min="0" max="359" value="0">
          <button class="btn btn-sm btn-p" onclick="calAlign()">🎯 Align Bow</button>
        </div>
      </div>
      <div class="form-g">
        <label class="form-l">Declination (°)</label>
        <div style="display:flex;gap:5px">
          <input class="form-i" id="cal-dec-deg" type="number" step="0.1" value="0">
          <button class="btn btn-sm" onclick="calDeclination()">Set</button>
        </div>
      </div>
    </div>

    <div class="btn-row">
      <button class="btn btn-sm btn-w" onclick="calCmd('invert')">⇄ Invert CW/CCW</button>
      <button class="btn btn-sm btn-d" onclick="calCmd('reset')">↺ Reset Calibration</button>
    </div>
    <div id="cal-result" class="log" style="margin-top:10px;max-height:90px">Ready.</div>
  </div>
</div>

<div class="sbar">
  <div class="sb-i"><div id="sb-motor" class="sb-d"></div><div class="sb-l">Motor</div></div>
  <div class="sb-i"><div id="sb-net"   class="sb-d"></div><div class="sb-l">Net</div></div>
  <div class="sb-i"><div id="sb-gps"   class="sb-d"></div><div class="sb-l">GPS</div></div>
  <div class="sb-i"><div id="sb-cam"   class="sb-d"></div><div class="sb-l">Cam</div></div>
  <div id="sb-mode">MODE: MANUAL</div>
</div>

<script>
// ════════════════════════════════════════════════════════════
//  Helpers
// ════════════════════════════════════════════════════════════
async function api(method, url, body) {
  try {
    const opts = { method, headers: {'Content-Type':'application/json'} };
    if (body !== undefined) opts.body = JSON.stringify(body);
    const r = await fetch(url, opts);
    return await r.json();
  } catch(e) { return {ok:false, error: String(e)}; }
}
const GET  = url      => api('GET',  url);
const POST = (url, b) => api('POST', url, b);
const DEL  = (url, b) => api('DELETE', url, b);

const METERS_PER_DEG_LAT = 111320.0;
function mPerDegLon(lat) { return 111320.0 * Math.max(0.1, Math.cos(lat * Math.PI / 180)); }
function haversineM(lat1, lon1, lat2, lon2) {
  const R = 6371000;
  const p1 = lat1 * Math.PI / 180, p2 = lat2 * Math.PI / 180;
  const dp = (lat2 - lat1) * Math.PI / 180, dl = (lon2 - lon1) * Math.PI / 180;
  const a = Math.sin(dp/2)**2 + Math.cos(p1)*Math.cos(p2)*Math.sin(dl/2)**2;
  return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}
function bearingDeg(lat1, lon1, lat2, lon2) {
  const p1 = lat1 * Math.PI / 180, p2 = lat2 * Math.PI / 180, dl = (lon2 - lon1) * Math.PI / 180;
  const y = Math.sin(dl) * Math.cos(p2);
  const x = Math.cos(p1) * Math.sin(p2) - Math.sin(p1) * Math.cos(p2) * Math.cos(dl);
  return (Math.atan2(y, x) * 180 / Math.PI + 360) % 360;
}
function latLonToXY(refLat, refLon, lat, lon) {
  return { x: (lon - refLon) * mPerDegLon(refLat), y: (lat - refLat) * METERS_PER_DEG_LAT };
}
function xyToLatLon(refLat, refLon, x, y) {
  return { lat: refLat + y / METERS_PER_DEG_LAT, lon: refLon + x / mPerDegLon(refLat) };
}
function escHtml(s) {
  return String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}
function fmtClock(sec) {
  if (sec === null || sec === undefined || isNaN(sec)) return '--:--';
  const s = Math.max(0, Math.round(sec));
  const m = Math.floor(s / 60), r = s % 60;
  return String(m).padStart(2,'0') + ':' + String(r).padStart(2,'0');
}

// ════════════════════════════════════════════════════════════
//  Tab navigation
// ════════════════════════════════════════════════════════════
let mapInited = false;
document.querySelectorAll('.tab').forEach(btn => {
  btn.addEventListener('click', () => {
    const id = btn.dataset.page;
    document.querySelectorAll('.tab').forEach(b => b.classList.remove('active'));
    document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
    btn.classList.add('active');
    document.getElementById('page-' + id).classList.add('active');
    if (id === 'path')     { initMap(); refreshPaths(); loadMissionPresets(); renderRadar(); }
    if (id === 'failsafe') { loadFailsafeState(); refreshHome(); }
    if (id === 'status')   refreshStatus();
    if (id === 'settings') loadSettings();
  });
});

// ════════════════════════════════════════════════════════════
//  Log
// ════════════════════════════════════════════════════════════
function log(msg, color) {
  const box = document.getElementById('log');
  if (!box) return;
  const ts  = new Date().toTimeString().slice(0,8);
  const d   = document.createElement('div');
  d.style.color = color || '#2CE0FF';
  d.textContent = `[${ts}] ${msg}`;
  box.appendChild(d);
  box.scrollTop = box.scrollHeight;
  while (box.children.length > 80) box.removeChild(box.firstChild);
}

// ════════════════════════════════════════════════════════════
//  Global Live State (GPS, Home, Failsafe, Mission)
// ════════════════════════════════════════════════════════════
const live = {
  fix: false, lat: 0, lon: 0, heading: 0, sats: 0, speedKmph: 0,
  homeSet: false, homeLat: 0, homeLon: 0,
  rthActive: false, patrolActive: false, patrolIdx: 0, patrolTotal: 0,
  loiterActive: false, extraMode: 'none', holdHeading: null,
  orbitActive: false, orbitLat: null, orbitLon: null, orbitRadius: 10,
  idleRthS: 300, idleRemS: 300, linkRemS: 60, estopLatched: false, failsafeReason: 'none',
  geofence: { active: false, inside: true, center_lat: 0, center_lon: 0, radius_m: 60 },
  trail: [],
  throttleScale: 1.0,
};

// ════════════════════════════════════════════════════════════
//  Mode
// ════════════════════════════════════════════════════════════
let currentMode = 'manual';

async function setMode(m) {
  const r = await POST('/api/mode', {mode: m});
  if (r.ok) {
    currentMode = m;
    applyModeUI(m);
    log('Mode -> ' + m.toUpperCase(),
        m==='record'?'#F59E0B': m==='replay'?'#14C8F7':'#6C92B8');
  } else {
    log('Mode change failed: ' + (r.error||''), '#EF4444');
  }
}

function applyModeUI(m) {
  let badgeText = m.toUpperCase();
  let badgeCls = m;
  if (live.rthActive)          { badgeText = 'RTH ACTIVE'; badgeCls = 'rth'; }
  else if (live.patrolActive)  { badgeText = `PATROL ${live.patrolIdx+1}/${live.patrolTotal||'?'}`; badgeCls = 'patrol'; }
  else if (live.loiterActive)  { badgeText = 'LOITER'; badgeCls = 'loiter'; }
  else if (live.extraMode && live.extraMode !== 'none') {
    badgeText = live.extraMode.toUpperCase().replace('_',' ');
    badgeCls = live.extraMode;
  }

  const badge = document.getElementById('mode-badge');
  badge.className = 'mode-badge ' + badgeCls;
  badge.textContent = badgeText;
  const sbm = document.getElementById('sb-mode');
  sbm.textContent = 'MODE: ' + badgeText;
  ['manual','record','replay'].forEach(x => {
    const b = document.getElementById('btn-' + x);
    if (b) b.className = 'mode-btn' + (x===m ? ' act-' + x : '');
  });
}

// ════════════════════════════════════════════════════════════
//  Drive + Sequence Guard
// ════════════════════════════════════════════════════════════
const _driveSid = Math.floor(Math.random() * 1e8) + 1;
let _driveSeq = 1;
let _lastL = null, _lastR = null;

function setThrottle(pct, el) {
  live.throttleScale = Math.max(0.1, Math.min(1.0, pct / 100));
  document.getElementById('thr-lbl').textContent = pct + '%';
  if (el && el.parentElement) {
    el.parentElement.querySelectorAll('.seg-btn').forEach(b => b.classList.remove('active'));
    el.classList.add('active');
  }
}

function showDrive(l, r) {
  document.getElementById('lv').textContent = Math.round(l);
  document.getElementById('rv').textContent = Math.round(r);
}

async function sendDrive(l, r) {
  l = Math.round(Math.max(-100, Math.min(100, l * live.throttleScale)));
  r = Math.round(Math.max(-100, Math.min(100, r * live.throttleScale)));
  showDrive(l, r);
  if (l === _lastL && r === _lastR) return;
  _lastL = l; _lastR = r;
  const seq = ++_driveSeq;
  await POST('/api/drive', {left:l, right:r, seq, sid:_driveSid});
  if (l !== 0 || r !== 0) resetLocalIdleEstimate();
}

async function stopMotors() {
  _lastL = null; _lastR = null;
  showDrive(0, 0);
  resetJoystick();
  live.rthActive = false; live.patrolActive = false; live.loiterActive = false;
  live.orbitActive = false; live.extraMode = 'none'; live.failsafeReason = 'none';
  applyMotorState({});
  const seq = ++_driveSeq;
  await POST('/api/stop', {seq, sid:_driveSid});
  resetLocalIdleEstimate();
  log('⛔ STOP sent', '#EF4444');
}

// ════════════════════════════════════════════════════════════
//  Joystick (PointerCapture + blur safety)
// ════════════════════════════════════════════════════════════
const jzone = document.getElementById('jzone');
const jknob = document.getElementById('jknob');
let jActive = false, activeJoyPtr = null, jCX=0, jCY=0, jR=0;

function joystickInit() {
  if (!jzone) return;
  const rect = jzone.getBoundingClientRect();
  jCX = rect.left + rect.width/2;
  jCY = rect.top  + rect.height/2;
  jR  = Math.max(20, rect.width/2 - 8);
  if (!jActive) resetJoystick();
}

function resetJoystick() {
  placeKnob(0, 0);
  showDrive(0, 0);
}

function placeKnob(dx, dy) {
  const hw = jzone.offsetWidth/2, hk = jknob.offsetWidth/2;
  jknob.style.left = (hw + dx - hk) + 'px';
  jknob.style.top  = (hw + dy - hk) + 'px';
}

function joystickMove(clientX, clientY) {
  const dx = clientX - jCX, dy = clientY - jCY;
  const dist = Math.sqrt(dx*dx + dy*dy);
  const clamped = Math.min(dist, jR);
  const ang = Math.atan2(dy, dx);
  const cx = Math.cos(ang)*clamped, cy = Math.sin(ang)*clamped;
  placeKnob(cx, cy);
  const nx = cx/jR, ny = cy/jR;
  const fwd  = -ny * 100;
  const turn =  nx * 100;
  sendDrive(fwd + turn, fwd - turn);
}

function onJoyDown(e) {
  e.preventDefault();
  const rect = jzone.getBoundingClientRect();
  jCX = rect.left + rect.width/2;
  jCY = rect.top  + rect.height/2;
  jR  = Math.max(20, rect.width/2 - 8);
  jActive = true;
  if (e.pointerId !== undefined) {
    activeJoyPtr = e.pointerId;
    try { jzone.setPointerCapture(e.pointerId); } catch(_){}
  }
  const t = e.touches ? e.touches[0] : e;
  joystickMove(t.clientX, t.clientY);
}

function onJoyMove(e) {
  if (!jActive) return;
  if (activeJoyPtr !== null && e.pointerId !== undefined && e.pointerId !== activeJoyPtr) return;
  e.preventDefault();
  const t = e.touches ? e.touches[0] : e;
  joystickMove(t.clientX, t.clientY);
}

function onJoyUp(e) {
  if (!jActive) return;
  if (activeJoyPtr !== null && e && e.pointerId !== undefined && e.pointerId !== activeJoyPtr) return;
  if (e && e.preventDefault) e.preventDefault();
  if (activeJoyPtr !== null) {
    try { jzone.releasePointerCapture(activeJoyPtr); } catch(_){}
  }
  activeJoyPtr = null;
  jActive = false;
  _lastL = null; _lastR = null;
  resetJoystick();
  POST('/api/stop', {seq: ++_driveSeq, sid:_driveSid});
}

if (window.PointerEvent) {
  jzone.addEventListener('pointerdown',        onJoyDown, {passive:false});
  jzone.addEventListener('pointermove',        onJoyMove, {passive:false});
  jzone.addEventListener('pointerup',          onJoyUp,   {passive:false});
  jzone.addEventListener('pointercancel',      onJoyUp,   {passive:false});
  jzone.addEventListener('lostpointercapture', onJoyUp,   {passive:false});
} else {
  jzone.addEventListener('touchstart',  onJoyDown, {passive:false});
  jzone.addEventListener('touchmove',   onJoyMove, {passive:false});
  jzone.addEventListener('touchend',    onJoyUp,   {passive:false});
  jzone.addEventListener('touchcancel', onJoyUp,   {passive:false});
}
window.addEventListener('resize', () => { joystickInit(); renderRadar(); });
setTimeout(joystickInit, 200);

// ════════════════════════════════════════════════════════════
//  Keyboard drive (desktop WASD + Arrows + Space + Q/E)
// ════════════════════════════════════════════════════════════
const _driveKeys = new Set(['w','a','s','d','arrowup','arrowdown','arrowleft','arrowright']);
const _held = new Set();
let _kbTimer = null;

function _updateKeyCaps() {
  const mapCap = {w:'k-w', a:'k-a', s:'k-s', d:'k-d', arrowup:'k-w', arrowleft:'k-a', arrowdown:'k-s', arrowright:'k-d', q:'k-q', e:'k-e'};
  ['k-w','k-a','k-s','k-d','k-q','k-e'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.classList.remove('lit');
  });
  _held.forEach(k => {
    const el = document.getElementById(mapCap[k]);
    if (el) el.classList.add('lit');
  });
}

function _kbTick() {
  let hasDrive = false;
  for (const k of _held) if (_driveKeys.has(k)) { hasDrive = true; break; }
  if (!hasDrive) return;
  let fwd=0, turn=0;
  if (_held.has('w')||_held.has('arrowup'))    fwd  =  100;
  if (_held.has('s')||_held.has('arrowdown'))  fwd  = -100;
  if (_held.has('a')||_held.has('arrowleft'))  turn = -60;
  if (_held.has('d')||_held.has('arrowright')) turn =  60;
  sendDrive(fwd+turn, fwd-turn);
}

document.addEventListener('keydown', e => {
  const tag = (e.target && e.target.tagName || '').toLowerCase();
  if (['input','textarea','select'].includes(tag) || (e.target && e.target.isContentEditable)) return;
  const k = e.key.toLowerCase();
  if (_driveKeys.has(k)) {
    e.preventDefault();
    if (!_held.has(k)) {
      _held.add(k);
      _updateKeyCaps();
      _kbTick();
      if (!_kbTimer) _kbTimer = setInterval(_kbTick, 80);
    }
  }
  if (k===' ') { e.preventDefault(); stopMotors(); }
  if (k==='q' && !_held.has('q')) { _held.add('q'); _updateKeyCaps(); netCmd('expand'); }
  if (k==='e' && !_held.has('e')) { _held.add('e'); _updateKeyCaps(); netCmd('contract'); }
});

document.addEventListener('keyup', e => {
  const k = e.key.toLowerCase();
  if (!_held.has(k)) return;
  _held.delete(k);
  _updateKeyCaps();
  if (k === 'q' || k === 'e') {
    if (!_held.has('q') && !_held.has('e')) netCmd('stop');
    return;
  }
  let anyDrive = false;
  for (const key of _held) if (_driveKeys.has(key)) { anyDrive = true; break; }
  if (!anyDrive) {
    clearInterval(_kbTimer); _kbTimer = null;
    stopMotors();
  }
});

function emergencyReleaseAll() {
  if (jActive) onJoyUp();
  if (_held.size) {
    const hadNet = _held.has('q') || _held.has('e');
    _held.clear();
    _updateKeyCaps();
    if (_kbTimer) { clearInterval(_kbTimer); _kbTimer = null; }
    stopMotors();
    if (hadNet) netCmd('stop');
  }
}
window.addEventListener('blur', emergencyReleaseAll);
document.addEventListener('visibilitychange', () => { if (document.hidden) emergencyReleaseAll(); });

// ════════════════════════════════════════════════════════════
//  Net winch
// ════════════════════════════════════════════════════════════
async function netCmd(cmd) {
  await POST('/api/net', {cmd});
  if (cmd !== 'stop') log('Net -> ' + cmd.toUpperCase(), '#F59E0B');
}

// ════════════════════════════════════════════════════════════
//  Camera + YOLO overlay
// ════════════════════════════════════════════════════════════
let flashOn = false, yoloOn = false, yoloTimer = null;
const camEl     = document.getElementById('cam');
const camErr    = document.getElementById('cam-err');
const camCanvas = document.getElementById('cam-yolo');

camEl.onerror = () => { camErr.classList.add('show'); };
camEl.onload  = () => { camErr.classList.remove('show'); };

function retryCam() {
  camErr.classList.remove('show');
  camEl.src = '/camera/stream?' + Date.now();
}

async function toggleFlash() {
  const nextState = !flashOn;
  const r = await POST('/api/flash', {state: nextState ? 'on' : 'off'});
  if (r.ok) {
    flashOn = nextState;
    document.getElementById('flash-btn').classList.toggle('on', flashOn);
    log('Flash ' + (flashOn ? 'ON ⚡' : 'OFF'), '#F59E0B');
  } else {
    log('Flash not supported or camera offline (ESP32-CAM only)', '#F59E0B');
  }
}

async function captureSnapshot() {
  const r = await POST('/api/camera/capture');
  if (r.ok) log(`📸 Snapshot saved: ${r.filename}`, '#00E5A0');
  else log('Snapshot failed: ' + (r.error || 'camera offline'), '#EF4444');
}

function toggleYolo() {
  yoloOn = !yoloOn;
  const btn = document.getElementById('yolo-btn');
  btn.classList.toggle('yolo-on', yoloOn);
  if (yoloOn) {
    document.getElementById('yolo-stat').textContent = 'YOLO: active';
    pollYolo();
    yoloTimer = setInterval(pollYolo, 850);
  } else {
    clearInterval(yoloTimer); yoloTimer = null;
    document.getElementById('yolo-stat').textContent = 'YOLO: standby';
    document.getElementById('yolo-dets').textContent = 'Detections: none';
    const ctx = camCanvas.getContext('2d');
    ctx.clearRect(0, 0, camCanvas.width, camCanvas.height);
  }
}

async function pollYolo() {
  if (!yoloOn) return;
  const r = await GET('/api/camera/detect');
  const ctx = camCanvas.getContext('2d');
  camCanvas.width = camEl.clientWidth || 640;
  camCanvas.height = camEl.clientHeight || 360;
  ctx.clearRect(0, 0, camCanvas.width, camCanvas.height);
  if (!r.available) {
    document.getElementById('yolo-stat').textContent = 'YOLO: unavailable';
    document.getElementById('yolo-dets').textContent = r.note || r.error || 'Detector offline';
    return;
  }
  const dets = r.detections || [];
  document.getElementById('yolo-stat').textContent = `YOLO: ${r.ms_elapsed ?? '--'}ms`;
  if (!dets.length) {
    document.getElementById('yolo-dets').textContent = 'Detections: clear water';
    return;
  }
  const fw = r.frame_width || camCanvas.width;
  const fh = r.frame_height || camCanvas.height;
  const sx = camCanvas.width / fw, sy = camCanvas.height / fh;
  ctx.lineWidth = 2;
  ctx.font = 'bold 11px Segoe UI, sans-serif';
  const labels = [];
  dets.forEach(d => {
    const [x1, y1, x2, y2] = d.bbox || [0,0,0,0];
    const rx = x1 * sx, ry = y1 * sy, rw = (x2 - x1) * sx, rh = (y2 - y1) * sy;
    ctx.strokeStyle = '#2CE0FF';
    ctx.strokeRect(rx, ry, rw, rh);
    const txt = `${d.class_name} ${Math.round((d.confidence||0)*100)}%`;
    labels.push(txt);
    const tw = ctx.measureText(txt).width + 8;
    ctx.fillStyle = 'rgba(0,82,180,.86)';
    ctx.fillRect(rx, Math.max(0, ry - 18), tw, 17);
    ctx.fillStyle = '#EAF4FF';
    ctx.fillText(txt, rx + 4, Math.max(12, ry - 5));
  });
  document.getElementById('yolo-dets').textContent = 'Detections: ' + labels.slice(0, 5).join(', ');
}

// ════════════════════════════════════════════════════════════
//  Failsafe, Idle Countdown, Home, RTH & Useful Commands
// ════════════════════════════════════════════════════════════
function resetLocalIdleEstimate() {
  if (live.idleRthS > 0) live.idleRemS = live.idleRthS;
  renderIdleCountdown();
}

function renderIdleCountdown() {
  const rthS = live.idleRthS;
  const remS = live.idleRemS;
  const off = !rthS || rthS <= 0;
  const txt = off ? 'OFF' : fmtClock(remS);
  const pct = off ? 100 : Math.max(0, Math.min(100, (remS / rthS) * 100));

  const pill = document.getElementById('hdr-idle-pill');
  const hval = document.getElementById('hdr-idle-val');
  if (hval) hval.textContent = txt;
  if (pill) {
    pill.className = 'hud-pill' + (off ? ' off' : (remS <= 20 ? ' danger' : remS <= 60 ? ' warn' : ''));
  }

  const lTime = document.getElementById('live-idle-time');
  const lBar  = document.getElementById('live-idle-bar');
  const fBig  = document.getElementById('fs-idle-big');
  const fBar  = document.getElementById('fs-idle-bar');
  const fCfg  = document.getElementById('fs-idle-cfg-lbl');
  if (lTime) lTime.textContent = txt;
  if (fBig)  fBig.textContent  = txt;
  if (fCfg)  fCfg.textContent  = off ? 'Disabled' : `Timeout: ${Math.round(rthS/60)} min (${rthS}s)`;
  const barCls = 'meter-fill' + (!off && remS <= 20 ? ' danger' : !off && remS <= 60 ? ' warn' : '');
  if (lBar) { lBar.style.width = pct + '%'; lBar.className = barCls; }
  if (fBar) { fBar.style.width = pct + '%'; fBar.className = barCls; }

  document.querySelectorAll('#idle-rth-segs .seg-btn').forEach(b => {
    b.classList.toggle('active', Number(b.dataset.sec) === Number(rthS));
  });
}

setInterval(() => {
  if (live.idleRthS > 0 && live.idleRemS > 0) {
    live.idleRemS = Math.max(0, live.idleRemS - 1);
    renderIdleCountdown();
  }
}, 1000);

function applyMotorState(m) {
  if (!m || typeof m !== 'object') return;
  if (m.link !== undefined) {
    const lv = String(m.link || '--').toUpperCase();
    const hp = document.getElementById('hdr-link-val');
    if (hp) hp.textContent = lv;
    const sl = document.getElementById('s-link-lbl');
    if (sl) sl.textContent = lv + (m.link_ok === false ? ' (waiting for boat)' : '');
  }
  if (m.idle_rth_s !== undefined) live.idleRthS = Number(m.idle_rth_s);
  if (m.idle_rem_s !== undefined) live.idleRemS = Number(m.idle_rem_s);
  if (m.rth_active !== undefined) live.rthActive = !!m.rth_active;
  if (m.patrol_active !== undefined) live.patrolActive = !!m.patrol_active;
  if (m.patrol_index !== undefined)  live.patrolIdx = Number(m.patrol_index);
  if (m.patrol_total !== undefined)  live.patrolTotal = Number(m.patrol_total);
  if (m.loiter_active !== undefined) live.loiterActive = !!m.loiter_active;
  if (m.extra_mode !== undefined)    live.extraMode = m.extra_mode || 'none';
  if (m.hold_heading !== undefined)  live.holdHeading = m.hold_heading;
  if (m.orbit_active !== undefined)  live.orbitActive = !!m.orbit_active;
  else if (m.extra_mode !== undefined) live.orbitActive = (m.extra_mode === 'orbit');
  if (m.orbit_lat != null)           live.orbitLat = Number(m.orbit_lat);
  if (m.orbit_lon != null)           live.orbitLon = Number(m.orbit_lon);
  if (m.orbit_radius != null)        live.orbitRadius = Number(m.orbit_radius);
  if (m.link_rem_s !== undefined)    live.linkRemS = Number(m.link_rem_s);
  if (m.estop_latched !== undefined) live.estopLatched = !!m.estop_latched;
  if (m.home_set !== undefined)      live.homeSet = !!m.home_set;
  if (m.home_lat != null)            live.homeLat = Number(m.home_lat);
  if (m.home_lon != null)            live.homeLon = Number(m.home_lon);
  if (m.failsafe_reason !== undefined) live.failsafeReason = m.failsafe_reason || 'none';
  if (m.geofence && typeof m.geofence === 'object') live.geofence = m.geofence;
  else if (m.geofence_active !== undefined) live.geofence.active = !!m.geofence_active;

  if (m.trim !== undefined) {
    const sl = document.getElementById('trim-slider');
    const lbl = document.getElementById('trim-val-lbl');
    if (sl && document.activeElement !== sl) sl.value = m.trim;
    if (lbl) lbl.textContent = (m.trim > 0 ? '+' : '') + m.trim;
  }
  if (m.auto_home !== undefined)   document.getElementById('fs-auto-home').checked = !!m.auto_home;
  if (m.mission_rth !== undefined) document.getElementById('fs-mission-rth').checked = !!m.mission_rth;
  if (m.geofence_rth !== undefined) document.getElementById('fs-gf-rth').checked = !!m.geofence_rth;
  if (m.link_rth_s !== undefined)  document.getElementById('fs-link-s').value = m.link_rth_s;
  if (m.cruise_speed !== undefined) document.getElementById('fs-cruise-spd').value = m.cruise_speed;

  // Patrol progress bar
  const pBar = document.getElementById('patrol-bar');
  const pLbl = document.getElementById('patrol-live-stat');
  if (live.patrolActive && live.patrolTotal > 0) {
    const pct = Math.round((Math.min(live.patrolIdx, live.patrolTotal) / live.patrolTotal) * 100);
    if (pBar) pBar.style.width = pct + '%';
    if (pLbl) pLbl.textContent = `Patrol: WP ${Math.min(live.patrolIdx + 1, live.patrolTotal)}/${live.patrolTotal} (${pct}%)`;
  } else {
    if (pBar) pBar.style.width = '0%';
    if (pLbl) pLbl.textContent = 'Patrol: Idle';
  }

  // Extra mode label
  const exLbl = document.getElementById('extra-mode-lbl');
  if (exLbl) {
    if (live.extraMode && live.extraMode !== 'none') {
      const hdgTxt = live.holdHeading != null ? ` (${Math.round(live.holdHeading)}°)` : '';
      exLbl.textContent = `Active: ${live.extraMode.toUpperCase()}${hdgTxt}`;
      exLbl.style.color = '#00E5A0';
    } else {
      exLbl.textContent = 'Mode: Normal';
      exLbl.style.color = '#6C92B8';
    }
  }

  // Failsafe banner
  const banner = document.getElementById('fs-banner');
  const bTxt = document.getElementById('fs-banner-txt');
  const rBadge = document.getElementById('fs-reason-badge');
  const activeReason = live.failsafeReason && live.failsafeReason !== 'none' ? live.failsafeReason : '';
  if (live.rthActive || activeReason) {
    banner.classList.add('show');
    bTxt.textContent = activeReason
      ? `FAILSAFE TRIGGERED (${activeReason.toUpperCase()}) — ${live.rthActive ? 'Auto-Returning to Home' : 'Check Boat'}`
      : 'RETURN TO HOME ACTIVE';
    if (rBadge) { rBadge.textContent = 'Triggered: ' + (activeReason || 'RTH'); rBadge.style.color = '#EF4444'; }
  } else {
    banner.classList.remove('show');
    if (rBadge) { rBadge.textContent = 'Status: Nominal'; rBadge.style.color = '#00E5A0'; }
  }

  // Home & Geofence labels
  const hLbl = document.getElementById('home-coords-lbl');
  if (hLbl) {
    hLbl.textContent = live.homeSet
      ? `Home: ${live.homeLat.toFixed(6)}, ${live.homeLon.toFixed(6)}`
      : 'Home: Not Set';
  }
  const gfLbl = document.getElementById('gf-stat-lbl');
  if (gfLbl) {
    gfLbl.textContent = live.geofence?.active
      ? `ARMED (${live.geofence.radius_m || 50}m · ${live.geofence.inside === false ? 'BREACH!' : 'Inside'})`
      : 'Geofence: OFF';
    gfLbl.style.color = live.geofence?.active
      ? (live.geofence.inside === false ? '#EF4444' : '#00E5A0')
      : '#6C92B8';
  }

  updateHomeAndFenceOverlays();
  applyModeUI(currentMode);
  renderIdleCountdown();
  renderRadar();
}

async function loadFailsafeState() {
  const r = await GET('/api/failsafe');
  if (r.supported === false) {
    log('Failsafe API not supported on connected motor_server (using defaults)', '#F59E0B');
  }
  applyMotorState(r);
}

async function pingIdleFailsafe() {
  const r = await POST('/api/failsafe/ping');
  if (r.ok) {
    applyMotorState(r);
    resetLocalIdleEstimate();
    log('👋 Idle timer reset (I\'m Here)', '#00E5A0');
  } else {
    log('Idle ping: ' + (r.error || 'motor_server offline/legacy'), '#F59E0B');
  }
}

async function setIdleTimeout(sec) {
  live.idleRthS = sec;
  live.idleRemS = sec;
  renderIdleCountdown();
  const r = await POST('/api/failsafe', {idle_rth_s: sec});
  if (r.ok) {
    applyMotorState(r);
    log(`Idle Auto-RTH set -> ${sec === 0 ? 'OFF' : (sec/60)+' min'}`, '#2CE0FF');
  } else {
    log('Idle timeout update: ' + (r.error || 'not supported'), '#F59E0B');
  }
}

async function pushFailsafePolicy() {
  const body = {
    idle_rth_s:   live.idleRthS,
    link_rth_s:   Number(document.getElementById('fs-link-s').value || 60),
    cruise_speed: Number(document.getElementById('fs-cruise-spd').value || 35),
    auto_home:    document.getElementById('fs-auto-home').checked,
    mission_rth:  document.getElementById('fs-mission-rth').checked,
    geofence_rth: document.getElementById('fs-gf-rth').checked,
  };
  const r = await POST('/api/failsafe', body);
  if (r.ok) {
    applyMotorState(r);
    log('Failsafe policy updated ✓', '#00E5A0');
  } else {
    log('Failsafe policy: ' + (r.error || 'not supported'), '#F59E0B');
  }
}

async function setHomeHere() {
  const r = await POST('/api/home/set', live.fix ? {lat: live.lat, lon: live.lon} : {});
  if (r.ok) {
    live.homeSet = true; live.homeLat = Number(r.lat); live.homeLon = Number(r.lon);
    applyMotorState({});
    log(`🏠 Home set -> ${live.homeLat.toFixed(6)}, ${live.homeLon.toFixed(6)}`, '#00E5A0');
  } else {
    log('Set Home failed: ' + (r.error || ''), '#EF4444');
  }
}
async function refreshHome() {
  const r = await GET('/api/home/get');
  if (r.set) { live.homeSet = true; live.homeLat = Number(r.lat); live.homeLon = Number(r.lon); applyMotorState({}); }
}
async function triggerRTH() {
  const r = await POST('/api/rth');
  if (r.ok) { live.rthActive = true; applyMotorState({}); log('🏠 Return-to-Home triggered!', '#F59E0B'); }
  else log('RTH failed: ' + (r.error || ''), '#EF4444');
}
async function cancelRTH() {
  const r = await POST('/api/rth/cancel');
  live.rthActive = false; live.failsafeReason = 'none';
  applyMotorState({});
  log(r.ok ? 'RTH cancelled' : 'RTH cancel: ' + (r.error||''), '#2CE0FF');
}

// Trim, Heading Hold, Cruise, Orbit, Loiter, Geofence
let _trimTimer = null;
function onTrimInput(val) {
  document.getElementById('trim-val-lbl').textContent = (val > 0 ? '+' : '') + val;
  clearTimeout(_trimTimer);
  _trimTimer = setTimeout(() => applyTrim(val), 180);
}
async function applyTrim(val) {
  clearTimeout(_trimTimer);
  const v = Math.max(-20, Math.min(20, parseInt(val, 10) || 0));
  document.getElementById('trim-val-lbl').textContent = (v > 0 ? '+' : '') + v;
  const r = await POST('/api/trim', {val: v});
  if (r.ok) log(`Steering Trim -> ${v}`, '#2CE0FF');
  else log('Trim: ' + (r.error || 'not supported'), '#F59E0B');
}
function setTrimZero() {
  document.getElementById('trim-slider').value = 0;
  applyTrim(0);
}

async function engageHeadingHold() {
  const rawDeg = document.getElementById('hdg-target-in').value.trim();
  const spd = Number(document.getElementById('cruise-spd-in').value || 35);
  const body = rawDeg === '' ? {speed: spd} : {deg: Number(rawDeg), speed: spd};
  const r = await POST('/api/heading_hold', body);
  if (r.ok) {
    live.extraMode = 'hdg_hold';
    live.orbitActive = false;
    live.holdHeading = r.hold_heading ?? r.target_heading ?? (rawDeg === '' ? live.heading : Number(rawDeg));
    applyMotorState({});
    log(`🧭 Heading Hold engaged (${Math.round(live.holdHeading||0)}° @ ${spd}%)`, '#00E5A0');
  } else {
    log('Heading Hold: ' + (r.error || 'not supported'), '#F59E0B');
  }
}

async function engageCruise() {
  const spd = Number(document.getElementById('cruise-spd-in').value || 35);
  const r = await POST('/api/cruise', {speed: spd});
  if (r.ok) {
    live.extraMode = 'cruise';
    live.orbitActive = false;
    live.holdHeading = r.hold_heading ?? r.target_heading ?? live.heading;
    applyMotorState({});
    log(`🚢 Straight Cruise locked @ ${spd}%`, '#00E5A0');
  } else {
    log('Cruise: ' + (r.error || 'not supported'), '#F59E0B');
  }
}

async function engageOrbitHere() {
  const rad = Number(document.getElementById('orbit-radius-in')?.value || 10);
  const spd = Number(document.getElementById('orbit-spd-in')?.value || 35);
  const body = live.fix ? {lat: live.lat, lon: live.lon, radius: rad, speed: spd} : {radius: rad, speed: spd};
  const r = await POST('/api/orbit', body);
  if (r.ok) {
    live.extraMode = 'orbit';
    live.orbitActive = true;
    live.orbitLat = r.lat ?? body.lat ?? (live.homeSet ? live.homeLat : null);
    live.orbitLon = r.lon ?? body.lon ?? (live.homeSet ? live.homeLon : null);
    live.orbitRadius = r.radius ?? rad;
    applyMotorState({});
    log(`🌀 Orbit engaged (r=${live.orbitRadius}m @ ${spd}%)`, '#00E5A0');
  } else {
    log('Orbit: ' + (r.error || 'not supported'), '#F59E0B');
  }
}

async function engageOrbitHome() {
  if (!live.homeSet) { log('Home not set yet', '#EF4444'); return; }
  const rad = Number(document.getElementById('orbit-radius-in')?.value || 10);
  const spd = Number(document.getElementById('orbit-spd-in')?.value || 35);
  const r = await POST('/api/orbit', {lat: live.homeLat, lon: live.homeLon, radius: rad, speed: spd});
  if (r.ok) {
    live.extraMode = 'orbit';
    live.orbitActive = true;
    live.orbitLat = r.lat ?? live.homeLat;
    live.orbitLon = r.lon ?? live.homeLon;
    live.orbitRadius = r.radius ?? rad;
    applyMotorState({});
    log(`🌀 Orbiting Home (r=${live.orbitRadius}m)`, '#00E5A0');
  } else {
    log('Orbit Home: ' + (r.error || 'not supported'), '#F59E0B');
  }
}

async function engageLoiterHere() {
  const r = await POST('/api/loiter', {});
  if (r.ok) { live.loiterActive = true; applyMotorState({}); log('⚓ Virtual Anchor engaged', '#00E5A0'); }
  else log('Loiter: ' + (r.error || 'failed'), '#F59E0B');
}

async function armGeofence() {
  const rad = Number(document.getElementById('gf-radius').value || 60);
  const ctr = document.getElementById('gf-center').value;
  let body = {radius: rad};
  if (ctr === 'home' && live.homeSet) { body.lat = live.homeLat; body.lon = live.homeLon; }
  else if (live.fix) { body.lat = live.lat; body.lon = live.lon; }
  const r = await POST('/api/geofence/set', body);
  if (r.ok) {
    live.geofence = {
      active:true,
      inside:true,
      center_lat: r.center_lat ?? r.lat ?? body.lat ?? 0,
      center_lon: r.center_lon ?? r.lon ?? body.lon ?? 0,
      radius_m:   r.radius_m ?? r.radius ?? rad,
    };
    applyMotorState({});
    log(`🛡️ Geofence armed (r=${live.geofence.radius_m}m)`, '#00E5A0');
  } else {
    log('Geofence arm failed: ' + (r.error || ''), '#EF4444');
  }
}

async function disarmGeofence() {
  const r = await POST('/api/geofence/off');
  live.geofence.active = false;
  applyMotorState({});
  log(r.ok ? '🔓 Geofence disarmed' : 'Geofence disarm: ' + (r.error||''), r.ok ? '#2CE0FF' : '#F59E0B');
}

// ════════════════════════════════════════════════════════════
//  Compass Cal & Bow Align Modal
// ════════════════════════════════════════════════════════════
let _calPollTimer = null;
function openCalModal() {
  document.getElementById('cal-modal').classList.add('open');
  calCmd('status');
  clearInterval(_calPollTimer);
  _calPollTimer = setInterval(() => calCmd('status', true), 1500);
}
function closeCalModal() {
  document.getElementById('cal-modal').classList.remove('open');
  clearInterval(_calPollTimer); _calPollTimer = null;
}
async function calCmd(cmd, silent) {
  const r = await GET('/api/compass/calibrate?cmd=' + encodeURIComponent(cmd));
  if (r.heading_deg != null) document.getElementById('cal-hdg').textContent = Math.round(r.heading_deg) + '°';
  if (r.new_heading_deg != null) document.getElementById('cal-hdg').textContent = Math.round(r.new_heading_deg) + '°';
  if (r.heading_cardinal || r.new_heading_cardinal) {
    document.getElementById('cal-card').textContent = r.heading_cardinal || r.new_heading_cardinal;
  }
  if (r.samples != null) document.getElementById('cal-samp').textContent = r.samples;
  if (!silent) {
    document.getElementById('cal-result').textContent = JSON.stringify(r, null, 2);
    log(`🧭 Compass ${cmd}: ${r.status || (r.ok?'ok':'err')}`, '#2CE0FF');
  }
}
async function calAlign() {
  const tgt = Number(document.getElementById('cal-align-deg').value || 0);
  const r = await GET(`/api/compass/calibrate?cmd=align&target=${encodeURIComponent(tgt)}`);
  document.getElementById('cal-result').textContent = JSON.stringify(r, null, 2);
  if (r.new_heading_deg != null) document.getElementById('cal-hdg').textContent = Math.round(r.new_heading_deg) + '°';
  log(`🎯 Bow aligned to ${tgt}°`, (r.status === 'ok' || r.ok === true) ? '#00E5A0' : '#EF4444');
}
async function calDeclination() {
  const deg = Number(document.getElementById('cal-dec-deg').value || 0);
  const r = await GET(`/api/compass/calibrate?cmd=declination&deg=${encodeURIComponent(deg)}`);
  document.getElementById('cal-result').textContent = JSON.stringify(r, null, 2);
  log(`🌐 Declination set to ${deg}°`, '#2CE0FF');
}

// ════════════════════════════════════════════════════════════
//  Board Status & Telemetry
// ════════════════════════════════════════════════════════════
function applyStatus(s) {
  for (const [key, sbKey] of [
    ['motor','motor'],['net','net'],['gps','gps'],['camera','cam']
  ]) {
    const on   = s[key]?.online;
    const data = s[key]?.data || {};
    const cls  = on ? 'on' : 'off';
    const dot  = document.getElementById('dot-' + key);
    const sbd  = document.getElementById('sb-'  + sbKey);
    if (dot) dot.className = 'dot ' + cls;
    if (sbd) sbd.className = 'sb-d ' + cls;
    const ipEl = document.getElementById('ip-' + key);
    if (ipEl) {
      if (data.ip) ipEl.textContent = data.ip;
      else if (!on) ipEl.textContent = 'offline';
      else if (!ipEl.textContent || ipEl.textContent === '--' || ipEl.textContent === 'offline') ipEl.textContent = 'online';
    }
    const exEl = document.getElementById('ex-' + key);
    if (exEl && on) {
      const parts = [];
      if (data.left  !== undefined) parts.push(`L:${data.left} R:${data.right}`);
      if (data.idle_rem_s !== undefined) parts.push(`idle:${fmtClock(data.idle_rem_s)}`);
      if (data.state !== undefined) parts.push(`state:${data.state}`);
      if (data.fix   !== undefined) parts.push(`fix:${data.fix} sats:${data.sats}`);
      if (data.frames_served !== undefined) parts.push(`frames:${data.frames_served}`);
      if (data.frames_captured !== undefined) parts.push(`frames:${data.frames_captured}`);
      exEl.textContent = parts.join(' · ');
    }
  }
  if (s.motor?.online && s.motor.data && Object.keys(s.motor.data).length) {
    applyMotorState({...s.motor.data, geofence: s.geofence || live.geofence});
  }
}

async function refreshStatus() {
  const r = await GET('/api/status');
  applyStatus(r);
  const raw = document.getElementById('board-raw');
  if (raw) raw.textContent = JSON.stringify(r, null, 2);
}

async function switchRadioLink(mode, localOnly) {
  const label = mode === 'lora' ? 'LoRa' : 'ESP-NOW';
  const msgEl = document.getElementById('s-link-msg');
  if (msgEl) msgEl.textContent = localOnly ? `Switching Shore Remote to ${label}...` : `Commanding Boat & Shore Remote -> ${label}...`;
  try {
    const r = await GET(`/api/link?mode=${encodeURIComponent(mode)}&local_only=${localOnly ? 1 : 0}`);
    if (r && r.ok) {
      if (msgEl) msgEl.textContent = r.status === 'switched_local'
        ? `Shore Remote switched to ${label}.`
        : (r.status === 'already_active' ? `Already on ${label}.` : `Command sent to Boat -> ${label} (waiting ACK)...`);
      setTimeout(refreshStatus, localOnly ? 700 : 1800);
    } else {
      if (msgEl) msgEl.textContent = `Switch failed: ${(r && r.error) || 'check Shore Remote connection'}`;
    }
  } catch (e) {
    if (msgEl) msgEl.textContent = `Switch error: ${e}`;
  }
}

async function refreshTelemetry() {
  const r = await GET('/api/telemetry');
  const box = document.getElementById('tele-raw');
  if (box) box.textContent = JSON.stringify(r, null, 2);
}

// ════════════════════════════════════════════════════════════
//  GPS, Dual Map (Leaflet) & Offline Vector Radar
// ════════════════════════════════════════════════════════════
let map = null, mapMarker = null, homeMarker = null, pathLine = null;
let wpLine = null, wpLayer = null, gfCircle = null, orbitCircle = null;
let canvasMode = 'map', tapToAddWP = true;
let radarRangeM = 60, radarOrigin = {lat: 12.9716, lon: 77.5946};
let missionWPs = [], selectedWpIdx = -1, dragWpIdx = -1;

function setCanvasMode(m) {
  canvasMode = m;
  const mapEl = document.getElementById('map');
  const radEl = document.getElementById('radar-wrap');
  const bMap = document.getElementById('view-map-btn');
  const bRad = document.getElementById('view-radar-btn');
  if (m === 'radar') {
    mapEl.classList.add('hide'); radEl.classList.add('show');
    bRad.className = 'btn btn-sm btn-p'; bMap.className = 'btn btn-sm';
    renderRadar();
  } else {
    radEl.classList.remove('show'); mapEl.classList.remove('hide');
    bMap.className = 'btn btn-sm btn-p'; bRad.className = 'btn btn-sm';
    if (map) setTimeout(() => map.invalidateSize(), 80);
  }
}

function toggleTapAddWP() {
  tapToAddWP = !tapToAddWP;
  const btn = document.getElementById('tap-wp-btn');
  btn.textContent = tapToAddWP ? '➕ Tap WP: ON' : '➕ Tap WP: OFF';
  btn.className = 'btn btn-sm ' + (tapToAddWP ? 'btn-s' : '');
}

function setRadarRange(val) {
  radarRangeM = Math.max(15, Number(val) || 60);
  document.getElementById('radar-hud-left').textContent = `RADAR ${radarRangeM}m`;
  renderRadar();
}

function initMap() {
  if (typeof L === 'undefined') {
    setCanvasMode('radar');
    return;
  }
  if (mapInited) { setTimeout(() => map && map.invalidateSize(), 100); return; }
  mapInited = true;
  map = L.map('map', {zoomControl:true}).setView([radarOrigin.lat, radarOrigin.lon], 16);
  const sat = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', {
    attribution:'Esri Satellite', maxZoom:20
  });
  const osm = L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
    attribution:'© OpenStreetMap', maxZoom:19
  });
  sat.addTo(map);
  L.control.layers({'Satellite': sat, 'Street': osm}, null, {position:'topright'}).addTo(map);

  mapMarker = L.circleMarker([0,0], {
    radius:9, color:'#14C8F7', fillColor:'#2CE0FF', fillOpacity:.95, weight:2
  }).addTo(map);
  pathLine = L.polyline([], {color:'#007AD9', weight:2.5, dashArray:'4 6', opacity:.65}).addTo(map);
  wpLine   = L.polyline([], {color:'#2CE0FF', weight:2.5, dashArray:'6 8', opacity:.75}).addTo(map);
  wpLayer  = L.layerGroup().addTo(map);

  map.on('click', ev => {
    if (!tapToAddWP) return;
    addWaypoint(ev.latlng.lat, ev.latlng.lng);
  });
  setTimeout(() => { map.invalidateSize(); renderMission(); }, 200);
}

function centerMapOnBoat() {
  const tgt = live.fix ? [live.lat, live.lon] : (live.homeSet ? [live.homeLat, live.homeLon] : null);
  if (tgt && map) map.setView(tgt, Math.max(map.getZoom(), 18));
  renderRadar();
}

function updateHomeAndFenceOverlays() {
  if (map && typeof L !== 'undefined') {
    if (live.homeSet) {
      if (!homeMarker) {
        homeMarker = L.circleMarker([live.homeLat, live.homeLon], {
          radius:8, color:'#00E5A0', fillColor:'#059669', fillOpacity:.9, weight:2
        }).bindTooltip('HOME').addTo(map);
      } else {
        homeMarker.setLatLng([live.homeLat, live.homeLon]);
      }
    }
    if (live.geofence?.active && live.geofence.center_lat) {
      if (!gfCircle) {
        gfCircle = L.circle([live.geofence.center_lat, live.geofence.center_lon], {
          radius: live.geofence.radius_m || 50, color:'#F59E0B', fillColor:'#F59E0B', fillOpacity:0.06, weight:2, dashArray:'6 4'
        }).addTo(map);
      } else {
        gfCircle.setLatLng([live.geofence.center_lat, live.geofence.center_lon]);
        gfCircle.setRadius(live.geofence.radius_m || 50);
      }
    } else if (gfCircle) {
      map.removeLayer(gfCircle); gfCircle = null;
    }
    if (live.orbitActive && live.orbitLat != null && live.orbitLon != null) {
      if (!orbitCircle) {
        orbitCircle = L.circle([live.orbitLat, live.orbitLon], {
          radius: live.orbitRadius || 10, color:'#2CE0FF', fillColor:'#14C8F7', fillOpacity:0.08, weight:2, dashArray:'4 4'
        }).addTo(map);
      } else {
        orbitCircle.setLatLng([live.orbitLat, live.orbitLon]);
        orbitCircle.setRadius(live.orbitRadius || 10);
      }
    } else if (orbitCircle) {
      map.removeLayer(orbitCircle); orbitCircle = null;
    }
  }
}

function applyGPS(d) {
  const fix = !!d.fix;
  const lat = Number(d.smooth_lat ?? d.lat ?? 0);
  const lon = Number(d.smooth_lon ?? d.lon ?? 0);
  const hdg = Number(d.fused_heading_deg ?? d.heading_deg ?? d.gps_course_deg ?? 0);

  live.fix = fix && (lat !== 0 || lon !== 0);
  if (live.fix) {
    live.lat = lat; live.lon = lon;
    radarOrigin = {lat, lon};
    live.trail.push([lat, lon]);
    if (live.trail.length > 250) live.trail.shift();
  } else if (live.homeSet) {
    radarOrigin = {lat: live.homeLat, lon: live.homeLon};
  }
  live.heading = hdg;
  live.sats = d.sats ?? 0;
  live.speedKmph = d.speed_kmph != null ? Number(d.speed_kmph) : 0;

  document.getElementById('gfix').textContent  = fix ? '✓ YES' : '✗ NO';
  document.getElementById('gfix').style.color  = fix ? '#00E5A0' : '#EF4444';
  document.getElementById('gsats').textContent = d.sats ?? '--';
  document.getElementById('gspd').textContent  = d.speed_kmph != null ? Number(d.speed_kmph).toFixed(1) : '--';
  document.getElementById('glat').textContent  = d.lat != null ? Number(d.lat).toFixed(6) : '--';
  document.getElementById('glon').textContent  = d.lon != null ? Number(d.lon).toFixed(6) : '--';

  document.getElementById('hdr-hdg').textContent   = `${Math.round(hdg)}°`;
  document.getElementById('live-sats').textContent = d.sats ?? '--';
  document.getElementById('live-spd').textContent  = d.speed_kmph != null ? Number(d.speed_kmph).toFixed(1) : '--';
  const hdEl = document.getElementById('live-home-d');
  if (hdEl) {
    hdEl.textContent = (live.fix && live.homeSet)
      ? Math.round(haversineM(live.lat, live.lon, live.homeLat, live.homeLon)) + 'm'
      : '--';
  }

  if (live.fix && map && mapMarker) {
    const ll = [live.lat, live.lon];
    mapMarker.setLatLng(ll);
    if (map.getZoom() <= 4) map.setView(ll, 18);
  }
  renderRadar();
}

// ── Offline Vector Radar Rendering + Tap/Drag WP Editing ────
function getRadarCenter() {
  if (live.fix) return {lat: live.lat, lon: live.lon};
  if (live.homeSet) return {lat: live.homeLat, lon: live.homeLon};
  if (missionWPs.length) return {lat: missionWPs[0].lat, lon: missionWPs[0].lon};
  return radarOrigin;
}

function radarPixelToLatLon(px, py, w, h) {
  const ctr = getRadarCenter();
  const scale = (Math.min(w, h) * 0.44) / radarRangeM; // px per meter
  const dxM = (px - w / 2) / scale;
  const dyM = (h / 2 - py) / scale;
  return xyToLatLon(ctr.lat, ctr.lon, dxM, dyM);
}

function latLonToRadarPixel(lat, lon, w, h) {
  const ctr = getRadarCenter();
  const scale = (Math.min(w, h) * 0.44) / radarRangeM;
  const xy = latLonToXY(ctr.lat, ctr.lon, lat, lon);
  return { x: w / 2 + xy.x * scale, y: h / 2 - xy.y * scale };
}

function renderRadar() {
  const wrap = document.getElementById('radar-wrap');
  const c = document.getElementById('radar-canvas');
  if (!c || !wrap || !wrap.classList.contains('show')) return;
  const rect = wrap.getBoundingClientRect();
  const w = Math.max(300, Math.round(rect.width)), h = Math.max(240, Math.round(rect.height));
  if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
  const ctx = c.getContext('2d');
  const cx = w / 2, cy = h / 2, maxR = Math.min(w, h) * 0.44;

  // Background
  const bg = ctx.createRadialGradient(cx, cy, 8, cx, cy, maxR * 1.3);
  bg.addColorStop(0, '#091E3C');
  bg.addColorStop(1, '#030A16');
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, w, h);

  // Range rings
  ctx.strokeStyle = 'rgba(21, 54, 99, 0.85)';
  ctx.lineWidth = 1;
  ctx.font = '10px Segoe UI, sans-serif';
  ctx.fillStyle = '#6C92B8';
  [0.25, 0.5, 0.75, 1.0].forEach(f => {
    const r = maxR * f;
    ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.stroke();
    ctx.fillText(Math.round(radarRangeM * f) + 'm', cx + 4, cy - r + 11);
  });
  ctx.beginPath();
  ctx.moveTo(cx - maxR, cy); ctx.lineTo(cx + maxR, cy);
  ctx.moveTo(cx, cy - maxR); ctx.lineTo(cx, cy + maxR);
  ctx.stroke();

  // Geofence
  if (live.geofence?.active && live.geofence.center_lat) {
    const gp = latLonToRadarPixel(live.geofence.center_lat, live.geofence.center_lon, w, h);
    const gr = (live.geofence.radius_m || 50) * (maxR / radarRangeM);
    ctx.save();
    ctx.setLineDash([6, 4]);
    ctx.strokeStyle = live.geofence.inside === false ? '#EF4444' : '#F59E0B';
    ctx.lineWidth = 1.8;
    ctx.beginPath(); ctx.arc(gp.x, gp.y, gr, 0, Math.PI * 2); ctx.stroke();
    ctx.restore();
  }

  // Orbit target circle
  if (live.orbitActive && live.orbitLat != null && live.orbitLon != null) {
    const op = latLonToRadarPixel(live.orbitLat, live.orbitLon, w, h);
    const or = (live.orbitRadius || 10) * (maxR / radarRangeM);
    ctx.save();
    ctx.setLineDash([4, 4]);
    ctx.strokeStyle = '#2CE0FF';
    ctx.lineWidth = 1.8;
    ctx.beginPath(); ctx.arc(op.x, op.y, or, 0, Math.PI * 2); ctx.stroke();
    ctx.restore();
  }

  // Breadcrumb trail
  if (live.trail.length > 1) {
    ctx.beginPath();
    live.trail.forEach((pt, idx) => {
      const p = latLonToRadarPixel(pt[0], pt[1], w, h);
      if (idx === 0) ctx.moveTo(p.x, p.y); else ctx.lineTo(p.x, p.y);
    });
    ctx.strokeStyle = 'rgba(0, 122, 217, 0.65)';
    ctx.lineWidth = 2;
    ctx.stroke();
  }

  // Home marker
  if (live.homeSet) {
    const hp = latLonToRadarPixel(live.homeLat, live.homeLon, w, h);
    ctx.fillStyle = '#00E5A0';
    ctx.beginPath(); ctx.arc(hp.x, hp.y, 7, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = '#030A16'; ctx.font = 'bold 9px sans-serif';
    ctx.fillText('H', hp.x - 3.5, hp.y + 3.2);
  }

  // Mission route & numbered WPs
  if (missionWPs.length > 0) {
    ctx.save();
    ctx.setLineDash([5, 4]);
    ctx.strokeStyle = '#2CE0FF';
    ctx.lineWidth = 2;
    ctx.beginPath();
    missionWPs.forEach((wp, i) => {
      const p = latLonToRadarPixel(wp.lat, wp.lon, w, h);
      if (i === 0) ctx.moveTo(p.x, p.y); else ctx.lineTo(p.x, p.y);
    });
    if (document.getElementById('mis-loop')?.checked && missionWPs.length > 2) {
      const p0 = latLonToRadarPixel(missionWPs[0].lat, missionWPs[0].lon, w, h);
      ctx.lineTo(p0.x, p0.y);
    }
    ctx.stroke();
    ctx.restore();

    missionWPs.forEach((wp, i) => {
      const p = latLonToRadarPixel(wp.lat, wp.lon, w, h);
      const sel = (i === selectedWpIdx);
      ctx.fillStyle = sel ? '#F59E0B' : '#007AD9';
      ctx.strokeStyle = '#9CF0FF';
      ctx.lineWidth = sel ? 2.5 : 1.5;
      ctx.beginPath(); ctx.arc(p.x, p.y, sel ? 11 : 9, 0, Math.PI * 2);
      ctx.fill(); ctx.stroke();
      ctx.fillStyle = '#fff';
      ctx.font = 'bold 10px sans-serif';
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillText(String(i + 1), p.x, p.y);
    });
    ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic';
  }

  // Boat marker
  const bp = live.fix
    ? latLonToRadarPixel(live.lat, live.lon, w, h)
    : {x: cx, y: cy};
  ctx.save();
  ctx.translate(bp.x, bp.y);
  ctx.rotate((live.heading || 0) * Math.PI / 180);
  ctx.fillStyle = '#2CE0FF';
  ctx.strokeStyle = '#EAF4FF';
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(0, -11); ctx.lineTo(8, 9); ctx.lineTo(0, 5); ctx.lineTo(-8, 9); ctx.closePath();
  ctx.fill(); ctx.stroke();
  ctx.restore();
}

const radarCanvas = document.getElementById('radar-canvas');
if (radarCanvas) {
  radarCanvas.addEventListener('pointerdown', e => {
    const rect = radarCanvas.getBoundingClientRect();
    const px = e.clientX - rect.left, py = e.clientY - rect.top;
    // Hit test existing WPs first
    let hit = -1;
    for (let i = 0; i < missionWPs.length; i++) {
      const p = latLonToRadarPixel(missionWPs[i].lat, missionWPs[i].lon, radarCanvas.width, radarCanvas.height);
      if (Math.hypot(p.x - px, p.y - py) <= 14) { hit = i; break; }
    }
    if (hit >= 0) {
      dragWpIdx = hit; selectedWpIdx = hit;
      try { radarCanvas.setPointerCapture(e.pointerId); } catch(_){}
      renderMission();
      return;
    }
    if (tapToAddWP) {
      const ll = radarPixelToLatLon(px, py, radarCanvas.width, radarCanvas.height);
      addWaypoint(ll.lat, ll.lon);
    }
  });
  radarCanvas.addEventListener('pointermove', e => {
    if (dragWpIdx < 0) return;
    const rect = radarCanvas.getBoundingClientRect();
    const ll = radarPixelToLatLon(e.clientX - rect.left, e.clientY - rect.top, radarCanvas.width, radarCanvas.height);
    missionWPs[dragWpIdx].lat = Number(ll.lat.toFixed(6));
    missionWPs[dragWpIdx].lon = Number(ll.lon.toFixed(6));
    renderMission();
  });
  const endDrag = e => {
    if (dragWpIdx >= 0) {
      dragWpIdx = -1;
      try { radarCanvas.releasePointerCapture(e.pointerId); } catch(_){}
    }
  };
  radarCanvas.addEventListener('pointerup', endDrag);
  radarCanvas.addEventListener('pointercancel', endDrag);
}

// ════════════════════════════════════════════════════════════
//  Waypoint Mission Builder + Pattern Generator + Presets
// ════════════════════════════════════════════════════════════
function addWaypoint(lat, lon) {
  missionWPs.push({lat: Number(Number(lat).toFixed(6)), lon: Number(Number(lon).toFixed(6))});
  selectedWpIdx = missionWPs.length - 1;
  renderMission();
}
function addBoatWP() {
  if (!live.fix) { log('No live GPS fix to add Boat Pos', '#F59E0B'); return; }
  addWaypoint(live.lat, live.lon);
}
function addHomeWP() {
  if (!live.homeSet) { log('Home position not set', '#F59E0B'); return; }
  addWaypoint(live.homeLat, live.homeLon);
}
function addPhoneWP() {
  if (!navigator.geolocation) { log('Browser geolocation unavailable', '#EF4444'); return; }
  navigator.geolocation.getCurrentPosition(
    pos => { addWaypoint(pos.coords.latitude, pos.coords.longitude); log('📱 Added Phone GPS WP', '#00E5A0'); },
    err => log('Phone GPS error: ' + err.message, '#EF4444'),
    {enableHighAccuracy: true, timeout: 6000}
  );
}
function addManualWP() {
  const lat = parseFloat(document.getElementById('wp-man-lat').value);
  const lon = parseFloat(document.getElementById('wp-man-lon').value);
  if (isNaN(lat) || isNaN(lon)) { log('Enter valid Lat & Lon', '#EF4444'); return; }
  addWaypoint(lat, lon);
}
function undoWP() { missionWPs.pop(); selectedWpIdx = Math.min(selectedWpIdx, missionWPs.length - 1); renderMission(); }
function clearWPs() { missionWPs = []; selectedWpIdx = -1; renderMission(); }
function moveWP(i, delta) {
  const j = i + delta;
  if (j < 0 || j >= missionWPs.length) return;
  [missionWPs[i], missionWPs[j]] = [missionWPs[j], missionWPs[i]];
  selectedWpIdx = j;
  renderMission();
}
function deleteWP(i) {
  missionWPs.splice(i, 1);
  if (selectedWpIdx >= missionWPs.length) selectedWpIdx = missionWPs.length - 1;
  renderMission();
}
function updateWPCoord(i, field, val) {
  const n = parseFloat(val);
  if (!isNaN(n) && missionWPs[i]) { missionWPs[i][field] = Number(n.toFixed(6)); renderMission(true); }
}

function renderMission(skipListRebuild) {
  let totalM = 0;
  for (let i = 1; i < missionWPs.length; i++) {
    totalM += haversineM(missionWPs[i-1].lat, missionWPs[i-1].lon, missionWPs[i].lat, missionWPs[i].lon);
  }
  const spdPct = Number(document.getElementById('mis-spd')?.value || 40);
  const estMps = Math.max(0.4, (spdPct / 100) * 1.8);
  const etaS = totalM / estMps;
  document.getElementById('mission-summary').textContent = `${missionWPs.length} WPs · ${Math.round(totalM)} m`;
  document.getElementById('mission-eta').textContent = `ETA: ${totalM > 0 ? fmtClock(etaS) : '--'}`;

  if (!skipListRebuild) {
    const box = document.getElementById('wp-list');
    if (!missionWPs.length) {
      box.innerHTML = '<div style="color:var(--dim);font-size:11px;padding:6px">Tap Map/Radar or use Pattern Generator to add waypoints.</div>';
    } else {
      box.innerHTML = missionWPs.map((w, i) => `
        <div class="wp-row ${i===selectedWpIdx?'selected':''}" onclick="selectedWpIdx=${i}">
          <div class="wp-num">${i+1}</div>
          <input class="wp-in" type="number" step="0.000001" value="${w.lat}" onchange="updateWPCoord(${i},'lat',this.value)">
          <input class="wp-in" type="number" step="0.000001" value="${w.lon}" onchange="updateWPCoord(${i},'lon',this.value)">
          <div class="wp-acts">
            <button class="ico-btn" onclick="event.stopPropagation();moveWP(${i},-1)" title="Move Up">↑</button>
            <button class="ico-btn" onclick="event.stopPropagation();moveWP(${i},1)" title="Move Down">↓</button>
            <button class="ico-btn" onclick="event.stopPropagation();deleteWP(${i})" title="Delete">✕</button>
          </div>
        </div>`).join('');
    }
  }

  // Update Leaflet markers & polyline
  if (map && typeof L !== 'undefined' && wpLayer && wpLine) {
    wpLayer.clearLayers();
    const latlngs = missionWPs.map(w => [w.lat, w.lon]);
    wpLine.setLatLngs(latlngs);
    missionWPs.forEach((w, i) => {
      const icon = L.divIcon({
        className: 'sw-wp-pin',
        html: `<div style="width:22px;height:22px;border-radius:50%;background:${i===selectedWpIdx?'#F59E0B':'#007AD9'};border:2px solid #9CF0FF;color:#fff;font:bold 11px/18px sans-serif;text-align:center;box-shadow:0 0 8px rgba(20,200,247,.7)">${i+1}</div>`,
        iconSize: [22, 22], iconAnchor: [11, 11],
      });
      const mk = L.marker([w.lat, w.lon], {icon, draggable:true});
      mk.on('dragend', ev => {
        const ll = ev.target.getLatLng();
        missionWPs[i].lat = Number(ll.lat.toFixed(6));
        missionWPs[i].lon = Number(ll.lng.toFixed(6));
        renderMission();
      });
      mk.on('click', () => { selectedWpIdx = i; renderMission(); });
      wpLayer.addLayer(mk);
    });
  }
  renderRadar();
}

function syncPatternFields() {
  const t = document.getElementById('pat-type').value;
  if (t === 'grid') {
    document.getElementById('pat-p1-lbl').textContent = 'Width (m)';
    document.getElementById('pat-p2-lbl').textContent = 'Height (m)';
    document.getElementById('pat-p3-lbl').textContent = 'Row Spacing (m)';
    document.getElementById('pat-p1').value = 40;
    document.getElementById('pat-p2').value = 30;
    document.getElementById('pat-p3').value = 8;
  } else if (t === 'outback') {
    document.getElementById('pat-p1-lbl').textContent = 'Distance (m)';
    document.getElementById('pat-p2-lbl').textContent = 'Bearing (°)';
    document.getElementById('pat-p3-lbl').textContent = 'Legs (1=Out+Back)';
    document.getElementById('pat-p1').value = 45;
    document.getElementById('pat-p2').value = Math.round(live.heading || 0);
    document.getElementById('pat-p3').value = 1;
  } else {
    document.getElementById('pat-p1-lbl').textContent = 'Radius (m)';
    document.getElementById('pat-p2-lbl').textContent = 'Start Angle (°)';
    document.getElementById('pat-p3-lbl').textContent = 'WP Count';
    document.getElementById('pat-p1').value = 18;
    document.getElementById('pat-p2').value = 0;
    document.getElementById('pat-p3').value = 10;
  }
}

function generatePattern(append) {
  const type   = document.getElementById('pat-type').value;
  const origin = document.getElementById('pat-origin').value;
  const p1     = Number(document.getElementById('pat-p1').value) || 30;
  const p2raw  = Number(document.getElementById('pat-p2').value);
  const p2     = Number.isFinite(p2raw) ? p2raw : 0;
  const p3     = Number(document.getElementById('pat-p3').value) || 8;
  const rotRaw = Number(document.getElementById('pat-rot').value);
  const rotDeg = Number.isFinite(rotRaw) ? rotRaw : 0;

  let ctr = getRadarCenter();
  if (origin === 'home' && live.homeSet) ctr = {lat: live.homeLat, lon: live.homeLon};
  else if (origin === 'center' && map) { const mc = map.getCenter(); ctr = {lat: mc.lat, lon: mc.lng}; }

  const gen = [];
  const rotRad = rotDeg * Math.PI / 180;
  const pushRot = (x, y) => {
    const rx = x * Math.cos(rotRad) - y * Math.sin(rotRad);
    const ry = x * Math.sin(rotRad) + y * Math.cos(rotRad);
    const ll = xyToLatLon(ctr.lat, ctr.lon, rx, ry);
    gen.push({lat: Number(ll.lat.toFixed(6)), lon: Number(ll.lon.toFixed(6))});
  };

  if (type === 'grid') {
    const w = Math.max(8, p1), h = Math.max(8, p2), sp = Math.max(3, p3);
    let y = -h / 2, ltr = true;
    while (y <= h / 2 + 0.1) {
      pushRot(ltr ? -w/2 : w/2, y);
      pushRot(ltr ? w/2 : -w/2, y);
      ltr = !ltr;
      y += sp;
    }
  } else if (type === 'outback') {
    const dist = Math.max(5, p1);
    const legs = Math.max(1, Math.min(10, Math.round(p3)));
    const brgRad = (p2 + rotDeg) * Math.PI / 180;
    const dx = Math.sin(brgRad) * dist, dy = Math.cos(brgRad) * dist;
    const llStart = xyToLatLon(ctr.lat, ctr.lon, 0, 0);
    const llFar   = xyToLatLon(ctr.lat, ctr.lon, dx, dy);
    gen.push({lat: Number(llStart.lat.toFixed(6)), lon: Number(llStart.lon.toFixed(6))});
    for (let k = 0; k < legs; k++) {
      gen.push({lat: Number(llFar.lat.toFixed(6)),   lon: Number(llFar.lon.toFixed(6))});
      gen.push({lat: Number(llStart.lat.toFixed(6)), lon: Number(llStart.lon.toFixed(6))});
    }
  } else {
    const rad = Math.max(4, p1), cnt = Math.max(4, Math.min(36, Math.round(p3)));
    for (let i = 0; i < cnt; i++) {
      const ang = ((p2 + rotDeg) * Math.PI / 180) + (i / cnt) * Math.PI * 2;
      const ll = xyToLatLon(ctr.lat, ctr.lon, Math.sin(ang) * rad, Math.cos(ang) * rad);
      gen.push({lat: Number(ll.lat.toFixed(6)), lon: Number(ll.lon.toFixed(6))});
    }
  }

  missionWPs = append ? missionWPs.concat(gen) : gen;
  renderMission();
  if (map && missionWPs.length > 1) {
    map.fitBounds(wpLine.getBounds(), {padding:[25,25]});
  }
  log(`✨ Generated ${type} pattern (${gen.length} WPs)`, '#2CE0FF');
}

async function launchPatrol() {
  if (missionWPs.length < 2) {
    log('Add at least 2 waypoints before launching patrol', '#EF4444');
    return;
  }
  const body = {
    waypoints:      missionWPs,
    loop:           document.getElementById('mis-loop').checked,
    rth_after:      document.getElementById('mis-rth').checked,
    speed:          Number(document.getElementById('mis-spd').value || 40),
    arrival_radius: Number(document.getElementById('mis-rad').value || 3.5),
  };
  const r = await POST('/api/patrol', body);
  if (r.ok || r.status === 'ok') {
    live.patrolActive = true;
    live.patrolTotal = missionWPs.length;
    live.patrolIdx = 0;
    applyMotorState({});
    log(`🚀 Patrol launched (${missionWPs.length} WPs, loop=${body.loop}, rth=${body.rth_after})`, '#00E5A0');
  } else {
    log('Patrol launch failed: ' + (r.error || 'motor_server error'), '#EF4444');
  }
}

async function cancelPatrol() {
  const r = await POST('/api/patrol/cancel');
  live.patrolActive = false;
  applyMotorState({});
  log(r.ok ? '⛔ Patrol cancelled' : 'Cancel patrol: ' + (r.error||''), '#F59E0B');
}

// Presets (PC disk + localStorage mirror)
function _syncPresetDropdown(list) {
  const sel = document.getElementById('preset-select');
  if (!sel) return;
  sel.innerHTML = '<option value="">-- Select Saved Preset --</option>' +
    list.map(p => `<option value="${escHtml(p.name)}">${escHtml(p.name)} (${(p.waypoints||[]).length} WPs)</option>`).join('');
  window._cachedPresets = list;
}

async function loadMissionPresets() {
  const r = await GET('/api/presets');
  if (r.ok && Array.isArray(r.presets)) {
    try { localStorage.setItem('swamn_presets', JSON.stringify(r.presets)); } catch(_){}
    _syncPresetDropdown(r.presets);
  } else {
    try {
      const local = JSON.parse(localStorage.getItem('swamn_presets') || '[]');
      _syncPresetDropdown(local);
    } catch(_){}
  }
}

async function saveMissionPreset() {
  if (!missionWPs.length) { log('No waypoints to save as preset', '#F59E0B'); return; }
  const name = document.getElementById('preset-name').value.trim() || ('Mission_' + new Date().toISOString().slice(11,16).replace(':',''));
  const body = {
    name,
    waypoints: missionWPs,
    loop: document.getElementById('mis-loop').checked,
    rth_after: document.getElementById('mis-rth').checked,
    speed: Number(document.getElementById('mis-spd').value || 40),
    arrival_radius: Number(document.getElementById('mis-rad').value || 3.5),
  };
  const r = await POST('/api/presets', body);
  if (r.ok) {
    _syncPresetDropdown(r.presets || []);
    document.getElementById('preset-select').value = r.preset?.name || name;
    log(`💾 Preset "${name}" saved (${missionWPs.length} WPs)`, '#00E5A0');
  } else {
    log('Preset save failed: ' + (r.error||''), '#EF4444');
  }
}

function loadMissionPreset() {
  const name = document.getElementById('preset-select').value;
  if (!name) return;
  const p = (window._cachedPresets || []).find(x => x.name === name);
  if (!p) return;
  missionWPs = (p.waypoints || []).map(w => ({lat: Number(w.lat), lon: Number(w.lon)}));
  document.getElementById('mis-loop').checked = !!p.loop;
  document.getElementById('mis-rth').checked  = p.rth_after !== false;
  if (p.speed) document.getElementById('mis-spd').value = p.speed;
  if (p.arrival_radius) document.getElementById('mis-rad').value = p.arrival_radius;
  renderMission();
  if (map && missionWPs.length > 1) map.fitBounds(wpLine.getBounds(), {padding:[25,25]});
  log(`📂 Loaded preset "${name}" (${missionWPs.length} WPs)`, '#00E5A0');
}

async function deleteMissionPreset() {
  const name = document.getElementById('preset-select').value;
  if (!name) return;
  const r = await DEL('/api/presets', {name});
  if (r.ok) { _syncPresetDropdown(r.presets || []); log(`🗑 Deleted preset "${name}"`, '#F59E0B'); }
}

// ════════════════════════════════════════════════════════════
//  Path Recording & Saved Tracks
// ════════════════════════════════════════════════════════════
async function recStart() {
  const r = await POST('/api/path/record/start');
  document.getElementById('rec-stat').textContent = r.ok ? 'Recording…' : 'Rec failed';
  log(r.ok ? '⏺ GPS Track Recording started' : 'Record start failed', r.ok ? '#F59E0B' : '#EF4444');
}
async function recStop() {
  const r = await POST('/api/path/record/stop');
  document.getElementById('rec-stat').textContent = 'Stopped';
  log('⏹ GPS Track Recording stopped', '#2CE0FF');
}
function exportGPX() { window.open('/api/export/gpx', '_blank'); }

let currentPath = [];
async function loadPathFromBot() {
  log('Loading track from GPS server…', '#14C8F7');
  const r = await GET('/api/path');
  if (r.points) {
    currentPath = r.points.map(p => [p.lat, p.lon]);
    missionWPs  = r.points.map(p => ({lat: Number(p.lat), lon: Number(p.lon)}));
    document.getElementById('path-info').textContent = `${currentPath.length} waypoints loaded from GPS bot.`;
    if (map && pathLine && currentPath.length > 1) {
      pathLine.setLatLngs(currentPath);
      map.fitBounds(pathLine.getBounds(), {padding:[20,20]});
    }
    renderMission();
    log(`Loaded ${currentPath.length} waypoints from bot.`, '#00E5A0');
  } else {
    log('Path load failed: ' + (r.error||'no data'), '#EF4444');
  }
}

async function savePathToPC() {
  log('Saving track to PC…', '#14C8F7');
  const payload = missionWPs.length ? {name:'mission', points: missionWPs} : {name:'path'};
  const r = await POST('/api/paths/save', payload);
  if (r.ok) {
    log(`Saved ${r.count} pts -> ${r.filename}`, '#00E5A0');
    refreshPaths();
  } else {
    log('Save failed: ' + (r.error||''), '#EF4444');
  }
}

async function refreshPaths() {
  const r = await GET('/api/paths');
  const el = document.getElementById('path-list');
  if (!Array.isArray(r) || !r.length) {
    el.innerHTML = '<div style="color:var(--dim);font-size:11px">No saved paths found.</div>';
    return;
  }
  el.innerHTML = r.map(p => `
    <div class="path-item">
      <div class="pi">
        <div class="pi-name">${escHtml(p.name)}</div>
        <div class="pi-meta">${p.count} pts &nbsp;·&nbsp; ${escHtml((p.saved_at||'').slice(0,16))}</div>
      </div>
      <button class="btn btn-sm" onclick="loadSavedPath('${escHtml(p.filename)}')">Load</button>
    </div>`).join('');
}

async function loadSavedPath(filename) {
  const r = await POST('/api/paths/load', {filename});
  if (r.points) {
    currentPath = r.points.map(p => [p.lat, p.lon]);
    missionWPs  = r.points.map(p => ({lat: Number(p.lat), lon: Number(p.lon)}));
    document.getElementById('path-info').textContent = `${currentPath.length} pts — "${r.name}"`;
    log(`Loaded "${r.name}" (${currentPath.length} pts) into Mission`, '#00E5A0');
    if (map && pathLine && currentPath.length > 1) {
      pathLine.setLatLngs(currentPath);
      map.fitBounds(pathLine.getBounds(), {padding:[20,20]});
    }
    renderMission();
  }
}

// ════════════════════════════════════════════════════════════
//  Settings
// ════════════════════════════════════════════════════════════
async function loadSettings() {
  const r = await GET('/api/config');
  document.getElementById('s-motor').value  = r.motor_url         || '';
  document.getElementById('s-net').value    = r.net_url           || '';
  document.getElementById('s-gps').value    = r.gps_url           || '';
  document.getElementById('s-camera').value = r.camera_url        || '';
  document.getElementById('s-mspd').value   = r.manual_speed      ?? 40;
  document.getElementById('s-aspd').value   = r.auto_speed        ?? 28;
  document.getElementById('s-wpr').value    = r.waypoint_radius_m ?? 4;
  document.getElementById('s-ci').value     = r.camera_interval_s ?? 2;
  if (r.home_lat && r.home_lon && !live.homeSet) {
    live.homeSet = true; live.homeLat = Number(r.home_lat); live.homeLon = Number(r.home_lon);
    applyMotorState({});
  }
}

async function saveSettings() {
  const body = {
    motor_url:          document.getElementById('s-motor').value.trim(),
    net_url:            document.getElementById('s-net').value.trim(),
    gps_url:            document.getElementById('s-gps').value.trim(),
    camera_url:         document.getElementById('s-camera').value.trim(),
    manual_speed:       +document.getElementById('s-mspd').value,
    auto_speed:         +document.getElementById('s-aspd').value,
    waypoint_radius_m:  +document.getElementById('s-wpr').value,
    camera_interval_s:  +document.getElementById('s-ci').value,
  };
  const r = await POST('/api/config', body);
  if (r.ok) {
    const msg = document.getElementById('set-msg');
    msg.style.display = 'block';
    setTimeout(() => msg.style.display = 'none', 3000);
    log('Settings saved ✓', '#00E5A0');
  }
}

// ════════════════════════════════════════════════════════════
//  SSE — live updates from server
// ════════════════════════════════════════════════════════════
function connectSSE() {
  const es = new EventSource('/api/events');
  es.addEventListener('gps', e => {
    try { applyGPS(JSON.parse(e.data)); } catch(_){}
  });
  es.addEventListener('motor', e => {
    try { applyMotorState(JSON.parse(e.data)); } catch(_){}
  });
  es.addEventListener('status', e => {
    try {
      const d = JSON.parse(e.data);
      const shaped = {};
      for (const [k,v] of Object.entries(d)) {
        if (v && typeof v === 'object') shaped[k] = {online: !!v.online, data: v.ip ? {ip: v.ip} : {}};
        else shaped[k] = {online: !!v, data: {}};
      }
      applyStatus(shaped);
    } catch(_){}
  });
  es.addEventListener('mode', e => {
    try {
      const d = JSON.parse(e.data);
      currentMode = d.mode;
      applyModeUI(d.mode);
    } catch(_){}
  });
  es.onerror = () => { es.close(); setTimeout(connectSSE, 4000); };
}
connectSSE();

// ════════════════════════════════════════════════════════════
//  Init
// ════════════════════════════════════════════════════════════
document.getElementById('srv-url').textContent = window.location.href;

(async () => {
  await loadSettings();
  const r = await GET('/api/mode');
  if (r.mode) { currentMode = r.mode; applyModeUI(r.mode); }
  await refreshPaths();
  await loadMissionPresets();
  await refreshStatus();
  await loadFailsafeState();
  renderIdleCountdown();
  log('🌊 SWAMN Ocean Vortex Command Center ready', '#00E5A0');
})();
</script>
</body>
</html>"""


@app.route("/")
def index():
    return _HTML, 200, {"Content-Type": "text/html; charset=utf-8"}


# ─────────────────────────────────────────────────────────────────────────────
#  Entry point
# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
        s.close()
    except Exception:
        local_ip = "127.0.0.1"

    bar = "=" * 52
    print(f"\n{bar}")
    print("  SWAMN Web Command Center  v3.1")
    print(bar)
    print(f"  Local  ->  http://localhost:5000")
    print(f"  Phone  ->  http://{local_ip}:5000")
    print(f"\n  Open the phone URL in any browser on the same Wi-Fi.")
    print(f"  Config: {CONFIG_PATH}")
    print(f"{bar}\n")

    app.run(host="0.0.0.0", port=5000, debug=False, threaded=True)
