"""
Flask HTTP server that replicates the SWAMN_Net_ESP32 Arduino sketch on a Raspberry Pi.
Controls 2x Continuous Rotation Servos for winch operations.
Uses lgpio directly for Raspberry Pi 5 compatibility.
"""
import math
import time
import threading
import argparse
import socket
import logging
from flask import Flask, request, jsonify, make_response
from flask_cors import CORS

logging.getLogger('werkzeug').setLevel(logging.ERROR)

app = Flask(__name__)
CORS(app)

# ── Pin / Timing Constants ────────────────────────────────────────────────────
SERVO_S1_PIN     = 18
SERVO_S2_PIN     = 19
STOP_US          = 1500
AUTO_STOP_MS     = 5000
CHECK_INTERVAL_S = 0.05

# ── Global State ──────────────────────────────────────────────────────────────
state_lock     = threading.RLock()
current_state  = "stop"
current_phase  = "idle"
s1_us          = STOP_US
s2_us          = STOP_US
run_start_time = 0
run_duration   = 0
start_time     = time.time()
MOCK_MODE      = False

# ── Extension Tracker Globals ─────────────────────────────────────────────────
_extension_mm     = 0.0        # Current estimated extension in mm
_calib_mm_per_sec = 50.0       # mm of extension per second at 100% speed
_max_extension_mm = 2000.0     # Physical travel limit in mm
_ext_lock         = threading.Lock()

# ── lgpio handle ──────────────────────────────────────────────────────────────
_chip = None
try:
    import lgpio as _lgpio
except ImportError:
    _lgpio = None
    print("[WARN] lgpio not available – will run in mock mode")

# ── Hardware Init ─────────────────────────────────────────────────────────────
def init_hardware(mock: bool) -> None:
    global _chip, MOCK_MODE
    MOCK_MODE = mock

    if mock or _lgpio is None:
        MOCK_MODE = True
        print("[MOCK] Net server: hardware mock mode active")
        return

    try:
        # Pi 5 exposes the 40-pin header via RP1 southbridge → gpiochip4.
        # Pi 4 and earlier use gpiochip0. Try 4 first, fall back to 0.
        try:
            _chip = _lgpio.gpiochip_open(4)
        except Exception:
            _chip = _lgpio.gpiochip_open(0)

        _lgpio.gpio_claim_output(_chip, SERVO_S1_PIN, 0)
        _lgpio.gpio_claim_output(_chip, SERVO_S2_PIN, 0)
        _lgpio.tx_servo(_chip, SERVO_S1_PIN, STOP_US)
        _lgpio.tx_servo(_chip, SERVO_S2_PIN, STOP_US)
        print(f"[HW] lgpio chip={_chip}  S1=GPIO{SERVO_S1_PIN}  S2=GPIO{SERVO_S2_PIN}  -> STOP")
    except Exception as e:
        print(f"[ERR] lgpio init failed: {e} -> mock mode")
        _chip = None
        MOCK_MODE = True

# ── Servo Control ─────────────────────────────────────────────────────────────
def set_servos(s1_val: int, s2_val: int) -> None:
    """Write pulse-width values to both servos and update the global us mirrors."""
    global s1_us, s2_us
    s1_us, s2_us = s1_val, s2_val
    if MOCK_MODE or _chip is None:
        print(f"[MOCK] Servos  S1={s1_val}us  S2={s2_val}us")
    else:
        _lgpio.tx_servo(_chip, SERVO_S1_PIN, s1_val)
        _lgpio.tx_servo(_chip, SERVO_S2_PIN, s2_val)

def hard_stop() -> None:
    """Immediately halt both servos and reset state to idle."""
    global current_state, current_phase, run_duration
    with state_lock:
        set_servos(STOP_US, STOP_US)
        current_state = "stop"
        current_phase = "idle"
        run_duration  = 0

def execute_command(cmd: str) -> None:
    """Parse a named command and apply the corresponding servo pulse widths."""
    global current_state, current_phase, run_start_time, run_duration
    with state_lock:
        if cmd == "stop":
            set_servos(STOP_US, STOP_US)
            current_state = "stop"
            current_phase = "idle"
            run_duration  = 0
            return

        current_state  = cmd
        current_phase  = "running"
        run_start_time = time.time()
        run_duration   = AUTO_STOP_MS

        # Expand (mirrored mount): S1=2000us (CW), S2=1000us (CCW)
        if   cmd == "expand":    set_servos(2000, 1000)
        elif cmd == "contract":  set_servos(1000, 2000)
        elif cmd == "expand1":   set_servos(2000, STOP_US)
        elif cmd == "contract1": set_servos(1000, STOP_US)
        elif cmd == "expand2":   set_servos(STOP_US, 1000)
        elif cmd == "contract2": set_servos(STOP_US, 2000)
        else:
            set_servos(STOP_US, STOP_US)
            current_state = "stop"
            current_phase = "idle"
            run_duration  = 0

# ── Speed Mapping ─────────────────────────────────────────────────────────────
def speed_to_us(speed: float) -> int:
    """
    Convert a speed percentage (-100..100) to a servo pulse width in microseconds.
    Values within the dead-band (±5%) map to STOP_US (1500 us).
    Full forward (+100%) -> 2000 us, full reverse (-100%) -> 1000 us.
    """
    DEAD = 5.0
    if abs(speed) <= DEAD:
        return STOP_US
    return int(STOP_US + (speed / 100.0) * 500)

# ── Auto-Stop Background Thread ───────────────────────────────────────────────
def auto_stop_thread_func() -> None:
    """
    Polls every CHECK_INTERVAL_S seconds. If a timed run has exceeded its
    run_duration, servos are halted and state returns to idle.
    """
    global current_phase, current_state, run_duration
    while True:
        time.sleep(CHECK_INTERVAL_S)
        with state_lock:
            if current_phase == "running":
                elapsed_ms = (time.time() - run_start_time) * 1000
                if elapsed_ms >= run_duration:
                    set_servos(STOP_US, STOP_US)
                    current_phase = "idle"
                    current_state = "stop"
                    run_duration  = 0

# ── Extension Tracker Background Thread ──────────────────────────────────────
def extension_tracker_thread() -> None:
    """
    Runs at 10 Hz. Integrates servo speed into an estimated linear extension.

    The effective speed is derived from s1_us. For named contract states the
    sign is forced negative (retracting); for named expand states it is forced
    positive (extending). Manual-speed states use the raw pulse-width sign.

    The result is clamped to [0, _max_extension_mm].
    """
    global _extension_mm
    while True:
        time.sleep(0.1)  # 10 Hz
        with state_lock:
            phase      = current_phase
            us1        = s1_us
            us2        = s2_us
            state_name = current_state

        if phase != "running":
            continue

        # Compute effective signed speed from active winch servo(s)
        d1 = us1 - STOP_US
        d2 = us2 - STOP_US
        if state_name in ("contract", "contract1", "contract2"):
            eff_speed = -max(abs(d1), abs(d2)) / 500.0 * 100.0
        elif state_name in ("expand", "expand1", "expand2"):
            eff_speed = max(abs(d1), abs(d2)) / 500.0 * 100.0
        elif abs(d1) >= 10:
            eff_speed = (d1 / 500.0) * 100.0
        else:
            # S2 is mirrored relative to S1
            eff_speed = (-d2 / 500.0) * 100.0

        # mm moved in this 0.1 s tick
        delta = (eff_speed / 100.0) * _calib_mm_per_sec * 0.1

        with _ext_lock:
            _extension_mm = max(0.0, min(_max_extension_mm, _extension_mm + delta))

# ── CORS (manual fallback headers) ───────────────────────────────────────────
@app.after_request
def add_cors_headers(response):
    response.headers["Access-Control-Allow-Origin"]  = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return response

# ── Routes ────────────────────────────────────────────────────────────────────
@app.route("/", methods=["GET"])
def index():
    help_text = (
        "SWAMN Net Server Pi\n"
        "Endpoints:\n"
        "  /net?cmd=<command>\n"
        "  Commands: expand, contract, expand1, contract1, expand2, contract2, stop\n"
        "  /net/speed?s1=N&s2=N   (N = -100..100 float)\n"
        "  /net/s1?speed=N        (set S1 only)\n"
        "  /net/s2?speed=N        (set S2 only)\n"
        "  /net/position          -> extension_mm, max_mm, percent\n"
        "  /net/calibrate?mm_per_sec=N\n"
        "  /net/reset_position\n"
        "  /status or /ping       -> JSON status\n"
    )
    r = make_response(help_text, 200)
    r.mimetype = "text/plain"
    return r


@app.route("/net", methods=["GET"])
def net_cmd():
    """Named command endpoint. cmd must be one of the six preset commands or stop."""
    cmd = request.args.get("cmd")
    valid_cmds = ["expand", "contract", "expand1", "contract1", "expand2", "contract2", "stop"]
    if cmd in valid_cmds:
        execute_command(cmd)
        return get_status()
    return jsonify({"error": "Invalid command"}), 400


@app.route("/net/speed", methods=["GET"])
def net_speed():
    """
    Variable-speed control for both servos simultaneously.

    Query params:
        s1  float  -100..100  speed for servo 1
        s2  float  -100..100  speed for servo 2

    Returns JSON with applied pulse widths and speed percentages.
    """
    global current_state, current_phase, run_start_time, run_duration

    try:
        s1_speed = float(request.args.get("s1", 0))
        s2_speed = float(request.args.get("s2", 0))
        if not (math.isfinite(s1_speed) and math.isfinite(s2_speed)):
            raise ValueError("non-finite")
    except (TypeError, ValueError):
        return jsonify({"error": "s1 and s2 must be numeric (-100..100)"}), 400

    s1_speed = max(-100.0, min(100.0, s1_speed))
    s2_speed = max(-100.0, min(100.0, s2_speed))

    us1 = speed_to_us(s1_speed)
    us2 = speed_to_us(s2_speed)

    with state_lock:
        set_servos(us1, us2)
        current_state  = "manual_speed"
        current_phase  = "running"
        run_start_time = time.time()
        run_duration   = AUTO_STOP_MS

    return jsonify({
        "status":   "ok",
        "s1_speed": s1_speed,
        "s2_speed": s2_speed,
        "s1_us":    us1,
        "s2_us":    us2,
    })


@app.route("/net/s1", methods=["GET"])
def net_s1():
    """
    Set only servo 1, leaving servo 2 unchanged.

    Query param:
        speed  float  -100..100
    """
    global current_state, current_phase, run_start_time, run_duration

    try:
        speed = float(request.args.get("speed", 0))
        if not math.isfinite(speed):
            raise ValueError("non-finite")
    except (TypeError, ValueError):
        return jsonify({"error": "speed must be numeric (-100..100)"}), 400

    speed = max(-100.0, min(100.0, speed))
    us    = speed_to_us(speed)

    with state_lock:
        cur_s2 = s2_us
        set_servos(us, cur_s2)         # preserve current s2
        current_state  = "manual_speed"
        current_phase  = "running"
        run_start_time = time.time()
        run_duration   = AUTO_STOP_MS

    return jsonify({
        "status":   "ok",
        "s1_speed": speed,
        "s1_us":    us,
        "s2_us":    cur_s2,
    })


@app.route("/net/s2", methods=["GET"])
def net_s2():
    """
    Set only servo 2, leaving servo 1 unchanged.

    Query param:
        speed  float  -100..100
    """
    global current_state, current_phase, run_start_time, run_duration

    try:
        speed = float(request.args.get("speed", 0))
        if not math.isfinite(speed):
            raise ValueError("non-finite")
    except (TypeError, ValueError):
        return jsonify({"error": "speed must be numeric (-100..100)"}), 400

    speed = max(-100.0, min(100.0, speed))
    us    = speed_to_us(speed)

    with state_lock:
        cur_s1 = s1_us
        set_servos(cur_s1, us)         # preserve current s1
        current_state  = "manual_speed"
        current_phase  = "running"
        run_start_time = time.time()
        run_duration   = AUTO_STOP_MS

    return jsonify({
        "status":   "ok",
        "s2_speed": speed,
        "s1_us":    cur_s1,
        "s2_us":    us,
    })


@app.route("/net/position", methods=["GET"])
def net_position():
    """Return the estimated net extension in mm, the physical limit, and a percentage."""
    with _ext_lock:
        ext = _extension_mm
    pct = (ext / _max_extension_mm * 100.0) if _max_extension_mm > 0 else 0.0
    return jsonify({
        "extension_mm": round(ext, 2),
        "max_mm":        _max_extension_mm,
        "percent":       round(pct, 2),
    })


@app.route("/net/calibrate", methods=["GET"])
def net_calibrate():
    """
    Update the calibration factor used by the extension tracker.

    Query param:
        mm_per_sec  float  millimetres of travel per second at 100% speed
    """
    global _calib_mm_per_sec

    try:
        mps = float(request.args.get("mm_per_sec", _calib_mm_per_sec))
        if not math.isfinite(mps):
            raise ValueError("non-finite")
    except (TypeError, ValueError):
        return jsonify({"error": "mm_per_sec must be numeric"}), 400

    if mps <= 0:
        return jsonify({"error": "mm_per_sec must be positive"}), 400

    _calib_mm_per_sec = mps
    return jsonify({"status": "ok", "mm_per_sec": _calib_mm_per_sec})


@app.route("/net/reset_position", methods=["GET"])
def net_reset_position():
    """Zero the extension tracker (call when net is fully retracted)."""
    global _extension_mm
    with _ext_lock:
        _extension_mm = 0.0
    return jsonify({"status": "ok"})


# ── Status / Ping ─────────────────────────────────────────────────────────────
def get_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


def get_status_data() -> dict:
    """Assemble a full status snapshot (thread-safe)."""
    with state_lock:
        elapsed_ms = (time.time() - run_start_time) * 1000 if current_phase == "running" else 0
        time_left  = max(0, run_duration - elapsed_ms) if current_phase == "running" else 0
        _s1_us     = s1_us
        _s2_us     = s2_us

    with _ext_lock:
        ext_mm = _extension_mm

    return {
        "device":           "SWAMN_Net_Pi",
        "state":            current_state,
        "phase":            current_phase,
        "left_us":          _s1_us,
        "right_us":         _s2_us,
        "time_left_ms":     int(time_left),
        "run_duration_ms":  run_duration,
        "ip":               get_ip(),
        "wifi_status":      "mocked" if MOCK_MODE else "connected",
        "ms_uptime":        int((time.time() - start_time) * 1000),
        # Extension tracker
        "extension_mm":     round(ext_mm, 2),
        "calib_mm_per_sec": _calib_mm_per_sec,
        # Speed convenience fields  (range -100..+100 %)
        "s1_speed_pct":     round((_s1_us - 1500) / 5.0, 2),
        "s2_speed_pct":     round((_s2_us - 1500) / 5.0, 2),
    }


@app.route("/status", methods=["GET"])
@app.route("/ping",   methods=["GET"])
def get_status():
    return jsonify(get_status_data())


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="SWAMN Net Server Pi")
    parser.add_argument("--port", type=int,        default=5002, help="Port to run on")
    parser.add_argument("--mock", action="store_true",           help="Run with mock GPIO")
    args = parser.parse_args()

    init_hardware(args.mock)

    # Auto-stop watchdog
    threading.Thread(target=auto_stop_thread_func, daemon=True).start()

    # Extension position tracker at 10 Hz
    threading.Thread(target=extension_tracker_thread, daemon=True).start()

    print(f"Starting SWAMN Net Server on port {args.port} (Mock={MOCK_MODE})")
    try:
        app.run(host="0.0.0.0", port=args.port, threaded=True)
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        hard_stop()
        if _chip is not None and _lgpio is not None:
            try:
                _lgpio.tx_servo(_chip, SERVO_S1_PIN, 0)
                _lgpio.tx_servo(_chip, SERVO_S2_PIN, 0)
                _lgpio.gpiochip_close(_chip)
            except Exception:
                pass


if __name__ == "__main__":
    main()
