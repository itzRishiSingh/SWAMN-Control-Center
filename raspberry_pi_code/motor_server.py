#!/usr/bin/env python3
"""
SWAMN Motor Server (Raspberry Pi Edition)

Flask HTTP server that replicates the SWAMN_Motor_ESP32 Arduino sketch on a Raspberry Pi.
Controls a BTS7960 Dual H-Bridge to drive two DC motors.
Provides HTTP API endpoints for manual control, Return to Home (RTH) autonomous navigation,
and safety watchdogs.
Updated for Raspberry Pi 5 using lgpio directly.

Hardware:
- Left motor:  RPWM=GPIO12, LPWM=GPIO13, REN=GPIO24, LEN=GPIO25
- Right motor: RPWM=GPIO6,  LPWM=GPIO26, REN=GPIO5,  LEN=GPIO23
- PWM frequency: 1000 Hz

Upgrades (v2):
- Slew limiter (50 Hz background thread) for smooth motor transitions
- Full PID heading controller for RTH (via pi_shared.PID)
- Telemetry logging to SQLite via pi_shared.TelemetryLogger
- Geofence monitor thread: auto-triggers RTH on breach
- New endpoints: /telemetry, /telemetry/export, /drive/timed
- /status now reports left_target, right_target, mock_mode, slew_rate
"""

import io
import os
import time
import math
import json
import threading
import argparse
import requests
import socket
import logging
from flask import Flask, request, jsonify, make_response
from flask_cors import CORS

logging.getLogger('werkzeug').setLevel(logging.ERROR)

# ---------------------------------------------------------------------------
# Optional pi_shared integration (PID, SlewLimiter, TelemetryLogger)
# ---------------------------------------------------------------------------
try:
    from pi_shared import PID, SlewLimiter, TelemetryLogger
    _SHARED = True
except ImportError:
    _SHARED = False
    PID = None
    SlewLimiter = None
    TelemetryLogger = None
    print("pi_shared not found - PID/Telemetry features disabled.")

# ---------------------------------------------------------------------------
# Configuration & State
# ---------------------------------------------------------------------------
APP_DIR       = os.path.dirname(os.path.abspath(__file__))
HOME_FILE     = os.environ.get('SWAMN_HOME_FILE') or os.path.join(APP_DIR, 'home.json')
FAILSAFE_FILE = os.environ.get('SWAMN_FAILSAFE_FILE') or os.path.join(APP_DIR, 'failsafe.json')

app = Flask(__name__)
CORS(app)

_boot_time = time.time()

state = {
    'left_speed':            0,
    'right_speed':           0,
    'left_target':           0,       # slew limiter destination (left)
    'right_target':          0,       # slew limiter destination (right)
    'last_command_time':     _boot_time,
    'last_user_cmd_time':    _boot_time,  # updated ONLY on actual user control commands
    'last_link_time':        _boot_time,  # updated on any valid link traffic (/status, /ping, cmds)
    'client_seen':           False,
    'estop_latched':         False,
    'rth_active':            False,
    'loiter_active':         False,   # Virtual Anchor / Station Keeping
    'loiter_lat':            None,
    'loiter_lon':            None,
    'loiter_radius':         2.0,     # metres — acceptable drift before correcting
    'loiter_drift_m':        0.0,     # live distance from anchor
    'patrol_active':         False,   # Grid / Waypoint Patrol
    'patrol_waypoints':      [],      # list of {'lat': float, 'lon': float}
    'patrol_index':          0,       # current waypoint index
    'patrol_total':          0,       # total waypoints in patrol
    'patrol_loop':           False,   # loop patrol continuously
    'patrol_rth_after':      True,    # auto-RTH when non-loop patrol completes
    'patrol_speed':          45.0,    # patrol cruise %
    'patrol_arrival_radius': 3.0,     # arrival radius in metres
    'home_lat':              None,
    'home_lon':              None,
    'home_heading':          None,    # compass heading (0-360 deg) captured when Home is set
    'home_set':              False,
    'gps_url':               'http://127.0.0.1:5003',  # same-Pi default
    # Failsafe & useful command configuration
    'idle_rth_s':            300,     # 5 minutes user-command idle auto-RTH (0 = OFF)
    'link_rth_s':            60,      # 60s link-lost failsafe (0 = OFF)
    'auto_home':             True,    # auto-set Home once on valid GPS fix if unset
    'mission_rth':           True,    # default RTH-after-mission toggle
    'geofence_rth':          True,    # trigger RTH on geofence breach
    'trim':                  0.0,     # differential steering balance (-20..+20)
    'cruise_speed':          45.0,    # default forward cruise %
    'failsafe_reason':       'none',  # 'none' | 'idle_timeout' | 'link_lost' | 'geofence'
    'extra_mode':            'none',  # 'none' | 'hdg_hold' | 'cruise' | 'orbit'
    'hold_heading':          0.0,     # target heading in deg
    'extra_speed':           0.0,     # speed % for hdg_hold / cruise / orbit
    'orbit_lat':             None,
    'orbit_lon':             None,
    'orbit_radius':          10.0,
    'orbit_cw':              1,
    'geofence_active':       False,
    'geofence_lat':          0.0,
    'geofence_lon':          0.0,
    'geofence_radius':       50.0,
}

# RTH constants (fallback PI when pi_shared unavailable)
RTH_INTERVAL  = 0.600   # seconds between GPS poll + correction
STOP_DISTANCE = 3.0     # metres - declare arrival
KP            = 1.2
KI            = 0.008

# Use RLock so the same thread can re-acquire (e.g. nested helpers)
state_lock       = threading.RLock()
_mode_lock       = threading.RLock()
_timed_drive_gen = 0
rth_thread       = None
rth_cancel_event = threading.Event()

loiter_thread       = None
loiter_cancel_event = threading.Event()

patrol_thread       = None
patrol_cancel_event = threading.Event()

extra_thread       = None
extra_cancel_event = threading.Event()

# ---------------------------------------------------------------------------
# Slew limiter globals (50 Hz background thread)
# ---------------------------------------------------------------------------
_left_slew_val  = 0.0
_right_slew_val = 0.0
_slew_rate      = 150.0   # % duty-cycle units per second
_slew_lock      = threading.Lock()

# ---------------------------------------------------------------------------
# Telemetry (optional) — use home-relative path so any username works
# ---------------------------------------------------------------------------
_tele_db = os.environ.get('SWAMN_TELEMETRY_DB') or os.path.join(APP_DIR, 'motor_telemetry.db')
_telemetry = None
if _SHARED and TelemetryLogger:
    try:
        _telemetry = TelemetryLogger(_tele_db)
    except Exception as _te:
        print(f"[WARN] TelemetryLogger init failed: {_te} — telemetry disabled.")

# ---------------------------------------------------------------------------
# lgpio Hardware Abstraction
# ---------------------------------------------------------------------------
try:
    import lgpio as _lgpio
    _LGPIO_AVAILABLE = True
except ImportError:
    _lgpio = None
    _LGPIO_AVAILABLE = False
    print("lgpio not found - will run in mock mode.")

_h        = None   # lgpio chip handle
MOCK_MODE = False

# Pin Definitions
L_RPWM = 12
L_LPWM = 13
L_REN  = 24
L_LEN  = 25

R_RPWM = 6
R_LPWM = 26
R_REN  = 5
R_LEN  = 23

PWM_FREQ = 1000  # Hz


def setup_hardware(mock_override: bool = False) -> None:
    """Initialise lgpio chip and claim all motor-control pins.

    Falls back to mock mode if lgpio is unavailable or chip open fails.
    """
    global _h, MOCK_MODE

    if mock_override or not _LGPIO_AVAILABLE:
        if mock_override:
            print("Mock mode forced via CLI.")
        else:
            print("lgpio unavailable - mock mode.")
        MOCK_MODE = True
        return

    try:
        # Pi 5 exposes the 40-pin header via RP1 southbridge → gpiochip4.
        # Pi 4 and earlier use gpiochip0. Try 4 first, fall back to 0.
        try:
            _h = _lgpio.gpiochip_open(4)
        except Exception:
            _h = _lgpio.gpiochip_open(0)

        # Enable / direction pins (high = H-bridge enabled)
        for pin in [L_REN, L_LEN, R_REN, R_LEN]:
            _lgpio.gpio_claim_output(_h, pin, 0)

        _lgpio.gpio_write(_h, L_REN, 1)
        _lgpio.gpio_write(_h, L_LEN, 1)
        _lgpio.gpio_write(_h, R_REN, 1)
        _lgpio.gpio_write(_h, R_LEN, 1)

        # PWM pins - claim then start at 0 %
        for pin in [L_RPWM, L_LPWM, R_RPWM, R_LPWM]:
            _lgpio.gpio_claim_output(_h, pin, 0)
            _lgpio.tx_pwm(_h, pin, PWM_FREQ, 0)

        MOCK_MODE = False
        print(f"lgpio hardware initialised: chip handle={_h}")

    except Exception as e:
        print(f"lgpio init failed: {e}. Falling back to mock mode.")
        _h = None
        MOCK_MODE = True


def _apply_motor_pwm(left: float, right: float) -> None:
    """Write PWM duty cycles directly to the H-bridge.

    Args:
        left:  Speed for left motor,  -100 to 100.
        right: Speed for right motor, -100 to 100.

    Called exclusively by the slew thread (or stop/cleanup paths).
    """
    if _h is None:
        return  # mock - skip silently

    # Left motor
    if left > 0:
        _lgpio.tx_pwm(_h, L_RPWM, PWM_FREQ, left)
        _lgpio.tx_pwm(_h, L_LPWM, PWM_FREQ, 0)
    elif left < 0:
        _lgpio.tx_pwm(_h, L_RPWM, PWM_FREQ, 0)
        _lgpio.tx_pwm(_h, L_LPWM, PWM_FREQ, -left)
    else:
        _lgpio.tx_pwm(_h, L_RPWM, PWM_FREQ, 0)
        _lgpio.tx_pwm(_h, L_LPWM, PWM_FREQ, 0)

    # Right motor
    if right > 0:
        _lgpio.tx_pwm(_h, R_RPWM, PWM_FREQ, right)
        _lgpio.tx_pwm(_h, R_LPWM, PWM_FREQ, 0)
    elif right < 0:
        _lgpio.tx_pwm(_h, R_RPWM, PWM_FREQ, 0)
        _lgpio.tx_pwm(_h, R_LPWM, PWM_FREQ, -right)
    else:
        _lgpio.tx_pwm(_h, R_RPWM, PWM_FREQ, 0)
        _lgpio.tx_pwm(_h, R_LPWM, PWM_FREQ, 0)


def _zero_targets_internal() -> None:
    """Zero motor targets without modifying user-command or link timers."""
    with state_lock:
        state['left_target']  = 0.0
        state['right_target'] = 0.0


def _hard_zero_slew() -> None:
    """Immediately zero both slew-limiter accumulators and hardware PWM output."""
    global _left_slew_val, _right_slew_val
    with state_lock:
        state['left_target']  = 0.0
        state['right_target'] = 0.0
        state['left_speed']   = 0.0
        state['right_speed']  = 0.0
    with _slew_lock:
        _left_slew_val  = 0.0
        _right_slew_val = 0.0
        _apply_motor_pwm(0.0, 0.0)


def set_motors(left: float, right: float) -> None:
    """Set slew-limiter targets for both motors and reset the drive watchdog timer.

    Actual PWM output ramps toward these targets in the slew_thread at 50 Hz.
    Logs the command to telemetry when pi_shared is available.

    Args:
        left:  Desired left motor speed,  -100 to 100.
        right: Desired right motor speed, -100 to 100.
    """
    left  = max(-100.0, min(100.0, float(left)))
    right = max(-100.0, min(100.0, float(right)))

    with state_lock:
        state['left_target']       = left
        state['right_target']      = right
        state['last_command_time'] = time.time()

    if _telemetry:
        _telemetry.log('manual', left, right)


def _mark_link_alive() -> None:
    """Record passive link activity (/status, /ping) without resetting idle timer."""
    with state_lock:
        state['last_link_time'] = time.time()
        state['client_seen']    = True


def _mark_user_command(clear_estop: bool = True, clear_fs_reason: bool = True) -> None:
    """Record an explicit user control command for the idle Auto-RTH failsafe."""
    now = time.time()
    with state_lock:
        state['last_user_cmd_time'] = now
        state['last_link_time']     = now
        state['client_seen']        = True
        if clear_estop:
            state['estop_latched'] = False
        if clear_fs_reason:
            state['failsafe_reason'] = 'none'


def _parse_bool(val, default: bool = False) -> bool:
    """Parse flexible bool values from JSON or query parameters."""
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    s = str(val).strip().lower()
    if s in ('1', 'true', 'yes', 'on'):
        return True
    if s in ('0', 'false', 'no', 'off'):
        return False
    return default


def _get_req_params() -> dict:
    """Merge URL query args and optional JSON body into a single dict."""
    params = {}
    for k, v in request.args.items():
        params[k] = v
    body = request.get_json(force=True, silent=True)
    if isinstance(body, dict):
        for k, v in body.items():
            if v is not None:
                params[k] = v
    return params


def _apply_trim(left: float, right: float) -> tuple[float, float]:
    """Apply differential steering trim (-20..+20) while keeping 0,0 exact stop."""
    if abs(left) < 0.01 and abs(right) < 0.01:
        return 0.0, 0.0
    with state_lock:
        trim = float(state['trim'])
    if abs(trim) < 0.01:
        return left, right
    l_out = max(-100.0, min(100.0, left  * (1.0 + trim / 100.0)))
    r_out = max(-100.0, min(100.0, right * (1.0 - trim / 100.0)))
    return round(l_out, 2), round(r_out, 2)


# ---------------------------------------------------------------------------
# Background thread: slew limiter at 50 Hz
# ---------------------------------------------------------------------------

def slew_thread() -> None:
    """Ramp actual PWM output toward the current targets at _slew_rate units/sec.

    Runs as a daemon thread at ~50 Hz.  Writes the smoothed values back to
    state['left_speed'] / state['right_speed'] so /status always reflects the
    real hardware output.
    """
    global _left_slew_val, _right_slew_val

    dt = 0.02  # 50 Hz

    while True:
        time.sleep(dt)

        with state_lock:
            lt = state['left_target']
            rt = state['right_target']

        with _slew_lock:
            max_d = _slew_rate * dt

            # Clamp step toward target
            _left_slew_val  += max(-max_d, min(max_d, lt - _left_slew_val))
            _right_slew_val += max(-max_d, min(max_d, rt - _right_slew_val))

            _apply_motor_pwm(_left_slew_val, _right_slew_val)

            with state_lock:
                state['left_speed']  = round(_left_slew_val, 1)
                state['right_speed'] = round(_right_slew_val, 1)


# ---------------------------------------------------------------------------
# Helper Functions
# ---------------------------------------------------------------------------

def get_local_ip() -> str:
    """Return the primary outbound IPv4 address of this host."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return the great-circle distance in metres between two GPS coordinates."""
    R    = 6_371_000
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a    = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2) ** 2
    a    = max(0.0, min(1.0, a))
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def calculate_bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return the initial compass bearing (0-360 deg) from point 1 to point 2."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dlam = math.radians(lon2 - lon1)
    y    = math.sin(dlam) * math.cos(phi2)
    x    = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dlam)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def signed_angle_error(target: float, current: float) -> float:
    """Return the shortest signed angular difference (target - current) in degrees.

    Result is in the range (-180, +180].
    """
    return (target - current + 540) % 360 - 180


def load_home() -> None:
    """Load persisted home position from home.json into shared state."""
    if os.path.exists(HOME_FILE):
        try:
            with open(HOME_FILE, 'r') as f:
                data = json.load(f)
            h_lat = data.get('lat')
            h_lon = data.get('lon')
            h_hdg = data.get('heading')
            h_set = bool(data.get('set', False)) and (h_lat is not None and h_lon is not None)
            with state_lock:
                state['home_lat'] = float(h_lat) if h_lat is not None else None
                state['home_lon'] = float(h_lon) if h_lon is not None else None
                state['home_heading'] = (float(h_hdg) % 360.0) if h_hdg is not None else None
                state['home_set'] = h_set
        except Exception as e:
            print(f"Error loading home: {e}")


def save_home() -> None:
    """Persist current home position from shared state to home.json."""
    with state_lock:
        data = {
            'lat': state['home_lat'],
            'lon': state['home_lon'],
            'heading': state['home_heading'],
            'set': state['home_set'],
        }
    try:
        with open(HOME_FILE, 'w') as f:
            json.dump(data, f)
    except Exception as e:
        print(f"Error saving home: {e}")


def load_failsafe() -> None:
    """Load persisted failsafe configuration from failsafe.json if present."""
    if os.path.exists(FAILSAFE_FILE):
        try:
            with open(FAILSAFE_FILE, 'r') as f:
                data = json.load(f)
            with state_lock:
                if 'idle_rth_s' in data:
                    state['idle_rth_s'] = max(0, min(86400, int(data['idle_rth_s'])))
                if 'link_rth_s' in data:
                    state['link_rth_s'] = max(0, min(86400, int(data['link_rth_s'])))
                if 'auto_home' in data:
                    state['auto_home'] = bool(data['auto_home'])
                if 'mission_rth' in data:
                    state['mission_rth'] = bool(data['mission_rth'])
                if 'geofence_rth' in data:
                    state['geofence_rth'] = bool(data['geofence_rth'])
                if 'trim' in data:
                    state['trim'] = max(-20.0, min(20.0, float(data['trim'])))
                if 'cruise_speed' in data:
                    state['cruise_speed'] = max(10.0, min(100.0, float(data['cruise_speed'])))
        except Exception as e:
            print(f"Error loading failsafe config: {e}")


def save_failsafe() -> None:
    """Persist failsafe configuration to failsafe.json."""
    with state_lock:
        data = {
            'idle_rth_s':   state['idle_rth_s'],
            'link_rth_s':   state['link_rth_s'],
            'auto_home':    state['auto_home'],
            'mission_rth':  state['mission_rth'],
            'geofence_rth': state['geofence_rth'],
            'trim':         state['trim'],
            'cruise_speed': state['cruise_speed'],
        }
    try:
        with open(FAILSAFE_FILE, 'w') as f:
            json.dump(data, f, indent=2)
    except Exception as e:
        print(f"Error saving failsafe config: {e}")


def get_failsafe_json() -> dict:
    """Build failsafe config & countdown status dict."""
    now = time.time()
    with state_lock:
        idle_s = int(state['idle_rth_s'])
        link_s = int(state['link_rth_s'])
        idle_rem = max(0, int(round(idle_s - (now - state['last_user_cmd_time'])))) if idle_s > 0 else 0
        link_rem = max(0, int(round(link_s - (now - state['last_link_time'])))) if link_s > 0 else 0
        return {
            "idle_rth_s":      idle_s,
            "idle_rem_s":      idle_rem,
            "link_rth_s":      link_s,
            "link_rem_s":      link_rem,
            "auto_home":       bool(state['auto_home']),
            "mission_rth":     bool(state['mission_rth']),
            "geofence_rth":    bool(state['geofence_rth']),
            "trim":            state['trim'],
            "cruise_speed":    state['cruise_speed'],
            "failsafe_reason": state['failsafe_reason'],
            "estop_latched":   bool(state['estop_latched']),
            "extra_mode":      state['extra_mode'],
            "hold_heading":    round(float(state['hold_heading']), 1),
            "geofence_active": bool(state['geofence_active']),
        }


def get_status_json() -> dict:
    """Build the status dict returned by /status and /ping."""
    now = time.time()
    with state_lock:
        ms_since = int((now - state['last_command_time']) * 1000)
        idle_s   = int(state['idle_rth_s'])
        link_s   = int(state['link_rth_s'])
        idle_rem = max(0, int(round(idle_s - (now - state['last_user_cmd_time'])))) if idle_s > 0 else 0
        link_rem = max(0, int(round(link_s - (now - state['last_link_time'])))) if link_s > 0 else 0
        return {
            "device":           "motor_server",
            "left":             state['left_speed'],
            "right":            state['right_speed'],
            "left_target":      state['left_target'],
            "right_target":     state['right_target'],
            "rth_active":       state['rth_active'],
            "loiter_active":    state['loiter_active'],
            "loiter_drift_m":   state['loiter_drift_m'],
            "anchor_lat":       state['loiter_lat'],
            "anchor_lon":       state['loiter_lon'],
            "patrol_active":    state['patrol_active'],
            "patrol_index":     state['patrol_index'],
            "patrol_total":     state['patrol_total'],
            "patrol_loop":      state['patrol_loop'],
            "patrol_rth_after": state['patrol_rth_after'],
            "home_set":         state['home_set'],
            "home_lat":         state['home_lat'],
            "home_lon":         state['home_lon'],
            "home_heading":     state['home_heading'],
            "ip":               get_local_ip(),
            "ms_since_command": ms_since,
            "mock_mode":        MOCK_MODE,
            "slew_rate":        _slew_rate,
            # Additive failsafe & useful mode fields
            "idle_rth_s":       idle_s,
            "idle_rem_s":       idle_rem,
            "link_rth_s":       link_s,
            "link_rem_s":       link_rem,
            "auto_home":        bool(state['auto_home']),
            "mission_rth":      bool(state['mission_rth']),
            "geofence_rth":     bool(state['geofence_rth']),
            "trim":             state['trim'],
            "cruise_speed":     state['cruise_speed'],
            "failsafe_reason":  state['failsafe_reason'],
            "extra_mode":       state['extra_mode'],
            "hold_heading":     round(float(state['hold_heading']), 1),
            "estop_latched":    bool(state['estop_latched']),
            "orbit_active":     state['extra_mode'] == 'orbit',
            "orbit_lat":        state['orbit_lat'],
            "orbit_lon":        state['orbit_lon'],
            "orbit_radius":     state['orbit_radius'],
            "geofence_active":  bool(state['geofence_active']),
        }


def _extract_valid_gps(gps: dict | None) -> tuple[bool, float, float, float]:
    """Return (valid, lat, lon, heading_deg) from a GPS JSON dict."""
    if not isinstance(gps, dict):
        return False, 0.0, 0.0, 0.0
    if not gps.get('fix', False):
        return False, 0.0, 0.0, 0.0
    age_ms = gps.get('age_ms')
    if age_ms is not None:
        try:
            age_val = int(age_ms)
            if age_val < 0 or age_val > 5000:
                return False, 0.0, 0.0, 0.0
        except (TypeError, ValueError):
            pass
    try:
        raw_lat = gps.get('smooth_lat')
        if raw_lat is None or raw_lat == 0.0:
            raw_lat = gps.get('lat', 0.0)
        raw_lon = gps.get('smooth_lon')
        if raw_lon is None or raw_lon == 0.0:
            raw_lon = gps.get('lon', 0.0)
        lat = float(raw_lat if raw_lat is not None else 0.0)
        lon = float(raw_lon if raw_lon is not None else 0.0)
        if not (math.isfinite(lat) and math.isfinite(lon)):
            return False, 0.0, 0.0, 0.0
        if lat == 0.0 and lon == 0.0:
            return False, 0.0, 0.0, 0.0
        sats = gps.get('sats')
        hdop = gps.get('hdop')
        if sats is not None and int(sats) < 4:
            return False, 0.0, 0.0, 0.0
        if hdop is not None and float(hdop) > 2.5:
            return False, 0.0, 0.0, 0.0
        hdg = None
        for key in ('fused_heading_deg', 'heading_deg', 'heading', 'track', 'gps_course_deg'):
            val = gps.get(key)
            if val is not None:
                try:
                    val_f = float(val)
                    if math.isfinite(val_f):
                        hdg = val_f
                        break
                except (TypeError, ValueError):
                    continue
        if hdg is None:
            hdg = 0.0
        return True, lat, lon, hdg % 360.0
    except (TypeError, ValueError):
        return False, 0.0, 0.0, 0.0


def _is_heading_usable(gps: dict | None) -> bool:
    """Return True if compass is OK or GPS course-over-ground is active."""
    if not isinstance(gps, dict):
        return False
    if gps.get('compass_ok') is False:
        try:
            spd = float(gps.get('speed_kmph') or 0.0)
            crs = gps.get('gps_course_deg')
            return spd > 0.5 and crs is not None
        except (TypeError, ValueError):
            return False
    return True


def _try_auto_home_from_gps(gps_url: str) -> None:
    """If auto_home is enabled and Home is not set yet, capture Home once on solid GPS."""
    with state_lock:
        if not state['auto_home'] or state['home_set']:
            return
    gps = _fetch_gps(gps_url)
    valid, lat, lon, hdg = _extract_valid_gps(gps)
    if not valid:
        return
    hdg_usable = _is_heading_usable(gps)
    with state_lock:
        if state['home_set'] or not state['auto_home']:
            return
        state['home_lat'] = lat
        state['home_lon'] = lon
        state['home_heading'] = round(hdg % 360.0, 1) if hdg_usable else None
        state['home_set'] = True
    save_home()
    print(
        f"[AUTO-HOME] Solid GPS fix acquired — Home automatically saved at "
        f"{lat:.6f}, {lon:.6f} (heading={state['home_heading']})"
    )


# ---------------------------------------------------------------------------
# Watchdog Thread
# ---------------------------------------------------------------------------

def watchdog_thread() -> None:
    """Safety watchdogs:
    1. 5s manual drive silence -> stop motors.
    2. 60s link-lost silence -> auto-RTH (failsafe_reason='link_lost').
    3. 5-min user-command idle -> auto-RTH if dist > 5m (failsafe_reason='idle_timeout').
    4. Auto-Home on solid GPS fix (once, if home not set yet).
    """
    last_auto_home_chk = 0.0
    last_idle_gps_chk  = 0.0

    while True:
        time.sleep(1)
        now = time.time()

        with state_lock:
            elapsed_drive = now - state['last_command_time']
            elapsed_link  = now - state['last_link_time']
            elapsed_user  = now - state['last_user_cmd_time']
            rth_active    = state['rth_active']
            loiter_active = state['loiter_active']
            patrol_active = state['patrol_active']
            extra_mode    = state['extra_mode']
            home_set      = state['home_set']
            home_lat      = state['home_lat']
            home_lon      = state['home_lon']
            estop_latched = state['estop_latched']
            client_seen   = state['client_seen']
            idle_rth_s    = int(state['idle_rth_s'])
            link_rth_s    = int(state['link_rth_s'])
            auto_home     = bool(state['auto_home'])
            gps_url       = state['gps_url']
            moving        = (
                state['left_speed'] != 0
                or state['right_speed'] != 0
                or state['left_target'] != 0
                or state['right_target'] != 0
            )

        # 0. Auto-Home on solid GPS fix
        if auto_home and not home_set and (now - last_auto_home_chk) >= 3.0:
            last_auto_home_chk = now
            _try_auto_home_from_gps(gps_url)

        # 1. Existing 5 s manual drive stop watchdog
        if (
            elapsed_drive > 5.0
            and not rth_active
            and not loiter_active
            and not patrol_active
            and extra_mode == 'none'
            and moving
        ):
            print("Watchdog: No drive command for 5 s - stopping motors.")
            if _telemetry:
                _telemetry.log('watchdog', 0, 0, 'auto-stop')
            _zero_targets_internal()

        # 2. Existing 60 s link-lost failsafe (skip during active Patrol so out-of-range missions complete)
        if (
            link_rth_s > 0
            and client_seen
            and elapsed_link >= link_rth_s
            and home_set
            and not estop_latched
            and not rth_active
            and not patrol_active
        ):
            already_home = False
            if home_lat is not None and home_lon is not None:
                gps = _fetch_gps(gps_url)
                valid, cur_lat, cur_lon, _ = _extract_valid_gps(gps)
                if valid and haversine(cur_lat, cur_lon, home_lat, home_lon) <= STOP_DISTANCE:
                    already_home = True
            if not already_home:
                print(f"Watchdog: Link lost for {link_rth_s} s - triggering RTH.")
                with state_lock:
                    state['failsafe_reason'] = 'link_lost'
                start_rth()
            continue

        # 3. 5-Minute User-Command-Idle Auto-RTH failsafe (manual/idle only, distance > 5m)
        if (
            idle_rth_s > 0
            and elapsed_user >= idle_rth_s
            and home_set
            and not estop_latched
            and not rth_active
            and not loiter_active
            and not patrol_active
            and extra_mode == 'none'
            and (now - last_idle_gps_chk) >= 2.0
        ):
            last_idle_gps_chk = now
            gps = _fetch_gps(gps_url)
            valid, cur_lat, cur_lon, _ = _extract_valid_gps(gps)
            if valid and home_lat is not None and home_lon is not None:
                dist = haversine(cur_lat, cur_lon, home_lat, home_lon)
                if dist > 5.0:
                    print(
                        f"Watchdog: User command idle for {idle_rth_s} s "
                        f"(dist={dist:.1f}m > 5m) - triggering Idle Auto-RTH."
                    )
                    if _telemetry:
                        _telemetry.log('watchdog', 0, 0, f'idle-rth dist={dist:.1f}m')
                    with state_lock:
                        state['failsafe_reason'] = 'idle_timeout'
                    start_rth()


# ---------------------------------------------------------------------------
# RTH Task
# ---------------------------------------------------------------------------

def _cancel_all_modes_locked() -> None:
    """Atomically cancel all active autonomous modes under _mode_lock."""
    with _mode_lock:
        cancel_rth()
        cancel_loiter()
        cancel_patrol()
        cancel_extra_mode()


def _compute_differential_drive(
    err: float,
    base_speed: float,
    dt: float,
    pid,
    kp: float,
    ki: float,
    integral_error: float,
    int_limit: float,
    allow_reverse: bool = False,
) -> tuple[float, float, float]:
    """Compute (left, right, integral_error) for aggressive tank/differential steering.

    When allow_reverse=True and the target is behind the boat (|err| > 125 deg),
    drives in reverse using the stern heading error so the boat backs straight
    toward the target to correct its position instead of spinning 180 deg.

    When moving forward (base_speed > 0.5) and heading error exceeds 45 deg
    (outside the reverse cone), resets the PID and performs an aggressive
    counter-rotating spin in place (e.g. +50% left, -50% right to turn right).
    """
    if allow_reverse and base_speed > 0.5 and abs(err) > 125.0:
        rev_err = signed_angle_error(err, 180.0)
        rev_base = -min(float(base_speed), 45.0)
        if pid is not None:
            pid.reset()
        rev_corr = max(-45.0, min(45.0, kp * rev_err))
        left = max(-100.0, min(100.0, rev_base + rev_corr))
        right = max(-100.0, min(100.0, rev_base - rev_corr))
        return left, right, 0.0

    if base_speed > 0.5 and abs(err) > 45.0:
        if pid is not None:
            pid.reset()
        spin = 50.0
        return (spin, -spin, 0.0) if err > 0.0 else (-spin, spin, 0.0)

    if pid is not None:
        correction = pid.compute(err, dt)
    else:
        integral_error = max(-int_limit, min(int_limit, integral_error + err * dt))
        correction = (kp * err) + (ki * integral_error)

    if base_speed <= 0.0:
        spin = 50.0 if abs(err) > 15.0 else max(25.0, min(50.0, abs(correction)))
        return (spin, -spin, integral_error) if err >= 0.0 else (-spin, spin, integral_error)

    left = max(-100.0, min(100.0, base_speed + correction))
    right = max(-100.0, min(100.0, base_speed - correction))
    return left, right, integral_error


def _turn_to_heading(
    target_heading: float,
    gps_url: str,
    cancel_ev: threading.Event,
    is_owner_fn,
    tol_deg: float = 12.0,
    timeout_s: float = 10.0,
    spin_pct: float = 50.0,
    poll_s: float = 0.25,
    tag: str = "TURN",
) -> bool:
    """Stop and counter-rotate in place until facing target_heading (within tol_deg).

    Returns True if aligned within tolerance before timeout/cancellation.
    """
    target_heading = float(target_heading) % 360.0
    _zero_targets_internal()
    deadline = time.time() + max(1.0, float(timeout_s))
    print(f"[{tag}] Rotating in place to heading {target_heading:.1f} deg (tol={tol_deg:.1f} deg)...")

    while not cancel_ev.is_set() and is_owner_fn() and time.time() < deadline:
        cur_hdg = _get_current_heading(gps_url)
        if cancel_ev.is_set() or not is_owner_fn():
            break
        if cur_hdg is None:
            _zero_targets_internal()
            cancel_ev.wait(poll_s)
            continue

        err = signed_angle_error(target_heading, cur_hdg)
        if abs(err) <= tol_deg:
            _zero_targets_internal()
            print(f"[{tag}] Aligned to {cur_hdg:.1f} deg (target {target_heading:.1f} deg, err={err:+.1f} deg).")
            return True

        spin = float(spin_pct) if abs(err) > 20.0 else max(30.0, min(float(spin_pct), abs(err) * 2.0))
        left, right = (spin, -spin) if err > 0.0 else (-spin, spin)
        with state_lock:
            if cancel_ev.is_set() or not is_owner_fn():
                break
            state['left_target']  = left
            state['right_target'] = right

        if _telemetry:
            _telemetry.log(tag.lower(), left, right, f'hdg={cur_hdg:.1f}->{target_heading:.1f}')

        cancel_ev.wait(poll_s)

    _zero_targets_internal()
    if not cancel_ev.is_set() and is_owner_fn():
        print(f"[{tag}] Turn timeout reached ({timeout_s:.1f}s) — stopping motors.")
    return False


def rth_task(cancel_ev: threading.Event | None = None) -> None:
    """Autonomous Return-To-Home navigation loop.

    Uses pi_shared.PID for heading correction when available; falls back to
    a simple PI controller otherwise.  Prefers /gps/smooth (fused) data and
    falls back to /gps if the smooth endpoint is unavailable.
    """
    if cancel_ev is None:
        cancel_ev = rth_cancel_event

    # Instantiate PID controller once per RTH run
    _pid = (
        PID(kp=1.2, ki=0.008, kd=0.15, output_limit=60, integral_limit=500)
        if _SHARED and PID
        else None
    )

    # Fallback PI state
    integral_error = 0.0

    with state_lock:
        target_lat   = state['home_lat']
        target_lon   = state['home_lon']
        home_heading = state['home_heading']
        gps_url      = state['gps_url']
        state['rth_active'] = True

    print(f"RTH Started. Target: {target_lat}, {target_lon}")
    my_thread = threading.current_thread()
    last_loop_t = time.time()

    try:
        while not cancel_ev.is_set():
            if rth_thread is not my_thread:
                break
            try:
                gps_data = _fetch_gps(gps_url)
                if cancel_ev.is_set() or rth_thread is not my_thread:
                    break
                valid, current_lat, current_lon, heading = _extract_valid_gps(gps_data)
                if not valid or not _is_heading_usable(gps_data):
                    _zero_targets_internal()
                    cancel_ev.wait(RTH_INTERVAL)
                    last_loop_t = time.time()
                    continue

                now = time.time()
                dt = max(0.05, min(2.0, now - last_loop_t))
                last_loop_t = now

                dist = haversine(current_lat, current_lon, target_lat, target_lon)
                print(f"RTH: Dist={dist:.1f} m  Heading={heading:.1f} deg")

                if dist <= STOP_DISTANCE:
                    print("RTH: Arrived at home — stopping before heading alignment.")
                    _zero_targets_internal()
                    cancel_ev.wait(0.8)
                    if (
                        not cancel_ev.is_set()
                        and rth_thread is my_thread
                        and home_heading is not None
                    ):
                        _turn_to_heading(
                            home_heading,
                            gps_url,
                            cancel_ev,
                            lambda: rth_thread is my_thread,
                            tol_deg=8.0,
                            timeout_s=12.0,
                            spin_pct=50.0,
                            poll_s=0.25,
                            tag="RTH-ALIGN",
                        )
                    break

                target_bearing = calculate_bearing(
                    current_lat, current_lon, target_lat, target_lon
                )
                err = signed_angle_error(target_bearing, heading)

                # Distance-adaptive base speed
                if dist > 20:
                    base_speed = 60
                elif dist > 5:
                    base_speed = 40
                else:
                    base_speed = 20

                # PID or fallback PI correction (aggressive tank turn + reverse on close overshoot)
                left, right, integral_error = _compute_differential_drive(
                    err,
                    base_speed,
                    dt,
                    _pid,
                    KP,
                    KI,
                    integral_error,
                    500.0,
                    allow_reverse=(dist <= 12.0),
                )

                # Set slew targets directly (avoids resetting watchdog timer
                # via set_motors() which touches last_command_time)
                with state_lock:
                    if cancel_ev.is_set() or rth_thread is not my_thread:
                        break
                    state['left_target']  = left
                    state['right_target'] = right

                if _telemetry:
                    _telemetry.log('rth', left, right)

            except Exception as e:
                print(f"RTH error: {e}")
                _zero_targets_internal()

            cancel_ev.wait(RTH_INTERVAL)

    finally:
        with state_lock:
            if rth_thread is my_thread:
                _zero_targets_internal()
                state['rth_active'] = False
        print("RTH finished / cancelled.")


def start_rth() -> bool:
    """Start the RTH background thread (no-op if already running or home not set).

    Cancels any active Loiter, Patrol, or extra autonomous mode before starting.

    Returns:
        True if RTH was started or already running, False if home is not set.
    """
    global rth_thread, rth_cancel_event, _timed_drive_gen

    with _mode_lock:
        with state_lock:
            if not state['home_set'] or state['home_lat'] is None or state['home_lon'] is None:
                return False
            if state['rth_active'] and rth_thread is not None and rth_thread.is_alive():
                return True
            state['estop_latched'] = False
            _timed_drive_gen += 1

        cancel_loiter()
        cancel_patrol()
        cancel_extra_mode()

        with state_lock:
            state['rth_active'] = True
        rth_cancel_event = threading.Event()
        ev = rth_cancel_event
        rth_thread = threading.Thread(target=rth_task, args=(ev,), daemon=True, name="rth_task")
        rth_thread.start()
        return True


def cancel_rth() -> None:
    """Signal the RTH thread to stop and wait up to 2 s for it to exit."""
    global rth_cancel_event

    with _mode_lock:
        t = rth_thread
        with state_lock:
            active = state['rth_active']
        if not active and not (t is not None and t.is_alive()):
            return

        rth_cancel_event.set()
        if t and t is not threading.current_thread():
            t.join(timeout=2.0)
        with state_lock:
            state['rth_active'] = False


# ---------------------------------------------------------------------------
# Geofence Monitor Thread
# ---------------------------------------------------------------------------

def _handle_geofence_breach() -> None:
    """Respond to a geofence breach: trigger RTH if home is set, else halt all motors."""
    with state_lock:
        state['failsafe_reason'] = 'geofence'
        home_ok = bool(state['home_set'] and state['home_lat'] is not None and state['home_lon'] is not None)
    if home_ok and start_rth():
        return
    # No home set (or RTH could not start): stop autonomous modes & halt motors
    cancel_loiter()
    cancel_patrol()
    cancel_extra_mode()
    _hard_zero_slew()


def geofence_monitor_thread() -> None:
    """Poll geofence state every 3 s and trigger RTH (or halt) on breach if geofence_rth is active."""
    local_breached = False
    while True:
        time.sleep(3)
        try:
            with state_lock:
                gps_url      = state['gps_url']
                rth_active   = state['rth_active']
                estop        = state['estop_latched']
                geofence_rth = state['geofence_rth']
                local_active = state['geofence_active']
                gf_lat       = state['geofence_lat']
                gf_lon       = state['geofence_lon']
                gf_rad       = state['geofence_radius']

            if not local_active:
                local_breached = False

            if rth_active or estop or not geofence_rth:
                continue

            # 1. Check local motor_server geofence if armed
            if local_active:
                gps = _fetch_gps(gps_url)
                valid, cur_lat, cur_lon, _ = _extract_valid_gps(gps)
                if valid:
                    dist = haversine(cur_lat, cur_lon, gf_lat, gf_lon)
                    hyst = min(2.0, gf_rad * 0.05)
                    if dist > gf_rad:
                        local_breached = True
                        print(f"Geofence breach (local, {dist:.1f}m > {gf_rad:.1f}m)! Triggering failsafe.")
                        _handle_geofence_breach()
                        continue
                    elif local_breached and dist <= max(0.0, gf_rad - hyst):
                        local_breached = False

            # 2. Also poll gps_server /geofence/status
            r = requests.get(f"{gps_url}/geofence/status", timeout=2)
            d = r.json()

            if d.get('active') and not d.get('inside', True):
                print("Geofence breach! Triggering failsafe.")
                _handle_geofence_breach()

        except Exception:
            pass  # network errors are expected; keep looping silently


# ---------------------------------------------------------------------------
# Virtual Anchor (Loiter / Station Keeping)
# ---------------------------------------------------------------------------

# Poll interval for the loiter correction loop
LOITER_INTERVAL = 0.5   # seconds — corrects up to 2 times per second

def _fetch_gps(gps_url: str) -> dict | None:
    """Shared GPS fetcher used by loiter, patrol and RTH tasks."""
    for endpoint in (f"{gps_url}/gps/smooth", f"{gps_url}/gps"):
        try:
            resp = requests.get(endpoint, timeout=2)
            if resp.status_code == 200:
                return resp.json()
        except Exception:
            continue
    return None


def loiter_task(cancel_ev: threading.Event | None = None) -> None:
    """Virtual Anchor — hold position within loiter_radius metres.

    The boat idles when within the dead-zone radius. If it drifts outside,
    it applies a gentle corrective burst proportional to the angle error to
    nudge it back on track, then idles again.  Very tight PID tuning keeps
    motor pulses short so the boat doesn't overshoot its anchor point.
    """
    if cancel_ev is None:
        cancel_ev = loiter_cancel_event

    _pid = (
        PID(kp=0.8, ki=0.003, kd=0.10, output_limit=45, integral_limit=300)
        if _SHARED and PID
        else None
    )
    integral_error = 0.0

    with state_lock:
        anchor_lat    = state['loiter_lat']
        anchor_lon    = state['loiter_lon']
        radius        = state['loiter_radius']
        gps_url       = state['gps_url']
        state['loiter_active'] = True

    print(f"[LOITER] Virtual Anchor set at {anchor_lat:.6f}, {anchor_lon:.6f}  radius={radius}m")
    my_thread = threading.current_thread()
    last_loop_t = time.time()

    try:
        while not cancel_ev.is_set():
            if loiter_thread is not my_thread:
                break
            gps = _fetch_gps(gps_url)
            if cancel_ev.is_set() or loiter_thread is not my_thread:
                break
            valid, cur_lat, cur_lon, heading = _extract_valid_gps(gps)

            if valid and _is_heading_usable(gps):
                now = time.time()
                dt = max(0.05, min(2.0, now - last_loop_t))
                last_loop_t = now

                drift = haversine(cur_lat, cur_lon, anchor_lat, anchor_lon)

                with state_lock:
                    state['loiter_drift_m'] = round(drift, 2)

                if drift > radius:
                    # Steer back toward anchor
                    bearing = calculate_bearing(cur_lat, cur_lon, anchor_lat, anchor_lon)
                    err     = signed_angle_error(bearing, heading)

                    # Speed scales with drift: max 40% at 10 m, min 15% within radius+1m
                    base_speed = max(15.0, min(40.0, drift * 4.0))

                    left, right, integral_error = _compute_differential_drive(
                        err,
                        base_speed,
                        dt,
                        _pid,
                        0.8,
                        0.003,
                        integral_error,
                        300.0,
                        allow_reverse=True,
                    )

                    with state_lock:
                        if cancel_ev.is_set() or loiter_thread is not my_thread:
                            break
                        state['left_target']  = left
                        state['right_target'] = right

                    if _telemetry:
                        _telemetry.log('loiter', left, right,
                                       f'drift={drift:.1f}m')

                    print(f"[LOITER] Drift {drift:.1f}m → correcting  "
                          f"L={left:.0f} R={right:.0f}")
                else:
                    # Inside dead zone — idle and reset PID to avoid stale integral/derivative kick
                    if _pid:
                        _pid.reset()
                    integral_error = 0.0
                    _zero_targets_internal()

            else:
                _zero_targets_internal()
                last_loop_t = time.time()

            cancel_ev.wait(LOITER_INTERVAL)

    finally:
        with state_lock:
            if loiter_thread is my_thread:
                _zero_targets_internal()
                state['loiter_active']  = False
                state['loiter_drift_m'] = 0.0
        print("[LOITER] Virtual Anchor released.")


def start_loiter(lat: float, lon: float, radius: float = 2.0) -> bool:
    """Start the Virtual Anchor background thread.

    Cancels any active RTH, Patrol, or extra autonomous mode before engaging.
    """
    global loiter_thread, loiter_cancel_event, _timed_drive_gen

    with _mode_lock:
        cancel_rth()
        cancel_patrol()
        cancel_extra_mode()
        cancel_loiter()

        with state_lock:
            state['estop_latched'] = False
            state['loiter_lat']    = lat
            state['loiter_lon']    = lon
            state['loiter_radius'] = radius
            state['loiter_active'] = True
            _timed_drive_gen += 1

        loiter_cancel_event = threading.Event()
        ev = loiter_cancel_event
        loiter_thread = threading.Thread(target=loiter_task, args=(ev,), daemon=True, name="loiter")
        loiter_thread.start()
        return True


def cancel_loiter() -> None:
    """Signal the Loiter thread to stop and wait up to 2 s."""
    global loiter_cancel_event

    with _mode_lock:
        t = loiter_thread
        with state_lock:
            active = state['loiter_active']
        if not active and not (t is not None and t.is_alive()):
            return

        loiter_cancel_event.set()
        if t and t is not threading.current_thread():
            t.join(timeout=2.0)
        with state_lock:
            state['loiter_active']  = False
            state['loiter_drift_m'] = 0.0


# ---------------------------------------------------------------------------
# Grid Patrol (Lawnmower / Waypoint Mission)
# ---------------------------------------------------------------------------

# Drive speed while patrolling (% — lower = more precise, higher = faster)
PATROL_SPEED    = 45
PATROL_INTERVAL = 0.6   # GPS poll rate during patrol (seconds)
PATROL_ARRIVAL  = 3.0   # metres — waypoint arrival threshold


def _compute_grid_patrol(corners: list, spacing_m: float = 8.0) -> list:
    """Generate a boustrophedon (lawnmower) path from a polygon of 4 GPS corners.

    Args:
        corners:   List of 4 {'lat': float, 'lon': float} corner points
                   in any order (convex hull will be used).
        spacing_m: Row spacing in metres.  Default 8 m ≈ 1× boat-width.

    Returns:
        Ordered list of {'lat', 'lon'} waypoints forming the grid.
    """
    if len(corners) < 2:
        return corners   # degenerate

    spacing_m = max(1.0, float(spacing_m))

    ref_lat = sum(c['lat'] for c in corners) / len(corners)
    ref_lon = sum(c['lon'] for c in corners) / len(corners)

    METERS_PER_DEG_LAT = 111_320.0
    METERS_PER_DEG_LON = 111_320.0 * math.cos(math.radians(ref_lat))

    local = [
        (
            (c['lon'] - ref_lon) * METERS_PER_DEG_LON,
            (c['lat'] - ref_lat) * METERS_PER_DEG_LAT,
        )
        for c in corners
    ]

    min_x = min(p[0] for p in local)
    max_x = max(p[0] for p in local)
    min_y = min(p[1] for p in local)
    max_y = max(p[1] for p in local)

    waypoints = []
    y         = min_y
    left_to_right = True
    y_coords = []
    while y <= max_y + 0.01:
        y_coords.append(y)
        y += spacing_m
    if not y_coords or (max_y - y_coords[-1]) > 0.5:
        y_coords.append(max_y)

    for row_y in y_coords:
        if left_to_right:
            x_start, x_end = min_x, max_x
        else:
            x_start, x_end = max_x, min_x

        waypoints.append({
            'lat': ref_lat + row_y / METERS_PER_DEG_LAT,
            'lon': ref_lon + x_start / METERS_PER_DEG_LON,
        })
        waypoints.append({
            'lat': ref_lat + row_y / METERS_PER_DEG_LAT,
            'lon': ref_lon + x_end / METERS_PER_DEG_LON,
        })

        left_to_right = not left_to_right

    return waypoints


def patrol_task(cancel_ev: threading.Event | None = None) -> None:
    """Waypoint / Grid Patrol — drive sequentially through waypoints.

    Supports optional continuous looping (patrol_loop), custom cruise speed
    (patrol_speed), arrival radius (patrol_arrival_radius), and automatic RTH
    upon normal completion (patrol_rth_after).
    """
    if cancel_ev is None:
        cancel_ev = patrol_cancel_event

    _pid = (
        PID(kp=1.0, ki=0.005, kd=0.12, output_limit=55, integral_limit=400)
        if _SHARED and PID
        else None
    )
    integral_error = 0.0

    with state_lock:
        waypoints      = list(state['patrol_waypoints'])
        gps_url        = state['gps_url']
        loop_patrol    = bool(state['patrol_loop'])
        rth_after      = bool(state['patrol_rth_after'])
        patrol_speed   = float(state['patrol_speed'])
        arrival_radius = float(state['patrol_arrival_radius'])
        state['patrol_active'] = True
        state['patrol_index']  = 0
        state['patrol_total']  = len(waypoints)

    print(
        f"[PATROL] Starting patrol — {len(waypoints)} waypoints "
        f"(loop={loop_patrol}, rth_after={rth_after}, speed={patrol_speed:.0f}%, rad={arrival_radius:.1f}m)."
    )
    my_thread = threading.current_thread()

    completed_normally = False
    try:
        idx = 0
        while not cancel_ev.is_set() and len(waypoints) > 0:
            if patrol_thread is not my_thread:
                break
            if idx >= len(waypoints):
                if loop_patrol:
                    idx = 0
                    print("[PATROL] Loop enabled — restarting waypoint sequence.")
                else:
                    completed_normally = True
                    break

            target     = waypoints[idx]
            target_lat = target['lat']
            target_lon = target['lon']

            with state_lock:
                state['patrol_index'] = idx

            if _pid:
                _pid.reset()
            integral_error = 0.0
            last_loop_t = time.time()

            print(f"[PATROL] Waypoint {idx+1}/{len(waypoints)}: "
                  f"{target_lat:.6f}, {target_lon:.6f}")

            while not cancel_ev.is_set():
                if patrol_thread is not my_thread:
                    break
                gps = _fetch_gps(gps_url)
                if cancel_ev.is_set() or patrol_thread is not my_thread:
                    break
                valid, cur_lat, cur_lon, heading = _extract_valid_gps(gps)

                if not valid or not _is_heading_usable(gps):
                    _zero_targets_internal()
                    cancel_ev.wait(PATROL_INTERVAL)
                    last_loop_t = time.time()
                    continue

                now = time.time()
                dt = max(0.05, min(2.0, now - last_loop_t))
                last_loop_t = now

                dist = haversine(cur_lat, cur_lon, target_lat, target_lon)

                if dist <= arrival_radius:
                    print(f"[PATROL] Waypoint {idx+1} reached (dist={dist:.1f}m) — stopping.")
                    _zero_targets_internal()
                    cancel_ev.wait(1.0)
                    if cancel_ev.is_set() or patrol_thread is not my_thread:
                        break
                    # Turn in place to face the next waypoint before moving forward
                    next_idx = idx + 1
                    if next_idx >= len(waypoints) and loop_patrol:
                        next_idx = 0
                    if next_idx < len(waypoints):
                        next_wp = waypoints[next_idx]
                        next_bearing = calculate_bearing(
                            cur_lat, cur_lon, next_wp['lat'], next_wp['lon']
                        )
                        _turn_to_heading(
                            next_bearing,
                            gps_url,
                            cancel_ev,
                            lambda: patrol_thread is my_thread,
                            tol_deg=15.0,
                            timeout_s=10.0,
                            spin_pct=50.0,
                            poll_s=0.25,
                            tag="PATROL-TURN",
                        )
                        _zero_targets_internal()
                        cancel_ev.wait(0.3)
                    break

                bearing = calculate_bearing(cur_lat, cur_lon, target_lat, target_lon)
                err     = signed_angle_error(bearing, heading)

                base_speed = patrol_speed if dist > 10 else min(patrol_speed, max(15.0, patrol_speed * 0.5))

                left, right, integral_error = _compute_differential_drive(
                    err,
                    base_speed,
                    dt,
                    _pid,
                    1.0,
                    0.005,
                    integral_error,
                    400.0,
                    allow_reverse=(dist <= arrival_radius * 3.0),
                )

                with state_lock:
                    if cancel_ev.is_set() or patrol_thread is not my_thread:
                        break
                    state['left_target']  = left
                    state['right_target'] = right

                if _telemetry:
                    _telemetry.log('patrol', left, right,
                                   f'wp={idx+1} dist={dist:.1f}m')

                cancel_ev.wait(PATROL_INTERVAL)

            idx += 1

    finally:
        with state_lock:
            is_owner = (patrol_thread is my_thread)
            if is_owner:
                _zero_targets_internal()
                state['patrol_active'] = False
                state['patrol_index']  = 0
            home_set_now = state['home_set']
            estop_now    = state['estop_latched']
        print("[PATROL] Patrol complete / cancelled.")

    if (
        is_owner
        and completed_normally
        and not cancel_ev.is_set()
        and rth_after
        and home_set_now
        and not estop_now
    ):
        print("[PATROL] Mission complete with rth_after=True — triggering RTH.")
        start_rth()


def start_patrol(
    waypoints: list,
    loop: bool = False,
    rth_after: bool | None = None,
    speed: float | None = None,
    arrival_radius: float | None = None,
) -> bool:
    """Start a Patrol with the given waypoint list.

    Cancels any active RTH, Loiter, or extra autonomous mode first.
    """
    global patrol_thread, patrol_cancel_event, _timed_drive_gen

    if len(waypoints) < 1:
        return False

    with _mode_lock:
        cancel_rth()
        cancel_loiter()
        cancel_extra_mode()
        cancel_patrol()

        with state_lock:
            eff_rth = bool(state['mission_rth']) if rth_after is None else bool(rth_after)
            eff_spd = float(PATROL_SPEED) if speed is None else max(15.0, min(100.0, float(speed)))
            eff_rad = float(PATROL_ARRIVAL) if arrival_radius is None else max(1.0, min(50.0, float(arrival_radius)))
            state['estop_latched']         = False
            state['patrol_waypoints']      = waypoints
            state['patrol_total']          = len(waypoints)
            state['patrol_index']          = 0
            state['patrol_loop']           = bool(loop)
            state['patrol_rth_after']      = eff_rth
            state['patrol_speed']          = eff_spd
            state['patrol_arrival_radius'] = eff_rad
            state['patrol_active']         = True
            _timed_drive_gen += 1

        patrol_cancel_event = threading.Event()
        ev = patrol_cancel_event
        patrol_thread = threading.Thread(target=patrol_task, args=(ev,), daemon=True, name="patrol")
        patrol_thread.start()
        return True


def cancel_patrol() -> None:
    """Signal the Patrol thread to stop and wait up to 2 s."""
    global patrol_cancel_event

    with _mode_lock:
        t = patrol_thread
        with state_lock:
            active = state['patrol_active']
        if not active and not (t is not None and t.is_alive()):
            return

        patrol_cancel_event.set()
        if t and t is not threading.current_thread():
            t.join(timeout=2.0)
        with state_lock:
            state['patrol_active'] = False
            state['patrol_index']  = 0


# ---------------------------------------------------------------------------
# Extra Autonomous Modes: Heading Hold, Straight Cruise, Orbit Target
# ---------------------------------------------------------------------------

EXTRA_INTERVAL = 0.35


def _get_current_heading(gps_url: str) -> float | None:
    """Fetch current compass/fused heading from GPS server."""
    for endpoint in (f"{gps_url}/gps/smooth", f"{gps_url}/compass", f"{gps_url}/gps"):
        try:
            resp = requests.get(endpoint, timeout=1.5)
            if resp.status_code != 200:
                continue
            d = resp.json()
            if d.get('compass_ok') is False:
                spd = float(d.get('speed_kmph') or 0.0)
                crs = d.get('gps_course_deg')
                if not (spd > 0.5 and crs is not None and d.get('fix')):
                    continue
            for key in ('fused_heading_deg', 'heading_deg', 'heading', 'track'):
                val = d.get(key)
                if val is not None:
                    val_f = float(val)
                    if math.isfinite(val_f):
                        return val_f % 360.0
        except Exception:
            continue
    return None


def extra_task(cancel_ev: threading.Event | None = None) -> None:
    """Background control loop for hdg_hold, cruise, and orbit modes."""
    if cancel_ev is None:
        cancel_ev = extra_cancel_event

    _pid = (
        PID(kp=1.0, ki=0.005, kd=0.12, output_limit=55, integral_limit=400)
        if _SHARED and PID
        else None
    )
    integral_error = 0.0

    with state_lock:
        mode     = state['extra_mode']
        gps_url  = state['gps_url']

    print(f"[NAV-EXTRA] Started mode={mode}")
    my_thread = threading.current_thread()
    last_loop_t = time.time()

    try:
        while not cancel_ev.is_set():
            if extra_thread is not my_thread:
                break
            with state_lock:
                mode         = state['extra_mode']
                hold_heading = float(state['hold_heading'])
                speed        = float(state['extra_speed'])
                orbit_lat    = state['orbit_lat']
                orbit_lon    = state['orbit_lon']
                orbit_rad    = float(state['orbit_radius'])
                orbit_cw     = int(state['orbit_cw'])

            now = time.time()
            dt = max(0.05, min(2.0, now - last_loop_t))
            last_loop_t = now

            if mode in ('hdg_hold', 'cruise'):
                cur_hdg = _get_current_heading(gps_url)
                if cancel_ev.is_set() or extra_thread is not my_thread:
                    break
                if cur_hdg is not None:
                    err = signed_angle_error(hold_heading, cur_hdg)
                    if mode == 'hdg_hold' and speed <= 0.0 and abs(err) < 4.0:
                        left, right = 0.0, 0.0
                    else:
                        left, right, integral_error = _compute_differential_drive(
                            err, speed, dt, _pid, 1.0, 0.005, integral_error, 400.0
                        )

                    with state_lock:
                        if cancel_ev.is_set() or extra_thread is not my_thread:
                            break
                        state['left_target']  = left
                        state['right_target'] = right
                    if _telemetry:
                        _telemetry.log(mode, left, right, f'hdg={hold_heading:.1f}')
                else:
                    _zero_targets_internal()

            elif mode == 'orbit' and orbit_lat is not None and orbit_lon is not None:
                gps = _fetch_gps(gps_url)
                if cancel_ev.is_set() or extra_thread is not my_thread:
                    break
                valid, cur_lat, cur_lon, cur_hdg = _extract_valid_gps(gps)
                if valid and _is_heading_usable(gps):
                    dist          = haversine(cur_lat, cur_lon, orbit_lat, orbit_lon)
                    b_to_center   = calculate_bearing(cur_lat, cur_lon, orbit_lat, orbit_lon)
                    b_from_center = (b_to_center + 180.0) % 360.0
                    e_r           = dist - orbit_rad
                    alpha_deg     = max(
                        -75.0,
                        min(75.0, math.degrees(math.atan2(e_r, max(3.0, orbit_rad * 0.6)))),
                    )
                    if orbit_cw >= 0:
                        target_bearing = (b_from_center + 90.0 + alpha_deg) % 360.0
                    else:
                        target_bearing = (b_from_center - 90.0 - alpha_deg) % 360.0

                    err = signed_angle_error(target_bearing, cur_hdg)
                    left, right, integral_error = _compute_differential_drive(
                        err, speed, dt, _pid, 1.0, 0.005, integral_error, 400.0
                    )
                    with state_lock:
                        if cancel_ev.is_set() or extra_thread is not my_thread:
                            break
                        state['hold_heading'] = round(target_bearing, 1)
                        state['left_target']  = left
                        state['right_target'] = right
                    if _telemetry:
                        _telemetry.log('orbit', left, right, f'd={dist:.1f}m r={orbit_rad:.1f}m')
                else:
                    _zero_targets_internal()

            else:
                break

            cancel_ev.wait(EXTRA_INTERVAL)

    finally:
        with state_lock:
            if extra_thread is my_thread:
                _zero_targets_internal()
                state['extra_mode']   = 'none'
                state['hold_heading'] = 0.0
        print("[NAV-EXTRA] Stopped.")


def start_extra_mode(
    mode: str,
    heading: float = 0.0,
    speed: float = 40.0,
    lat: float | None = None,
    lon: float | None = None,
    radius: float = 10.0,
    cw: int = 1,
) -> bool:
    """Start hdg_hold, cruise, or orbit mode, cancelling conflicting modes."""
    global extra_thread, extra_cancel_event, _timed_drive_gen

    with _mode_lock:
        cancel_rth()
        cancel_loiter()
        cancel_patrol()
        cancel_extra_mode()

        with state_lock:
            state['estop_latched'] = False
            state['extra_mode']    = mode
            state['hold_heading']  = float(heading) % 360.0
            state['extra_speed']   = max(0.0, min(100.0, float(speed)))
            state['orbit_lat']     = lat
            state['orbit_lon']     = lon
            state['orbit_radius']  = max(3.0, min(200.0, float(radius)))
            state['orbit_cw']      = 1 if cw >= 0 else -1
            _timed_drive_gen += 1

        extra_cancel_event = threading.Event()
        ev = extra_cancel_event
        extra_thread = threading.Thread(target=extra_task, args=(ev,), daemon=True, name=f"extra_{mode}")
        extra_thread.start()
        return True


def cancel_extra_mode() -> None:
    """Signal any active extra autonomous mode to exit and wait up to 2 s."""
    global extra_cancel_event

    with _mode_lock:
        t = extra_thread
        with state_lock:
            active = (state['extra_mode'] != 'none')
        if not active and not (t is not None and t.is_alive()):
            return

        extra_cancel_event.set()
        if t and t is not threading.current_thread():
            t.join(timeout=2.0)
        with state_lock:
            state['extra_mode']   = 'none'
            state['hold_heading'] = 0.0


# ---------------------------------------------------------------------------
# Flask Routes
# ---------------------------------------------------------------------------

@app.route('/', methods=['GET'])
def index():
    """Human-readable endpoint listing."""
    return (
        "SWAMN Motor Server v3<br>"
        "Endpoints:<br>"
        "/drive?left=N&amp;right=N (-100 to 100)<br>"
        "/drive/timed?left=N&amp;right=N&amp;ms=N<br>"
        "/stop<br>"
        "/status or /ping<br>"
        "/home/set?lat=X&amp;lon=Y<br>"
        "/home/get<br>"
        "/rth | /rth/cancel<br>"
        "/loiter | /loiter/cancel | /loiter/status<br>"
        "/patrol (POST) | /patrol/cancel | /patrol/status<br>"
        "/failsafe | /failsafe/ping<br>"
        "/trim?val=-20..20<br>"
        "/heading_hold?deg=..&amp;speed=..<br>"
        "/cruise?speed=..<br>"
        "/orbit?lat=..&amp;lon=..&amp;radius=..&amp;speed=..<br>"
        "/geofence/set | /geofence/off | /geofence/status<br>"
        "/telemetry | /telemetry/export<br>"
    ), 200


@app.route('/drive', methods=['GET', 'POST'])
def drive():
    """Set motor speeds immediately (cancels autonomous modes and applies trim).

    Query/JSON params:
        left  (float): Left motor speed, -100 to 100.
        right (float): Right motor speed, -100 to 100.
    """
    p = _get_req_params()
    try:
        left  = float(p['left'])  if 'left'  in p else None
        right = float(p['right']) if 'right' in p else None
        if (left is not None and not math.isfinite(left)) or (right is not None and not math.isfinite(right)):
            raise ValueError("non-finite")
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid left or right parameter"}), 400

    if left is None or right is None:
        return jsonify({"error": "Missing left or right parameter"}), 400

    _cancel_all_modes_locked()

    global _timed_drive_gen
    with state_lock:
        _timed_drive_gen += 1

    _mark_user_command(clear_estop=True, clear_fs_reason=True)
    l_out, r_out = _apply_trim(left, right)
    set_motors(l_out, r_out)
    return jsonify({"status": "ok", "left": l_out, "right": r_out, "raw_left": left, "raw_right": right})


@app.route('/drive/timed', methods=['GET', 'POST'])
def drive_timed():
    """Drive for a fixed duration then automatically stop."""
    p = _get_req_params()
    try:
        left  = float(p['left'])  if 'left'  in p else None
        right = float(p['right']) if 'right' in p else None
        ms    = int(p['ms'])      if 'ms'    in p else None
        if (left is not None and not math.isfinite(left)) or (right is not None and not math.isfinite(right)):
            raise ValueError("non-finite")
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid left, right, or ms parameter"}), 400

    if left is None or right is None or ms is None:
        return jsonify({"error": "Missing left, right, or ms parameter"}), 400

    if ms <= 0 or ms > 30_000:
        return jsonify({"error": "ms must be between 1 and 30000"}), 400

    _cancel_all_modes_locked()
    _mark_user_command(clear_estop=True, clear_fs_reason=True)

    l_out, r_out = _apply_trim(left, right)

    global _timed_drive_gen
    with state_lock:
        _timed_drive_gen += 1
        my_gen = _timed_drive_gen

    def _timed_drive():
        set_motors(l_out, r_out)
        time.sleep(ms / 1000.0)
        with state_lock:
            if _timed_drive_gen != my_gen:
                return
        set_motors(0, 0)

    threading.Thread(target=_timed_drive, daemon=True, name="drive_timed").start()
    return jsonify({"status": "ok", "left": l_out, "right": r_out, "ms": ms})


@app.route('/stop', methods=['GET', 'POST'])
def stop():
    """Stop both motors immediately and cancel any active autonomous mode.

    Pass ?estop=1 to latch E-STOP (blocks auto-RTH until cleared by user command).
    """
    p = _get_req_params()
    estop_arg = p.get('estop')
    estop_on  = _parse_bool(estop_arg, False)

    _cancel_all_modes_locked()
    global _timed_drive_gen
    with state_lock:
        _timed_drive_gen += 1
    set_motors(0, 0)

    if estop_on:
        with state_lock:
            state['estop_latched']      = True
            state['failsafe_reason']    = 'none'
            state['last_user_cmd_time'] = time.time()
            state['last_link_time']     = time.time()
            state['client_seen']        = True
        _hard_zero_slew()
        return jsonify({"status": "ok", "estop": True, "message": "E-STOP latched — motors halted"})

    clear_estop = (estop_arg is not None and not estop_on)
    _mark_user_command(clear_estop=clear_estop, clear_fs_reason=True)
    return jsonify({"status": "ok", "estop": False, "message": "Motors stopped — all autonomous modes cancelled"})


@app.route('/estop', methods=['GET', 'POST'])
def estop_latch_route():
    """Explicit E-STOP endpoint — halts motors and latches estop_latched=True."""
    _cancel_all_modes_locked()
    global _timed_drive_gen
    with state_lock:
        _timed_drive_gen += 1
    set_motors(0, 0)
    with state_lock:
        state['estop_latched']      = True
        state['failsafe_reason']    = 'none'
        state['last_user_cmd_time'] = time.time()
        state['last_link_time']     = time.time()
        state['client_seen']        = True
    _hard_zero_slew()
    return jsonify({"status": "ok", "estop": True, "message": "E-STOP engaged"})


@app.route('/estop/clear', methods=['GET', 'POST'])
def estop_clear_route():
    """Clear latched E-STOP without moving motors."""
    _mark_user_command(clear_estop=True, clear_fs_reason=True)
    return jsonify({"status": "ok", "estop": False, "message": "E-STOP cleared"})


@app.route('/status', methods=['GET'])
@app.route('/ping',   methods=['GET'])
def status():
    """Return full system status (passive poll — keeps link alive, does NOT reset idle timer)."""
    _mark_link_alive()
    return jsonify(get_status_json())


@app.route('/home/set', methods=['GET', 'POST'])
def home_set():
    """Persist a new home position and heading (uses current GPS/compass if omitted)."""
    p = _get_req_params()
    try:
        lat = float(p['lat']) if 'lat' in p else None
        lon = float(p['lon']) if 'lon' in p else None
        heading = float(p['heading']) % 360.0 if 'heading' in p and p['heading'] not in (None, '') else None
        if (
            (lat is not None and not math.isfinite(lat))
            or (lon is not None and not math.isfinite(lon))
            or (heading is not None and not math.isfinite(heading))
        ):
            raise ValueError("non-finite")
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid lat/lon/heading parameter"}), 400

    with state_lock:
        g_url = state['gps_url']

    if lat is None or lon is None:
        gps = _fetch_gps(g_url)
        valid, g_lat, g_lon, g_hdg = _extract_valid_gps(gps)
        if valid:
            lat, lon = g_lat, g_lon
            if heading is None and _is_heading_usable(gps):
                heading = round(g_hdg % 360.0, 1)
        elif gps and gps.get('lat') is not None and gps.get('lon') is not None:
            lat = float(gps['lat'])
            lon = float(gps['lon'])
            if heading is None and _is_heading_usable(gps):
                heading = round(g_hdg % 360.0, 1)
        else:
            return jsonify({"error": "Missing lat/lon parameter and no current GPS fix available"}), 400
    elif heading is None:
        # Capture current boat heading automatically when setting home by coords
        cur_hdg = _get_current_heading(g_url)
        if cur_hdg is not None:
            heading = round(cur_hdg % 360.0, 1)

    with state_lock:
        state['home_lat'] = lat
        state['home_lon'] = lon
        state['home_heading'] = heading
        state['home_set'] = True

    _mark_user_command(clear_estop=False, clear_fs_reason=False)
    save_home()
    return jsonify({"status": "ok", "lat": lat, "lon": lon, "heading": heading})


@app.route('/home/get', methods=['GET'])
def home_get():
    """Return the currently persisted home position and heading."""
    _mark_link_alive()
    with state_lock:
        return jsonify({
            "lat": state['home_lat'],
            "lon": state['home_lon'],
            "heading": state['home_heading'],
            "set": state['home_set'],
        })


@app.route('/rth', methods=['GET', 'POST'])
def rth():
    """Trigger Return-To-Home navigation.  Home must be set first."""
    with state_lock:
        if not state['home_set']:
            return jsonify({"error": "Home not set"}), 400

    _mark_user_command(clear_estop=True, clear_fs_reason=True)
    start_rth()
    return jsonify({"status": "ok", "message": "RTH triggered"})


@app.route('/rth/cancel', methods=['GET', 'POST'])
def rth_cancel_route():
    """Cancel an active RTH and stop motors."""
    cancel_rth()
    set_motors(0, 0)
    _mark_user_command(clear_estop=True, clear_fs_reason=True)
    return jsonify({"status": "ok", "message": "RTH cancelled"})


# ---------------------------------------------------------------------------
# Virtual Anchor (Loiter) Routes
# ---------------------------------------------------------------------------

@app.route('/loiter', methods=['GET', 'POST'])
def loiter_start():
    """Drop a Virtual Anchor at the CURRENT GPS position or provided lat/lon."""
    p = _get_req_params()
    try:
        radius = float(p.get('radius', 2.0))
        lat    = float(p['lat']) if 'lat' in p else None
        lon    = float(p['lon']) if 'lon' in p else None
        if not math.isfinite(radius) or radius <= 0:
            raise ValueError("invalid radius")
        if (lat is not None and not math.isfinite(lat)) or (lon is not None and not math.isfinite(lon)):
            raise ValueError("non-finite")
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid loiter parameters"}), 400

    with state_lock:
        gps_url    = state['gps_url']
        gen_before = _timed_drive_gen

    samples_count = 1
    if lat is None or lon is None:
        samples_lat = []
        samples_lon = []
        for i in range(5):
            with state_lock:
                if _timed_drive_gen != gen_before or state['estop_latched']:
                    return jsonify({"error": "Loiter aborted by newer stop/drive/mode command"}), 409
            gps = _fetch_gps(gps_url)
            valid, slat, slon, _ = _extract_valid_gps(gps)
            if valid:
                samples_lat.append(slat)
                samples_lon.append(slon)
            if i < 4:
                time.sleep(0.6)

        if not samples_lat:
            return jsonify({"error": "No GPS fix — cannot drop anchor. Wait for satellite lock."}), 503

        lat = sum(samples_lat) / len(samples_lat)
        lon = sum(samples_lon) / len(samples_lon)
        samples_count = len(samples_lat)
        print(f"[LOITER] Anchor averaged from {samples_count} GPS samples → {lat:.7f}, {lon:.7f}")

    with _mode_lock:
        with state_lock:
            if _timed_drive_gen != gen_before or state['estop_latched']:
                return jsonify({"error": "Loiter aborted by newer stop/drive/mode command"}), 409
        _mark_user_command(clear_estop=True, clear_fs_reason=True)
        start_loiter(lat, lon, radius)
    return jsonify({
        "status":     "ok",
        "message":    "Virtual Anchor engaged",
        "anchor_lat": round(lat, 7),
        "anchor_lon": round(lon, 7),
        "radius_m":   radius,
        "samples":    samples_count,
    })


@app.route('/loiter/cancel', methods=['GET', 'POST'])
def loiter_cancel_route():
    """Release the Virtual Anchor and stop motors."""
    cancel_loiter()
    set_motors(0, 0)
    _mark_user_command(clear_estop=True, clear_fs_reason=True)
    return jsonify({"status": "ok", "message": "Virtual Anchor released"})


@app.route('/loiter/status', methods=['GET'])
def loiter_status():
    """Return current loiter / station-keeping status."""
    _mark_link_alive()
    with state_lock:
        return jsonify({
            "loiter_active": state['loiter_active'],
            "anchor_lat":    state['loiter_lat'],
            "anchor_lon":    state['loiter_lon'],
            "radius_m":      state['loiter_radius'],
            "drift_m":       state['loiter_drift_m'],
        })


# ---------------------------------------------------------------------------
# Grid / Waypoint Patrol Routes
# ---------------------------------------------------------------------------

@app.route('/patrol', methods=['POST'])
def patrol_start():
    """Start a Waypoint / Grid Patrol.

    Accepts JSON body:
      - waypoints: [{"lat": ..., "lon": ...}, ...]  (or corners + spacing_m)
      - loop (bool, optional): repeat mission continuously
      - rth_after (bool, optional): auto-RTH when finished
      - speed (float, optional): patrol throttle % (15..100)
      - arrival_radius (float, optional): arrival radius in metres
    """
    body = request.get_json(force=True, silent=True) or {}

    if 'waypoints' in body:
        raw_wps = body['waypoints']
        if not isinstance(raw_wps, list):
            return jsonify({"error": "'waypoints' must be a list"}), 400
        waypoints = []
        for wp in raw_wps:
            try:
                w_lat = float(wp['lat'])
                w_lon = float(wp['lon'])
                if not (math.isfinite(w_lat) and math.isfinite(w_lon)):
                    raise ValueError("non-finite")
                waypoints.append({'lat': w_lat, 'lon': w_lon})
            except (KeyError, TypeError, ValueError):
                return jsonify({"error": "Each waypoint must have finite numeric lat and lon"}), 400
        if len(waypoints) < 1:
            return jsonify({"error": "Need at least 1 waypoint"}), 400
    elif 'corners' in body:
        raw_corners = body['corners']
        if not isinstance(raw_corners, list) or len(raw_corners) < 2:
            return jsonify({"error": "Need at least 2 corners"}), 400
        corners = []
        for c in raw_corners:
            try:
                c_lat = float(c['lat'])
                c_lon = float(c['lon'])
                if not (math.isfinite(c_lat) and math.isfinite(c_lon)):
                    raise ValueError("non-finite")
                corners.append({'lat': c_lat, 'lon': c_lon})
            except (KeyError, TypeError, ValueError):
                return jsonify({"error": "Each corner must have finite numeric lat and lon"}), 400
        try:
            spacing_m = float(body.get('spacing_m', 8.0))
            if not math.isfinite(spacing_m) or spacing_m <= 0:
                raise ValueError("spacing_m must be > 0")
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid spacing_m (must be positive number)"}), 400
        waypoints = _compute_grid_patrol(corners, spacing_m)
    else:
        return jsonify({"error": "Provide 'waypoints' list or 'corners' list"}), 400

    loop_flag = _parse_bool(body.get('loop'), False)
    rth_after = _parse_bool(body['rth_after']) if 'rth_after' in body and body['rth_after'] is not None else None
    try:
        speed_val   = float(body['speed']) if 'speed' in body and body['speed'] is not None else None
        arrival_rad = float(body['arrival_radius']) if 'arrival_radius' in body and body['arrival_radius'] is not None else None
        if (speed_val is not None and not math.isfinite(speed_val)) or (arrival_rad is not None and not math.isfinite(arrival_rad)):
            raise ValueError("non-finite")
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid patrol speed or arrival_radius"}), 400

    _mark_user_command(clear_estop=True, clear_fs_reason=True)
    ok = start_patrol(
        waypoints,
        loop=loop_flag,
        rth_after=rth_after,
        speed=speed_val,
        arrival_radius=arrival_rad,
    )
    if not ok:
        return jsonify({"error": "Could not start patrol"}), 500

    with state_lock:
        eff_rth   = state['patrol_rth_after']
        eff_speed = state['patrol_speed']
        eff_rad   = state['patrol_arrival_radius']

    return jsonify({
        "status":         "ok",
        "message":        "Patrol started",
        "waypoints":      len(waypoints),
        "loop":           loop_flag,
        "rth_after":      eff_rth,
        "speed":          eff_speed,
        "arrival_radius": eff_rad,
        "preview":        waypoints[:3],
    })


@app.route('/patrol/cancel', methods=['GET', 'POST'])
def patrol_cancel_route():
    """Cancel the active Patrol and stop motors."""
    cancel_patrol()
    set_motors(0, 0)
    _mark_user_command(clear_estop=True, clear_fs_reason=True)
    return jsonify({"status": "ok", "message": "Grid Patrol cancelled"})


@app.route('/patrol/status', methods=['GET'])
def patrol_status():
    """Return current patrol progress."""
    _mark_link_alive()
    with state_lock:
        idx       = state['patrol_index']
        total     = state['patrol_total']
        wps       = state['patrol_waypoints']
        active    = state['patrol_active']
        loop_flag = state['patrol_loop']
        rth_after = state['patrol_rth_after']
        speed     = state['patrol_speed']
        arr_rad   = state['patrol_arrival_radius']

    pct = round((idx / total * 100) if total > 0 else 0, 1)
    current_wp = wps[idx] if active and idx < len(wps) else None

    return jsonify({
        "patrol_active":    active,
        "waypoint_index":   idx,
        "total_waypoints":  total,
        "percent_done":     pct,
        "current_waypoint": current_wp,
        "loop":             loop_flag,
        "rth_after":        rth_after,
        "speed":            speed,
        "arrival_radius":   arr_rad,
    })


# ---------------------------------------------------------------------------
# Failsafe, Trim, Heading Hold, Cruise, Orbit & Geofence Routes
# ---------------------------------------------------------------------------

@app.route('/failsafe', methods=['GET', 'POST'])
def failsafe_route():
    """Read or update failsafe & steering configuration."""
    p = _get_req_params()
    cfg_keys = {'idle_rth_s', 'link_rth_s', 'auto_home', 'mission_rth', 'geofence_rth', 'trim', 'cruise_speed'}
    is_write = (request.method == 'POST') or any(k in p for k in cfg_keys)

    if is_write:
        try:
            new_idle = max(0, min(86400, int(float(p['idle_rth_s'])))) if 'idle_rth_s' in p else None
            new_link = max(0, min(86400, int(float(p['link_rth_s'])))) if 'link_rth_s' in p else None
            new_trim = round(max(-20.0, min(20.0, float(p['trim']))), 1) if 'trim' in p else None
            new_cr   = round(max(10.0, min(100.0, float(p['cruise_speed']))), 1) if 'cruise_speed' in p else None
            if (new_trim is not None and not math.isfinite(new_trim)) or (new_cr is not None and not math.isfinite(new_cr)):
                raise ValueError("non-finite")
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid failsafe parameter value"}), 400

        with state_lock:
            if new_idle is not None:
                state['idle_rth_s'] = new_idle
            if new_link is not None:
                state['link_rth_s'] = new_link
            if 'auto_home' in p:
                state['auto_home'] = _parse_bool(p['auto_home'], state['auto_home'])
            if 'mission_rth' in p:
                state['mission_rth'] = _parse_bool(p['mission_rth'], state['mission_rth'])
            if 'geofence_rth' in p:
                state['geofence_rth'] = _parse_bool(p['geofence_rth'], state['geofence_rth'])
            if new_trim is not None:
                state['trim'] = new_trim
            if new_cr is not None:
                state['cruise_speed'] = new_cr
        save_failsafe()
        _mark_user_command(clear_estop=False, clear_fs_reason=False)
    else:
        _mark_link_alive()

    return jsonify({"status": "ok", **get_failsafe_json()})


@app.route('/failsafe/ping', methods=['GET', 'POST'])
def failsafe_ping():
    """Reset the user-command idle Auto-RTH countdown timer."""
    with state_lock:
        rth_now = state['rth_active']
    _mark_user_command(clear_estop=True, clear_fs_reason=not rth_now)
    return jsonify({"status": "ok", "message": "Idle timer reset", **get_failsafe_json()})


@app.route('/trim', methods=['GET', 'POST'])
def trim_route():
    """Read or update differential steering trim (-20..20)."""
    p = _get_req_params()
    raw = p.get('val', p.get('trim'))
    if raw is None:
        _mark_link_alive()
        with state_lock:
            return jsonify({"status": "ok", "trim": state['trim']})
    try:
        raw_f = float(raw)
        if not math.isfinite(raw_f):
            raise ValueError("non-finite")
        val = round(max(-20.0, min(20.0, raw_f)), 1)
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid trim val (expected -20..20)"}), 400

    with state_lock:
        state['trim'] = val
    save_failsafe()
    _mark_user_command(clear_estop=False, clear_fs_reason=False)
    return jsonify({"status": "ok", "trim": val})


@app.route('/heading_hold', methods=['GET', 'POST'])
def heading_hold_route():
    """Hold a target or current compass heading (optional forward speed %)."""
    p = _get_req_params()
    if _parse_bool(p.get('cancel'), False) or _parse_bool(p.get('off'), False):
        cancel_extra_mode()
        set_motors(0, 0)
        _mark_user_command(clear_estop=True, clear_fs_reason=True)
        return jsonify({"status": "ok", "extra_mode": "none", "message": "Heading hold stopped"})

    with state_lock:
        gps_url = state['gps_url']

    deg_raw = p.get('deg', p.get('hdg'))
    if deg_raw is None or str(deg_raw).strip().lower() in ('', 'current', 'auto'):
        target_deg = _get_current_heading(gps_url)
        if target_deg is None:
            return jsonify({"error": "Compass/GPS heading unavailable"}), 503
    else:
        try:
            deg_num = float(deg_raw)
            if not math.isfinite(deg_num):
                raise ValueError("non-finite")
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid deg parameter"}), 400
        if deg_num < 0:
            target_deg = _get_current_heading(gps_url)
            if target_deg is None:
                return jsonify({"error": "Compass/GPS heading unavailable"}), 503
        else:
            target_deg = deg_num % 360.0

    try:
        speed = float(p.get('speed', 0.0))
        if not math.isfinite(speed):
            raise ValueError("non-finite")
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid speed parameter"}), 400
    speed = max(0.0, min(100.0, speed))

    _mark_user_command(clear_estop=True, clear_fs_reason=True)
    start_extra_mode('hdg_hold', heading=target_deg, speed=speed)
    return jsonify({
        "status":       "ok",
        "extra_mode":   "hdg_hold",
        "hold_heading": round(target_deg, 1),
        "speed":        speed,
    })


@app.route('/cruise', methods=['GET', 'POST'])
def cruise_route():
    """Forward heading-hold straight cruise at the requested speed %."""
    p = _get_req_params()
    if _parse_bool(p.get('cancel'), False) or _parse_bool(p.get('off'), False):
        cancel_extra_mode()
        set_motors(0, 0)
        _mark_user_command(clear_estop=True, clear_fs_reason=True)
        return jsonify({"status": "ok", "extra_mode": "none", "message": "Cruise stopped"})

    with state_lock:
        gps_url       = state['gps_url']
        default_speed = float(state['cruise_speed'])

    try:
        speed = float(p.get('speed', default_speed))
        if not math.isfinite(speed):
            raise ValueError("non-finite")
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid speed parameter"}), 400

    if speed <= 0.0:
        cancel_extra_mode()
        set_motors(0, 0)
        _mark_user_command(clear_estop=True, clear_fs_reason=True)
        return jsonify({"status": "ok", "extra_mode": "none", "message": "Cruise stopped"})

    speed = max(10.0, min(100.0, speed))

    deg_raw = p.get('deg')
    if deg_raw is None or str(deg_raw).strip() == '':
        target_deg = _get_current_heading(gps_url)
        if target_deg is None:
            return jsonify({"error": "Compass/GPS heading unavailable"}), 503
    else:
        try:
            deg_f = float(deg_raw)
            if not math.isfinite(deg_f):
                raise ValueError("non-finite")
            target_deg = deg_f % 360.0
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid deg parameter"}), 400

    _mark_user_command(clear_estop=True, clear_fs_reason=True)
    start_extra_mode('cruise', heading=target_deg, speed=speed)
    return jsonify({
        "status":       "ok",
        "extra_mode":   "cruise",
        "hold_heading": round(target_deg, 1),
        "speed":        speed,
    })


@app.route('/orbit', methods=['GET', 'POST'])
def orbit_route():
    """Orbit/circle autonomously around a lat/lon anchor (or current GPS / Home)."""
    p = _get_req_params()
    if _parse_bool(p.get('cancel'), False) or _parse_bool(p.get('off'), False):
        cancel_extra_mode()
        set_motors(0, 0)
        _mark_user_command(clear_estop=True, clear_fs_reason=True)
        return jsonify({"status": "ok", "extra_mode": "none", "message": "Orbit stopped"})

    with state_lock:
        gps_url  = state['gps_url']
        home_set = state['home_set']
        h_lat    = state['home_lat']
        h_lon    = state['home_lon']

    try:
        lat    = float(p['lat']) if 'lat' in p and str(p['lat']).strip() != '' else None
        lon    = float(p['lon']) if 'lon' in p and str(p['lon']).strip() != '' else None
        raw_r  = float(p.get('radius', 10.0))
        raw_s  = float(p.get('speed', 40.0))
        if not (math.isfinite(raw_r) and math.isfinite(raw_s)):
            raise ValueError("non-finite")
        if (lat is not None and not math.isfinite(lat)) or (lon is not None and not math.isfinite(lon)):
            raise ValueError("non-finite")
        radius = max(3.0, min(200.0, raw_r))
        speed  = max(15.0, min(100.0, raw_s))
        cw_raw = p.get('cw', 1)
        if isinstance(cw_raw, bool):
            cw = 1 if cw_raw else -1
        elif str(cw_raw).strip().lower() in ('false', 'ccw', '0', '-1', 'no'):
            cw = -1
        elif str(cw_raw).strip().lower() in ('true', 'cw', '1', 'yes'):
            cw = 1
        else:
            cw = 1 if int(cw_raw) > 0 else -1
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid orbit parameters"}), 400

    if lat is None or lon is None or (abs(lat) < 1e-6 and abs(lon) < 1e-6):
        gps = _fetch_gps(gps_url)
        valid, cur_lat, cur_lon, _ = _extract_valid_gps(gps)
        if valid:
            lat, lon = cur_lat, cur_lon
        elif home_set and h_lat is not None and h_lon is not None:
            lat, lon = float(h_lat), float(h_lon)
        else:
            return jsonify({"error": "No GPS fix or Home set for orbit center"}), 503

    _mark_user_command(clear_estop=True, clear_fs_reason=True)
    start_extra_mode('orbit', speed=speed, lat=lat, lon=lon, radius=radius, cw=cw)
    return jsonify({
        "status":     "ok",
        "extra_mode": "orbit",
        "lat":        round(lat, 7),
        "lon":        round(lon, 7),
        "radius":     radius,
        "speed":      speed,
        "cw":         1 if cw >= 0 else -1,
    })


@app.route('/geofence/set', methods=['GET', 'POST'])
def geofence_set_route():
    """Arm geofence monitoring in motor_server (and forward to gps_server if reachable)."""
    p = _get_req_params()
    with state_lock:
        gps_url  = state['gps_url']
        home_set = state['home_set']
        h_lat    = state['home_lat']
        h_lon    = state['home_lon']

    try:
        lat    = float(p['lat']) if 'lat' in p and str(p['lat']).strip() != '' else None
        lon    = float(p['lon']) if 'lon' in p and str(p['lon']).strip() != '' else None
        raw_r  = float(p.get('radius', 50.0))
        if not math.isfinite(raw_r):
            raise ValueError("non-finite")
        if (lat is not None and not math.isfinite(lat)) or (lon is not None and not math.isfinite(lon)):
            raise ValueError("non-finite")
        radius = max(5.0, min(5000.0, raw_r))
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid geofence parameters"}), 400

    if lat is None or lon is None:
        gps = _fetch_gps(gps_url)
        valid, g_lat, g_lon, _ = _extract_valid_gps(gps)
        if valid:
            lat, lon = g_lat, g_lon
        elif home_set and h_lat is not None and h_lon is not None:
            lat, lon = float(h_lat), float(h_lon)
        else:
            return jsonify({"error": "Missing lat/lon and no GPS fix or Home available"}), 400

    with state_lock:
        state['geofence_active'] = True
        state['geofence_rth']    = True
        state['geofence_lat']    = lat
        state['geofence_lon']    = lon
        state['geofence_radius'] = radius
    save_failsafe()
    _mark_user_command(clear_estop=False, clear_fs_reason=False)

    try:
        requests.get(
            f"{gps_url}/geofence/set",
            params={"lat": lat, "lon": lon, "radius": radius},
            timeout=1.5,
        )
    except Exception:
        pass

    return jsonify({
        "status": "ok",
        "active": True,
        "lat":    round(lat, 7),
        "lon":    round(lon, 7),
        "radius": radius,
    })


@app.route('/geofence/off', methods=['GET', 'POST'])
def geofence_off_route():
    """Disarm geofence auto-RTH monitoring cleanly."""
    with state_lock:
        state['geofence_active'] = False
        state['geofence_rth']    = False
        gps_url = state['gps_url']
    save_failsafe()
    _mark_user_command(clear_estop=False, clear_fs_reason=False)
    try:
        requests.get(f"{gps_url}/geofence/off", timeout=1.5)
    except Exception:
        pass
    return jsonify({"status": "ok", "active": False, "geofence_rth": False})


@app.route('/geofence/status', methods=['GET'])
def geofence_status_route():
    """Return motor_server geofence state (checking gps_server if local inactive)."""
    _mark_link_alive()
    with state_lock:
        active   = state['geofence_active']
        gf_rth   = state['geofence_rth']
        gf_lat   = state['geofence_lat']
        gf_lon   = state['geofence_lon']
        gf_rad   = state['geofence_radius']
        gps_url  = state['gps_url']

    if active:
        gps = _fetch_gps(gps_url)
        valid, cur_lat, cur_lon, _ = _extract_valid_gps(gps)
        dist = haversine(cur_lat, cur_lon, gf_lat, gf_lon) if valid else 0.0
        inside = (dist <= gf_rad) if valid else True
        return jsonify({
            "active":       True,
            "geofence_rth": gf_rth,
            "inside":       inside,
            "distance_m":   round(dist, 2),
            "center_lat":   gf_lat,
            "center_lon":   gf_lon,
            "radius_m":     gf_rad,
        })

    if gf_rth:
        try:
            r = requests.get(f"{gps_url}/geofence/status", timeout=1.5)
            if r.status_code == 200:
                d = r.json()
                d['geofence_rth'] = gf_rth
                return jsonify(d)
        except Exception:
            pass

    return jsonify({
        "active":       False,
        "geofence_rth": gf_rth,
        "inside":       True,
        "distance_m":   0.0,
        "center_lat":   gf_lat,
        "center_lon":   gf_lon,
        "radius_m":     gf_rad,
    })


@app.route('/telemetry', methods=['GET'])
def telemetry():
    """Return the 100 most recent telemetry records as JSON.

    Returns an empty list with a note when pi_shared / TelemetryLogger is
    unavailable.
    """
    if not _telemetry:
        return jsonify({"commands": [], "note": "pi_shared not available"})
    return jsonify({"commands": _telemetry.recent(100)})


@app.route('/telemetry/export', methods=['GET'])
def telemetry_export():
    """Download the full telemetry database as a CSV file.

    Returns 503 when pi_shared / TelemetryLogger is unavailable.
    """
    if not _telemetry:
        return make_response(
            jsonify({"error": "pi_shared not available"}), 503
        )

    csv_data = _telemetry.export_csv()
    resp = make_response(csv_data)
    resp.headers["Content-Type"]        = "text/csv"
    resp.headers["Content-Disposition"] = "attachment; filename=motor_telemetry.csv"
    return resp


# ---------------------------------------------------------------------------
# Main Entry Point
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="SWAMN Motor HTTP Server")
    parser.add_argument(
        '--port',
        type=int,
        default=5001,
        help='Port to run the server on (default: 5001)',
    )
    parser.add_argument(
        '--gps-url',
        type=str,
        default='http://127.0.0.1:5003',
        help='Base URL of the GPS service (default: http://127.0.0.1:5003)',
    )
    parser.add_argument(
        '--mock',
        action='store_true',
        help='Force mock GPIO implementation (no hardware writes)',
    )
    args = parser.parse_args()

    with state_lock:
        state['gps_url'] = args.gps_url

    print(f"Setting up hardware (Mock={args.mock})...")
    setup_hardware(mock_override=args.mock)

    print("Loading home & failsafe configuration...")
    load_home()
    load_failsafe()

    print("Starting watchdog thread...")
    threading.Thread(target=watchdog_thread, daemon=True, name="watchdog").start()

    print("Starting slew-limiter thread (50 Hz)...")
    threading.Thread(target=slew_thread, daemon=True, name="slew").start()

    print("Starting geofence monitor thread...")
    threading.Thread(target=geofence_monitor_thread, daemon=True, name="geofence_monitor").start()

    if _telemetry:
        print(f"Telemetry logging active: {_tele_db}")
    else:
        print("Telemetry disabled (pi_shared not installed).")

    print(f"Starting Flask server on port {args.port}...")
    try:
        app.run(host='0.0.0.0', port=args.port, threaded=True)
    finally:
        print("Stopping motors and cleaning up...")
        # Hard-stop: bypass slew so motors halt immediately on shutdown
        with state_lock:
            state['left_target']  = 0
            state['right_target'] = 0
        _apply_motor_pwm(0, 0)
        if _h is not None and _lgpio is not None:
            try:
                for pin in [L_RPWM, L_LPWM, R_RPWM, R_LPWM]:
                    _lgpio.tx_pwm(_h, pin, PWM_FREQ, 0)
                _lgpio.gpiochip_close(_h)
            except Exception:
                pass
