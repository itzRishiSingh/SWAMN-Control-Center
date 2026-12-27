#!/usr/bin/env python3
"""
phone_controller.py — SWAMN Mobile Touch Controller & Live GPS Trail Map
========================================================================
Runs on port 5000 of the Raspberry Pi 5.
Serves a responsive mobile web application optimized for BOTH Landscape
(preferred dual-thumb console layout) and Portrait modes.

Zero-Glitch, Single-DOM Architecture:
  - Rock-solid Virtual Thumb Joystick using PointerCapture (never gets stuck or drops).
  - Tactile D-Pad option with dead-man auto-stop.
  - Widescreen center display with:
      • 100% offline Vector Radar & glowing breadcrumb trail.
      • Compass-aligned rotating vessel icon.
      • Direct Phone Waypoint Mission Builder (tap-to-place on BOTH Leaflet & Radar).
      • Live 5-Min Idle Auto-RTH countdown, Failsafe drawer, Trim, Heading Hold, Cruise & Orbit.
      • Live video camera stream toggle + snapshot.
  - Big red ALL-STOP emergency button.
  - Net winch expand/contract controls & speed limit presets.

Usage:
  python3 phone_controller.py
  # Then open http://<PI_IP>:5000 on your phone browser
"""

import argparse
import socket
import threading
import urllib.request
import urllib.parse
import urllib.error
import json
import time
import logging
from flask import Flask, Response, request, jsonify, stream_with_context
from flask_cors import CORS

# Suppress Werkzeug HTTP access log spam (keep terminal clean)
logging.getLogger('werkzeug').setLevel(logging.ERROR)

app = Flask(__name__)
CORS(app)

MOTOR_URL  = "http://127.0.0.1:5001"
NET_URL    = "http://127.0.0.1:5002"
GPS_URL    = "http://127.0.0.1:5003"
CAMERA_URL = "http://127.0.0.1:5004"

# ─────────────────────────────────────────────────────────────────────────────
#  Helpers: Forward HTTP GET / POST
# ─────────────────────────────────────────────────────────────────────────────
def forward_get(base_url, path, params=None, timeout=1.5):
    return forward_request(base_url, path, method="GET", params=params, timeout=timeout)

def forward_request(base_url, path, method="GET", params=None, json_body=None, timeout=2.0):
    url = f"{base_url}{path}"
    if params:
        clean_params = {k: v for k, v in params.items() if v is not None}
        if clean_params:
            sep = "&" if "?" in url else "?"
            url += sep + urllib.parse.urlencode(clean_params)
    headers = {"User-Agent": "SWAMN-Phone-Server"}
    body_bytes = None
    if method.upper() == "POST":
        headers["Content-Type"] = "application/json"
        body_bytes = json.dumps(json_body if json_body is not None else {}).encode("utf-8")
    try:
        req = urllib.request.Request(url, data=body_bytes, headers=headers, method=method.upper())
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read(), resp.status, resp.headers.get("Content-Type", "application/json")
    except urllib.error.HTTPError as he:
        try:
            err_body = he.read()
        except Exception:
            err_body = json.dumps({"status": "error", "message": str(he)}).encode()
        ctype = he.headers.get("Content-Type", "application/json") if he.headers else "application/json"
        return err_body, he.code, ctype
    except Exception as exc:
        return json.dumps({"status": "error", "message": str(exc)}).encode(), 502, "application/json"

_telemetry_lock = threading.Lock()


def _set_telemetry(**kwargs):
    with _telemetry_lock:
        _vessel_telemetry.update(kwargs)


def _forward_motor_flex(path, label=None, timeout=2.5):
    if label:
        _set_telemetry(last_cmd=label, cmd_time=time.time())
    params = dict(request.args) if request.args else None
    body = request.get_json(force=True, silent=True) if request.method == "POST" else None
    data, code, ctype = forward_request(
        MOTOR_URL,
        path,
        method=request.method,
        params=params,
        json_body=body,
        timeout=timeout,
    )
    return Response(data, status=code, mimetype=ctype)

# ─────────────────────────────────────────────────────────────────────────────
#  API Endpoints (Proxying to 127.0.0.1:5001-5004) & Live Telemetry Store
# ─────────────────────────────────────────────────────────────────────────────

_vessel_telemetry = {
    "last_cmd": "STANDBY",
    "left": 0,
    "right": 0,
    "cmd_time": time.time(),
    "net_cmd": "IDLE",
    "net_time": time.time()
}

def _interpret_drive_cmd(l_int, r_int):
    if l_int == 0 and r_int == 0:
        return "STOP"
    if l_int > 0 and r_int > 0:
        if abs(l_int - r_int) < 15:
            return "▲ FORWARD"
        elif l_int < r_int:
            return "▲◂ FWD-LEFT"
        else:
            return "▲▸ FWD-RIGHT"
    elif l_int < 0 and r_int < 0:
        if abs(l_int - r_int) < 15:
            return "▼ REVERSE"
        elif l_int > r_int:
            return "▼◂ REV-LEFT"
        else:
            return "▼▸ REV-RIGHT"
    elif l_int < 0 and r_int > 0:
        return "◀ SPIN LEFT"
    elif l_int > 0 and r_int < 0:
        return "▶ SPIN RIGHT"
    elif l_int > 0 and r_int == 0:
        return "▸ PIVOT RIGHT"
    elif l_int == 0 and r_int > 0:
        return "◂ PIVOT LEFT"
    elif l_int < 0 and r_int == 0:
        return "▸ REV-PIVOT-R"
    else:
        return "◂ REV-PIVOT-L"

_drive_seq_lock = threading.Lock()
_last_drive_sid = 0
_last_drive_seq = 0

def _accept_drive_seq(allow_lower=False):
    global _last_drive_sid, _last_drive_seq
    seq = request.args.get("seq", default=None, type=int)
    if seq is None or seq <= 0:
        return True
    sid = request.args.get("sid", default=0, type=int)
    with _drive_seq_lock:
        if sid and sid != _last_drive_sid:
            _last_drive_sid = sid
            _last_drive_seq = 0
        if not allow_lower and seq < _last_drive_seq and (_last_drive_seq - seq) < 1000:
            return False
        if seq > _last_drive_seq:
            _last_drive_seq = seq
        return True

@app.route("/api/telemetry/live")
def api_telemetry_live():
    with _telemetry_lock:
        return jsonify(dict(_vessel_telemetry))

@app.route("/api/drive")
def api_drive():
    if not _accept_drive_seq(allow_lower=False):
        return jsonify({"status": "stale_ignored"}), 200
    left = request.args.get("left", default="0")
    right = request.args.get("right", default="0")

    try:
        l_int = int(round(float(left)))
        r_int = int(round(float(right)))
    except Exception:
        l_int, r_int = 0, 0

    _set_telemetry(
        last_cmd=_interpret_drive_cmd(l_int, r_int),
        left=l_int,
        right=r_int,
        cmd_time=time.time(),
    )

    data, code, ctype = forward_get(MOTOR_URL, "/drive", {"left": left, "right": right})
    return Response(data, status=code, mimetype=ctype)

@app.route("/api/stop", methods=["GET", "POST"])
def api_stop():
    _accept_drive_seq(allow_lower=True)
    estop = request.args.get("estop")

    _set_telemetry(
        last_cmd="🛑 E-STOP" if estop in ("1", "true", "yes") else "⏹ ALL-STOP",
        left=0,
        right=0,
        cmd_time=time.time(),
    )
    params = {"estop": estop} if estop is not None else None
    data, code, ctype = forward_get(MOTOR_URL, "/stop", params)
    return Response(data, status=code, mimetype=ctype)

@app.route("/api/estop/clear", methods=["GET", "POST"])
def api_estop_clear():
    return _forward_motor_flex("/estop/clear", label="▶ E-STOP CLEARED")

@app.route("/api/status")
def api_status():
    data, code, ctype = forward_get(MOTOR_URL, "/status", timeout=1.5)
    return Response(data, status=code, mimetype=ctype)

@app.route("/api/rth", methods=["GET", "POST"])
def api_rth():
    _set_telemetry(last_cmd="🏠 RTH ACTIVE", cmd_time=time.time())
    data, code, ctype = forward_request(MOTOR_URL, "/rth", method=request.method)
    return Response(data, status=code, mimetype=ctype)

@app.route("/api/rth/cancel", methods=["GET", "POST"])
def api_rth_cancel():
    _set_telemetry(last_cmd="⏹ RTH CANCELLED", cmd_time=time.time())
    data, code, ctype = forward_request(MOTOR_URL, "/rth/cancel", method=request.method)
    return Response(data, status=code, mimetype=ctype)

@app.route("/api/home/set", methods=["GET", "POST"])
def api_home_set():
    lat = request.args.get("lat")
    lon = request.args.get("lon")
    heading = request.args.get("heading")
    params = {}
    if lat and lon:
        params["lat"] = lat
        params["lon"] = lon
    if heading is not None and heading != "":
        params["heading"] = heading
    body = request.get_json(force=True, silent=True) if request.method == "POST" else None
    data, code, ctype = forward_request(
        MOTOR_URL, "/home/set", method=request.method,
        params=params if params else None, json_body=body
    )
    return Response(data, status=code, mimetype=ctype)

@app.route("/api/home/get")
def api_home_get():
    data, code, ctype = forward_get(MOTOR_URL, "/home/get")
    return Response(data, status=code, mimetype=ctype)

@app.route("/api/failsafe", methods=["GET", "POST"])
def api_failsafe():
    return _forward_motor_flex("/failsafe")

@app.route("/api/failsafe/ping", methods=["GET", "POST"])
def api_failsafe_ping():
    return _forward_motor_flex("/failsafe/ping", label="✋ IDLE TIMER RESET")

@app.route("/api/patrol", methods=["POST"])
def api_patrol():
    _set_telemetry(last_cmd="🗺️ PATROL ACTIVE", cmd_time=time.time())
    body = request.get_json(force=True, silent=True) or {}
    data, code, ctype = forward_request(MOTOR_URL, "/patrol", method="POST", json_body=body, timeout=3.0)
    return Response(data, status=code, mimetype=ctype)

@app.route("/api/patrol/cancel", methods=["GET", "POST"])
def api_patrol_cancel():
    return _forward_motor_flex("/patrol/cancel", label="⏹ PATROL STOPPED")

@app.route("/api/patrol/status")
def api_patrol_status():
    data, code, ctype = forward_get(MOTOR_URL, "/patrol/status", timeout=1.5)
    return Response(data, status=code, mimetype=ctype)

@app.route("/api/cruise", methods=["GET", "POST"])
def api_cruise():
    return _forward_motor_flex("/cruise", label="⏩ CRUISE MODE")

@app.route("/api/heading_hold", methods=["GET", "POST"])
def api_heading_hold():
    return _forward_motor_flex("/heading_hold", label="🧭 HEADING HOLD")

@app.route("/api/orbit", methods=["GET", "POST"])
def api_orbit():
    return _forward_motor_flex("/orbit", label="🌀 ORBIT MODE")

@app.route("/api/trim", methods=["GET", "POST"])
def api_trim():
    return _forward_motor_flex("/trim")

@app.route("/api/loiter", methods=["GET", "POST"])
def api_loiter():
    return _forward_motor_flex("/loiter", label="⚓ VIRTUAL ANCHOR", timeout=5.0)

@app.route("/api/loiter/cancel", methods=["GET", "POST"])
def api_loiter_cancel():
    return _forward_motor_flex("/loiter/cancel", label="⏹ ANCHOR RELEASED")

@app.route("/api/geofence/set", methods=["GET", "POST"])
def api_geofence_set():
    params = dict(request.args) if request.args else {}
    body = request.get_json(force=True, silent=True) if request.method == "POST" else None
    if isinstance(body, dict):
        for k, v in body.items():
            if v is not None and k not in params:
                params[k] = v

    lat = params.get("lat")
    lon = params.get("lon")
    radius = params.get("radius", 50.0)

    if lat is None or lon is None or str(lat).strip() == "" or str(lon).strip() == "":
        g_raw, g_code, _ = forward_get(GPS_URL, "/gps", timeout=1.5)
        if g_code == 200:
            try:
                gd = json.loads(g_raw)
                if gd.get("fix") and gd.get("lat") is not None and gd.get("lon") is not None:
                    lat, lon = gd["lat"], gd["lon"]
            except Exception:
                pass
        if lat is None or lon is None or str(lat).strip() == "" or str(lon).strip() == "":
            h_raw, h_code, _ = forward_get(MOTOR_URL, "/home/get", timeout=1.5)
            if h_code == 200:
                try:
                    hd = json.loads(h_raw)
                    if hd.get("set") and hd.get("lat") is not None and hd.get("lon") is not None:
                        lat, lon = hd["lat"], hd["lon"]
                except Exception:
                    pass

    if lat is None or lon is None or str(lat).strip() == "" or str(lon).strip() == "":
        return jsonify({"status": "error", "message": "Missing lat/lon and no GPS fix or Home available"}), 400

    gf_params = {"lat": lat, "lon": lon, "radius": radius}
    forward_get(GPS_URL, "/geofence/set", gf_params, timeout=1.5)
    data, code, ctype = forward_request(MOTOR_URL, "/geofence/set", method="POST", json_body=gf_params, timeout=2.0)
    return Response(data, status=code, mimetype=ctype)

@app.route("/api/geofence/off", methods=["GET", "POST"])
def api_geofence_off():
    forward_get(GPS_URL, "/geofence/off", timeout=1.0)
    data, code, ctype = forward_request(MOTOR_URL, "/geofence/off", method="POST", json_body={}, timeout=2.0)
    if code >= 500:
        return jsonify({"status": "ok", "active": False, "note": "motor_server unreachable"}), 200
    return Response(data, status=code, mimetype=ctype)

@app.route("/api/geofence/status")
def api_geofence_status():
    data, code, ctype = forward_get(MOTOR_URL, "/geofence/status", timeout=1.5)
    if code == 200:
        return Response(data, status=code, mimetype=ctype)
    data2, code2, ctype2 = forward_get(GPS_URL, "/geofence/status", timeout=1.5)
    return Response(data2, status=code2, mimetype=ctype2)

@app.route("/api/net")
def api_net():
    cmd = request.args.get("cmd", default="stop").upper()
    if cmd == "EXPAND":
        net_lbl = "⬇ EXPANDING"
    elif cmd == "CONTRACT":
        net_lbl = "⬆ RETRACTING"
    else:
        net_lbl = "IDLE"
    _set_telemetry(net_cmd=net_lbl, net_time=time.time())

    data, code, ctype = forward_get(NET_URL, "/net", {"cmd": cmd.lower()})
    return Response(data, status=code, mimetype=ctype)

@app.route("/api/gps")
def api_gps():
    data, code, ctype = forward_get(GPS_URL, "/gps", timeout=2.0)
    return Response(data, status=code, mimetype=ctype)

@app.route("/api/compass")
def api_compass():
    data, code, ctype = forward_get(GPS_URL, "/compass", timeout=1.5)
    return Response(data, status=code, mimetype=ctype)

@app.route("/api/compass/calibrate", methods=["GET", "POST"])
def api_compass_calibrate():
    qs = request.query_string.decode("utf-8", errors="ignore")
    path = f"/compass/calibrate?{qs}" if qs else "/compass/calibrate?cmd=status"
    data, code, ctype = forward_get(GPS_URL, path, timeout=3.0)
    return Response(data, status=code, mimetype=ctype)

@app.route("/api/path")
def api_path():
    data, code, ctype = forward_get(GPS_URL, "/path", timeout=2.0)
    return Response(data, status=code, mimetype=ctype)

@app.route("/api/path/clear")
def api_path_clear():
    data, code, ctype = forward_get(GPS_URL, "/path/clear", timeout=2.0)
    return Response(data, status=code, mimetype=ctype)

@app.route("/api/export/gpx")
def api_export_gpx():
    data, code, ctype = forward_get(GPS_URL, "/export/gpx", timeout=3.0)
    return Response(
        data,
        status=code,
        mimetype="application/gpx+xml",
        headers={"Content-Disposition": "attachment; filename=swamn_track.gpx"}
    )

@app.route("/cam/capture")
def cam_capture():
    data, code, ctype = forward_get(CAMERA_URL, "/capture", timeout=2.0)
    return Response(data, status=code, mimetype="image/jpeg" if code == 200 else ctype)

@app.route("/cam/stream")
def cam_stream():
    """Proxy live MJPEG camera stream from camera_server.py (:5004/stream)"""
    def generate():
        url = f"{CAMERA_URL}/stream"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "SWAMN-Phone-Server"})
            with urllib.request.urlopen(req, timeout=10.0) as resp:
                while True:
                    chunk = resp.read(4096)
                    if not chunk:
                        break
                    yield chunk
        except Exception:
            return
    return Response(stream_with_context(generate()), mimetype="multipart/x-mixed-replace; boundary=frame")

@app.route("/api/health")
def api_health():
    """Ping all backend services and return their status"""
    status = {}
    for name, url in [("motor", MOTOR_URL), ("net", NET_URL), ("gps", GPS_URL), ("camera", CAMERA_URL)]:
        try:
            with urllib.request.urlopen(f"{url}/ping", timeout=0.8) as r:
                status[name] = (r.status == 200)
        except Exception:
            status[name] = False
    return jsonify(status)

# ─────────────────────────────────────────────────────────────────────────────
#  Mobile UI Frontend (SWAMN Ocean Vortex Ground Station)
# ─────────────────────────────────────────────────────────────────────────────
HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no, viewport-fit=cover">
  <meta name="mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
  <meta name="apple-mobile-web-app-title" content="SWAMN GS">
  <meta name="theme-color" content="#030A16">
  <link rel="manifest" href="data:application/manifest+json,%7B%22name%22%3A%22SWAMN%20Ground%20Station%22%2C%22short_name%22%3A%22SWAMN%22%2C%22start_url%22%3A%22%2F%22%2C%22display%22%3A%22fullscreen%22%2C%22orientation%22%3A%22landscape%22%2C%22theme_color%22%3A%22%23030A16%22%2C%22background_color%22%3A%22%23030A16%22%7D">
  <title>SWAMN Ground Station</title>
  <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" onerror="this.onerror=null;">
  <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" onerror="window.LEAFLET_FAILED=true;"></script>
  <style>
    :root {
      --bg: #030A16;
      --bg-deep: #061326;
      --card: #0A182E;
      --card-glass: rgba(10, 24, 46, 0.90);
      --border: #153663;
      --border-bright: #1E4B85;
      --azure-dark: #003B8E;
      --azure: #0052B4;
      --azure-bright: #007AD9;
      --cyan: #14C8F7;
      --cyan-bright: #2CE0FF;
      --accent: #007AD9;
      --accent-bright: #14C8F7;
      --success: #10B981;
      --warn: #F59E0B;
      --danger: #EF4444;
      --text: #F0F7FF;
      --text-dim: #8FB0D9;
    }
    * {
      box-sizing: border-box;
      margin: 0;
      padding: 0;
      -webkit-tap-highlight-color: transparent;
      user-select: none;
      -webkit-user-select: none;
    }
    input, textarea, select {
      user-select: text;
      -webkit-user-select: text;
    }
    html, body {
      background: radial-gradient(circle at 50% 0%, #071933 0%, var(--bg) 75%);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      width: 100%;
      height: 100%;
      overflow: hidden;
      overscroll-behavior: none;
      touch-action: manipulation;
    }

    /* ── TOP HEADER ────────────────────────────────────────── */
    header {
      background: linear-gradient(90deg, rgba(3, 10, 22, 0.98) 0%, rgba(10, 24, 46, 0.95) 50%, rgba(3, 10, 22, 0.98) 100%);
      border-bottom: 1px solid var(--border);
      padding: 0 8px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      height: 42px;
      flex-shrink: 0;
      z-index: 100;
      gap: 6px;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 6px;
      flex-shrink: 0;
    }
    .brand-svg-wrap {
      display: flex;
      align-items: center;
      gap: 5px;
    }
    .hud-badge {
      font-size: 9px;
      font-weight: 800;
      color: var(--cyan);
      background: rgba(0, 82, 180, 0.25);
      padding: 2px 5px;
      border-radius: 4px;
      border: 1px solid var(--border-bright);
      letter-spacing: 0.5px;
    }
    .btn-fs {
      display: flex;
      align-items: center;
      gap: 3px;
      background: linear-gradient(135deg, rgba(0, 82, 180, 0.35), rgba(0, 122, 217, 0.25));
      border: 1px solid var(--azure-bright);
      color: var(--cyan-bright);
      padding: 3px 7px;
      border-radius: 5px;
      font-size: 10px;
      font-weight: 800;
      cursor: pointer;
      touch-action: none;
      transition: all 0.15s;
    }
    .btn-fs:active {
      background: var(--azure-bright);
      color: #fff;
      transform: scale(0.94);
    }
    .btn-fs.active {
      background: rgba(16, 185, 129, 0.2);
      border-color: #059669;
      color: #34d399;
    }

    /* Center Switcher (Map / Cam / Mission / Safety) */
    .view-switcher {
      display: flex;
      background: #040D1B;
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 2px;
      gap: 2px;
      overflow-x: auto;
    }
    .sw-btn {
      padding: 4px 8px;
      font-size: 10px;
      font-weight: 800;
      color: var(--text-dim);
      background: transparent;
      border: none;
      border-radius: 4px;
      cursor: pointer;
      white-space: nowrap;
    }
    .sw-btn.active {
      background: linear-gradient(135deg, var(--azure), var(--azure-bright));
      color: #fff;
      box-shadow: 0 0 10px rgba(20, 200, 247, 0.35);
    }

    /* Idle Timer Header Pill & Health Pills */
    .header-right {
      display: flex;
      align-items: center;
      gap: 5px;
      flex-shrink: 0;
    }
    .idle-pill {
      display: flex;
      align-items: center;
      gap: 4px;
      font-size: 10px;
      font-weight: 900;
      padding: 3px 7px;
      border-radius: 5px;
      background: rgba(10, 24, 46, 0.95);
      border: 1px solid var(--border-bright);
      color: var(--cyan);
      cursor: pointer;
      white-space: nowrap;
    }
    .idle-pill.warn {
      border-color: var(--warn);
      color: #FBBF24;
      background: rgba(245, 158, 11, 0.18);
      animation: pulse-warn 1.4s infinite;
    }
    .idle-pill.triggered {
      border-color: var(--cyan-bright);
      color: #fff;
      background: rgba(20, 200, 247, 0.28);
      animation: pulse-cyan 1s infinite;
    }
    @keyframes pulse-warn {
      0%, 100% { box-shadow: 0 0 0 0 rgba(245, 158, 11, 0.5); }
      50% { box-shadow: 0 0 8px 2px rgba(245, 158, 11, 0.6); }
    }
    @keyframes pulse-cyan {
      0%, 100% { box-shadow: 0 0 0 0 rgba(20, 200, 247, 0.6); }
      50% { box-shadow: 0 0 12px 3px rgba(20, 200, 247, 0.8); }
    }
    .indicators {
      display: flex;
      gap: 3px;
    }
    .pill {
      font-size: 8px;
      font-weight: 800;
      padding: 2px 4px;
      border-radius: 4px;
      background: #081427;
      color: var(--text-dim);
      border: 1px solid var(--border);
      display: flex;
      align-items: center;
      gap: 2px;
    }
    .pill.online {
      color: #34D399;
      border-color: #059669;
      background: rgba(16, 185, 129, 0.16);
    }
    .pill.dot::before {
      content: '';
      width: 5px;
      height: 5px;
      border-radius: 50%;
      background: currentColor;
    }

    /* ── UNIFIED GROUND STATION BODY ───────────────────────── */
    .gs-body {
      width: 100%;
      height: calc(100% - 42px);
      box-sizing: border-box;
    }
    .panel-card {
      background: var(--card-glass);
      backdrop-filter: blur(8px);
      border: 1px solid var(--border);
      border-radius: 9px;
      padding: 7px;
      box-sizing: border-box;
      display: flex;
      flex-direction: column;
      gap: 5px;
      box-shadow: 0 4px 18px rgba(0, 0, 0, 0.45);
    }

    /* ── 1. STEERING / DRIVE (LEFT THUMB) ───────────────────── */
    .panel-drive {
      display: flex;
      flex-direction: column;
      justify-content: space-between;
    }
    .sub-switcher {
      display: flex;
      background: #040D1B;
      border: 1px solid var(--border);
      border-radius: 5px;
      padding: 2px;
      gap: 2px;
    }
    .sub-btn {
      flex: 1;
      padding: 4px 0;
      font-size: 9px;
      font-weight: 800;
      color: var(--text-dim);
      background: transparent;
      border: none;
      border-radius: 3px;
      cursor: pointer;
      text-align: center;
    }
    .sub-btn.active {
      background: linear-gradient(135deg, var(--azure), var(--azure-bright));
      color: #fff;
    }
    .joy-wrap {
      display: flex;
      align-items: center;
      justify-content: center;
      width: 100%;
      flex: 1;
    }
    .joystick-base {
      width: 136px;
      height: 136px;
      background: radial-gradient(circle, #0D2345 28%, #040D1B 92%);
      border: 2px solid var(--border-bright);
      border-radius: 50%;
      position: relative;
      touch-action: none;
      cursor: pointer;
      box-shadow: inset 0 0 18px rgba(20, 200, 247, 0.14), 0 4px 12px rgba(0, 0, 0, 0.5);
    }
    .joystick-knob {
      width: 50px;
      height: 50px;
      background: radial-gradient(circle at 35% 35%, var(--cyan-bright), var(--azure));
      border: 2px solid #BAE6FD;
      border-radius: 50%;
      position: absolute;
      top: 50%;
      left: 50%;
      transform: translate(-50%, -50%);
      box-shadow: 0 0 16px rgba(20, 200, 247, 0.7);
      pointer-events: none;
      will-change: transform;
    }
    .dpad-wrap {
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      gap: 4px;
      flex: 1;
      touch-action: none;
    }
    .dpad-row {
      display: flex;
      gap: 6px;
    }
    .btn-dpad {
      width: 50px;
      height: 40px;
      background: #0D1F3C;
      border: 1px solid var(--border-bright);
      border-radius: 6px;
      color: var(--text);
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      font-weight: 800;
      cursor: pointer;
      touch-action: none;
    }
    .btn-dpad span {
      font-size: 7px;
      font-weight: 700;
      color: var(--text-dim);
    }
    .btn-dpad:active, .btn-dpad.pressed {
      background: linear-gradient(135deg, var(--azure), var(--azure-bright));
      border-color: var(--cyan);
      transform: scale(0.95);
    }
    .motor-meters {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 4px;
    }
    .meter-box {
      background: #040D1B;
      border: 1px solid var(--border);
      border-radius: 5px;
      padding: 3px 6px;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }
    .meter-box span:first-child {
      font-size: 8px;
      font-weight: 700;
      color: var(--text-dim);
    }
    .meter-val {
      font-size: 11px;
      font-weight: 800;
      color: var(--cyan);
    }

    /* ── 2. CENTER VIEWPORT (MAP / CAMERA / DRAWERS) ───────── */
    .panel-viewport {
      position: relative;
      background: #030A16;
      border-radius: 9px;
      overflow: hidden;
      border: 1px solid var(--border);
      touch-action: none;
    }
    .viewport-box {
      position: absolute;
      inset: 0;
      width: 100%;
      height: 100%;
    }
    #radar-canvas {
      position: absolute;
      inset: 0;
      width: 100%;
      height: 100%;
      display: none;
      touch-action: none;
      background: radial-gradient(circle at center, #081830 0%, #030A16 100%);
    }
    #leaflet-map {
      position: absolute;
      inset: 0;
      width: 100%;
      height: 100%;
      display: block;
      z-index: 5;
      background: #030A16;
    }
    .leaflet-container {
      background: #030A16 !important;
    }
    @keyframes boat-pulse {
      0%   { box-shadow: 0 0 0 0 rgba(20, 200, 247, 0.85), 0 0 10px #14C8F7; }
      70%  { box-shadow: 0 0 0 12px rgba(20, 200, 247, 0), 0 0 16px #007AD9; }
      100% { box-shadow: 0 0 0 0 rgba(20, 200, 247, 0), 0 0 10px #14C8F7; }
    }
    .boat-marker-pin {
      width: 28px;
      height: 28px;
      display: flex;
      align-items: center;
      justify-content: center;
      position: relative;
      transition: transform 0.2s ease-out;
    }
    .boat-marker-body {
      width: 18px;
      height: 18px;
      background: linear-gradient(135deg, #0052B4, #007AD9);
      border: 2px solid #ffffff;
      border-radius: 50%;
      box-shadow: 0 0 10px #14C8F7;
      animation: boat-pulse 2s infinite;
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 10px;
    }
    .boat-heading-arrow {
      position: absolute;
      top: -6px;
      width: 0;
      height: 0;
      border-left: 5px solid transparent;
      border-right: 5px solid transparent;
      border-bottom: 9px solid #14C8F7;
      filter: drop-shadow(0 0 4px #2CE0FF);
    }
    #cam-viewport img {
      width: 100%;
      height: 100%;
      object-fit: contain;
    }
    .cam-snap-btn {
      position: absolute;
      right: 10px;
      bottom: 10px;
      z-index: 25;
      background: linear-gradient(135deg, var(--azure), var(--azure-bright));
      border: 1px solid var(--cyan);
      color: #fff;
      font-size: 11px;
      font-weight: 800;
      padding: 6px 10px;
      border-radius: 6px;
      cursor: pointer;
    }

    /* HUD tags on map */
    .map-hud-overlay {
      position: absolute;
      top: 6px;
      left: 6px;
      right: 6px;
      display: flex;
      flex-wrap: wrap;
      gap: 4px;
      justify-content: space-between;
      pointer-events: none;
      z-index: 20;
    }
    .hud-tag {
      background: rgba(10, 24, 46, 0.88);
      border: 1px solid var(--border-bright);
      backdrop-filter: blur(4px);
      padding: 2px 6px;
      border-radius: 5px;
      display: flex;
      flex-direction: column;
      pointer-events: auto;
    }
    .ht-lbl {
      font-size: 7px;
      font-weight: 700;
      color: var(--text-dim);
      letter-spacing: 0.4px;
    }
    .ht-val {
      font-size: 10px;
      font-weight: 800;
      color: var(--cyan);
    }

    /* Failsafe Reason Banner */
    .fs-banner {
      position: absolute;
      top: 44px;
      left: 8px;
      right: 8px;
      z-index: 24;
      display: none;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      padding: 5px 8px;
      border-radius: 6px;
      background: rgba(127, 29, 29, 0.92);
      border: 1px solid #F87171;
      color: #FEF2F2;
      font-size: 10px;
      font-weight: 800;
      box-shadow: 0 4px 12px rgba(0, 0, 0, 0.5);
    }
    .fs-banner.info {
      background: rgba(0, 82, 180, 0.92);
      border-color: var(--cyan);
    }
    .fs-banner-btn {
      padding: 3px 7px;
      border-radius: 4px;
      border: 1px solid rgba(255, 255, 255, 0.4);
      background: rgba(0, 0, 0, 0.35);
      color: #fff;
      font-size: 9px;
      font-weight: 800;
      cursor: pointer;
    }

    /* Bottom-left Map Tap-WP Quick Bar */
    .wp-tap-bar {
      position: absolute;
      left: 6px;
      bottom: 8px;
      z-index: 22;
      display: flex;
      align-items: center;
      gap: 4px;
      flex-wrap: wrap;
      max-width: calc(100% - 52px);
    }
    .wp-chip {
      background: rgba(10, 24, 46, 0.92);
      border: 1px solid var(--border-bright);
      color: var(--text);
      font-size: 10px;
      font-weight: 800;
      padding: 5px 8px;
      border-radius: 6px;
      cursor: pointer;
      display: flex;
      align-items: center;
      gap: 3px;
    }
    .wp-chip.active {
      background: linear-gradient(135deg, var(--azure), var(--azure-bright));
      border-color: var(--cyan-bright);
      color: #fff;
      box-shadow: 0 0 12px rgba(20, 200, 247, 0.45);
    }
    .wp-chip.go {
      background: rgba(16, 185, 129, 0.22);
      border-color: #10B981;
      color: #34D399;
    }
    .wp-chip.stop {
      background: rgba(239, 68, 68, 0.22);
      border-color: #EF4444;
      color: #FCA5A5;
    }

    /* Floating map actions */
    .map-floating-bar {
      position: absolute;
      right: 6px;
      bottom: 8px;
      display: flex;
      flex-direction: column;
      gap: 4px;
      z-index: 20;
    }
    .map-fab {
      width: 30px;
      height: 30px;
      background: rgba(10, 24, 46, 0.92);
      border: 1px solid var(--border-bright);
      border-radius: 6px;
      color: var(--text);
      font-size: 12px;
      font-weight: 800;
      display: flex;
      align-items: center;
      justify-content: center;
      cursor: pointer;
    }
    .map-fab:active {
      background: var(--azure-bright);
      transform: scale(0.92);
    }

    /* ── SLIDE-OVER DRAWERS (MISSION BUILDER / FAILSAFE) ───── */
    .viewport-drawer {
      position: absolute;
      inset: 0;
      z-index: 40;
      background: rgba(4, 13, 27, 0.96);
      backdrop-filter: blur(10px);
      display: none;
      flex-direction: column;
      overflow: hidden;
    }
    .viewport-drawer.open {
      display: flex;
    }
    .drawer-hdr {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 6px 10px;
      background: linear-gradient(90deg, rgba(0, 59, 142, 0.45), rgba(10, 24, 46, 0.95));
      border-bottom: 1px solid var(--border-bright);
      flex-shrink: 0;
      gap: 6px;
    }
    .drawer-title {
      font-size: 11px;
      font-weight: 900;
      letter-spacing: 0.6px;
      color: var(--cyan);
    }
    .drawer-meta {
      font-size: 10px;
      font-weight: 700;
      color: var(--text-dim);
    }
    .drawer-close {
      background: rgba(239, 68, 68, 0.2);
      border: 1px solid #EF4444;
      color: #FCA5A5;
      border-radius: 5px;
      padding: 3px 8px;
      font-size: 10px;
      font-weight: 800;
      cursor: pointer;
    }
    .drawer-body {
      flex: 1;
      overflow-y: auto;
      touch-action: pan-y;
      padding: 8px;
      display: flex;
      flex-direction: column;
      gap: 7px;
    }
    .sec-box {
      background: rgba(10, 24, 46, 0.85);
      border: 1px solid var(--border);
      border-radius: 7px;
      padding: 7px;
      display: flex;
      flex-direction: column;
      gap: 5px;
    }
    .sec-lbl {
      font-size: 9px;
      font-weight: 800;
      color: var(--cyan);
      letter-spacing: 0.5px;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }
    .row-wrap {
      display: flex;
      flex-wrap: wrap;
      gap: 4px;
      align-items: center;
    }
    .mini-btn {
      padding: 5px 8px;
      font-size: 10px;
      font-weight: 800;
      border-radius: 5px;
      border: 1px solid var(--border-bright);
      background: #0D203D;
      color: var(--text);
      cursor: pointer;
      flex-shrink: 0;
    }
    .mini-btn.primary {
      background: linear-gradient(135deg, var(--azure), var(--azure-bright));
      border-color: var(--cyan);
      color: #fff;
    }
    .mini-btn.success {
      background: rgba(16, 185, 129, 0.22);
      border-color: #10B981;
      color: #34D399;
    }
    .mini-btn.warn {
      background: rgba(245, 158, 11, 0.2);
      border-color: #F59E0B;
      color: #FBBF24;
    }
    .mini-btn.danger {
      background: rgba(239, 68, 68, 0.2);
      border-color: #EF4444;
      color: #FCA5A5;
    }
    .mini-btn.active {
      background: var(--azure-bright);
      border-color: var(--cyan-bright);
      color: #fff;
    }
    .mini-inp {
      background: #030A16;
      border: 1px solid var(--border-bright);
      border-radius: 5px;
      color: var(--text);
      font-size: 11px;
      padding: 4px 6px;
      min-width: 0;
      flex: 1;
    }
    .mini-sel {
      background: #030A16;
      border: 1px solid var(--border-bright);
      border-radius: 5px;
      color: var(--text);
      font-size: 10px;
      padding: 4px 6px;
    }
    .wp-list {
      display: flex;
      flex-direction: column;
      gap: 3px;
      max-height: 140px;
      overflow-y: auto;
      touch-action: pan-y;
    }
    .wp-item {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 4px;
      background: #051123;
      border: 1px solid var(--border);
      border-radius: 5px;
      padding: 4px 6px;
      font-size: 10px;
    }
    .wp-item.selected {
      border-color: var(--cyan);
      background: rgba(0, 122, 217, 0.18);
    }
    .wp-badge {
      background: linear-gradient(135deg, var(--azure), var(--cyan));
      color: #030A16;
      font-weight: 900;
      font-size: 9px;
      padding: 2px 5px;
      border-radius: 4px;
      min-width: 26px;
      text-align: center;
    }
    .wp-coords {
      flex: 1;
      font-family: monospace;
      font-size: 10px;
      color: var(--text);
      cursor: pointer;
    }
    .wp-dist {
      font-size: 9px;
      color: var(--cyan);
      font-weight: 700;
    }
    .wp-act {
      background: #0D203D;
      border: 1px solid var(--border-bright);
      color: var(--text);
      border-radius: 4px;
      padding: 2px 5px;
      font-size: 10px;
      font-weight: 800;
      cursor: pointer;
    }
    .chk-pill {
      display: flex;
      align-items: center;
      gap: 4px;
      font-size: 10px;
      font-weight: 700;
      color: var(--text);
      background: #051123;
      border: 1px solid var(--border);
      padding: 4px 7px;
      border-radius: 5px;
      cursor: pointer;
    }
    .prog-track {
      width: 100%;
      height: 6px;
      background: #040D1B;
      border-radius: 4px;
      overflow: hidden;
      border: 1px solid var(--border);
    }
    .prog-fill {
      height: 100%;
      width: 0%;
      background: linear-gradient(90deg, var(--azure), var(--cyan-bright));
      transition: width 0.3s;
    }

    /* ── 3. ACTIONS & SAFETY (RIGHT THUMB) ──────────────────── */
    .panel-actions {
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      overflow-y: auto;
    }
    .btn-emergency {
      background: rgba(239, 68, 68, 0.22);
      border: 2px solid var(--danger);
      border-radius: 8px;
      color: #FCA5A5;
      font-weight: 900;
      cursor: pointer;
      display: flex;
      align-items: center;
      justify-content: center;
      gap: 4px;
      touch-action: none;
      min-height: 36px;
      font-size: 13px;
      letter-spacing: 0.8px;
      flex-shrink: 0;
    }
    .btn-emergency:active {
      background: var(--danger);
      color: #fff;
      transform: scale(0.97);
    }
    .winch-bar {
      display: grid;
      grid-template-columns: 1fr 1fr 1fr;
      gap: 4px;
      min-height: 32px;
      flex-shrink: 0;
    }
    .btn-net {
      border-radius: 5px;
      border: 1px solid var(--border-bright);
      background: #0D1F3C;
      color: var(--text);
      font-size: 9px;
      font-weight: 800;
      cursor: pointer;
      display: flex;
      align-items: center;
      justify-content: center;
      touch-action: none;
    }
    .btn-net.expand {
      border-color: #059669;
      background: rgba(16, 185, 129, 0.14);
      color: #34D399;
    }
    .btn-net.contract {
      border-color: #D97706;
      background: rgba(245, 158, 11, 0.14);
      color: #FBBF24;
    }
    .btn-net.stop {
      border-color: #475569;
      color: #CBD5E1;
    }
    .btn-net:active {
      transform: scale(0.95);
      filter: brightness(1.2);
    }
    .speed-bar {
      display: flex;
      flex-direction: column;
      gap: 3px;
      flex-shrink: 0;
    }
    .speed-title {
      font-size: 8px;
      font-weight: 800;
      color: var(--text-dim);
      display: flex;
      justify-content: space-between;
    }
    .speed-btns {
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 3px;
    }
    .spd-btn {
      padding: 4px 0;
      font-size: 9px;
      font-weight: 800;
      background: #0D1F3C;
      border: 1px solid var(--border-bright);
      color: var(--text-dim);
      border-radius: 4px;
      cursor: pointer;
      text-align: center;
    }
    .spd-btn.active {
      background: linear-gradient(135deg, var(--azure), var(--azure-bright));
      color: #fff;
      border-color: var(--cyan);
    }
    .quick-nav-grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 4px;
      flex-shrink: 0;
    }
    .q-btn {
      padding: 5px 2px;
      font-size: 9px;
      font-weight: 800;
      border-radius: 5px;
      border: 1px solid var(--border-bright);
      background: #0D1F3C;
      color: var(--text);
      cursor: pointer;
      text-align: center;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .q-btn.rth {
      border-color: var(--cyan);
      color: var(--cyan-bright);
      background: rgba(20, 200, 247, 0.14);
    }
    .q-btn.active {
      background: linear-gradient(135deg, var(--azure), var(--azure-bright));
      border-color: var(--cyan-bright);
      color: #fff;
    }
    .q-btn:active {
      transform: scale(0.95);
    }

    /* ═════════════════════════════════════════════════════════ */
    /* LAYOUT: LANDSCAPE MODE (PREFERRED CONSOLE)                */
    /* ═════════════════════════════════════════════════════════ */
    @media (orientation: landscape) {
      .gs-body {
        display: grid;
        grid-template-columns: 194px 1fr 188px;
        grid-template-rows: 100%;
        padding: 5px max(8px, env(safe-area-inset-right)) 5px max(8px, env(safe-area-inset-left));
        gap: 6px;
      }
      .panel-drive { height: 100%; }
      .panel-viewport { height: 100%; }
      .panel-actions { height: 100%; }
    }

    /* ═════════════════════════════════════════════════════════ */
    /* LAYOUT: PORTRAIT MODE (VERTICAL STACK)                    */
    /* ═════════════════════════════════════════════════════════ */
    @media (orientation: portrait) {
      .indicators { display: none; }
      .gs-body {
        display: flex;
        flex-direction: column;
        padding: 6px;
        gap: 6px;
        height: calc(100% - 42px);
        overflow-y: auto;
      }
      .panel-viewport {
        height: 295px;
        flex-shrink: 0;
      }
      .panel-drive {
        flex: 1;
        min-height: 190px;
        padding: 8px;
      }
      .panel-actions {
        padding: 8px;
        gap: 6px;
        flex-shrink: 0;
      }
    }
  </style>
</head>
<body>

  <!-- Top Status Bar with Inline SWAMN Wave-Vortex SVG Logo -->
  <header>
    <div class="brand">
      <div class="brand-svg-wrap" title="SWAMN Autonomous Surface Vessel">
        <svg width="28" height="28" viewBox="0 0 64 64" fill="none" xmlns="http://www.w3.org/2000/svg" aria-label="SWAMN Logo">
          <defs>
            <linearGradient id="swWaveDeep" x1="8" y1="54" x2="54" y2="8" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stop-color="#003B8E"/>
              <stop offset="100%" stop-color="#007AD9"/>
            </linearGradient>
            <linearGradient id="swWaveCyan" x1="12" y1="48" x2="56" y2="16" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stop-color="#007AD9"/>
              <stop offset="100%" stop-color="#2CE0FF"/>
            </linearGradient>
          </defs>
          <path d="M18 14C29 6 47 10 51 25C52 30 49 35 45 37C46 29 41 21 31 19C26 18 22 16 18 14Z" fill="url(#swWaveDeep)"/>
          <path d="M10 28C11 16 24 10 37 15C30 16 22 21 19 29C17 34 15 38 10 28Z" fill="url(#swWaveCyan)"/>
          <path d="M14 43C8 33 11 20 23 17C19 23 18 32 23 39C27 45 35 49 44 48C33 54 20 52 14 43Z" fill="url(#swWaveCyan)"/>
          <path d="M23 50C17 41 18 29 26 22C24 29 25 38 33 43C39 47 47 46 53 41C47 52 32 56 23 50Z" fill="url(#swWaveDeep)"/>
          <path d="M35 42C42 42 48 37 51 30C53 34 52 40 47 43C43 45 38 44 35 42Z" fill="#14C8F7"/>
          <ellipse cx="47" cy="11" rx="3.2" ry="1.8" transform="rotate(-18 47 11)" fill="#14C8F7"/>
          <ellipse cx="55" cy="18" rx="2.4" ry="4" transform="rotate(-22 55 18)" fill="#2CE0FF"/>
          <ellipse cx="58" cy="28" rx="2.1" ry="3.5" transform="rotate(-8 58 28)" fill="#14C8F7"/>
          <ellipse cx="56" cy="37" rx="1.8" ry="3" transform="rotate(14 56 37)" fill="#007AD9"/>
        </svg>
        <svg width="78" height="17" viewBox="0 0 132 28" fill="none" xmlns="http://www.w3.org/2000/svg" aria-label="SWAMN">
          <!-- S -->
          <path d="M21 6H9C6.2 6 4 7.8 4 10.3C4 12.7 6 14 9 14H16.5C19.5 14 21.5 15.6 21.5 18.2C21.5 20.8 19.3 22.5 16.5 22.5H4" stroke="#F0F7FF" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>
          <!-- W -->
          <path d="M28 6L33.5 22.5L39.5 10L45.5 22.5L51 6" stroke="#F0F7FF" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>
          <!-- Stylized A with Cyan Droplet -->
          <path d="M58 22.5L67 6L76 22.5" stroke="#F0F7FF" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>
          <path d="M67 13.8C67 13.8 69.7 17.1 69.7 19C69.7 20.5 68.5 21.7 67 21.7C65.5 21.7 64.3 20.5 64.3 19C64.3 17.1 67 13.8 67 13.8Z" fill="#14C8F7"/>
          <!-- M -->
          <path d="M84 22.5V6L92.5 16.5L101 6V22.5" stroke="#F0F7FF" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>
          <!-- N -->
          <path d="M110 22.5V6L124 22.5V6" stroke="#F0F7FF" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>
      </div>
      <span class="hud-badge">PI 5</span>
      <button id="btn-fullscreen" class="btn-fs" onclick="toggleFullscreen()" title="Toggle Fullscreen">
        ⛶ <span>FULL</span>
      </button>
    </div>

    <!-- Center View Switcher -->
    <div class="view-switcher">
      <button id="sw-map" class="sw-btn active" onclick="setViewMode('map')">🗺️ MAP</button>
      <button id="sw-cam" class="sw-btn" onclick="setViewMode('cam')">📷 CAM</button>
      <button id="sw-mission" class="sw-btn" onclick="openDrawer('mission')">📍 WPs (<span id="hdr-wp-cnt">0</span>)</button>
      <button id="sw-safety" class="sw-btn" onclick="openDrawer('safety')">🛡️ SAFE</button>
    </div>

    <!-- Live 5-Min Idle Auto-RTH Countdown & Health Indicators -->
    <div class="header-right">
      <button id="idle-countdown-pill" class="idle-pill" onclick="pingIdleTimer()" title="Tap to Reset 5-Min Auto-RTH Idle Timer">
        ⏱️ <span id="idle-countdown-txt">05:00</span>
      </button>
      <div class="indicators">
        <div id="ind-motor" class="pill dot">MOT</div>
        <div id="ind-net"   class="pill dot">NET</div>
        <div id="ind-gps"   class="pill dot">GPS</div>
        <div id="ind-cam"   class="pill dot">CAM</div>
      </div>
    </div>
  </header>

  <!-- Ground Station Main Body -->
  <div class="gs-body">
    <!-- ── 1. STEERING / DRIVE PANEL (LEFT THUMB) ──────────────── -->
    <div class="panel-drive panel-card">
      <div class="sub-switcher">
        <button id="sub-joy" class="sub-btn active" onclick="setDriveInput('joy')">JOYSTICK</button>
        <button id="sub-dpad" class="sub-btn" onclick="setDriveInput('dpad')">D-PAD</button>
      </div>

      <!-- Rock-Solid Virtual Thumb Joystick -->
      <div id="joy-container" class="joy-wrap">
        <div id="joy-base" class="joystick-base">
          <div id="joy-knob" class="joystick-knob"></div>
        </div>
      </div>

      <!-- Tactile D-Pad -->
      <div id="dpad-container" class="dpad-wrap" style="display:none;">
        <div class="dpad-row">
          <button class="btn-dpad" id="btn-fwd">▲<span>FWD</span></button>
        </div>
        <div class="dpad-row">
          <button class="btn-dpad" id="btn-left">◀<span>L</span></button>
          <button class="btn-dpad" id="btn-center-stop" style="background:#450a0a; border-color:#991b1b; color:#fca5a5;">⏹</button>
          <button class="btn-dpad" id="btn-right">▶<span>R</span></button>
        </div>
        <div class="dpad-row">
          <button class="btn-dpad" id="btn-rev">▼<span>REV</span></button>
        </div>
      </div>

      <!-- Motor Power Readouts -->
      <div class="motor-meters">
        <div class="meter-box"><span>L-MOT</span><span id="disp-left" class="meter-val">0%</span></div>
        <div class="meter-box"><span>R-MOT</span><span id="disp-right" class="meter-val">0%</span></div>
      </div>
    </div>

    <!-- ── 2. CENTER VIEWPORT (MAP / CAMERA / DRAWERS) ─────────── -->
    <div class="panel-viewport">
      <!-- Map & Vector Radar -->
      <div id="map-viewport" class="viewport-box">
        <canvas id="radar-canvas"></canvas>
        <div id="leaflet-map"></div>

        <!-- HUD Tag Overlay -->
        <div class="map-hud-overlay">
          <div class="hud-tag">
            <span class="ht-lbl">TRAIL</span>
            <span id="hud-dist" class="ht-val">0.0 m</span>
          </div>
          <div class="hud-tag">
            <span class="ht-lbl">TO HOME</span>
            <span id="hud-to-home" class="ht-val">--</span>
          </div>
          <div class="hud-tag">
            <span class="ht-lbl">SPEED</span>
            <span id="hud-spd" class="ht-val">0.0 km/h</span>
          </div>
          <div class="hud-tag">
            <span class="ht-lbl">MODE</span>
            <span id="hud-mode" class="ht-val" style="color:var(--cyan);">MANUAL</span>
          </div>
          <div class="hud-tag">
            <span class="ht-lbl">GPS</span>
            <span id="hud-fix" class="ht-val" style="color:#ef4444;">WAIT</span>
          </div>
        </div>

        <!-- Failsafe / E-STOP Alert Banner -->
        <div id="fs-banner" class="fs-banner">
          <span id="fs-banner-txt">⚠️ AUTO-RTH ACTIVE</span>
          <div class="row-wrap">
            <button class="fs-banner-btn" onclick="pingIdleTimer()">✋ I'm Here</button>
            <button class="fs-banner-btn" onclick="cancelActiveFailsafe()">✕ Stop/Resume</button>
          </div>
        </div>

        <!-- Bottom-Left Tap-to-Place WP Quick Bar -->
        <div class="wp-tap-bar">
          <button id="btn-tap-wp" class="wp-chip" onclick="toggleWpTapMode()">🎯 TAP WP: OFF</button>
          <button id="btn-tap-undo" class="wp-chip" style="display:none;" onclick="undoWaypoint()">↩</button>
          <button id="btn-tap-boat" class="wp-chip" style="display:none;" onclick="addBoatWaypoint()">+Boat</button>
          <button id="btn-tap-run" class="wp-chip go" style="display:none;" onclick="startMission()">▶ RUN (<span id="tap-wp-cnt">0</span>)</button>
          <button id="btn-tap-stop" class="wp-chip stop" style="display:none;" onclick="stopMission()">⏹ STOP WP</button>
        </div>

        <!-- Map Float Controls -->
        <div class="map-floating-bar">
          <button class="map-fab" title="Recenter on Boat / Home" onclick="centerMapOnVessel()">🎯</button>
          <button class="map-fab" title="Center on My Phone Location" onclick="centerOnPhone()">📱</button>
          <button class="map-fab" title="Zoom In" onclick="zoomMap(1.4)">➕</button>
          <button class="map-fab" title="Zoom Out" onclick="zoomMap(0.7)">➖</button>
          <button class="map-fab" id="fab-layer" title="Toggle Map Layer" onclick="toggleMapLayer()">🛰️</button>
        </div>
      </div>

      <!-- Live Video Feed -->
      <div id="cam-viewport" class="viewport-box" style="display:none;">
        <img id="camera-stream" src="" alt="Live Camera Feed">
        <button class="cam-snap-btn" onclick="captureCamSnap()">📸 SNAP</button>
      </div>

      <!-- ── DRAWER A: PHONE-DIRECT WAYPOINT MISSION BUILDER ────── -->
      <div id="mission-drawer" class="viewport-drawer">
        <div class="drawer-hdr">
          <div>
            <div class="drawer-title">📍 WAYPOINT MISSION BUILDER</div>
            <div class="drawer-meta" id="mission-summary">0 WPs · 0.0 m route · Est --</div>
          </div>
          <button class="drawer-close" onclick="closeDrawers()">✕ MAP</button>
        </div>
        <div class="drawer-body">
          <!-- Tap & Quick Add -->
          <div class="sec-box">
            <div class="sec-lbl">
              <span>ADD WAYPOINTS (WORKS ONLINE &amp; OFFLINE RADAR)</span>
              <span id="patrol-status-txt" style="color:var(--text-dim);">IDLE</span>
            </div>
            <div class="row-wrap">
              <button class="mini-btn primary" onclick="enableTapAndShowMap()">🎯 Tap Map/Radar</button>
              <button class="mini-btn" onclick="addBoatWaypoint()">📍 +Boat Pos</button>
              <button class="mini-btn" onclick="addPhoneWaypoint()">📱 +Phone GPS</button>
              <button class="mini-btn warn" onclick="undoWaypoint()">↩ Undo</button>
              <button class="mini-btn danger" onclick="clearWaypoints()">🗑️ Clear</button>
            </div>
            <div class="row-wrap">
              <input id="wp-lat-in" class="mini-inp" type="number" step="any" placeholder="Lat (e.g. 12.9716)">
              <input id="wp-lon-in" class="mini-inp" type="number" step="any" placeholder="Lon (e.g. 77.5946)">
              <button class="mini-btn primary" onclick="addManualWaypoint()">+ Add</button>
            </div>
          </div>

          <!-- Quick Pattern Generator -->
          <div class="sec-box">
            <div class="sec-lbl"><span>QUICK PATTERN GENERATOR</span><span>NO LAPTOP NEEDED</span></div>
            <div class="row-wrap">
              <select id="pat-anchor" class="mini-sel">
                <option value="boat">Anchor: Boat</option>
                <option value="home">Anchor: Home</option>
                <option value="center">Anchor: Map/Radar</option>
              </select>
              <input id="pat-size" class="mini-inp" type="number" value="25" min="5" max="500" style="max-width:64px;" title="Size / Distance (m)">
              <span style="font-size:10px;color:var(--text-dim);">m</span>
              <button class="mini-btn" onclick="generatePattern('outback')">↔ Out&amp;Back</button>
              <button class="mini-btn" onclick="generatePattern('box')">▦ Survey Box</button>
              <button class="mini-btn" onclick="generatePattern('orbit')">⭕ Orbit</button>
            </div>
          </div>

          <!-- Waypoint List -->
          <div class="sec-box">
            <div class="sec-lbl"><span>WAYPOINT LIST (TAP ROW TO FOCUS)</span><span id="wp-list-count">0 WPs</span></div>
            <div id="wp-list" class="wp-list">
              <div style="font-size:10px;color:var(--text-dim);padding:4px;">No waypoints yet. Tap Map/Radar or use Pattern Generator.</div>
            </div>
          </div>

          <!-- Execution Options & Presets -->
          <div class="sec-box">
            <div class="sec-lbl"><span>EXECUTION &amp; LOCAL PRESETS</span></div>
            <div class="row-wrap">
              <span style="font-size:10px;color:var(--text-dim);">Speed:</span>
              <select id="wp-speed" class="mini-sel" onchange="updateMissionSummary()">
                <option value="25">25%</option>
                <option value="45" selected>45%</option>
                <option value="65">65%</option>
                <option value="85">85%</option>
              </select>
              <span style="font-size:10px;color:var(--text-dim);">Arr:</span>
              <select id="wp-rad" class="mini-sel">
                <option value="2">2m</option>
                <option value="3" selected>3m</option>
                <option value="5">5m</option>
                <option value="8">8m</option>
              </select>
              <label class="chk-pill"><input type="checkbox" id="wp-loop" onchange="renderWaypointsAll()"> 🔁 Loop</label>
              <label class="chk-pill"><input type="checkbox" id="wp-rth-after" checked onchange="renderWaypointsAll()"> 🏠 RTH Finish</label>
            </div>
            <div class="row-wrap">
              <input id="preset-name" class="mini-inp" type="text" placeholder="Preset name...">
              <button class="mini-btn" onclick="saveMissionPreset()">💾 Save</button>
              <select id="preset-sel" class="mini-sel" style="max-width:115px;"><option value="">-- Presets --</option></select>
              <button class="mini-btn" onclick="loadMissionPreset()">📂 Load</button>
              <button class="mini-btn danger" onclick="deleteMissionPreset()">✕</button>
            </div>
            <div class="prog-track"><div id="patrol-prog-bar" class="prog-fill"></div></div>
            <div class="row-wrap">
              <button class="mini-btn success" style="flex:1;" onclick="startMission()">▶ START MISSION</button>
              <button class="mini-btn danger" style="flex:1;" onclick="stopMission()">⏹ STOP MISSION</button>
            </div>
          </div>
        </div>
      </div>

      <!-- ── DRAWER B: FAILSAFE & USEFUL COMMANDS ───────────────── -->
      <div id="safety-drawer" class="viewport-drawer">
        <div class="drawer-hdr">
          <div>
            <div class="drawer-title">🛡️ FAILSAFE &amp; AUTOPILOT COMMANDS</div>
            <div class="drawer-meta" id="safety-sub-txt">5-Min Idle Auto-RTH + Nav Assist</div>
          </div>
          <button class="drawer-close" onclick="closeDrawers()">✕ MAP</button>
        </div>
        <div class="drawer-body">
          <!-- Idle Auto-RTH & Toggles -->
          <div class="sec-box">
            <div class="sec-lbl">
              <span>5-MIN COMMAND-IDLE AUTO-RTH</span>
              <span id="fs-drawer-rem" style="color:var(--cyan);">05:00</span>
            </div>
            <div class="row-wrap">
              <button class="mini-btn primary" onclick="pingIdleTimer()">✋ I'm Here (Reset Timer)</button>
              <button class="mini-btn" id="idle-opt-60"  onclick="setIdleTimeout(60)">1m</button>
              <button class="mini-btn" id="idle-opt-180" onclick="setIdleTimeout(180)">3m</button>
              <button class="mini-btn active" id="idle-opt-300" onclick="setIdleTimeout(300)">5m</button>
              <button class="mini-btn" id="idle-opt-600" onclick="setIdleTimeout(600)">10m</button>
              <button class="mini-btn danger" id="idle-opt-0" onclick="setIdleTimeout(0)">OFF</button>
            </div>
            <div class="row-wrap">
              <label class="chk-pill"><input type="checkbox" id="fs-auto-home" checked onchange="pushFailsafeConfig()"> 📍 Auto-Home GPS</label>
              <label class="chk-pill"><input type="checkbox" id="fs-mission-rth" checked onchange="pushFailsafeConfig()"> 🏠 Mission RTH</label>
              <label class="chk-pill"><input type="checkbox" id="fs-geofence-rth" checked onchange="pushFailsafeConfig()"> 🛡️ Geofence RTH</label>
            </div>
          </div>

          <!-- Geofence -->
          <div class="sec-box">
            <div class="sec-lbl"><span>GEOFENCE SAFETY PERIMETER</span><span id="gf-status-lbl">DISARMED</span></div>
            <div class="row-wrap">
              <span style="font-size:10px;color:var(--text-dim);">Radius:</span>
              <input id="gf-radius" class="mini-inp" type="number" value="50" min="5" max="5000" style="max-width:74px;">
              <span style="font-size:10px;color:var(--text-dim);">m</span>
              <button class="mini-btn primary" onclick="armGeofence()">🛡️ Arm Here/Home</button>
              <button class="mini-btn danger" onclick="disarmGeofence()">🔓 Off</button>
            </div>
          </div>

          <!-- Steering Trim -->
          <div class="sec-box">
            <div class="sec-lbl"><span>DIFFERENTIAL STEERING TRIM</span><span id="trim-val-lbl">0</span></div>
            <div class="row-wrap">
              <span style="font-size:9px;color:var(--text-dim);">-20</span>
              <input id="trim-slider" type="range" min="-20" max="20" step="1" value="0" style="flex:1;" oninput="onTrimInput(this.value)" onchange="applyTrim(this.value)">
              <span style="font-size:9px;color:var(--text-dim);">+20</span>
              <button class="mini-btn" onclick="applyTrim(0)">Center</button>
            </div>
          </div>

          <!-- Heading Hold / Cruise / Orbit / Anchor / RTH -->
          <div class="sec-box">
            <div class="sec-lbl"><span>AUTOPILOT &amp; USEFUL COMMANDS</span><span id="extra-mode-lbl">NONE</span></div>
            <div class="row-wrap">
              <input id="hdg-target-in" class="mini-inp" type="number" min="0" max="359" placeholder="Deg (blank=cur)" style="max-width:105px;">
              <input id="hdg-speed-in" class="mini-inp" type="number" min="0" max="100" value="0" placeholder="Spd%" style="max-width:56px;">
              <button class="mini-btn primary" onclick="startHeadingHold()">🧭 Hold Hdg</button>
              <button class="mini-btn" onclick="stopExtraMode()">⏹</button>
            </div>
            <div class="row-wrap">
              <span style="font-size:10px;color:var(--text-dim);">Cruise%:</span>
              <input id="cruise-spd-in" class="mini-inp" type="number" min="10" max="100" value="45" style="max-width:60px;">
              <button class="mini-btn primary" onclick="startCruise()">⏩ Straight Cruise</button>
              <button class="mini-btn" onclick="stopExtraMode()">⏹</button>
            </div>
            <div class="row-wrap">
              <span style="font-size:10px;color:var(--text-dim);">Orbit R(m):</span>
              <input id="orbit-rad-in" class="mini-inp" type="number" min="3" max="200" value="12" style="max-width:56px;">
              <button class="mini-btn primary" onclick="startOrbit()">🌀 Orbit Here</button>
              <button class="mini-btn" onclick="stopExtraMode()">⏹</button>
            </div>
            <div class="row-wrap">
              <button class="mini-btn warn" id="btn-loiter" onclick="toggleLoiter()">⚓ Anchor / Loiter</button>
              <button class="mini-btn primary" onclick="triggerRTH(true)">🏠 Come Home Now</button>
              <button class="mini-btn danger" onclick="cancelRTH()">✕ Cancel RTH</button>
              <button class="mini-btn" onclick="alignBowNorth()">🧭 Bow=N(0°)</button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- ── 3. ACTIONS & SAFETY PANEL (RIGHT THUMB) ──────────────── -->
    <div class="panel-actions panel-card">
      <!-- Big Emergency Stop -->
      <button class="btn-emergency" onclick="emergencyStop(true)">
        <span>⚠️ ALL-STOP</span>
      </button>

      <!-- Net Winch -->
      <div class="winch-bar">
        <button class="btn-net expand" id="btn-net-exp" onpointerdown="startNet('expand')" onpointerup="stopNet()" onpointercancel="stopNet()" onlostpointercapture="stopNet()">⬇ EXP</button>
        <button class="btn-net stop" onclick="stopNet()">⏹</button>
        <button class="btn-net contract" id="btn-net-con" onpointerdown="startNet('contract')" onpointerup="stopNet()" onpointercancel="stopNet()" onlostpointercapture="stopNet()">⬆ CON</button>
      </div>

      <!-- Speed Presets -->
      <div class="speed-bar">
        <span class="speed-title">SPEED LIMIT: <b id="speed-label" style="color:var(--cyan);">40%</b></span>
        <div class="speed-btns">
          <button class="spd-btn" id="spd-btn-25" onclick="updateSpeed(25)">25%</button>
          <button class="spd-btn active" id="spd-btn-40" onclick="updateSpeed(40)">40%</button>
          <button class="spd-btn" id="spd-btn-65" onclick="updateSpeed(65)">65%</button>
          <button class="spd-btn" id="spd-btn-100" onclick="updateSpeed(100)">MAX</button>
        </div>
      </div>

      <!-- Quick Nav & Useful Actions -->
      <div class="quick-nav-grid">
        <button class="q-btn" onclick="setHome()">📍 SET HOME</button>
        <button class="q-btn rth" id="qbtn-rth" onclick="triggerRTH(false)">🏠 RTH NOW</button>
        <button class="q-btn" id="qbtn-hdg" onclick="quickHeadingHold()">🧭 HDG HOLD</button>
        <button class="q-btn" id="qbtn-cruise" onclick="quickCruise()">⏩ CRUISE</button>
        <button class="q-btn" id="qbtn-orbit" onclick="quickOrbit()">🌀 ORBIT</button>
        <button class="q-btn" onclick="openDrawer('mission')">📍 MISSION</button>
        <button class="q-btn" onclick="openDrawer('safety')">🛡️ FAILSAFE</button>
        <button class="q-btn" onclick="pingIdleTimer()">✋ I'M HERE</button>
        <button class="q-btn" onclick="clearTrail()">🗑️ CLEAR</button>
        <button class="q-btn" style="color:var(--cyan);" onclick="exportGpx()">📥 GPX</button>
      </div>
    </div>
  </div>

  <!-- ───────────────────────────────────────────────────────── -->
  <!-- JavaScript Controller Engine                               -->
  <!-- ───────────────────────────────────────────────────────── -->
  <script>
    // Global Drive State
    let maxSpeed = 40;
    let driveInterval = null;
    let currentLeft = 0;
    let currentRight = 0;
    let activeDirection = null;

    // View & Layer States
    let currentView = 'map'; // 'map' or 'cam'
    let activeDrawer = null; // null | 'mission' | 'safety'
    let currentLayer = 'satellite'; // 'satellite', 'google', 'osm', 'radar'

    // GPS, Trail & Telemetry State
    let trailPoints = [];
    let totalTrailDistanceM = 0;
    let startPoint = null;
    let homePoint = null;
    let currentVessel = null; // {lat, lon, speed, heading, fix}
    let phoneGeoPos = null;
    let motorStatus = {
      idle_rth_s: 300,
      idle_rem_s: 300,
      auto_home: true,
      mission_rth: true,
      geofence_rth: true,
      trim: 0,
      failsafe_reason: 'none',
      extra_mode: 'none',
      hold_heading: 0,
      rth_active: false,
      loiter_active: false,
      patrol_active: false,
      patrol_index: 0,
      patrol_total: 0,
      estop_latched: false,
      orbit_lat: null,
      orbit_lon: null,
      orbit_radius: 10
    };
    let geofenceState = { active: false, center_lat: 0, center_lon: 0, radius_m: 50 };

    // Waypoint Mission Builder State
    let missionWaypoints = [];
    let selectedWpIdx = -1;
    let wpTapMode = false;
    const PRESET_STORAGE_KEY = 'swamn_phone_missions_v1';

    // Canvas Radar State
    const canvas = document.getElementById('radar-canvas');
    const ctx = canvas.getContext('2d');
    let radarZoom = 2.5; // pixels per meter
    let panX = 0;
    let panY = 0;
    let isPanning = false;
    let panStartX = 0;
    let panStartY = 0;
    let panDownClientX = 0;
    let panDownClientY = 0;
    let panMoved = false;

    // Leaflet Multi-Layer & Markers State
    let leafletMapInstance = null;
    let leafletPolyline = null;
    let leafletBoatMarker = null;
    let leafletHomeMarker = null;
    let leafletWpPolyline = null;
    let leafletWpMarkers = [];
    let leafletOrbitCircle = null;
    let leafletFenceCircle = null;
    let esriSatLayer = null;
    let googleSatLayer = null;
    let osmLayer = null;
    let esriLabelsLayer = null;

    function vibrate(ms = 25) {
      if (window.navigator && window.navigator.vibrate) {
        window.navigator.vibrate(ms);
      }
    }

    // ─────────────────────────────────────────────────────────
    // 0. Fullscreen & Orientation Lock Engine
    // ─────────────────────────────────────────────────────────
    function isFullscreenActive() {
      return !!(
        document.fullscreenElement ||
        document.webkitFullscreenElement ||
        document.mozFullScreenElement ||
        document.msFullscreenElement
      );
    }

    function updateFsButton() {
      const fsBtn = document.getElementById('btn-fullscreen');
      if (!fsBtn) return;
      if (isFullscreenActive()) {
        fsBtn.classList.add('active');
        fsBtn.innerHTML = '🗗 <span>EXIT</span>';
      } else {
        fsBtn.classList.remove('active');
        fsBtn.innerHTML = '⛶ <span>FULL</span>';
      }
      setTimeout(() => {
        resizeRadarCanvas();
        if (leafletMapInstance) leafletMapInstance.invalidateSize();
      }, 150);
    }

    async function toggleFullscreen() {
      vibrate(20);
      try {
        if (!isFullscreenActive()) {
          const docEl = document.documentElement;
          if (docEl.requestFullscreen) {
            await docEl.requestFullscreen();
          } else if (docEl.webkitRequestFullscreen) {
            await docEl.webkitRequestFullscreen();
          } else if (docEl.mozRequestFullScreen) {
            await docEl.mozRequestFullScreen();
          } else if (docEl.msRequestFullscreen) {
            await docEl.msRequestFullscreen();
          } else {
            alert('To run borderless full-screen on iPhone:\\n1. Tap Share [↑] in Safari\\n2. Tap "Add to Home Screen"\\n3. Open SWAMN from Home Screen!');
            return;
          }
          if (screen.orientation && screen.orientation.lock) {
            screen.orientation.lock('landscape').catch(() => {});
          }
        } else {
          if (document.exitFullscreen) {
            await document.exitFullscreen();
          } else if (document.webkitExitFullscreen) {
            await document.webkitExitFullscreen();
          } else if (document.mozCancelFullScreen) {
            await document.mozCancelFullScreen();
          } else if (document.msExitFullscreen) {
            await document.msExitFullscreen();
          }
        }
      } catch (err) {
        console.warn('Fullscreen toggle:', err);
      }
      updateFsButton();
    }

    document.addEventListener('fullscreenchange', updateFsButton);
    document.addEventListener('webkitfullscreenchange', updateFsButton);
    document.addEventListener('mozfullscreenchange', updateFsButton);
    document.addEventListener('MSFullscreenChange', updateFsButton);

    // ─────────────────────────────────────────────────────────
    // 1. Rock-Solid Virtual Joystick (Multi-Guard Pointer Engine)
    // ─────────────────────────────────────────────────────────
    const joyBase = document.getElementById('joy-base');
    const joyKnob = document.getElementById('joy-knob');
    let jActive = false;
    let activeJoyPointerId = null;
    let activeDpadPointerId = null;
    let jCenterX = 0;
    let jCenterY = 0;
    const maxRadius = 45;

    function resetJoystickVisual() {
      jActive = false;
      activeJoyPointerId = null;
      joyKnob.style.transform = 'translate(-50%, -50%)';
    }

    function forceStopAllControls() {
      resetJoystickVisual();
      activeDpadPointerId = null;
      document.querySelectorAll('.btn-dpad.pressed').forEach(b => b.classList.remove('pressed'));
      if (currentLeft !== 0 || currentRight !== 0 || driveInterval !== null || driveInFlight) {
        stopDrive();
      }
    }

    function onJoyPointerDown(e) {
      e.preventDefault();
      if (jActive && activeJoyPointerId !== null && e.pointerId !== activeJoyPointerId) return;
      jActive = true;
      activeJoyPointerId = e.pointerId;
      try { joyBase.setPointerCapture(e.pointerId); } catch (_) {}

      const rect = joyBase.getBoundingClientRect();
      jCenterX = rect.left + rect.width / 2;
      jCenterY = rect.top + rect.height / 2;

      vibrate(20);
      onJoyPointerMove(e, true);

      clearInterval(driveInterval);
      driveInterval = setInterval(() => {
        if (jActive) sendDrive(currentLeft, currentRight);
        else clearInterval(driveInterval);
      }, 220);
    }

    function onJoyPointerMove(e, force = false) {
      if (!jActive) return;
      if (activeJoyPointerId !== null && e.pointerId !== activeJoyPointerId) return;
      if (e.pointerType === 'mouse' && e.buttons === 0) {
        onJoyPointerUp(e);
        return;
      }
      e.preventDefault();

      const dx = e.clientX - jCenterX;
      const dy = e.clientY - jCenterY;

      const dist = Math.min(Math.hypot(dx, dy), maxRadius);
      const angle = Math.atan2(dy, dx);

      const kX = Math.cos(angle) * dist;
      const kY = Math.sin(angle) * dist;

      joyKnob.style.transform = `translate(calc(-50% + ${kX}px), calc(-50% + ${kY}px))`;

      const nx = kX / maxRadius;
      const ny = -kY / maxRadius;

      if (dist < 4) {
        currentLeft = 0;
        currentRight = 0;
        sendDrive(0, 0, true);
        return;
      }

      const mag = Math.min(1, Math.hypot(nx, ny));
      const dir = (Math.abs(ny) < 0.15 || ny >= 0) ? 1 : -1;
      let left = 0;
      let right = 0;
      if (Math.abs(nx) < 0.15) {
        left = ny * maxSpeed;
        right = ny * maxSpeed;
      } else if (nx > 0) {
        left = dir * mag * maxSpeed;
        right = 0;
      } else {
        left = 0;
        right = dir * mag * maxSpeed;
      }

      left = Math.max(-100, Math.min(100, left));
      right = Math.max(-100, Math.min(100, right));

      sendDrive(left, right, force);
    }

    function onJoyPointerUp(e) {
      if (!jActive) return;
      if (activeJoyPointerId !== null && e && e.pointerId !== undefined && e.pointerId !== activeJoyPointerId) return;
      try { joyBase.releasePointerCapture(e.pointerId); } catch (_) {}
      resetJoystickVisual();
      stopDrive();
    }

    joyBase.addEventListener('pointerdown', onJoyPointerDown);
    joyBase.addEventListener('pointermove', onJoyPointerMove);
    joyBase.addEventListener('pointerup', onJoyPointerUp);
    joyBase.addEventListener('pointercancel', onJoyPointerUp);
    joyBase.addEventListener('lostpointercapture', () => {
      if (jActive) {
        resetJoystickVisual();
        stopDrive();
      }
    });
    joyBase.addEventListener('contextmenu', (e) => { e.preventDefault(); forceStopAllControls(); });
    joyBase.addEventListener('touchend', (e) => {
      if (jActive && (!e.touches || e.touches.length === 0)) {
        resetJoystickVisual();
        stopDrive();
      }
    }, { passive: true });
    joyBase.addEventListener('touchcancel', () => {
      if (jActive) {
        resetJoystickVisual();
        stopDrive();
      }
    }, { passive: true });

    // Global safety net: if mobile browser steals gesture, switches app, or drops pointerup outside joyBase
    window.addEventListener('pointerup', (e) => {
      if (jActive && (activeJoyPointerId === null || e.pointerId === activeJoyPointerId)) onJoyPointerUp(e);
      if (activeDirection && (activeDpadPointerId === null || e.pointerId === activeDpadPointerId)) forceStopAllControls();
    });
    window.addEventListener('pointercancel', forceStopAllControls);
    window.addEventListener('touchend', (e) => {
      if ((jActive || activeDirection) && (!e.touches || e.touches.length === 0)) forceStopAllControls();
    }, { passive: true });
    window.addEventListener('touchcancel', forceStopAllControls, { passive: true });
    window.addEventListener('blur', forceStopAllControls);
    window.addEventListener('pagehide', forceStopAllControls);
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) forceStopAllControls();
    });

    // ─────────────────────────────────────────────────────────
    // 2. Drive & D-Pad Controls
    // ─────────────────────────────────────────────────────────
    function setDriveInput(mode) {
      document.getElementById('sub-joy').classList.toggle('active', mode === 'joy');
      document.getElementById('sub-dpad').classList.toggle('active', mode === 'dpad');
      document.getElementById('joy-container').style.display = (mode === 'joy') ? 'flex' : 'none';
      document.getElementById('dpad-container').style.display = (mode === 'dpad') ? 'flex' : 'none';
      forceStopAllControls();
      vibrate(20);
    }

    function setupDpadBtn(id, getSpeeds) {
      const btn = document.getElementById(id);
      if (!btn) return;

      const start = (e) => {
        e.preventDefault();
        vibrate(25);
        btn.classList.add('pressed');
        activeDirection = id;
        activeDpadPointerId = e.pointerId;
        try { btn.setPointerCapture(e.pointerId); } catch (_) {}
        const [l, r] = getSpeeds();
        sendDrive(l, r, true);
        clearInterval(driveInterval);
        driveInterval = setInterval(() => {
          if (activeDirection === id) {
            const [l2, r2] = getSpeeds();
            sendDrive(l2, r2);
          } else {
            clearInterval(driveInterval);
          }
        }, 220);
      };

      const stop = (e) => {
        if (e && e.cancelable) e.preventDefault();
        if (activeDpadPointerId !== null && e && e.pointerId !== undefined && e.pointerId !== activeDpadPointerId) return;
        try { if (e && e.pointerId !== undefined) btn.releasePointerCapture(e.pointerId); } catch (_) {}
        btn.classList.remove('pressed');
        if (activeDirection === id) {
          activeDpadPointerId = null;
          stopDrive();
        }
      };

      btn.addEventListener('pointerdown', start);
      btn.addEventListener('pointerup', stop);
      btn.addEventListener('pointercancel', stop);
      btn.addEventListener('lostpointercapture', () => {
        btn.classList.remove('pressed');
        if (activeDirection === id) {
          activeDpadPointerId = null;
          stopDrive();
        }
      });
      btn.addEventListener('contextmenu', (e) => { e.preventDefault(); stop(e); });
      btn.addEventListener('pointerleave', (e) => {
        try { if (btn.hasPointerCapture && btn.hasPointerCapture(e.pointerId)) return; } catch (_) {}
        stop(e);
      });
    }

    setupDpadBtn('btn-fwd',   () => [maxSpeed, maxSpeed]);
    setupDpadBtn('btn-rev',   () => [-maxSpeed, -maxSpeed]);
    setupDpadBtn('btn-left',  () => [0, maxSpeed]);
    setupDpadBtn('btn-right', () => [maxSpeed, 0]);
    document.getElementById('btn-center-stop').addEventListener('click', () => emergencyStop(true));

    function updateSpeed(val) {
      maxSpeed = parseInt(val, 10);
      document.getElementById('speed-label').innerText = maxSpeed + '%';
      [25, 40, 65, 100].forEach(spd => {
        const btn = document.getElementById(`spd-btn-${spd}`);
        if (btn) btn.classList.toggle('active', spd === maxSpeed);
      });
      vibrate(15);
    }

    let lastSentLeft = null;
    let lastSentRight = null;
    let lastDriveTime = 0;
    const driveSid = Math.floor(Math.random() * 65000) + 1;
    let driveSeq = 0;
    let driveInFlight = false;
    let pendingDrive = null;
    let driveAbortCtrl = null;

    function dispatchDriveFetch(l, r) {
      if (!jActive && !activeDirection && (l !== 0 || r !== 0)) return;
      const seq = ++driveSeq;
      lastSentLeft = l;
      lastSentRight = r;
      lastDriveTime = Date.now();
      driveInFlight = true;
      driveAbortCtrl = (typeof AbortController !== 'undefined') ? new AbortController() : null;
      const opts = driveAbortCtrl ? { signal: driveAbortCtrl.signal } : {};

      fetch(`/api/drive?left=${l}&right=${r}&sid=${driveSid}&seq=${seq}`, opts)
        .catch(() => {})
        .finally(() => {
          driveInFlight = false;
          if (pendingDrive && (jActive || activeDirection)) {
            const next = pendingDrive;
            pendingDrive = null;
            dispatchDriveFetch(next.l, next.r);
          } else {
            pendingDrive = null;
          }
        });
    }

    function sendDrive(left, right, force = false) {
      const targetLeft = Math.round(left);
      const targetRight = Math.round(right);
      const now = Date.now();

      currentLeft = targetLeft;
      currentRight = targetRight;
      document.getElementById('disp-left').innerText = currentLeft + '%';
      document.getElementById('disp-right').innerText = currentRight + '%';

      if (!force && targetLeft === lastSentLeft && targetRight === lastSentRight && (now - lastDriveTime < 300)) {
        return;
      }
      if (!force && (now - lastDriveTime < 75)) {
        return;
      }
      if (targetLeft === 0 && targetRight === 0) {
        pendingDrive = null;
        if (!jActive && !activeDirection) {
          stopDrive();
          return;
        }
      }
      if (driveInFlight) {
        pendingDrive = { l: targetLeft, r: targetRight };
        return;
      }
      dispatchDriveFetch(targetLeft, targetRight);
    }

    function stopDrive() {
      clearInterval(driveInterval);
      driveInterval = null;
      resetJoystickVisual();
      activeDirection = null;
      activeDpadPointerId = null;
      document.querySelectorAll('.btn-dpad.pressed').forEach(b => b.classList.remove('pressed'));
      pendingDrive = null;
      if (driveAbortCtrl) {
        try { driveAbortCtrl.abort(); } catch (_) {}
        driveAbortCtrl = null;
      }
      driveInFlight = false;
      currentLeft = 0;
      currentRight = 0;
      lastSentLeft = 0;
      lastSentRight = 0;
      lastDriveTime = Date.now();
      document.getElementById('disp-left').innerText = '0%';
      document.getElementById('disp-right').innerText = '0%';
      const seq = ++driveSeq;
      fetch(`/api/stop?sid=${driveSid}&seq=${seq}`).catch(() => {});
    }

    function emergencyStop(isEstop = true) {
      vibrate(55);
      clearInterval(driveInterval);
      driveInterval = null;
      resetJoystickVisual();
      activeDirection = null;
      activeDpadPointerId = null;
      document.querySelectorAll('.btn-dpad.pressed').forEach(b => b.classList.remove('pressed'));
      pendingDrive = null;
      if (driveAbortCtrl) {
        try { driveAbortCtrl.abort(); } catch (_) {}
        driveAbortCtrl = null;
      }
      driveInFlight = false;
      currentLeft = 0;
      currentRight = 0;
      lastSentLeft = 0;
      lastSentRight = 0;
      lastDriveTime = Date.now();
      document.getElementById('disp-left').innerText = '0%';
      document.getElementById('disp-right').innerText = '0%';
      const seq = ++driveSeq;
      const q = isEstop ? '&estop=1' : '';
      fetch(`/api/stop?sid=${driveSid}&seq=${seq}${q}`)
        .then(() => pollMotorStatus())
        .catch(() => {});
    }

    function startNet(cmd) {
      vibrate(30);
      fetch(`/api/net?cmd=${cmd}`).catch(() => {});
    }
    function stopNet() {
      fetch('/api/net?cmd=stop').catch(() => {});
    }

    // ─────────────────────────────────────────────────────────
    // 3. View Switcher & Drawers
    // ─────────────────────────────────────────────────────────
    function closeDrawers() {
      activeDrawer = null;
      document.getElementById('mission-drawer').classList.remove('open');
      document.getElementById('safety-drawer').classList.remove('open');
      document.getElementById('sw-mission').classList.remove('active');
      document.getElementById('sw-safety').classList.remove('active');
      document.getElementById('sw-map').classList.toggle('active', currentView === 'map');
      document.getElementById('sw-cam').classList.toggle('active', currentView === 'cam');
    }

    function openDrawer(name) {
      vibrate(15);
      if (activeDrawer === name) {
        closeDrawers();
        return;
      }
      activeDrawer = name;
      document.getElementById('mission-drawer').classList.toggle('open', name === 'mission');
      document.getElementById('safety-drawer').classList.toggle('open', name === 'safety');
      document.getElementById('sw-mission').classList.toggle('active', name === 'mission');
      document.getElementById('sw-safety').classList.toggle('active', name === 'safety');
      document.getElementById('sw-map').classList.remove('active');
      document.getElementById('sw-cam').classList.remove('active');
      if (name === 'mission') {
        renderWpList();
        refreshPresetDropdown();
      }
    }

    function setViewMode(mode) {
      closeDrawers();
      currentView = mode;
      document.getElementById('sw-map').classList.toggle('active', mode === 'map');
      document.getElementById('sw-cam').classList.toggle('active', mode === 'cam');

      const mapEl = document.getElementById('map-viewport');
      const camEl = document.getElementById('cam-viewport');

      if (mode === 'map') {
        mapEl.style.display = 'block';
        camEl.style.display = 'none';
        const camImg = document.getElementById('camera-stream');
        if (camImg) camImg.src = '';
        if (currentLayer === 'radar') resizeRadarCanvas();
        else if (leafletMapInstance) setTimeout(() => leafletMapInstance.invalidateSize(), 100);
      } else {
        mapEl.style.display = 'none';
        camEl.style.display = 'block';
        const camImg = document.getElementById('camera-stream');
        if (camImg) camImg.src = '/cam/stream?t=' + Date.now();
      }
      vibrate(15);
    }

    function captureCamSnap() {
      vibrate(20);
      window.open('/cam/capture?t=' + Date.now(), '_blank');
    }

    // ─────────────────────────────────────────────────────────
    // 4. GPS Trail Ingestion & Math
    // ─────────────────────────────────────────────────────────
    function haversineM(lat1, lon1, lat2, lon2) {
      const R = 6371000;
      const dLat = (lat2 - lat1) * Math.PI / 180;
      const dLon = (lon2 - lon1) * Math.PI / 180;
      const a = Math.sin(dLat / 2) ** 2 +
                Math.cos(lat1 * Math.PI / 180) * Math.cos(lat2 * Math.PI / 180) *
                Math.sin(dLon / 2) ** 2;
      return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
    }

    function offsetLatLon(lat, lon, northM, eastM) {
      const dLat = northM / 111132.0;
      const mLon = 111320.0 * Math.cos(lat * Math.PI / 180.0);
      const dLon = eastM / (Math.abs(mLon) > 1e-6 ? mLon : 111320.0);
      return {
        lat: Number((lat + dLat).toFixed(7)),
        lon: Number((lon + dLon).toFixed(7))
      };
    }

    function ingestGpsFix(lat, lon, speed, heading, hasFix) {
      const hudFix = document.getElementById('hud-fix');
      if (!hasFix || !lat || !lon || (lat === 0 && lon === 0)) {
        hudFix.innerText = 'NO FIX';
        hudFix.style.color = '#ef4444';
        return;
      }

      hudFix.innerText = 'LOCKED';
      hudFix.style.color = '#34d399';
      document.getElementById('hud-spd').innerText = (speed || 0).toFixed(1) + ' km/h';

      currentVessel = {
        lat: lat,
        lon: lon,
        speed: speed || 0,
        heading: (heading !== undefined && heading !== null) ? heading : 0,
        t: Date.now()
      };

      if (!startPoint) {
        startPoint = { lat, lon };
        if (leafletMapInstance) {
          leafletMapInstance.setView([lat, lon], 18);
        }
      }

      if (trailPoints.length > 0) {
        const last = trailPoints[trailPoints.length - 1];
        const d = haversineM(last.lat, last.lon, lat, lon);
        if (d >= 0.4 || (Date.now() - last.t > 4000)) {
          totalTrailDistanceM += d;
          trailPoints.push({ lat, lon, t: Date.now(), speed });
          if (trailPoints.length > 3000) trailPoints.shift();
        }
      } else {
        trailPoints.push({ lat, lon, t: Date.now(), speed });
      }

      document.getElementById('hud-dist').innerText = totalTrailDistanceM.toFixed(1) + ' m';

      if (homePoint) {
        const dHome = haversineM(lat, lon, homePoint.lat, homePoint.lon);
        document.getElementById('hud-to-home').innerText = dHome.toFixed(1) + ' m';
      }

      if (currentLayer === 'radar') renderRadar();
      else updateLeaflet();
    }

    // ─────────────────────────────────────────────────────────
    // 5. Tactical Vector Radar Canvas Engine (100% Offline + Tap WP)
    // ─────────────────────────────────────────────────────────
    function resizeRadarCanvas() {
      const rect = canvas.parentElement.getBoundingClientRect();
      if (rect.width < 10 || rect.height < 10) return;
      const dpr = window.devicePixelRatio || 1;
      canvas.width = rect.width * dpr;
      canvas.height = rect.height * dpr;
      ctx.scale(dpr, dpr);
      renderRadar();
    }
    window.addEventListener('resize', resizeRadarCanvas);
    window.addEventListener('orientationchange', () => setTimeout(resizeRadarCanvas, 200));

    function getRadarCenter() {
      if (currentVessel && currentVessel.lat && currentVessel.lon) {
        return { lat: currentVessel.lat, lon: currentVessel.lon, hasGps: true };
      }
      if (homePoint && homePoint.lat && homePoint.lon) {
        return { lat: homePoint.lat, lon: homePoint.lon, hasGps: false };
      }
      if (phoneGeoPos && phoneGeoPos.lat && phoneGeoPos.lon) {
        return { lat: phoneGeoPos.lat, lon: phoneGeoPos.lon, hasGps: false };
      }
      if (missionWaypoints.length > 0) {
        return { lat: missionWaypoints[0].lat, lon: missionWaypoints[0].lon, hasGps: false };
      }
      return { lat: 20.5937, lon: 78.9629, hasGps: false };
    }

    function latLonToCanvas(lat, lon, centerLat, centerLon, w, h) {
      const metersPerLat = 111132;
      const metersPerLon = 111320 * Math.cos(centerLat * Math.PI / 180);
      const dxMeters = (lon - centerLon) * (Math.abs(metersPerLon) > 1e-6 ? metersPerLon : 111320);
      const dyMeters = (lat - centerLat) * metersPerLat;

      const x = w / 2 + dxMeters * radarZoom + panX;
      const y = h / 2 - dyMeters * radarZoom + panY;
      return { x, y };
    }

    function canvasToLatLon(x, y, centerLat, centerLon, w, h) {
      const metersPerLat = 111132;
      const metersPerLon = 111320 * Math.cos(centerLat * Math.PI / 180);
      const dxMeters = (x - w / 2 - panX) / radarZoom;
      const dyMeters = (h / 2 + panY - y) / radarZoom;
      const lat = centerLat + dyMeters / metersPerLat;
      const lon = centerLon + dxMeters / (Math.abs(metersPerLon) > 1e-6 ? metersPerLon : 111320);
      return {
        lat: Number(lat.toFixed(7)),
        lon: Number(lon.toFixed(7))
      };
    }

    function renderRadar() {
      const dpr = window.devicePixelRatio || 1;
      const w = canvas.width / dpr;
      const h = canvas.height / dpr;
      if (w < 10 || h < 10) return;

      ctx.clearRect(0, 0, w, h);

      const rc = getRadarCenter();
      const centerLat = rc.lat;
      const centerLon = rc.lon;
      const cx = w / 2 + panX;
      const cy = h / 2 + panY;

      // Range rings (10m, 25m, 50m, 100m, 200m)
      const rings = [10, 25, 50, 100, 200];
      ctx.strokeStyle = '#153663';
      ctx.lineWidth = 1;
      ctx.font = '9px monospace';
      ctx.fillStyle = '#5B86BA';

      rings.forEach(radiusMeters => {
        const rPx = radiusMeters * radarZoom;
        if (rPx > 10 && rPx < Math.max(w, h) * 1.5) {
          ctx.beginPath();
          ctx.arc(cx, cy, rPx, 0, Math.PI * 2);
          ctx.stroke();
          ctx.fillText(radiusMeters + 'm', cx + rPx + 4, cy - 3);
        }
      });

      // Crosshairs
      ctx.beginPath();
      ctx.strokeStyle = 'rgba(20, 200, 247, 0.14)';
      ctx.moveTo(cx, 0); ctx.lineTo(cx, h);
      ctx.moveTo(0, cy); ctx.lineTo(w, cy);
      ctx.stroke();

      // Cardinal North
      ctx.fillStyle = '#14C8F7';
      ctx.font = 'bold 10px sans-serif';
      ctx.fillText('▲ N', cx - 9, 52);

      // Geofence circle on Radar
      if (geofenceState.active && geofenceState.center_lat && geofenceState.center_lon) {
        const gp = latLonToCanvas(geofenceState.center_lat, geofenceState.center_lon, centerLat, centerLon, w, h);
        const rPx = geofenceState.radius_m * radarZoom;
        ctx.save();
        ctx.beginPath();
        ctx.strokeStyle = 'rgba(239, 68, 68, 0.75)';
        ctx.lineWidth = 2;
        ctx.setLineDash([6, 4]);
        ctx.arc(gp.x, gp.y, rPx, 0, Math.PI * 2);
        ctx.stroke();
        ctx.restore();
      }

      // Orbit circle on Radar
      if (motorStatus.extra_mode === 'orbit' && motorStatus.orbit_lat && motorStatus.orbit_lon) {
        const op = latLonToCanvas(motorStatus.orbit_lat, motorStatus.orbit_lon, centerLat, centerLon, w, h);
        const orPx = (motorStatus.orbit_radius || 10) * radarZoom;
        ctx.save();
        ctx.beginPath();
        ctx.strokeStyle = 'rgba(44, 224, 255, 0.8)';
        ctx.lineWidth = 2;
        ctx.setLineDash([4, 4]);
        ctx.arc(op.x, op.y, orPx, 0, Math.PI * 2);
        ctx.stroke();
        ctx.restore();
      }

      // Breadcrumb Trail
      if (trailPoints.length > 1) {
        ctx.beginPath();
        ctx.strokeStyle = '#14C8F7';
        ctx.lineWidth = 3;
        ctx.lineCap = 'round';
        ctx.lineJoin = 'round';
        ctx.shadowColor = '#14C8F7';
        ctx.shadowBlur = 8;

        for (let i = 0; i < trailPoints.length; i++) {
          const pt = latLonToCanvas(trailPoints[i].lat, trailPoints[i].lon, centerLat, centerLon, w, h);
          if (i === 0) ctx.moveTo(pt.x, pt.y);
          else ctx.lineTo(pt.x, pt.y);
        }
        ctx.stroke();
        ctx.shadowBlur = 0;
      }

      // Waypoint Mission Route & Numbered Markers
      if (missionWaypoints.length > 0) {
        ctx.save();
        ctx.beginPath();
        ctx.strokeStyle = '#2CE0FF';
        ctx.lineWidth = 2;
        ctx.setLineDash([6, 4]);
        if (currentVessel) {
          const vp = latLonToCanvas(currentVessel.lat, currentVessel.lon, centerLat, centerLon, w, h);
          ctx.moveTo(vp.x, vp.y);
        }
        missionWaypoints.forEach((wp, idx) => {
          const pt = latLonToCanvas(wp.lat, wp.lon, centerLat, centerLon, w, h);
          if (idx === 0 && !currentVessel) ctx.moveTo(pt.x, pt.y);
          else ctx.lineTo(pt.x, pt.y);
        });
        const loopOn = document.getElementById('wp-loop') && document.getElementById('wp-loop').checked;
        if (loopOn && missionWaypoints.length > 1) {
          const firstPt = latLonToCanvas(missionWaypoints[0].lat, missionWaypoints[0].lon, centerLat, centerLon, w, h);
          ctx.lineTo(firstPt.x, firstPt.y);
        }
        ctx.stroke();

        // Optional RTH-on-finish preview line
        const rthFinish = document.getElementById('wp-rth-after') && document.getElementById('wp-rth-after').checked;
        if (!loopOn && rthFinish && homePoint) {
          const lastWp = missionWaypoints[missionWaypoints.length - 1];
          const lp = latLonToCanvas(lastWp.lat, lastWp.lon, centerLat, centerLon, w, h);
          const hp = latLonToCanvas(homePoint.lat, homePoint.lon, centerLat, centerLon, w, h);
          ctx.beginPath();
          ctx.strokeStyle = 'rgba(245, 158, 11, 0.7)';
          ctx.moveTo(lp.x, lp.y);
          ctx.lineTo(hp.x, hp.y);
          ctx.stroke();
        }
        ctx.setLineDash([]);

        // Draw numbered waypoints
        missionWaypoints.forEach((wp, idx) => {
          const pt = latLonToCanvas(wp.lat, wp.lon, centerLat, centerLon, w, h);
          const isCurrent = motorStatus.patrol_active && motorStatus.patrol_index === idx;
          const isSel = selectedWpIdx === idx;
          ctx.fillStyle = isCurrent ? '#10B981' : (isSel ? '#F59E0B' : '#007AD9');
          ctx.strokeStyle = isSel ? '#FFF' : '#2CE0FF';
          ctx.lineWidth = isSel ? 2.5 : 1.5;
          ctx.beginPath();
          ctx.arc(pt.x, pt.y, 10, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();

          ctx.fillStyle = '#FFFFFF';
          ctx.font = 'bold 9px sans-serif';
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.fillText(String(idx + 1), pt.x, pt.y + 0.5);
        });
        ctx.textAlign = 'start';
        ctx.textBaseline = 'alphabetic';
        ctx.restore();
      }

      // Start Point
      if (startPoint) {
        const sp = latLonToCanvas(startPoint.lat, startPoint.lon, centerLat, centerLon, w, h);
        ctx.fillStyle = '#10B981';
        ctx.beginPath();
        ctx.arc(sp.x, sp.y, 5, 0, Math.PI * 2);
        ctx.fill();
        ctx.font = '9px sans-serif';
        ctx.fillStyle = '#34D399';
        ctx.fillText('START', sp.x + 7, sp.y + 3);
      }

      // Home Point & Line
      if (homePoint) {
        const hp = latLonToCanvas(homePoint.lat, homePoint.lon, centerLat, centerLon, w, h);
        if (currentVessel) {
          const vp = latLonToCanvas(currentVessel.lat, currentVessel.lon, centerLat, centerLon, w, h);
          ctx.beginPath();
          ctx.strokeStyle = 'rgba(245, 158, 11, 0.6)';
          ctx.lineWidth = 1.5;
          ctx.setLineDash([4, 4]);
          ctx.moveTo(vp.x, vp.y);
          ctx.lineTo(hp.x, hp.y);
          ctx.stroke();
          ctx.setLineDash([]);
        }
        ctx.fillStyle = '#EF4444';
        ctx.beginPath();
        ctx.arc(hp.x, hp.y, 6, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = '#FCA5A5';
        ctx.font = 'bold 9px sans-serif';
        ctx.fillText('HOME', hp.x + 8, hp.y + 3);
      }

      // Vessel Chevron or Offline Hint
      if (!currentVessel) {
        ctx.fillStyle = '#8FB0D9';
        ctx.font = '11px sans-serif';
        ctx.textAlign = 'center';
        ctx.fillText(wpTapMode ? 'TAP RADAR TO ADD WAYPOINTS (OFFLINE READY)' : 'Offline Vector Radar Ready (Waiting for GPS lock)', w / 2, h - 42);
        ctx.textAlign = 'start';
        return;
      }

      const vp = latLonToCanvas(currentVessel.lat, currentVessel.lon, centerLat, centerLon, w, h);
      ctx.save();
      ctx.translate(vp.x, vp.y);
      ctx.rotate((currentVessel.heading || 0) * Math.PI / 180);

      ctx.shadowColor = '#14C8F7';
      ctx.shadowBlur = 10;
      ctx.fillStyle = '#007AD9';
      ctx.strokeStyle = '#2CE0FF';
      ctx.lineWidth = 2;

      ctx.beginPath();
      ctx.moveTo(0, -13);
      ctx.lineTo(7, 9);
      ctx.lineTo(0, 4);
      ctx.lineTo(-7, 9);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      ctx.restore();
    }

    // Canvas Map Touch Pan & Tap-to-Place Waypoints
    canvas.addEventListener('pointerdown', (e) => {
      isPanning = true;
      panStartX = e.clientX - panX;
      panStartY = e.clientY - panY;
      panDownClientX = e.clientX;
      panDownClientY = e.clientY;
      panMoved = false;
    });
    window.addEventListener('pointermove', (e) => {
      if (!isPanning) return;
      if (Math.hypot(e.clientX - panDownClientX, e.clientY - panDownClientY) > 6) {
        panMoved = true;
      }
      if (panMoved) {
        panX = e.clientX - panStartX;
        panY = e.clientY - panStartY;
        renderRadar();
      }
    });
    canvas.addEventListener('pointerup', (e) => {
      if (isPanning && !panMoved) {
        const rect = canvas.getBoundingClientRect();
        const x = e.clientX - rect.left;
        const y = e.clientY - rect.top;
        const dpr = window.devicePixelRatio || 1;
        const w = canvas.width / dpr;
        const h = canvas.height / dpr;
        const rc = getRadarCenter();

        // First check if user tapped an existing WP marker
        let hitIdx = -1;
        missionWaypoints.forEach((wp, idx) => {
          const pt = latLonToCanvas(wp.lat, wp.lon, rc.lat, rc.lon, w, h);
          if (Math.hypot(pt.x - x, pt.y - y) <= 16) hitIdx = idx;
        });

        if (hitIdx >= 0) {
          selectedWpIdx = hitIdx;
          vibrate(15);
          renderWaypointsAll();
        } else if (wpTapMode) {
          const ll = canvasToLatLon(x, y, rc.lat, rc.lon, w, h);
          addWaypoint(ll.lat, ll.lon);
        }
      }
      isPanning = false;
    });
    window.addEventListener('pointerup', () => { isPanning = false; });
    window.addEventListener('pointercancel', () => { isPanning = false; });

    function centerOnPhone() {
      vibrate(20);
      if (navigator.geolocation) {
        navigator.geolocation.getCurrentPosition(
          (pos) => {
            phoneGeoPos = { lat: pos.coords.latitude, lon: pos.coords.longitude };
            if (currentLayer === 'radar') {
              panX = 0; panY = 0; renderRadar();
            } else if (leafletMapInstance) {
              leafletMapInstance.setView([pos.coords.latitude, pos.coords.longitude], 18);
            }
            vibrate(20);
          },
          (err) => {
            alert('Phone GPS location: ' + err.message);
          },
          { enableHighAccuracy: true, timeout: 5000 }
        );
      } else {
        alert('Geolocation not supported on this browser.');
      }
    }

    function zoomMap(factor) {
      vibrate(15);
      if (currentLayer === 'radar') {
        radarZoom = Math.max(0.3, Math.min(20, radarZoom * factor));
        renderRadar();
      } else if (leafletMapInstance) {
        if (factor > 1) leafletMapInstance.zoomIn();
        else leafletMapInstance.zoomOut();
      }
    }

    function centerMapOnVessel() {
      vibrate(20);
      if (currentLayer === 'radar') {
        panX = 0;
        panY = 0;
        renderRadar();
      } else if (leafletMapInstance) {
        if (currentVessel && currentVessel.lat && currentVessel.lon) {
          leafletMapInstance.setView([currentVessel.lat, currentVessel.lon], 18);
        } else if (homePoint && homePoint.lat && homePoint.lon) {
          leafletMapInstance.setView([homePoint.lat, homePoint.lon], 17);
        } else if (missionWaypoints.length > 0) {
          leafletMapInstance.setView([missionWaypoints[0].lat, missionWaypoints[0].lon], 17);
        } else {
          centerOnPhone();
        }
      }
    }

    // Toggle Multi-Layer (Esri Satellite -> Google Sat -> OpenStreetMap -> Tactical Radar)
    function toggleMapLayer() {
      vibrate(15);
      const radarEl = document.getElementById('radar-canvas');
      const mapEl = document.getElementById('leaflet-map');
      const fabBtn = document.getElementById('fab-layer');

      if (currentLayer === 'satellite') {
        currentLayer = 'google';
        fabBtn.innerText = '🌐';
        fabBtn.title = 'Layer: Google Satellite';
        if (leafletMapInstance) {
          leafletMapInstance.removeLayer(esriSatLayer);
          leafletMapInstance.addLayer(googleSatLayer);
        }
      } else if (currentLayer === 'google') {
        currentLayer = 'osm';
        fabBtn.innerText = '🗺️';
        fabBtn.title = 'Layer: Street Map';
        if (leafletMapInstance) {
          leafletMapInstance.removeLayer(googleSatLayer);
          if (esriLabelsLayer) leafletMapInstance.removeLayer(esriLabelsLayer);
          leafletMapInstance.addLayer(osmLayer);
        }
      } else if (currentLayer === 'osm') {
        currentLayer = 'radar';
        fabBtn.innerText = '🎯';
        fabBtn.title = 'Layer: Offline Vector Radar';
        mapEl.style.display = 'none';
        radarEl.style.display = 'block';
        resizeRadarCanvas();
      } else {
        currentLayer = 'satellite';
        fabBtn.innerText = '🛰️';
        fabBtn.title = 'Layer: Esri Satellite';
        radarEl.style.display = 'none';
        mapEl.style.display = 'block';
        if (leafletMapInstance) {
          leafletMapInstance.removeLayer(osmLayer);
          leafletMapInstance.addLayer(esriSatLayer);
          if (esriLabelsLayer) leafletMapInstance.addLayer(esriLabelsLayer);
          leafletMapInstance.invalidateSize();
          updateLeaflet();
        } else {
          initLeaflet();
        }
      }
    }

    function initLeaflet() {
      if (typeof L === 'undefined') {
        console.warn('Leaflet not loaded, using offline Vector Radar');
        currentLayer = 'radar';
        document.getElementById('leaflet-map').style.display = 'none';
        document.getElementById('radar-canvas').style.display = 'block';
        resizeRadarCanvas();
        return;
      }

      if (!leafletMapInstance) {
        esriSatLayer = L.tileLayer(
          'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
          { maxZoom: 20, maxNativeZoom: 19, attribution: 'Esri Satellite' }
        );
        googleSatLayer = L.tileLayer(
          'https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}',
          { maxZoom: 20, attribution: 'Google Satellite' }
        );
        osmLayer = L.tileLayer(
          'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
          { maxZoom: 19, attribution: 'OpenStreetMap' }
        );
        esriLabelsLayer = L.tileLayer(
          'https://services.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}',
          { maxZoom: 20, opacity: 0.85 }
        );

        let initLat = 20.5937;
        let initLon = 78.9629;
        let initZoom = 15;

        if (currentVessel && currentVessel.lat && currentVessel.lon) {
          initLat = currentVessel.lat;
          initLon = currentVessel.lon;
          initZoom = 18;
        } else if (homePoint && homePoint.lat && homePoint.lon) {
          initLat = homePoint.lat;
          initLon = homePoint.lon;
          initZoom = 17;
        }

        leafletMapInstance = L.map('leaflet-map', {
          center: [initLat, initLon],
          zoom: initZoom,
          maxZoom: 21,
          zoomControl: false,
          attributionControl: false,
          layers: [esriSatLayer, esriLabelsLayer]
        });

        leafletPolyline = L.polyline([], {
          color: '#14C8F7',
          weight: 2.5,
          dashArray: '4, 6',
          opacity: 0.65,
          lineJoin: 'round'
        }).addTo(leafletMapInstance);

        leafletWpPolyline = L.polyline([], {
          color: '#2CE0FF',
          weight: 2.5,
          dashArray: '6, 8',
          opacity: 0.75
        }).addTo(leafletMapInstance);

        // Tap-to-place Waypoint directly on Leaflet Map
        leafletMapInstance.on('click', (e) => {
          if (!wpTapMode) return;
          addWaypoint(Number(e.latlng.lat.toFixed(7)), Number(e.latlng.lng.toFixed(7)));
        });

        if (!currentVessel && !homePoint && navigator.geolocation) {
          navigator.geolocation.getCurrentPosition(
            (pos) => {
              phoneGeoPos = { lat: pos.coords.latitude, lon: pos.coords.longitude };
              if (!currentVessel && !homePoint && leafletMapInstance) {
                leafletMapInstance.setView([pos.coords.latitude, pos.coords.longitude], 17);
              }
            },
            () => {},
            { timeout: 5000, maximumAge: 60000 }
          );
        }
      }

      updateLeaflet();
      setTimeout(() => { if (leafletMapInstance) leafletMapInstance.invalidateSize(); }, 200);
    }

    function updateLeaflet() {
      if (!leafletMapInstance) return;

      if (trailPoints.length > 0) {
        leafletPolyline.setLatLngs(trailPoints.map(p => [p.lat, p.lon]));
      }

      if (currentVessel && currentVessel.lat && currentVessel.lon) {
        const heading = currentVessel.heading || 0;
        const boatHtml = `
          <div class="boat-marker-pin" style="transform: rotate(${heading}deg);">
            <div class="boat-heading-arrow"></div>
            <div class="boat-marker-body">⛵</div>
          </div>
        `;
        const boatIcon = L.divIcon({
          className: 'custom-boat-marker',
          html: boatHtml,
          iconSize: [28, 28],
          iconAnchor: [14, 14]
        });

        if (!leafletBoatMarker) {
          leafletBoatMarker = L.marker([currentVessel.lat, currentVessel.lon], { icon: boatIcon }).addTo(leafletMapInstance);
        } else {
          leafletBoatMarker.setLatLng([currentVessel.lat, currentVessel.lon]);
          leafletBoatMarker.setIcon(boatIcon);
        }
      }

      if (homePoint && homePoint.lat && homePoint.lon) {
        if (!leafletHomeMarker) {
          const homeIcon = L.divIcon({
            className: 'custom-home-marker',
            html: `<div style="background:#EF4444; color:#fff; border-radius:50%; width:24px; height:24px; display:flex; align-items:center; justify-content:center; border:2px solid #fff; box-shadow:0 0 10px #EF4444; font-size:12px;">🏠</div>`,
            iconSize: [24, 24],
            iconAnchor: [12, 12]
          });
          leafletHomeMarker = L.marker([homePoint.lat, homePoint.lon], { icon: homeIcon, title: 'HOME' }).addTo(leafletMapInstance);
        } else {
          leafletHomeMarker.setLatLng([homePoint.lat, homePoint.lon]);
        }
      }

      // Geofence ring
      if (geofenceState.active && geofenceState.center_lat && geofenceState.center_lon) {
        if (!leafletFenceCircle) {
          leafletFenceCircle = L.circle([geofenceState.center_lat, geofenceState.center_lon], {
            radius: geofenceState.radius_m || 50,
            color: '#EF4444',
            dashArray: '6,4',
            fillOpacity: 0.06,
            weight: 2
          }).addTo(leafletMapInstance);
        } else {
          leafletFenceCircle.setLatLng([geofenceState.center_lat, geofenceState.center_lon]);
          leafletFenceCircle.setRadius(geofenceState.radius_m || 50);
        }
      } else if (leafletFenceCircle) {
        leafletMapInstance.removeLayer(leafletFenceCircle);
        leafletFenceCircle = null;
      }

      // Orbit ring
      if (motorStatus.extra_mode === 'orbit' && motorStatus.orbit_lat && motorStatus.orbit_lon) {
        if (!leafletOrbitCircle) {
          leafletOrbitCircle = L.circle([motorStatus.orbit_lat, motorStatus.orbit_lon], {
            radius: motorStatus.orbit_radius || 10,
            color: '#2CE0FF',
            dashArray: '4,4',
            fillOpacity: 0.08,
            weight: 2
          }).addTo(leafletMapInstance);
        } else {
          leafletOrbitCircle.setLatLng([motorStatus.orbit_lat, motorStatus.orbit_lon]);
          leafletOrbitCircle.setRadius(motorStatus.orbit_radius || 10);
        }
      } else if (leafletOrbitCircle) {
        leafletMapInstance.removeLayer(leafletOrbitCircle);
        leafletOrbitCircle = null;
      }

      syncLeafletWaypoints();
    }

    function syncLeafletWaypoints() {
      if (!leafletMapInstance || !leafletWpPolyline) return;
      leafletWpMarkers.forEach(m => leafletMapInstance.removeLayer(m));
      leafletWpMarkers = [];

      const pts = [];
      if (currentVessel && currentVessel.lat && currentVessel.lon && missionWaypoints.length > 0) {
        pts.push([currentVessel.lat, currentVessel.lon]);
      }
      missionWaypoints.forEach((wp, idx) => {
        pts.push([wp.lat, wp.lon]);
        const isCurrent = motorStatus.patrol_active && motorStatus.patrol_index === idx;
        const isSel = selectedWpIdx === idx;
        const bg = isCurrent ? '#10B981' : (isSel ? '#F59E0B' : '#007AD9');
        const icon = L.divIcon({
          className: 'wp-div-icon',
          html: `<div style="background:${bg};color:#fff;border:2px solid #2CE0FF;border-radius:50%;width:22px;height:22px;display:flex;align-items:center;justify-content:center;font-size:10px;font-weight:900;box-shadow:0 0 8px rgba(20,200,247,0.8);">${idx + 1}</div>`,
          iconSize: [22, 22],
          iconAnchor: [11, 11]
        });
        const mk = L.marker([wp.lat, wp.lon], { icon }).addTo(leafletMapInstance);
        mk.on('click', () => {
          selectedWpIdx = idx;
          renderWaypointsAll();
        });
        leafletWpMarkers.push(mk);
      });
      const loopOn = document.getElementById('wp-loop') && document.getElementById('wp-loop').checked;
      if (loopOn && missionWaypoints.length > 1) {
        pts.push([missionWaypoints[0].lat, missionWaypoints[0].lon]);
      }
      leafletWpPolyline.setLatLngs(pts);
    }

    // ─────────────────────────────────────────────────────────
    // 6. Phone-Direct Waypoint Mission Builder
    // ─────────────────────────────────────────────────────────
    function toggleWpTapMode() {
      wpTapMode = !wpTapMode;
      vibrate(20);
      updateTapBarUi();
      renderRadar();
    }

    function enableTapAndShowMap() {
      wpTapMode = true;
      closeDrawers();
      setViewMode('map');
      updateTapBarUi();
      renderRadar();
    }

    function updateTapBarUi() {
      const n = missionWaypoints.length;
      document.getElementById('hdr-wp-cnt').innerText = n;
      document.getElementById('tap-wp-cnt').innerText = n;
      const btnTap = document.getElementById('btn-tap-wp');
      btnTap.classList.toggle('active', wpTapMode);
      btnTap.innerText = wpTapMode ? '🎯 TAP WP: ON' : '🎯 TAP WP: OFF';
      document.getElementById('btn-tap-undo').style.display = (n > 0) ? 'flex' : 'none';
      document.getElementById('btn-tap-boat').style.display = wpTapMode ? 'flex' : 'none';
      document.getElementById('btn-tap-run').style.display = (n > 0) ? 'flex' : 'none';
      document.getElementById('btn-tap-stop').style.display = motorStatus.patrol_active ? 'flex' : 'none';
    }

    function computeMissionDistanceM() {
      let total = 0;
      for (let i = 1; i < missionWaypoints.length; i++) {
        total += haversineM(
          missionWaypoints[i - 1].lat, missionWaypoints[i - 1].lon,
          missionWaypoints[i].lat, missionWaypoints[i].lon
        );
      }
      const loopOn = document.getElementById('wp-loop') && document.getElementById('wp-loop').checked;
      if (loopOn && missionWaypoints.length > 1) {
        total += haversineM(
          missionWaypoints[missionWaypoints.length - 1].lat, missionWaypoints[missionWaypoints.length - 1].lon,
          missionWaypoints[0].lat, missionWaypoints[0].lon
        );
      }
      return total;
    }

    function updateMissionSummary() {
      const n = missionWaypoints.length;
      const d = computeMissionDistanceM();
      const spdPct = Number(document.getElementById('wp-speed').value || 45);
      const estSpeedMps = Math.max(0.4, (spdPct / 100.0) * 1.8);
      const etaS = Math.round(d / estSpeedMps);
      const etaStr = n > 0 ? `${Math.floor(etaS / 60)}m ${etaS % 60}s` : '--';
      document.getElementById('mission-summary').innerText = `${n} WPs · ${d.toFixed(1)} m route · Est ${etaStr}`;
      document.getElementById('wp-list-count').innerText = `${n} WPs`;
    }

    function renderWpList() {
      const listEl = document.getElementById('wp-list');
      if (!listEl) return;
      if (missionWaypoints.length === 0) {
        listEl.innerHTML = '<div style="font-size:10px;color:var(--text-dim);padding:4px;">No waypoints yet. Tap Map/Radar or use Pattern Generator.</div>';
        return;
      }
      let html = '';
      missionWaypoints.forEach((wp, i) => {
        const legM = i === 0
          ? (currentVessel ? haversineM(currentVessel.lat, currentVessel.lon, wp.lat, wp.lon) : 0)
          : haversineM(missionWaypoints[i - 1].lat, missionWaypoints[i - 1].lon, wp.lat, wp.lon);
        const selCls = (i === selectedWpIdx) ? ' selected' : '';
        html += `
          <div class="wp-item${selCls}">
            <span class="wp-badge">W${i + 1}</span>
            <span class="wp-coords" onclick="focusWaypoint(${i})">${wp.lat.toFixed(6)}, ${wp.lon.toFixed(6)}</span>
            <span class="wp-dist">${legM.toFixed(0)}m</span>
            <button class="wp-act" onclick="moveWaypoint(${i}, -1)">↑</button>
            <button class="wp-act" onclick="moveWaypoint(${i}, 1)">↓</button>
            <button class="wp-act" style="color:#FCA5A5;" onclick="deleteWaypoint(${i})">✕</button>
          </div>
        `;
      });
      listEl.innerHTML = html;
    }

    function renderWaypointsAll() {
      updateTapBarUi();
      updateMissionSummary();
      renderWpList();
      if (currentLayer === 'radar') renderRadar();
      else updateLeaflet();
    }

    function addWaypoint(lat, lon) {
      if (!Number.isFinite(lat) || !Number.isFinite(lon)) return;
      missionWaypoints.push({ lat: Number(lat.toFixed(7)), lon: Number(lon.toFixed(7)) });
      selectedWpIdx = missionWaypoints.length - 1;
      vibrate(15);
      renderWaypointsAll();
    }

    function undoWaypoint() {
      if (missionWaypoints.length === 0) return;
      missionWaypoints.pop();
      selectedWpIdx = Math.min(selectedWpIdx, missionWaypoints.length - 1);
      vibrate(15);
      renderWaypointsAll();
    }

    function clearWaypoints() {
      missionWaypoints = [];
      selectedWpIdx = -1;
      vibrate(25);
      renderWaypointsAll();
    }

    function deleteWaypoint(idx) {
      missionWaypoints.splice(idx, 1);
      selectedWpIdx = -1;
      vibrate(15);
      renderWaypointsAll();
    }

    function moveWaypoint(idx, dir) {
      const next = idx + dir;
      if (next < 0 || next >= missionWaypoints.length) return;
      const tmp = missionWaypoints[idx];
      missionWaypoints[idx] = missionWaypoints[next];
      missionWaypoints[next] = tmp;
      selectedWpIdx = next;
      vibrate(12);
      renderWaypointsAll();
    }

    function focusWaypoint(idx) {
      const wp = missionWaypoints[idx];
      if (!wp) return;
      selectedWpIdx = idx;
      if (currentLayer === 'radar') {
        renderRadar();
      } else if (leafletMapInstance) {
        leafletMapInstance.setView([wp.lat, wp.lon], Math.max(leafletMapInstance.getZoom(), 18));
      }
      renderWpList();
    }

    function addManualWaypoint() {
      const lat = parseFloat(document.getElementById('wp-lat-in').value);
      const lon = parseFloat(document.getElementById('wp-lon-in').value);
      if (!Number.isFinite(lat) || !Number.isFinite(lon) || Math.abs(lat) > 90 || Math.abs(lon) > 180) {
        alert('Enter valid numeric Lat (-90..90) and Lon (-180..180).');
        return;
      }
      addWaypoint(lat, lon);
      document.getElementById('wp-lat-in').value = '';
      document.getElementById('wp-lon-in').value = '';
    }

    function addBoatWaypoint() {
      if (!currentVessel || !currentVessel.lat || !currentVessel.lon) {
        alert('Boat GPS fix not available yet.');
        return;
      }
      addWaypoint(currentVessel.lat, currentVessel.lon);
    }

    function addPhoneWaypoint() {
      if (!navigator.geolocation) {
        alert('Geolocation not supported on this browser.');
        return;
      }
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          phoneGeoPos = { lat: pos.coords.latitude, lon: pos.coords.longitude };
          addWaypoint(pos.coords.latitude, pos.coords.longitude);
        },
        (err) => alert('Phone GPS error: ' + err.message),
        { enableHighAccuracy: true, timeout: 5000 }
      );
    }

    function getPatternAnchor() {
      const mode = document.getElementById('pat-anchor').value;
      if (mode === 'boat' && currentVessel && currentVessel.lat) {
        return { lat: currentVessel.lat, lon: currentVessel.lon, hdg: currentVessel.heading || 0 };
      }
      if (mode === 'home' && homePoint && homePoint.lat) {
        return { lat: homePoint.lat, lon: homePoint.lon, hdg: 0 };
      }
      if (currentLayer !== 'radar' && leafletMapInstance) {
        const c = leafletMapInstance.getCenter();
        return { lat: c.lat, lon: c.lng, hdg: currentVessel ? (currentVessel.heading || 0) : 0 };
      }
      const rc = getRadarCenter();
      return { lat: rc.lat, lon: rc.lon, hdg: currentVessel ? (currentVessel.heading || 0) : 0 };
    }

    function generatePattern(kind) {
      const sizeM = Math.max(5, Math.min(500, parseFloat(document.getElementById('pat-size').value) || 25));
      const a = getPatternAnchor();
      const rad = (a.hdg || 0) * Math.PI / 180;
      const pts = [];

      if (kind === 'outback') {
        const dN = Math.cos(rad) * sizeM;
        const dE = Math.sin(rad) * sizeM;
        pts.push(offsetLatLon(a.lat, a.lon, dN, dE));
        pts.push({ lat: Number(a.lat.toFixed(7)), lon: Number(a.lon.toFixed(7)) });
      } else if (kind === 'box') {
        const half = sizeM / 2.0;
        const step = Math.max(6, Math.round(sizeM / 3));
        let leftToRight = true;
        for (let y = -half; y <= half + 0.1; y += step) {
          const x1 = leftToRight ? -half : half;
          const x2 = leftToRight ? half : -half;
          pts.push(offsetLatLon(a.lat, a.lon, y, x1));
          pts.push(offsetLatLon(a.lat, a.lon, y, x2));
          leftToRight = !leftToRight;
        }
      } else if (kind === 'orbit') {
        const count = 8;
        for (let i = 0; i < count; i++) {
          const th = (i / count) * Math.PI * 2;
          pts.push(offsetLatLon(a.lat, a.lon, Math.cos(th) * sizeM, Math.sin(th) * sizeM));
        }
      }

      missionWaypoints = pts;
      selectedWpIdx = 0;
      vibrate(25);
      renderWaypointsAll();
    }

    function _loadPresetMap() {
      try {
        return JSON.parse(localStorage.getItem(PRESET_STORAGE_KEY) || '{}') || {};
      } catch (_) {
        return {};
      }
    }

    function refreshPresetDropdown() {
      const sel = document.getElementById('preset-sel');
      if (!sel) return;
      const map = _loadPresetMap();
      const prev = sel.value;
      sel.innerHTML = '<option value="">-- Presets --</option>';
      Object.keys(map).sort().forEach(name => {
        const opt = document.createElement('option');
        opt.value = name;
        opt.innerText = `${name} (${(map[name].wps || []).length})`;
        sel.appendChild(opt);
      });
      if (prev && map[prev]) sel.value = prev;
    }

    function saveMissionPreset() {
      if (missionWaypoints.length === 0) {
        alert('Add at least 1 waypoint before saving a preset.');
        return;
      }
      const nameEl = document.getElementById('preset-name');
      const name = (nameEl.value || '').trim() || ('Mission_' + new Date().toLocaleTimeString());
      const map = _loadPresetMap();
      map[name] = {
        wps: missionWaypoints,
        loop: document.getElementById('wp-loop').checked,
        rth_after: document.getElementById('wp-rth-after').checked,
        speed: document.getElementById('wp-speed').value,
        rad: document.getElementById('wp-rad').value
      };
      try {
        localStorage.setItem(PRESET_STORAGE_KEY, JSON.stringify(map));
        nameEl.value = '';
        refreshPresetDropdown();
        document.getElementById('preset-sel').value = name;
        vibrate(20);
      } catch (e) {
        alert('Could not save preset: ' + e);
      }
    }

    function loadMissionPreset() {
      const name = document.getElementById('preset-sel').value;
      if (!name) return;
      const map = _loadPresetMap();
      const item = map[name];
      if (!item || !Array.isArray(item.wps)) return;
      missionWaypoints = item.wps.map(w => ({ lat: Number(w.lat), lon: Number(w.lon) }));
      document.getElementById('wp-loop').checked = !!item.loop;
      document.getElementById('wp-rth-after').checked = item.rth_after !== false;
      if (item.speed) document.getElementById('wp-speed').value = String(item.speed);
      if (item.rad) document.getElementById('wp-rad').value = String(item.rad);
      selectedWpIdx = 0;
      vibrate(20);
      renderWaypointsAll();
    }

    function deleteMissionPreset() {
      const name = document.getElementById('preset-sel').value;
      if (!name) return;
      const map = _loadPresetMap();
      delete map[name];
      try {
        localStorage.setItem(PRESET_STORAGE_KEY, JSON.stringify(map));
        refreshPresetDropdown();
        vibrate(15);
      } catch (_) {}
    }

    function startMission() {
      if (missionWaypoints.length === 0) {
        alert('Add at least 1 waypoint first!');
        openDrawer('mission');
        return;
      }
      vibrate(40);
      const payload = {
        waypoints: missionWaypoints,
        loop: !!document.getElementById('wp-loop').checked,
        rth_after: !!document.getElementById('wp-rth-after').checked,
        speed: parseFloat(document.getElementById('wp-speed').value || '45'),
        arrival_radius: parseFloat(document.getElementById('wp-rad').value || '3')
      };
      fetch('/api/patrol', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      })
        .then(r => r.json())
        .then(d => {
          if (d.status === 'ok') {
            pollMotorStatus();
            closeDrawers();
          } else {
            alert('Mission start failed: ' + (d.error || d.message || 'Unknown error'));
          }
        })
        .catch(e => alert('Mission error: ' + e));
    }

    function stopMission() {
      vibrate(30);
      fetch('/api/patrol/cancel', { method: 'POST' })
        .then(() => pollMotorStatus())
        .catch(() => {});
    }

    // ─────────────────────────────────────────────────────────
    // 7. Failsafe, Trim & Useful Commands
    // ─────────────────────────────────────────────────────────
    function formatMMSS(sec) {
      const s = Math.max(0, Math.round(sec || 0));
      const m = Math.floor(s / 60);
      const rem = s % 60;
      return String(m).padStart(2, '0') + ':' + String(rem).padStart(2, '0');
    }

    function pingIdleTimer() {
      vibrate(25);
      fetch('/api/failsafe/ping', { method: 'POST' })
        .then(r => r.json())
        .then(() => pollMotorStatus())
        .catch(() => {});
    }

    function setIdleTimeout(sec) {
      vibrate(20);
      fetch('/api/failsafe', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ idle_rth_s: sec })
      })
        .then(() => pollMotorStatus())
        .catch(() => {});
    }

    function pushFailsafeConfig() {
      const payload = {
        auto_home: !!document.getElementById('fs-auto-home').checked,
        mission_rth: !!document.getElementById('fs-mission-rth').checked,
        geofence_rth: !!document.getElementById('fs-geofence-rth').checked
      };
      fetch('/api/failsafe', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      })
        .then(() => pollMotorStatus())
        .catch(() => {});
    }

    function armGeofence() {
      vibrate(30);
      const radius = Math.max(5, parseFloat(document.getElementById('gf-radius').value) || 50);
      const params = { radius };
      if (currentVessel && currentVessel.lat && currentVessel.lon) {
        params.lat = currentVessel.lat;
        params.lon = currentVessel.lon;
      } else if (homePoint && homePoint.lat && homePoint.lon) {
        params.lat = homePoint.lat;
        params.lon = homePoint.lon;
      }
      fetch('/api/geofence/set', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(params)
      })
        .then(r => r.json())
        .then(d => {
          if (d.status === 'ok') {
            geofenceState = { active: true, center_lat: d.lat, center_lon: d.lon, radius_m: d.radius || radius };
            updateGeofenceUi();
          } else {
            alert('Geofence error: ' + (d.error || d.message || 'No GPS/Home'));
          }
        })
        .catch(e => alert('Geofence failed: ' + e));
    }

    function disarmGeofence() {
      vibrate(20);
      fetch('/api/geofence/off', { method: 'POST' })
        .then(() => {
          geofenceState.active = false;
          updateGeofenceUi();
        })
        .catch(() => {});
    }

    function updateGeofenceUi() {
      const lbl = document.getElementById('gf-status-lbl');
      if (lbl) {
        lbl.innerText = geofenceState.active ? `ARMED (${Math.round(geofenceState.radius_m || 50)}m)` : 'DISARMED';
        lbl.style.color = geofenceState.active ? '#34D399' : 'var(--text-dim)';
      }
      if (currentLayer === 'radar') renderRadar();
      else updateLeaflet();
    }

    function onTrimInput(val) {
      document.getElementById('trim-val-lbl').innerText = val;
    }

    function applyTrim(val) {
      const v = Math.max(-20, Math.min(20, parseFloat(val) || 0));
      document.getElementById('trim-slider').value = v;
      document.getElementById('trim-val-lbl').innerText = v;
      fetch(`/api/trim?val=${v}`, { method: 'POST' })
        .then(() => pollMotorStatus())
        .catch(() => {});
    }

    function startHeadingHold() {
      vibrate(25);
      const degStr = (document.getElementById('hdg-target-in').value || '').trim();
      const spd = Math.max(0, Math.min(100, parseFloat(document.getElementById('hdg-speed-in').value) || 0));
      const params = { speed: spd };
      if (degStr !== '') params.deg = parseFloat(degStr);
      fetch('/api/heading_hold', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(params)
      })
        .then(r => r.json())
        .then(d => {
          if (d.status !== 'ok') alert(d.error || 'Heading hold unavailable');
          pollMotorStatus();
        })
        .catch(() => {});
    }

    function quickHeadingHold() {
      if (motorStatus.extra_mode === 'hdg_hold') {
        stopExtraMode();
        return;
      }
      vibrate(25);
      fetch('/api/heading_hold?deg=-1&speed=0', { method: 'POST' })
        .then(r => r.json())
        .then(d => {
          if (d.status !== 'ok') alert(d.error || 'Heading hold failed');
          pollMotorStatus();
        })
        .catch(() => {});
    }

    function startCruise() {
      vibrate(25);
      const spd = Math.max(10, Math.min(100, parseFloat(document.getElementById('cruise-spd-in').value) || maxSpeed));
      fetch(`/api/cruise?speed=${spd}`, { method: 'POST' })
        .then(r => r.json())
        .then(d => {
          if (d.status !== 'ok') alert(d.error || 'Cruise unavailable');
          pollMotorStatus();
        })
        .catch(() => {});
    }

    function quickCruise() {
      if (motorStatus.extra_mode === 'cruise') {
        stopExtraMode();
        return;
      }
      vibrate(25);
      const spd = Math.max(15, maxSpeed);
      fetch(`/api/cruise?speed=${spd}`, { method: 'POST' })
        .then(r => r.json())
        .then(d => {
          if (d.status !== 'ok') alert(d.error || 'Cruise failed');
          pollMotorStatus();
        })
        .catch(() => {});
    }

    function startOrbit() {
      vibrate(25);
      const rad = Math.max(3, Math.min(200, parseFloat(document.getElementById('orbit-rad-in').value) || 12));
      const spd = Math.max(15, Math.min(100, maxSpeed));
      const body = { radius: rad, speed: spd };
      if (currentVessel && currentVessel.lat && currentVessel.lon) {
        body.lat = currentVessel.lat;
        body.lon = currentVessel.lon;
      } else if (homePoint && homePoint.lat && homePoint.lon) {
        body.lat = homePoint.lat;
        body.lon = homePoint.lon;
      }
      fetch('/api/orbit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body)
      })
        .then(r => r.json())
        .then(d => {
          if (d.status !== 'ok') alert(d.error || 'Orbit unavailable');
          pollMotorStatus();
        })
        .catch(() => {});
    }

    function quickOrbit() {
      if (motorStatus.extra_mode === 'orbit') {
        stopExtraMode();
        return;
      }
      startOrbit();
    }

    function stopExtraMode() {
      vibrate(20);
      fetch('/api/cruise?cancel=1', { method: 'POST' })
        .then(() => pollMotorStatus())
        .catch(() => {});
    }

    function toggleLoiter() {
      vibrate(25);
      const url = motorStatus.loiter_active ? '/api/loiter/cancel' : '/api/loiter';
      fetch(url, { method: 'POST' })
        .then(r => r.json())
        .then(d => {
          if (d.status !== 'ok' && d.error) alert(d.error);
          pollMotorStatus();
        })
        .catch(() => {});
    }

    function alignBowNorth() {
      vibrate(20);
      if (confirm('Align current bow direction as North (0°)?')) {
        fetch('/api/compass/calibrate?cmd=align&target=0', { method: 'POST' })
          .then(r => r.json())
          .then(d => alert(d.status === 'ok' ? 'Compass bow aligned to 0° North!' : (d.message || 'Align failed')))
          .catch(() => {});
      }
    }

    function cancelActiveFailsafe() {
      vibrate(30);
      if (motorStatus.estop_latched) {
        fetch('/api/estop/clear', { method: 'POST' }).then(() => pollMotorStatus()).catch(() => {});
      } else if (motorStatus.rth_active) {
        fetch('/api/rth/cancel', { method: 'POST' }).then(() => pollMotorStatus()).catch(() => {});
      } else {
        pingIdleTimer();
      }
    }

    // ─────────────────────────────────────────────────────────
    // 8. Navigation Actions (Clear, Export, Save Home, RTH)
    // ─────────────────────────────────────────────────────────
    function clearTrail() {
      if (confirm('Clear the current recorded path trail?')) {
        trailPoints = [];
        totalTrailDistanceM = 0;
        document.getElementById('hud-dist').innerText = '0.0 m';
        fetch('/api/path/clear').catch(() => {});
        renderRadar();
        if (leafletPolyline) leafletPolyline.setLatLngs([]);
        vibrate(30);
      }
    }

    function exportGpx() {
      vibrate(25);
      window.open('/api/export/gpx', '_blank');
    }

    function setHome() {
      vibrate(40);
      const q = [];
      if (currentVessel && currentVessel.lat && currentVessel.lon) {
        q.push(`lat=${currentVessel.lat}`, `lon=${currentVessel.lon}`);
      }
      if (currentVessel && typeof currentVessel.heading === 'number' && isFinite(currentVessel.heading)) {
        q.push(`heading=${currentVessel.heading.toFixed(1)}`);
      }
      const url = q.length ? `/api/home/set?${q.join('&')}` : '/api/home/set';
      fetch(url).then(r => r.json()).then(data => {
        if (data.status === 'ok') {
          homePoint = { lat: data.lat, lon: data.lon, heading: data.heading };
          const hTxt = (typeof data.heading === 'number') ? `, heading ${data.heading.toFixed(1)}°` : '';
          alert(`Home Saved at (${data.lat}, ${data.lon}${hTxt})`);
          updateLeaflet();
          renderRadar();
        } else {
          alert('Could not save home: ' + (data.error || 'No GPS fix'));
        }
      }).catch(e => alert('Failed to save home: ' + e));
    }

    function triggerRTH(skipConfirm = false) {
      vibrate(60);
      if (motorStatus.rth_active) {
        cancelRTH();
        return;
      }
      if (skipConfirm || confirm('Initiate autonomous Return to Home (RTH)? Vessel will navigate back to home.')) {
        fetch('/api/rth', { method: 'POST' })
          .then(r => r.json())
          .then(d => {
            if (d.status !== 'ok' && d.error) alert(d.error);
            pollMotorStatus();
          });
      }
    }

    function cancelRTH() {
      vibrate(30);
      fetch('/api/rth/cancel', { method: 'POST' }).then(() => pollMotorStatus()).catch(() => {});
    }

    // ─────────────────────────────────────────────────────────
    // 9. Motor Status & Failsafe UI Synchronization
    // ─────────────────────────────────────────────────────────
    function applyMotorStatus(st) {
      if (!st || st.device !== 'motor_server') return;
      motorStatus = Object.assign({}, motorStatus, st);

      // Sync homePoint automatically if Auto-Home captured it
      if (st.home_set && st.home_lat && st.home_lon) {
        const changed = !homePoint || Math.abs(homePoint.lat - st.home_lat) > 1e-6 || Math.abs(homePoint.lon - st.home_lon) > 1e-6;
        homePoint = { lat: st.home_lat, lon: st.home_lon };
        if (changed) {
          if (currentLayer === 'radar') renderRadar();
          else updateLeaflet();
        }
      }

      // Sync live motor readouts when autonomous modes are active
      if (!jActive && !activeDirection && (st.rth_active || st.loiter_active || st.patrol_active || st.extra_mode !== 'none')) {
        document.getElementById('disp-left').innerText = Math.round(st.left || 0) + '%';
        document.getElementById('disp-right').innerText = Math.round(st.right || 0) + '%';
      }

      // Idle Auto-RTH countdown pill
      const idleS = Number(st.idle_rth_s !== undefined ? st.idle_rth_s : 300);
      const idleRem = Number(st.idle_rem_s !== undefined ? st.idle_rem_s : 300);
      const pill = document.getElementById('idle-countdown-pill');
      const txt = document.getElementById('idle-countdown-txt');
      const drawerRem = document.getElementById('fs-drawer-rem');

      const txtVal = (idleS === 0) ? 'OFF' : formatMMSS(idleRem);
      txt.innerText = txtVal;
      if (drawerRem) drawerRem.innerText = (idleS === 0) ? 'OFF' : formatMMSS(idleRem);

      pill.classList.remove('warn', 'triggered');
      if (st.failsafe_reason === 'idle_timeout' && st.rth_active) {
        pill.classList.add('triggered');
      } else if (idleS > 0 && idleRem <= 60) {
        pill.classList.add('warn');
      }

      // Highlight selected idle option button
      [60, 180, 300, 600, 0].forEach(v => {
        const el = document.getElementById('idle-opt-' + v);
        if (el) el.classList.toggle('active', idleS === v);
      });

      // Sync drawer checkboxes when drawer is closed (avoid fighting user clicks)
      if (activeDrawer !== 'safety') {
        const ah = document.getElementById('fs-auto-home');
        const mr = document.getElementById('fs-mission-rth');
        const gr = document.getElementById('fs-geofence-rth');
        const ts = document.getElementById('trim-slider');
        const tl = document.getElementById('trim-val-lbl');
        if (ah && st.auto_home !== undefined) ah.checked = !!st.auto_home;
        if (mr && st.mission_rth !== undefined) mr.checked = !!st.mission_rth;
        if (gr && st.geofence_rth !== undefined) gr.checked = !!st.geofence_rth;
        if (ts && st.trim !== undefined) {
          ts.value = st.trim;
          if (tl) tl.innerText = st.trim;
        }
      }

      // Mode HUD badge
      const hudMode = document.getElementById('hud-mode');
      let modeTxt = 'MANUAL';
      let modeCol = 'var(--cyan)';
      if (st.estop_latched) {
        modeTxt = 'E-STOP'; modeCol = '#EF4444';
      } else if (st.rth_active) {
        modeTxt = 'RTH'; modeCol = '#F59E0B';
      } else if (st.patrol_active) {
        modeTxt = `WP ${(st.patrol_index || 0) + 1}/${st.patrol_total || 0}`; modeCol = '#10B981';
      } else if (st.loiter_active) {
        modeTxt = 'ANCHOR'; modeCol = '#38BDF8';
      } else if (st.extra_mode === 'hdg_hold') {
        modeTxt = `HDG ${Math.round(st.hold_heading || 0)}°`; modeCol = '#2CE0FF';
      } else if (st.extra_mode === 'cruise') {
        modeTxt = `CRUISE ${Math.round(st.hold_heading || 0)}°`; modeCol = '#2CE0FF';
      } else if (st.extra_mode === 'orbit') {
        modeTxt = `ORBIT ${Math.round(st.orbit_radius || 10)}m`; modeCol = '#2CE0FF';
      }
      hudMode.innerText = modeTxt;
      hudMode.style.color = modeCol;

      // Extra mode label & right-panel active states
      const emLbl = document.getElementById('extra-mode-lbl');
      if (emLbl) emLbl.innerText = (st.extra_mode || 'none').toUpperCase();
      document.getElementById('qbtn-rth').classList.toggle('active', !!st.rth_active);
      document.getElementById('qbtn-hdg').classList.toggle('active', st.extra_mode === 'hdg_hold');
      document.getElementById('qbtn-cruise').classList.toggle('active', st.extra_mode === 'cruise');
      document.getElementById('qbtn-orbit').classList.toggle('active', st.extra_mode === 'orbit');
      const btnLoiter = document.getElementById('btn-loiter');
      if (btnLoiter) btnLoiter.classList.toggle('active', !!st.loiter_active);

      // Patrol progress bar & tap bar stop button
      const pct = st.patrol_active && st.patrol_total > 0
        ? Math.round(((st.patrol_index || 0) / st.patrol_total) * 100)
        : 0;
      const bar = document.getElementById('patrol-prog-bar');
      if (bar) bar.style.width = pct + '%';
      const pTxt = document.getElementById('patrol-status-txt');
      if (pTxt) {
        pTxt.innerText = st.patrol_active
          ? `RUNNING WP ${(st.patrol_index || 0) + 1}/${st.patrol_total} (${pct}%)`
          : 'IDLE';
        pTxt.style.color = st.patrol_active ? '#34D399' : 'var(--text-dim)';
      }
      updateTapBarUi();

      // Failsafe / E-STOP banner
      const banner = document.getElementById('fs-banner');
      const bTxt = document.getElementById('fs-banner-txt');
      if (st.estop_latched) {
        banner.style.display = 'flex';
        banner.classList.remove('info');
        bTxt.innerText = '🛑 E-STOP LATCHED — Auto-RTH paused until resumed';
      } else if (st.failsafe_reason && st.failsafe_reason !== 'none') {
        banner.style.display = 'flex';
        banner.classList.toggle('info', !!st.rth_active);
        const mapReason = {
          idle_timeout: '⏱️ 5-MIN IDLE AUTO-RTH TRIGGERED',
          link_lost: '📡 LINK-LOST AUTO-RTH TRIGGERED',
          geofence: '🛡️ GEOFENCE BREACH AUTO-RTH TRIGGERED'
        };
        bTxt.innerText = mapReason[st.failsafe_reason] || ('⚠️ FAILSAFE: ' + st.failsafe_reason);
      } else {
        banner.style.display = 'none';
      }
    }

    function pollMotorStatus() {
      fetch('/api/status')
        .then(r => r.json())
        .then(st => applyMotorStatus(st))
        .catch(() => {});
    }

    // ─────────────────────────────────────────────────────────
    // 10. Background Poller (1.5s Interval)
    // ─────────────────────────────────────────────────────────
    let latestCompassHeading = 0;

    setInterval(() => {
      // 1. Health
      fetch('/api/health').then(r => r.json()).then(h => {
        ['motor', 'net', 'gps', 'cam'].forEach(k => {
          const el = document.getElementById('ind-' + k);
          const key = k === 'cam' ? 'camera' : k;
          if (el) el.classList.toggle('online', !!h[key]);
        });
      }).catch(() => {});

      // 2. Motor & Failsafe Status (passive link-alive poll, NEVER resets idle timer)
      pollMotorStatus();

      // 3. Compass
      fetch('/api/compass').then(r => r.json()).then(c => {
        const hdg = (c && c.heading !== undefined) ? c.heading : (c && c.heading_deg !== undefined ? c.heading_deg : undefined);
        if (hdg !== undefined) {
          latestCompassHeading = hdg;
          if (currentVessel) {
            currentVessel.heading = hdg;
            if (currentLayer !== 'radar') updateLeaflet();
            else renderRadar();
          }
        }
      }).catch(() => {});

      // 4. GPS Fix
      fetch('/api/gps').then(r => r.json()).then(g => {
        if (g && g.lat !== undefined) {
          const hdg = (g.fused_heading_deg !== undefined && g.fused_heading_deg !== null)
            ? g.fused_heading_deg
            : latestCompassHeading;
          ingestGpsFix(g.lat, g.lon, g.speed_kmph, hdg, !!g.fix);
        }
      }).catch(() => {});

      // 5. Geofence Status
      fetch('/api/geofence/status').then(r => r.json()).then(gf => {
        if (gf && gf.active !== undefined) {
          geofenceState = gf;
          const lbl = document.getElementById('gf-status-lbl');
          if (lbl) {
            lbl.innerText = gf.active ? `ARMED (${Math.round(gf.radius_m || 50)}m)` : 'DISARMED';
            lbl.style.color = gf.active ? '#34D399' : 'var(--text-dim)';
          }
        }
      }).catch(() => {});
    }, 1500);

    // Initial Load Setup
    window.addEventListener('load', () => {
      initLeaflet();
      resizeRadarCanvas();
      refreshPresetDropdown();
      updateMissionSummary();
      updateTapBarUi();
      pollMotorStatus();

      fetch('/api/home/get').then(r => r.json()).then(h => {
        if (h && h.set && h.lat && h.lon) {
          homePoint = { lat: h.lat, lon: h.lon };
          if (leafletMapInstance && (!currentVessel || !currentVessel.lat)) {
            leafletMapInstance.setView([h.lat, h.lon], 17);
          }
          updateLeaflet();
          renderRadar();
        }
      }).catch(() => {});

      fetch('/api/path').then(r => r.json()).then(data => {
        if (data && data.points && data.points.length > 0) {
          data.points.forEach(p => {
            if (p.lat && p.lon) ingestGpsFix(p.lat, p.lon, 0, 0, true);
          });
        }
      }).catch(() => {});
    });
  </script>
</body>
</html>
"""

@app.route("/")
def index():
    return HTML_PAGE, 200, {"Content-Type": "text/html; charset=utf-8"}

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="SWAMN Phone Web Controller")
    parser.add_argument("--port", type=int, default=5000, help="HTTP port (default: 5000)")
    parser.add_argument("--motor-url", default=MOTOR_URL, help="Motor server base URL")
    parser.add_argument("--net-url", default=NET_URL, help="Net server base URL")
    parser.add_argument("--gps-url", default=GPS_URL, help="GPS server base URL")
    parser.add_argument("--camera-url", default=CAMERA_URL, help="Camera server base URL")
    parser.add_argument("--mock", action="store_true", help="Accepted for CLI parity with other servers")
    args = parser.parse_args()

    MOTOR_URL = args.motor_url.rstrip("/")
    NET_URL = args.net_url.rstrip("/")
    GPS_URL = args.gps_url.rstrip("/")
    CAMERA_URL = args.camera_url.rstrip("/")

    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
        s.close()
    except Exception:
        local_ip = "127.0.0.1"

    print("=" * 65)
    print("  SWAMN Mobile Controller & GPS Trail Tracker (Pi 5)")
    print("  Unified Single-DOM Engine (Landscape & Portrait)")
    print("=" * 65)
    print(f"  Phone Browser URL: http://{local_ip}:{args.port}")
    print(f"  Localhost:        http://127.0.0.1:{args.port}")
    print("=" * 65)
    print("Ready for phone connection. Press Ctrl+C to stop.")

    app.run(host="0.0.0.0", port=args.port, debug=False, threaded=True)
