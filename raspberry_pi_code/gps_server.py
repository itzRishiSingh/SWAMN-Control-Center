import os
import sys
import time
import math
import json
import struct
import socket
import logging
import argparse
import threading
from collections import deque
from flask import Flask, jsonify, request, make_response, Response

# ---------------------------------------------------------------------------
# Dependency Imports & Mocks
# ---------------------------------------------------------------------------
try:
    import serial
except ImportError:
    serial = None

try:
    from smbus2 import SMBus
except ImportError:
    SMBus = None

try:
    import pynmea2
except ImportError:
    pynmea2 = None

# EKF / shared math — optional pi_shared module
try:
    from pi_shared import Kalman2D, haversine as _haversine
    _SHARED = True
except ImportError:
    _SHARED = False

    def _haversine(lat1, lon1, lat2, lon2):
        """Fallback Haversine distance (metres) when pi_shared is unavailable."""
        R = 6_371_000
        phi1, phi2 = math.radians(lat1), math.radians(lat2)
        dphi  = math.radians(lat2 - lat1)
        dlam  = math.radians(lon2 - lon1)
        a = (math.sin(dphi / 2) ** 2
             + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2) ** 2)
        a = max(0.0, min(1.0, a))
        return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


# AGPS loader — optional, dramatically reduces Time To First Fix
try:
    from agps_loader import inject_agps, save_cache as _agps_save_cache
    _AGPS = True
except ImportError:
    _AGPS = False
    def inject_agps(**kwargs): return False
    def _agps_save_cache(*args, **kwargs): pass

# ---------------------------------------------------------------------------
# Configuration & Constants (HGLRC M100 PRO: u-blox M10 + QMC5883L)
# ---------------------------------------------------------------------------
GPS_DEFAULT_PORT = '/dev/ttyAMA0' if os.path.exists('/dev/ttyAMA0') else '/dev/serial0'
GPS_BAUD         = 115200  # HGLRC M100 PRO default baud rate
COMPASS_I2C_BUS  = 1
COMPASS_ADDR     = 0x0D

# QMC5883L Registers
QMC_OUT_X_LSB = 0x00
QMC_OUT_X_MSB = 0x01
QMC_OUT_Y_LSB = 0x02
QMC_OUT_Y_MSB = 0x03
QMC_OUT_Z_LSB = 0x04
QMC_OUT_Z_MSB = 0x05
QMC_STATUS    = 0x06
QMC_CONTROL_1 = 0x09
QMC_CONTROL_2 = 0x0A
QMC_SET_RESET = 0x0B

APP_DIR = os.path.dirname(os.path.abspath(__file__))

# Compass Calibration & Persistent Storage
COMPASS_CALIB_FILE = os.environ.get('SWAMN_COMPASS_CALIB_FILE') or os.path.join(APP_DIR, 'compass_calib.json')
MAG_DECLINATION    = -0.3  # degrees

_compass_calib_lock = threading.RLock()
_compass_calib = {
    'offset_x': 0.0,
    'offset_y': 0.0,
    'offset_z': 0.0,
    'scale_x': 1.0,
    'scale_y': 1.0,
    'scale_z': 1.0,
    'declination': MAG_DECLINATION,
    'heading_offset': 0.0,
    'invert': True,
}
_calib_routine = {
    'active': False,
    'min_x': 999999, 'max_x': -999999,
    'min_y': 999999, 'max_y': -999999,
    'min_z': 999999, 'max_z': -999999,
    'samples': 0,
    'start_time': 0.0
}

def load_compass_calibration():
    global _compass_calib
    try:
        if os.path.exists(COMPASS_CALIB_FILE):
            with open(COMPASS_CALIB_FILE, 'r') as f:
                saved = json.load(f)
                with _compass_calib_lock:
                    _compass_calib.update(saved)
                logger.info(f"Loaded persistent compass calibration: {_compass_calib}")
        else:
            logger.info("No compass_calib.json found; starting with neutral offsets.")
    except Exception as e:
        logger.warning(f"Error loading compass calibration: {e}")

def save_compass_calibration():
    try:
        with _compass_calib_lock:
            data = dict(_compass_calib)
        with open(COMPASS_CALIB_FILE, 'w') as f:
            json.dump(data, f, indent=2)
        logger.info(f"Compass calibration persisted to {COMPASS_CALIB_FILE}")
    except Exception as e:
        logger.error(f"Error saving compass calibration: {e}")

PATH_JSON_FILE = os.environ.get('SWAMN_PATH_FILE') or os.path.join(APP_DIR, 'path.json')

# Accuracy quality gates (M10 GPS, 1.5 m CEP)
HDOP_MAX         = 2.5    # reject fix if HDOP > 2.5  (~3.5 m position error)
SATS_MIN         = 4      # reject fix if fewer than 4 satellites in use (standard 3D requirement)
OUTLIER_MAX_M    = 15.0   # reject if position jumps more than 15 m at once
RECORD_AVG_N     = 3      # average this many fixes before writing a path point
M10_CEP          = 1.5    # hardware CEP in metres

# Geofence monitor poll interval (seconds)
_GEOFENCE_POLL_S = 2.0

logging.basicConfig(level=logging.INFO,
                    format='[%(asctime)s] %(levelname)s - %(message)s')
logger = logging.getLogger('gps_server')
logging.getLogger('werkzeug').setLevel(logging.ERROR)

app = Flask(__name__)


@app.after_request
def _cors_after_request(response):
    return add_cors_headers(response)

# ---------------------------------------------------------------------------
# EKF globals
# ---------------------------------------------------------------------------
# Tuned for u-blox M10: slow boat, 1.5m CEP
_ekf              = Kalman2D(process_noise=5e-5, measurement_noise=2.25) if _SHARED else None
_last_gps_t       = 0.0  # epoch seconds of last valid GPS fix processed by EKF
_last_agps_save_t = 0.0  # epoch seconds of last AGPS cache write

# ---------------------------------------------------------------------------
# Waypoint globals
# ---------------------------------------------------------------------------
_waypoints = []                 # list of {'lat': float, 'lon': float}
_wp_lock   = threading.Lock()  # protects _waypoints

# ---------------------------------------------------------------------------
# Geofence globals
# ---------------------------------------------------------------------------
_geofence = {
    'active': False,
    'lat':    0.0,
    'lon':    0.0,
    'radius': 50.0,   # metres
}
_gf_lock = threading.Lock()    # protects _geofence dict


# ---------------------------------------------------------------------------
# Global State
# ---------------------------------------------------------------------------
class GPSState:
    def __init__(self):
        # RLock allows nested acquisition (prevents deadlock inside api_status)
        self.lock = threading.RLock()

        # GPS data
        self.fix            = False
        self.lat            = 0.0
        self.lon            = 0.0
        self.speed_kmph     = 0.0
        self.gps_course_deg = 0.0
        self.sats           = 0
        self.hdop           = 0.0
        self.last_fix_time  = 0.0

        # Smoothed / fused data (EKF output)
        self.smooth_lat         = 0.0
        self.smooth_lon         = 0.0
        self.fused_heading_deg  = 0.0

        # Compass data
        self.compass_ok       = False
        self.heading_deg      = 0.0
        self.heading_cardinal = "N"
        self.raw_x            = 0
        self.raw_y            = 0
        self.raw_z            = 0
        self.heading_history  = deque(maxlen=10)  # 10-sample rolling average (~1s at 10Hz)

        # Recording data
        self.recording        = False
        self.path_points      = []
        self._record_buf      = []    # buffer for per-point averaging

        # Quality tracking
        self.fixes_accepted   = 0
        self.fixes_rejected   = 0
        self.last_good_lat    = None
        self.last_good_lon    = None
        self.accuracy_est_m   = M10_CEP

        # Try loading existing path from disk
        self._load_path()

    # ------------------------------------------------------------------
    def update_gps(self, fix, lat, lon, speed, course, sats, hdop):
        with self.lock:
            if sats > 0:
                self.sats = sats
            if hdop > 0:
                self.hdop = hdop
            if not fix:
                self.fix = False
                return

            # Gate 1: HDOP quality check
            if hdop > HDOP_MAX and hdop > 0:
                self.fixes_rejected += 1
                logger.debug(f'Fix rejected: HDOP {hdop:.1f} > {HDOP_MAX}')
                return
            # Gate 2: Minimum satellite count
            if sats < SATS_MIN and sats > 0:
                self.fixes_rejected += 1
                logger.debug(f'Fix rejected: sats {sats} < {SATS_MIN}')
                return
            # Gate 3: Outlier / position jump check (bypassed after >10s outage so GPS can recover)
            now = time.time()
            dt_since_good = (now - self.last_fix_time) if self.last_fix_time > 0 else 999.0
            if self.last_good_lat is not None and dt_since_good < 10.0:
                dist = _haversine(self.last_good_lat, self.last_good_lon, lat, lon)
                max_jump = max(OUTLIER_MAX_M, dt_since_good * 15.0)
                if dist > max_jump:
                    self.fixes_rejected += 1
                    logger.warning(f'Fix rejected: outlier jump {dist:.1f} m')
                    return

            # Fix accepted
            self.fix                = True
            self.fixes_accepted    += 1
            self.lat                = lat
            self.lon                = lon
            self.speed_kmph         = speed
            self.gps_course_deg     = course
            self.sats               = sats
            self.hdop               = hdop
            self.last_fix_time      = now
            self.last_good_lat      = lat
            self.last_good_lon      = lon
            # Live accuracy estimate: CEP * HDOP (conservative)
            self.accuracy_est_m = round(M10_CEP * max(hdop, 1.0), 2)

            if self.recording:
                # Multi-sample averaging: write centroid of RECORD_AVG_N fixes
                # Reduces jitter by sqrt(N) ~= 1.7x for N=3
                self._record_buf.append((lat, lon))
                if len(self._record_buf) >= RECORD_AVG_N:
                    avg_lat = sum(p[0] for p in self._record_buf) / len(self._record_buf)
                    avg_lon = sum(p[1] for p in self._record_buf) / len(self._record_buf)
                    self._record_buf.clear()
                    self.path_points.append({
                        'lat': round(avg_lat, 8),
                        'lon': round(avg_lon, 8),
                        'ms':  int(now * 1000),
                    })
                    if len(self.path_points) % 5 == 0:
                        self._save_path()

    def update_compass(self, ok, heading, rx, ry, rz):
        with self.lock:
            self.compass_ok = ok
            if ok:
                self.raw_x = rx
                self.raw_y = ry
                self.raw_z = rz

                # Vector-averaging to avoid 359/1 degree wrap-around artefacts
                self.heading_history.append(heading)
                sum_sin = sum(math.sin(math.radians(h)) for h in self.heading_history)
                sum_cos = sum(math.cos(math.radians(h)) for h in self.heading_history)
                avg_rad = math.atan2(sum_sin, sum_cos)
                avg_deg = (math.degrees(avg_rad) + 360) % 360

                self.heading_deg      = round(avg_deg, 2)
                self.heading_cardinal = get_cardinal(self.heading_deg)

    def clear_heading_history(self):
        with self.lock:
            self.heading_history.clear()

    def get_fix_age_ms(self):
        with self.lock:
            if self.last_fix_time == 0:
                return -1
            return int((time.time() - self.last_fix_time) * 1000)

    def is_fix_valid(self):
        with self.lock:
            return self.fix and (time.time() - self.last_fix_time) < 5.0

    def start_recording(self, clear=False):
        with self.lock:
            if clear:
                self.path_points = []
                self._record_buf.clear()
            self.recording = True
            self._save_path()

    def stop_recording(self):
        with self.lock:
            if self._record_buf:
                avg_lat = sum(p[0] for p in self._record_buf) / len(self._record_buf)
                avg_lon = sum(p[1] for p in self._record_buf) / len(self._record_buf)
                self._record_buf.clear()
                self.path_points.append({
                    'lat': round(avg_lat, 8),
                    'lon': round(avg_lon, 8),
                    'ms':  int(time.time() * 1000),
                })
            self.recording = False
            self._save_path()

    def clear_path(self):
        with self.lock:
            self.path_points = []
            self._record_buf.clear()
            self._save_path()

    def _save_path(self):
        try:
            with open(PATH_JSON_FILE, 'w') as f:
                json.dump({'points': self.path_points}, f)
        except Exception as e:
            logger.error(f"Failed to save path: {e}")

    def _load_path(self):
        try:
            if os.path.exists(PATH_JSON_FILE):
                with open(PATH_JSON_FILE, 'r') as f:
                    data = json.load(f)
                    self.path_points = data.get('points', [])
        except Exception as e:
            logger.error(f"Failed to load path: {e}")


state = GPSState()


# ---------------------------------------------------------------------------
# Helper Functions
# ---------------------------------------------------------------------------
def get_cardinal(heading: float) -> str:
    """Return 8-point cardinal direction string for a heading in degrees."""
    dirs = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW']
    ix = int((heading + 22.5) / 45.0) % 8
    return dirs[ix]


def get_ip() -> str:
    """Return the Pi's LAN IP by opening a UDP socket toward 8.8.8.8."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('8.8.8.8', 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return '127.0.0.1'


def add_cors_headers(response):
    """Attach permissive CORS headers to every API response."""
    response.headers['Access-Control-Allow-Origin']  = '*'
    response.headers['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS'
    response.headers['Access-Control-Allow-Headers'] = 'Content-Type'
    return response


def get_fused_heading(st: GPSState) -> float:
    """
    Fuse GPS course and compass heading using circular/vector averaging.

    When the compass is healthy, trust it primarily (75% compass / 25% GPS course)
    and only blend GPS course when moving steadily forward (> 1.8 km/h) AND GPS
    course agrees with the compass within 75 deg. This prevents slow drift,
    pivoting in place, or reversing (where GPS COG is 180 deg opposite the bow)
    from suddenly yanking the fused heading to a wrong direction.

    When the compass is unavailable, fall back to GPS course (> 0.5 km/h).
    """
    if not st.compass_ok:
        if st.is_fix_valid() and st.speed_kmph > 0.5:
            return st.gps_course_deg % 360.0
        return st.heading_deg

    if st.is_fix_valid() and st.speed_kmph > 1.8:
        diff = abs((st.gps_course_deg - st.heading_deg + 540.0) % 360.0 - 180.0)
        if diff <= 75.0:
            # Weights: 75% compass, 25% GPS course
            r1, r2 = math.radians(st.gps_course_deg), math.radians(st.heading_deg)
            sin_avg = 0.25 * math.sin(r1) + 0.75 * math.sin(r2)
            cos_avg = 0.25 * math.cos(r1) + 0.75 * math.cos(r2)
            return math.degrees(math.atan2(sin_avg, cos_avg)) % 360.0
    return st.heading_deg


# ---------------------------------------------------------------------------
# Hardware Threads & Hardware Configuration Helpers
# ---------------------------------------------------------------------------

def build_ubx_packet(cls: int, msg_id: int, payload: bytes) -> bytes:
    """Build a standard u-blox binary UBX frame with 2-byte Fletcher checksum."""
    import struct
    length_bytes = struct.pack('<H', len(payload))
    ck_data = bytes([cls, msg_id]) + length_bytes + payload
    ck_a = ck_b = 0
    for b in ck_data:
        ck_a = (ck_a + b) & 0xFF
        ck_b = (ck_b + ck_a) & 0xFF
    return bytes([0xB5, 0x62, cls, msg_id]) + length_bytes + payload + bytes([ck_a, ck_b])


def configure_ubx_m10(ser):
    """
    Configure u-blox 10th Gen GNSS (HGLRC M100 PRO):
      1. Enable NMEA output on UART1 (UBX-CFG-PRT + UBX-CFG-VALSET)
      2. Set 5 Hz (200 ms) high-rate navigation measurement rate (UBX-CFG-RATE)
      3. Enable SBAS / GAGAN satellite augmentation for India (UBX-CFG-SBAS)
    """
    import struct
    try:
        # 1. UBX-CFG-PRT: Enable NMEA + UBX output on UART1
        prt_payload = struct.pack('<BBHIIHHHH', 1, 0, 0, 0x08D0, 115200, 0x0007, 0x0003, 0, 0)
        ser.write(build_ubx_packet(0x06, 0x00, prt_payload))
        time.sleep(0.05)

        # 2. UBX-CFG-VALSET: Force NMEA protocol ON and enable RMC, GGA, GSA, VTG
        valset_payload = bytes([0x00, 0x01, 0x00, 0x00])
        valset_payload += struct.pack('<IB', 0x10740002, 1)  # CFG-UART1OUTPROT-NMEA = 1
        valset_payload += struct.pack('<IB', 0x10740001, 1)  # CFG-UART1OUTPROT-UBX = 1
        valset_payload += struct.pack('<IB', 0x209100ac, 1)  # CFG-MSGOUT-NMEA_ID_RMC_UART1 = 1
        valset_payload += struct.pack('<IB', 0x209100bb, 1)  # CFG-MSGOUT-NMEA_ID_GGA_UART1 = 1
        valset_payload += struct.pack('<IB', 0x209100c0, 1)  # CFG-MSGOUT-NMEA_ID_GSA_UART1 = 1
        valset_payload += struct.pack('<IB', 0x209100b1, 1)  # CFG-MSGOUT-NMEA_ID_VTG_UART1 = 1
        ser.write(build_ubx_packet(0x06, 0x8A, valset_payload))
        time.sleep(0.05)

        # 3. UBX-CFG-RATE (0x06, 0x08): measRate=200ms (5Hz), navRate=1, timeRef=1 (GPS)
        rate_payload = struct.pack('<HHH', 200, 1, 1)
        ser.write(build_ubx_packet(0x06, 0x08, rate_payload))
        time.sleep(0.05)

        # 4. UBX-CFG-SBAS (0x06, 0x16): enable GAGAN / PRN augmentation
        sbas_payload = struct.pack('<BBBBI', 0x01, 0x07, 0x03, 0x00, 0x00051100)
        ser.write(build_ubx_packet(0x06, 0x16, sbas_payload))
        ser.flush()
        logger.info("u-blox M10 configured: NMEA enabled, 5 Hz Navigation Rate & SBAS/GAGAN active.")
    except Exception as e:
        logger.warning(f"u-blox M10 configuration non-fatal error: {e}")


def probe_serial_gps(port: str, baud: int, timeout_sec: float = 0.8) -> bool:
    """Check if valid NMEA sentences or binary UBX packets are being received on port at given baud."""
    if serial is None:
        return False
    try:
        with serial.Serial(port, baud, timeout=timeout_sec) as test_ser:
            test_ser.reset_input_buffer()
            start_t = time.time()
            while time.time() - start_t < timeout_sec:
                raw_chunk = test_ser.read(test_ser.in_waiting or 32)
                if not raw_chunk:
                    time.sleep(0.04)
                    continue
                # 1. Binary UBX header (0xB5 0x62)
                if b'\xb5\x62' in raw_chunk:
                    return True
                # 2. ASCII NMEA start ($)
                if b'$' in raw_chunk:
                    return True
    except Exception:
        pass
    return False


def detect_gps_port_and_baud(preferred_port: str, preferred_baud: int = 115200):
    """
    Auto-probe candidate ports and baud rates.
    HGLRC M100 PRO defaults to 115200 bps; older modules use 9600 or 38400.
    """
    candidate_ports = []
    for p in [preferred_port, '/dev/ttyAMA0', '/dev/serial0', '/dev/ttyS0']:
        if p and p not in candidate_ports:
            candidate_ports.append(p)

    candidate_bauds = []
    for b in [preferred_baud, 115200, 38400, 9600, 57600]:
        if b not in candidate_bauds:
            candidate_bauds.append(b)

    logger.info(f"Auto-probing GPS on ports {candidate_ports} with bauds {candidate_bauds}...")
    for port in candidate_ports:
        for baud in candidate_bauds:
            if probe_serial_gps(port, baud, timeout_sec=0.7):
                logger.info(f"✓ HGLRC M100 PRO GPS auto-detected on {port} @ {baud} bps.")
                return port, baud

    logger.warning(f"Auto-probe found no live GPS stream. Falling back to {preferred_port} @ {preferred_baud}")
    return preferred_port, preferred_baud


def compute_compass_heading(x: float, y: float, calib: dict) -> float:
    """Convert raw QMC5883L (x, y) into calibrated compass heading in [0, 360)."""
    ox    = calib.get('offset_x', 0.0)
    oy    = calib.get('offset_y', 0.0)
    sx    = calib.get('scale_x', 1.0)
    sy    = calib.get('scale_y', 1.0)
    dec   = calib.get('declination', MAG_DECLINATION)
    h_off = calib.get('heading_offset', 0.0)
    inv   = bool(calib.get('invert', False))

    cx = (x - ox) * sx
    cy = (y - oy) * sy
    deg = math.degrees(math.atan2(cy, cx))
    if inv:
        deg = -deg
    return (deg + dec + h_off + 360.0) % 360.0


def _record_calib_sample(x: int, y: int, z: int) -> dict:
    """Update active 360-degree min/max capture (if active) and return calibration snapshot."""
    with _compass_calib_lock:
        if _calib_routine['active']:
            _calib_routine['min_x'] = min(_calib_routine['min_x'], x)
            _calib_routine['max_x'] = max(_calib_routine['max_x'], x)
            _calib_routine['min_y'] = min(_calib_routine['min_y'], y)
            _calib_routine['max_y'] = max(_calib_routine['max_y'], y)
            _calib_routine['min_z'] = min(_calib_routine['min_z'], z)
            _calib_routine['max_z'] = max(_calib_routine['max_z'], z)
            _calib_routine['samples'] += 1
        return dict(_compass_calib)


def _refresh_compass_after_calib(calib_snap: dict):
    """Clear rolling heading buffer and recompute heading from latest sample."""
    with state.lock:
        if not state.compass_ok:
            return
        rx, ry, rz = state.raw_x, state.raw_y, state.raw_z
        state.heading_history.clear()
    if rx != 0 or ry != 0:
        new_hdg = compute_compass_heading(rx, ry, calib_snap)
        state.update_compass(True, new_hdg, rx, ry, rz)
        with state.lock:
            state.fused_heading_deg = get_fused_heading(state)


def compass_thread_func(mock: bool = False):
    """
    Continuously read the QMC5883L magnetometer over I2C and push
    calibrated, averaged heading into GPSState.  Falls back to a
    slowly-rotating mock when hardware is absent.
    """
    bus = None
    if not mock and SMBus is not None:
        try:
            bus = SMBus(COMPASS_I2C_BUS)
            # Init QMC5883L: SET/RESET period first, then
            # Control 1: Continuous (0x01) | ODR 100 Hz (0x08) | RNG 2G (0x00) | OSR 512 (0x00) = 0x09
            bus.write_byte_data(COMPASS_ADDR, QMC_SET_RESET, 0x01)
            bus.write_byte_data(COMPASS_ADDR, QMC_CONTROL_1, 0x09)
            logger.info("QMC5883L Compass (HGLRC M100 PRO) initialized on I2C bus 1 (0x0D).")
        except Exception as e:
            logger.error(f"Compass init failed: {e}. Falling back to mock compass.")
            mock = True

    angle = 0.0
    i2c_err_streak = 0
    mag_baseline = None
    spike_streak = 0
    while True:
        try:
            if mock:
                angle = (angle + 1.5) % 360
                rx = int(1000 * math.cos(math.radians(angle)))
                ry = int(1000 * math.sin(math.radians(angle)))
                rz = 50
                calib_snap = _record_calib_sample(rx, ry, rz)
                heading_deg = compute_compass_heading(rx, ry, calib_snap)
                state.update_compass(True, heading_deg, rx, ry, rz)
                # Update fused heading after compass change
                with state.lock:
                    state.fused_heading_deg = get_fused_heading(state)
                time.sleep(0.1)
                continue

            # Poll data-ready bit
            status = bus.read_byte_data(COMPASS_ADDR, QMC_STATUS)
            i2c_err_streak = 0
            if status & 0x01:   # Data Ready
                data = bus.read_i2c_block_data(COMPASS_ADDR, QMC_OUT_X_LSB, 6)
                if status & 0x02:   # Overflow (OVL) — bytes read to clear latch, sample discarded
                    time.sleep(0.05)
                    continue
                x = data[0] | (data[1] << 8)
                y = data[2] | (data[3] << 8)
                z = data[4] | (data[5] << 8)

                # Convert raw values to signed 16-bit integers
                if x > 32767: x -= 65536
                if y > 32767: y -= 65536
                if z > 32767: z -= 65536

                mag_norm = math.sqrt(x * x + y * y + z * z)
                if mag_norm < 10.0:
                    time.sleep(0.05)
                    continue

                if mag_baseline is not None and (
                    mag_norm > mag_baseline * 2.5 or mag_norm < mag_baseline * 0.35
                ):
                    spike_streak += 1
                    if spike_streak < 5:
                        time.sleep(0.05)
                        continue
                    mag_baseline = mag_norm
                    spike_streak = 0
                else:
                    spike_streak = 0
                    mag_baseline = mag_norm if mag_baseline is None else (0.92 * mag_baseline + 0.08 * mag_norm)

                calib_snap  = _record_calib_sample(x, y, z)
                heading_deg = compute_compass_heading(x, y, calib_snap)

                state.update_compass(True, heading_deg, x, y, z)
                # Refresh fused heading every compass cycle
                with state.lock:
                    state.fused_heading_deg = get_fused_heading(state)

        except Exception as e:
            i2c_err_streak += 1
            logger.error(f"Compass read error ({i2c_err_streak}): {e}")
            if i2c_err_streak >= 5:
                state.update_compass(False, 0, 0, 0, 0)

        time.sleep(0.05)


def gps_thread_func(serial_port: str, baud: int = 115200, mock: bool = False):
    """
    Continuously read multi-constellation GPS telemetry from u-blox M10 GNSS:
      - Native binary UBX-NAV-PVT packets (high accuracy, 5 Hz, low overhead)
      - Standard ASCII NMEA sentences ($GNRMC, $GNGGA, $GNGSA, $GNVTG) via pynmea2
    Applies EKF smoothing and pushes live state into GPSState.
    """
    global _last_gps_t, _last_agps_save_t

    ser = None
    if not mock and serial is not None:
        try:
            ser = serial.Serial(serial_port, baud, timeout=0.5)
            logger.info(f"HGLRC M100 PRO GPS serial opened on {serial_port} @ {baud} bps.")
            configure_ubx_m10(ser)
        except Exception as e:
            logger.warning(f"GPS open failed on {serial_port} @ {baud}: {e}. Retrying auto-detection...")
            detected_port, detected_baud = detect_gps_port_and_baud(serial_port, baud)
            try:
                ser = serial.Serial(detected_port, detected_baud, timeout=0.5)
                logger.info(f"GPS connected via probe on {detected_port} @ {detected_baud} bps.")
                configure_ubx_m10(ser)
            except Exception as e2:
                logger.error(f"GPS init failed on {detected_port}: {e2}. Falling back to mock GPS.")
                mock = True

    mock_lat, mock_lon = 37.7749, -122.4194
    rx_buf = bytearray()

    while True:
        try:
            if mock:
                # Simulate slow forward drift
                mock_lat += 0.00001
                mock_lon += 0.00001
                now = time.time()

                # EKF smoothing on mock data
                dt = (now - _last_gps_t) if _last_gps_t > 0 else 0.2
                _last_gps_t = now
                if _ekf is not None:
                    slat, slon = _ekf.update(mock_lat, mock_lon, dt)
                else:
                    slat, slon = mock_lat, mock_lon

                state.update_gps(
                    fix=True, lat=mock_lat, lon=mock_lon,
                    speed=15.5, course=45.0, sats=8, hdop=1.2,
                )
                with state.lock:
                    state.smooth_lat        = slat
                    state.smooth_lon        = slon
                    state.fused_heading_deg = get_fused_heading(state)

                time.sleep(0.2)
                continue

            # Read available bytes from serial stream
            chunk = ser.read(ser.in_waiting or 64)
            if not chunk:
                continue
            rx_buf.extend(chunk)

            # Process all complete packets in rx_buf
            while len(rx_buf) > 0:
                # 1. Binary UBX Packet Check (Header: 0xB5 0x62)
                if rx_buf[0] == 0xB5:
                    if len(rx_buf) < 2:
                        break  # wait for second sync byte
                    if rx_buf[1] == 0x62:
                        if len(rx_buf) < 6:
                            break  # wait for class, id, and length
                        payload_len = rx_buf[4] | (rx_buf[5] << 8)
                        total_pkt_len = 6 + payload_len + 2
                        if payload_len > 1024:
                            rx_buf.pop(0)  # corrupt length, discard sync byte
                            continue
                        if len(rx_buf) < total_pkt_len:
                            break  # wait for remaining packet bytes
                        pkt = bytes(rx_buf[:total_pkt_len])
                        del rx_buf[:total_pkt_len]

                        # Verify Fletcher-8 checksum
                        cka, ckb = 0, 0
                        for b in pkt[2:-2]:
                            cka = (cka + b) & 0xFF
                            ckb = (ckb + cka) & 0xFF
                        if cka == pkt[-2] and ckb == pkt[-1]:
                            msg_cls = pkt[2]
                            msg_id  = pkt[3]
                            payload = pkt[6:-2]

                            # UBX-NAV-PVT (0x01, 0x07): 92 bytes navigation solution
                            if msg_cls == 0x01 and msg_id == 0x07 and len(payload) >= 92:
                                (itow, year, month, day, hour, minute, sec, valid,
                                 tacc, nano, fix_type, flags, flags2, num_sv,
                                 lon, lat, height, h_msl, h_acc, v_acc,
                                 vel_n, vel_e, vel_d, g_speed, head_mot,
                                 s_acc, head_acc, p_dop, flags3, reserved,
                                 head_veh, mag_dec, mag_acc) = struct.unpack('<IH6BIi4B4i2I5i2I2H4sihH', payload[:92])

                                fix_ok = (fix_type in (2, 3, 4)) and bool(flags & 0x01)
                                lat_deg    = lat / 1e7
                                lon_deg    = lon / 1e7
                                speed_kmph = max(0.0, (g_speed / 1000.0) * 3.6)
                                course_deg = (head_mot / 1e5) % 360.0
                                hdop_val   = round(p_dop * 0.01, 2)
                                sats_val   = num_sv

                                with state.lock:
                                    state.sats = sats_val
                                    state.hdop = hdop_val
                                    if speed_kmph > 0:
                                        state.speed_kmph = round(speed_kmph, 2)
                                    if course_deg > 0:
                                        state.gps_course_deg = round(course_deg, 2)

                                if fix_ok:
                                    now = time.time()
                                    dt = (now - _last_gps_t) if _last_gps_t > 0 else 0.2
                                    _last_gps_t = now
                                    if _ekf is not None:
                                        slat, slon = _ekf.update(lat_deg, lon_deg, dt)
                                    else:
                                        slat, slon = lat_deg, lon_deg

                                    state.update_gps(
                                        fix=True, lat=lat_deg, lon=lon_deg,
                                        speed=speed_kmph, course=course_deg,
                                        sats=sats_val, hdop=hdop_val
                                    )
                                    with state.lock:
                                        state.smooth_lat        = slat
                                        state.smooth_lon        = slon
                                        state.fused_heading_deg = get_fused_heading(state)

                                    if _AGPS and (now - _last_agps_save_t >= 30.0):
                                        _last_agps_save_t = now
                                        _agps_save_cache(lat_deg, lon_deg)
                                else:
                                    state.update_gps(False, 0, 0, 0, 0, sats_val, hdop_val)

                            # UBX-NAV-SAT (0x01, 0x35): Visible satellite tracking count
                            elif msg_cls == 0x01 and msg_id == 0x35 and len(payload) >= 8:
                                num_svs_visible = payload[5]
                                if num_svs_visible > 0:
                                    with state.lock:
                                        state.sats = num_svs_visible

                        continue
                    else:
                        rx_buf.pop(0)
                        continue

                # 2. ASCII NMEA Sentence Check ($ = 0x24)
                elif rx_buf[0] == 0x24:
                    nl_idx = rx_buf.find(b'\n')
                    if nl_idx == -1:
                        if len(rx_buf) > 512:
                            rx_buf.pop(0)
                        break
                    line_bytes = bytes(rx_buf[:nl_idx+1])
                    del rx_buf[:nl_idx+1]

                    if pynmea2 is None:
                        continue

                    try:
                        line = line_bytes.decode('ascii', errors='ignore').strip()
                        if not line.startswith('$') or ',' not in line:
                            continue

                        # Header check: ends with RMC, GGA, GSA, or VTG
                        header = line.split(',')[0].strip().upper()

                        if header.endswith('RMC'):
                            msg = pynmea2.parse(line)
                            if getattr(msg, 'status', '') == 'A':
                                lat    = msg.latitude
                                lon    = msg.longitude
                                speed  = msg.spd_over_grnd * 1.852 if msg.spd_over_grnd else 0.0  # knots -> km/h
                                course = msg.true_course if msg.true_course else 0.0
                                now    = time.time()

                                # EKF smoothing
                                dt = (now - _last_gps_t) if _last_gps_t > 0 else 0.2
                                _last_gps_t = now
                                if _ekf is not None:
                                    slat, slon = _ekf.update(lat, lon, dt)
                                else:
                                    slat, slon = lat, lon

                                state.update_gps(
                                    fix=True, lat=lat, lon=lon,
                                    speed=speed, course=course,
                                    sats=state.sats, hdop=state.hdop,
                                )
                                with state.lock:
                                    state.smooth_lat        = slat
                                    state.smooth_lon        = slon
                                    state.fused_heading_deg = get_fused_heading(state)

                                # Save position to AGPS cache every 30 s so next boot is faster
                                if _AGPS and (now - _last_agps_save_t >= 30.0):
                                    _last_agps_save_t = now
                                    _agps_save_cache(lat, lon)
                            else:
                                state.update_gps(False, 0, 0, 0, 0, 0, 0)

                        elif header.endswith('GGA'):
                            msg = pynmea2.parse(line)
                            if getattr(msg, 'gps_qual', None) and int(msg.gps_qual) > 0:
                                with state.lock:
                                    if msg.num_sats:
                                        state.sats = int(msg.num_sats)
                                    if msg.horizontal_dil:
                                        state.hdop = float(msg.horizontal_dil)

                        elif header.endswith('GSA'):
                            try:
                                msg = pynmea2.parse(line)
                                fix_type = int(msg.mode_fix_type) if getattr(msg, 'mode_fix_type', None) else 1
                                if fix_type < 2:
                                    state.update_gps(False, 0, 0, 0, 0, 0, 0)
                                elif getattr(msg, 'hdop', None):
                                    with state.lock:
                                        state.hdop = float(msg.hdop)
                            except Exception:
                                pass

                        elif header.endswith('VTG'):
                            try:
                                msg = pynmea2.parse(line)
                                if getattr(msg, 'spd_over_grnd_kmph', None) is not None:
                                    with state.lock:
                                        state.speed_kmph = float(msg.spd_over_grnd_kmph)
                                if getattr(msg, 'true_track', None) is not None and msg.true_track != '':
                                    with state.lock:
                                        state.gps_course_deg = float(msg.true_track)
                            except Exception:
                                pass

                    except pynmea2.ParseError:
                        pass  # Silently discard malformed NMEA sentences
                    except Exception as e:
                        logger.debug(f"NMEA sentence parse error: {e}")
                    continue

                # 3. Stream Alignment (Neither UBX nor NMEA header byte)
                else:
                    i_ubx = rx_buf.find(b'\xb5')
                    i_nmea = rx_buf.find(b'$')
                    if i_ubx == -1 and i_nmea == -1:
                        rx_buf.clear()
                        break
                    elif i_ubx == -1:
                        del rx_buf[:i_nmea]
                    elif i_nmea == -1:
                        del rx_buf[:i_ubx]
                    else:
                        del rx_buf[:min(i_ubx, i_nmea)]

        except Exception as e:
            logger.error(f"GPS read error: {e}")
            time.sleep(0.5)


def geofence_monitor_thread():
    """
    Background daemon: checks every 2 s whether the boat has breached the
    active geofence and logs a WARNING if so.
    """
    while True:
        time.sleep(_GEOFENCE_POLL_S)
        try:
            with _gf_lock:
                active = _geofence['active']
                gf_lat = _geofence['lat']
                gf_lon = _geofence['lon']
                radius = _geofence['radius']

            if not active:
                continue

            with state.lock:
                fix_valid = state.is_fix_valid()
                slat      = state.smooth_lat
                slon      = state.smooth_lon

            if not fix_valid:
                continue

            dist = _haversine(slat, slon, gf_lat, gf_lon)
            if dist > radius:
                logger.warning(
                    f"GEOFENCE BREACH: boat is {dist:.1f} m from centre "
                    f"({gf_lat}, {gf_lon}), radius={radius} m"
                )
        except Exception as e:
            logger.error(f"Geofence monitor error: {e}")


# ---------------------------------------------------------------------------
# API Routes — Original Endpoints (preserved exactly)
# ---------------------------------------------------------------------------
@app.route('/gps',    methods=['GET'])
@app.route('/status', methods=['GET'])
@app.route('/ping',   methods=['GET'])
def api_status():
    """Main GPS/status endpoint. Also served at /status and /ping."""
    with state.lock:
        is_valid_fix = state.is_fix_valid()
        with _wp_lock:
            wq = len(_waypoints)
        data = {
            'device':            'gps_server',
            'fix':               is_valid_fix,
            'lat':               state.lat if is_valid_fix else 0.0,
            'lon':               state.lon if is_valid_fix else 0.0,
            'smooth_lat':        state.smooth_lat if is_valid_fix else 0.0,
            'smooth_lon':        state.smooth_lon if is_valid_fix else 0.0,
            'fused_heading_deg': state.fused_heading_deg,
            'sats':              state.sats,
            'hdop':              state.hdop,
            'speed_kmph':        state.speed_kmph,
            'age_ms':            state.get_fix_age_ms(),
            'compass_ok':        state.compass_ok,
            'heading_deg':       state.heading_deg,
            'heading_cardinal':  state.heading_cardinal,
            'gps_course_deg':    state.gps_course_deg,
            'recording':         state.recording,
            'path_points':       len(state.path_points),
            'waypoints_queued':  wq,
            'ip':                get_ip(),
            'accuracy_est_m':    state.accuracy_est_m,
            'fixes_accepted':    state.fixes_accepted,
            'fixes_rejected':    state.fixes_rejected,
        }
    resp = jsonify(data)
    return add_cors_headers(resp)


@app.route('/compass', methods=['GET'])
def api_compass():
    """Raw + averaged compass data and calibration state."""
    with _compass_calib_lock:
        calib_active = _calib_routine['active']
        calib_data   = dict(_compass_calib)
    with state.lock:
        data = {
            'compass_ok':       state.compass_ok,
            'heading':          state.heading_deg,        # Direct compatibility with phone_controller.py
            'heading_deg':      state.heading_deg,
            'heading_cardinal': state.heading_cardinal,
            'raw_x':            state.raw_x,
            'raw_y':            state.raw_y,
            'raw_z':            state.raw_z,
            'calibrating':      calib_active,
            'calibration':      calib_data,
        }
    resp = jsonify(data)
    return add_cors_headers(resp)


@app.route('/compass/calibrate', methods=['GET', 'POST'])
def api_compass_calibrate():
    """
    Real-time QMC5883L Compass Calibration & Front Alignment:
      ?cmd=start                 : Begin sampling min/max magnetic field while rotating boat 360°
      ?cmd=stop                  : Calculate hard-iron offsets & soft-iron scales, save to disk
      ?cmd=align&target=0        : Align current bow (front of bot) to known heading (default 0=North)
      ?cmd=offset&deg=90         : Manually set bow mounting offset in degrees [-180, 180]
      ?cmd=invert[&val=1|0]      : Toggle or set CW/CCW direction inversion
      ?cmd=declination&deg=-0.3  : Set local magnetic declination in degrees
      ?cmd=status                : Return sampling count, live heading, and active offsets
      ?cmd=reset                 : Reset all magnetic + mounting calibration to neutral
    """
    cmd = request.args.get('cmd', 'status').lower()

    if cmd == 'start':
        with _compass_calib_lock:
            _calib_routine['active']     = True
            _calib_routine['min_x']      = 999999
            _calib_routine['max_x']      = -999999
            _calib_routine['min_y']      = 999999
            _calib_routine['max_y']      = -999999
            _calib_routine['min_z']      = 999999
            _calib_routine['max_z']      = -999999
            _calib_routine['samples']    = 0
            _calib_routine['start_time'] = time.time()
        resp = jsonify({
            'status': 'ok',
            'active': True,
            'message': 'Calibration started. Slowly rotate vessel 360 degrees horizontally.'
        })

    elif cmd == 'stop':
        with _compass_calib_lock:
            _calib_routine['active'] = False
            samples = _calib_routine['samples']
            min_x, max_x = _calib_routine['min_x'], _calib_routine['max_x']
            min_y, max_y = _calib_routine['min_y'], _calib_routine['max_y']
            min_z, max_z = _calib_routine['min_z'], _calib_routine['max_z']

            if samples >= 20 and max_x > min_x and max_y > min_y:
                off_x = (max_x + min_x) / 2.0
                off_y = (max_y + min_y) / 2.0
                off_z = (max_z + min_z) / 2.0 if max_z > min_z else 0.0

                delta_x = (max_x - min_x) / 2.0
                delta_y = (max_y - min_y) / 2.0
                avg_delta = (delta_x + delta_y) / 2.0
                scale_x = round(avg_delta / delta_x, 4) if delta_x > 0 else 1.0
                scale_y = round(avg_delta / delta_y, 4) if delta_y > 0 else 1.0

                _compass_calib['offset_x'] = round(off_x, 2)
                _compass_calib['offset_y'] = round(off_y, 2)
                _compass_calib['offset_z'] = round(off_z, 2)
                _compass_calib['scale_x']  = scale_x
                _compass_calib['scale_y']  = scale_y
                save_compass_calibration()
                calib_snap = dict(_compass_calib)
                ok = True
            else:
                calib_snap = dict(_compass_calib)
                ok = False

        if ok:
            _refresh_compass_after_calib(calib_snap)
            resp = jsonify({
                'status': 'ok',
                'active': False,
                'samples': samples,
                'calibrated': True,
                'calibration': calib_snap
            })
        else:
            resp = jsonify({
                'status': 'error',
                'active': False,
                'samples': samples,
                'message': 'Insufficient data or rotation incomplete. Minimum 20 samples across full rotation required.'
            })

    elif cmd == 'align':
        try:
            raw_target = float(request.args.get('target', 0.0))
            if not math.isfinite(raw_target):
                raise ValueError('target must be finite')
            target = raw_target % 360.0
        except ValueError as e:
            resp = jsonify({'status': 'error', 'message': f'Invalid target angle: {e}'})
            resp.status_code = 400
            return add_cors_headers(resp)

        with state.lock:
            compass_ok = state.compass_ok
            cur_hdg    = state.heading_deg
            rx, ry, rz = state.raw_x, state.raw_y, state.raw_z

        if not compass_ok:
            resp = jsonify({'status': 'error', 'message': 'Compass not ready / not detected.'})
            resp.status_code = 400
            return add_cors_headers(resp)

        with _compass_calib_lock:
            old_off  = float(_compass_calib.get('heading_offset', 0.0))
            base_hdg = (cur_hdg - old_off) % 360.0
            new_off  = round(((target - base_hdg + 180.0) % 360.0) - 180.0, 2)
            _compass_calib['heading_offset'] = new_off
            save_compass_calibration()
            calib_snap = dict(_compass_calib)

        _refresh_compass_after_calib(calib_snap)
        with state.lock:
            state.heading_history.clear()
            state.heading_history.append(target)
            state.heading_deg       = round(target, 2)
            state.heading_cardinal  = get_cardinal(state.heading_deg)
            state.fused_heading_deg = get_fused_heading(state)
            new_hdg                 = state.heading_deg
            new_card                = state.heading_cardinal

        logger.info(f"Compass bow aligned to {target:.1f} deg (heading_offset={new_off} deg)")
        resp = jsonify({
            'status': 'ok',
            'target_deg': round(target, 2),
            'heading_offset': new_off,
            'new_heading_deg': new_hdg,
            'new_heading_cardinal': new_card,
            'calibration': calib_snap
        })

    elif cmd == 'offset':
        try:
            deg = float(request.args['deg'])
            if not math.isfinite(deg):
                raise ValueError('deg must be finite')
            wrapped = round(((deg + 180.0) % 360.0) - 180.0, 2)
        except (KeyError, ValueError) as e:
            resp = jsonify({'status': 'error', 'message': f'Pass ?deg=<angle>: {e}'})
            resp.status_code = 400
            return add_cors_headers(resp)

        with _compass_calib_lock:
            _compass_calib['heading_offset'] = wrapped
            save_compass_calibration()
            calib_snap = dict(_compass_calib)

        _refresh_compass_after_calib(calib_snap)
        with state.lock:
            new_hdg = state.heading_deg
        resp = jsonify({
            'status': 'ok',
            'heading_offset': wrapped,
            'new_heading_deg': new_hdg,
            'calibration': calib_snap
        })

    elif cmd == 'invert':
        val_arg = request.args.get('val')
        with _compass_calib_lock:
            if val_arg is not None:
                inv = val_arg.strip().lower() in ('1', 'true', 'yes', 'on')
            else:
                inv = not bool(_compass_calib.get('invert', False))
            _compass_calib['invert'] = inv
            save_compass_calibration()
            calib_snap = dict(_compass_calib)

        _refresh_compass_after_calib(calib_snap)
        with state.lock:
            new_hdg = state.heading_deg
        logger.info(f"Compass CW/CCW direction invert set to {inv}")
        resp = jsonify({
            'status': 'ok',
            'invert': inv,
            'new_heading_deg': new_hdg,
            'calibration': calib_snap
        })

    elif cmd == 'declination':
        try:
            raw_dec = float(request.args['deg'])
            if not math.isfinite(raw_dec):
                raise ValueError('deg must be finite')
            dec = round(raw_dec, 2)
        except (KeyError, ValueError) as e:
            resp = jsonify({'status': 'error', 'message': f'Pass ?deg=<declination>: {e}'})
            resp.status_code = 400
            return add_cors_headers(resp)

        with _compass_calib_lock:
            _compass_calib['declination'] = dec
            save_compass_calibration()
            calib_snap = dict(_compass_calib)

        _refresh_compass_after_calib(calib_snap)
        with state.lock:
            new_hdg = state.heading_deg
        resp = jsonify({
            'status': 'ok',
            'declination': dec,
            'new_heading_deg': new_hdg,
            'calibration': calib_snap
        })

    elif cmd == 'reset':
        with _compass_calib_lock:
            _calib_routine['active']         = False
            _compass_calib['offset_x']       = 0.0
            _compass_calib['offset_y']       = 0.0
            _compass_calib['offset_z']       = 0.0
            _compass_calib['scale_x']        = 1.0
            _compass_calib['scale_y']        = 1.0
            _compass_calib['heading_offset'] = 0.0
            _compass_calib['invert']         = True
            save_compass_calibration()
            calib_snap = dict(_compass_calib)

        _refresh_compass_after_calib(calib_snap)
        resp = jsonify({
            'status': 'ok',
            'message': 'Compass calibration reset to neutral offsets.',
            'calibration': calib_snap
        })

    else:  # status
        with _compass_calib_lock:
            active    = _calib_routine['active']
            samples   = _calib_routine['samples']
            duration  = round(time.time() - _calib_routine['start_time'], 1) if active else 0.0
            min_xyz   = {'x': _calib_routine['min_x'], 'y': _calib_routine['min_y'], 'z': _calib_routine['min_z']}
            max_xyz   = {'x': _calib_routine['max_x'], 'y': _calib_routine['max_y'], 'z': _calib_routine['max_z']}
            calib_snap = dict(_compass_calib)
        with state.lock:
            hdg_now  = state.heading_deg
            card_now = state.heading_cardinal
        resp = jsonify({
            'active': active,
            'samples': samples,
            'elapsed_s': duration,
            'heading_deg': hdg_now,
            'heading_cardinal': card_now,
            'min': min_xyz,
            'max': max_xyz,
            'current_calibration': calib_snap
        })

    return add_cors_headers(resp)


@app.route('/record/start', methods=['GET'])
def api_record_start():
    """Start path recording. Pass ?clear=1 to wipe existing points first."""
    clear = request.args.get('clear', '0') == '1'
    state.start_recording(clear=clear)
    with state.lock:
        fix = state.is_fix_valid()
        pts = len(state.path_points)
    resp = jsonify({'status': 'ok', 'recording': True, 'fix': fix, 'path_points': pts})
    return add_cors_headers(resp)


@app.route('/record/stop', methods=['GET'])
def api_record_stop():
    """Stop path recording and persist to disk."""
    state.stop_recording()
    with state.lock:
        fix = state.is_fix_valid()
        pts = len(state.path_points)
    resp = jsonify({'status': 'ok', 'recording': False, 'fix': fix, 'path_points': pts})
    return add_cors_headers(resp)


@app.route('/path', methods=['GET'])
def api_path():
    """Return all recorded path points."""
    with state.lock:
        data = {'points': list(state.path_points)}
    resp = jsonify(data)
    return add_cors_headers(resp)


@app.route('/path/clear', methods=['GET'])
def api_path_clear():
    """Erase the recorded path and persist the empty list."""
    state.clear_path()
    resp = jsonify({'status': 'ok', 'cleared': True})
    return add_cors_headers(resp)


# ---------------------------------------------------------------------------
# API Routes — NEW: Smooth GPS endpoint
# ---------------------------------------------------------------------------
@app.route('/gps/smooth', methods=['GET'])
def api_gps_smooth():
    """
    Extended GPS payload including EKF-smoothed coordinates and fused heading.
    Suitable for autopilot consumers that need low-noise position data.
    """
    with state.lock:
        is_valid_fix = state.is_fix_valid()
        with _wp_lock:
            wq = len(_waypoints)
        data = {
            'device':            'gps_server',
            'fix':               is_valid_fix,
            'lat':               state.lat if is_valid_fix else 0.0,
            'lon':               state.lon if is_valid_fix else 0.0,
            'smooth_lat':        state.smooth_lat if is_valid_fix else 0.0,
            'smooth_lon':        state.smooth_lon if is_valid_fix else 0.0,
            'fused_heading_deg': state.fused_heading_deg,
            'speed_kmph':        state.speed_kmph,
            'sats':              state.sats,
            'hdop':              state.hdop,
            'age_ms':            state.get_fix_age_ms(),
            'compass_ok':        state.compass_ok,
            'heading_deg':       state.heading_deg,
            'heading_cardinal':  state.heading_cardinal,
            'gps_course_deg':    state.gps_course_deg,
            'waypoints_queued':  wq,
            'ip':                get_ip(),
            'accuracy_est_m':    state.accuracy_est_m,
            'fixes_accepted':    state.fixes_accepted,
            'fixes_rejected':    state.fixes_rejected,
        }
    resp = jsonify(data)
    return add_cors_headers(resp)


# ---------------------------------------------------------------------------
# API Routes — NEW: GPS Quality Diagnostics
# ---------------------------------------------------------------------------
@app.route('/gps/quality', methods=['GET'])
def api_gps_quality():
    """Real-time GPS quality diagnostics."""
    with state.lock:
        hdop   = state.hdop
        sats   = state.sats
        fix    = state.is_fix_valid()
        acc    = state.accuracy_est_m
        accept = state.fixes_accepted
        reject = state.fixes_rejected
    total   = accept + reject
    rej_pct = round(reject / total * 100, 1) if total > 0 else 0.0
    if not fix:            quality = 'no_fix'
    elif hdop <= 1.0 and sats >= 8: quality = 'excellent'
    elif hdop <= 1.5 and sats >= 6: quality = 'good'
    elif hdop <= 2.5 and sats >= 5: quality = 'marginal'
    else:                  quality = 'poor'
    data = {
        'fix_quality':    quality,
        'accuracy_est_m': acc,
        'hdop':           hdop,
        'sats':           sats,
        'fixes_accepted': accept,
        'fixes_rejected': reject,
        'rejection_rate': rej_pct,
        'record_avg_n':   RECORD_AVG_N,
        'hdop_max':       HDOP_MAX,
        'sats_min':       SATS_MIN,
        'outlier_max_m':  OUTLIER_MAX_M,
    }
    resp = jsonify(data)
    return add_cors_headers(resp)


# ---------------------------------------------------------------------------
# API Routes — NEW: Waypoints
# ---------------------------------------------------------------------------
@app.route('/waypoints', methods=['POST'])
def api_waypoints_set():
    """
    Replace the waypoint queue.

    Body: JSON array of {'lat', 'lon'} objects, or {'points': [...]} / {'waypoints': [...]}.
    Returns: {status: 'ok', count: N}
    """
    body = request.get_json(force=True, silent=True)
    if isinstance(body, dict):
        raw_wps = body.get('points') if isinstance(body.get('points'), list) else body.get('waypoints')
    elif isinstance(body, list):
        raw_wps = body
    else:
        raw_wps = None

    if not isinstance(raw_wps, list):
        resp = jsonify({'status': 'error', 'message': 'Expected JSON array or {"points": [...]}'})
        resp.status_code = 400
        return add_cors_headers(resp)

    wps = []
    for item in raw_wps:
        try:
            lat = float(item['lat'])
            lon = float(item['lon'])
            if not (math.isfinite(lat) and math.isfinite(lon)):
                raise ValueError('non-finite coordinate')
            wps.append({'lat': lat, 'lon': lon})
        except (KeyError, TypeError, ValueError):
            resp = jsonify({'status': 'error', 'message': 'Each waypoint must have finite numeric lat and lon'})
            resp.status_code = 400
            return add_cors_headers(resp)

    with _wp_lock:
        _waypoints.clear()
        _waypoints.extend(wps)

    resp = jsonify({'status': 'ok', 'count': len(_waypoints)})
    return add_cors_headers(resp)


@app.route('/waypoints/next', methods=['GET'])
def api_waypoints_next():
    """
    Peek at the first waypoint without removing it.

    Returns {lat, lon, remaining} or {lat: null, lon: null, remaining: 0}.
    """
    with _wp_lock:
        if _waypoints:
            wp   = _waypoints[0]
            data = {'lat': wp['lat'], 'lon': wp['lon'], 'remaining': len(_waypoints)}
        else:
            data = {'lat': None, 'lon': None, 'remaining': 0}
    resp = jsonify(data)
    return add_cors_headers(resp)


@app.route('/waypoints/done', methods=['GET'])
def api_waypoints_done():
    """
    Mark the current (first) waypoint as reached and remove it from the queue.

    Returns {status: 'ok', remaining: N}.
    """
    with _wp_lock:
        if _waypoints:
            _waypoints.pop(0)
        remaining = len(_waypoints)
    resp = jsonify({'status': 'ok', 'remaining': remaining})
    return add_cors_headers(resp)


@app.route('/waypoints/clear', methods=['GET'])
def api_waypoints_clear():
    """Discard all queued waypoints. Returns {status: 'ok'}."""
    with _wp_lock:
        _waypoints.clear()
    resp = jsonify({'status': 'ok'})
    return add_cors_headers(resp)


# ---------------------------------------------------------------------------
# API Routes — NEW: Geofence
# ---------------------------------------------------------------------------
@app.route('/geofence/set', methods=['GET'])
def api_geofence_set():
    """
    Define and activate a circular geofence.

    Query params: lat (float), lon (float), radius (float, metres, default 50).
    Returns {status: 'ok'}.
    """
    try:
        lat    = float(request.args['lat'])
        lon    = float(request.args['lon'])
        radius = float(request.args.get('radius', 50.0))
        if not (math.isfinite(lat) and math.isfinite(lon) and math.isfinite(radius) and radius > 0):
            raise ValueError('coordinates must be finite and radius > 0')
    except (KeyError, ValueError) as e:
        resp = jsonify({'status': 'error', 'message': f'Invalid params: {e}'})
        resp.status_code = 400
        return add_cors_headers(resp)

    with _gf_lock:
        _geofence['active'] = True
        _geofence['lat']    = lat
        _geofence['lon']    = lon
        _geofence['radius'] = radius

    logger.info(f"Geofence set: centre=({lat}, {lon}), radius={radius} m")
    resp = jsonify({'status': 'ok'})
    return add_cors_headers(resp)


@app.route('/geofence/off', methods=['GET', 'POST'])
def api_geofence_off():
    """Disarm the circular geofence."""
    with _gf_lock:
        _geofence['active'] = False
    logger.info("Geofence disarmed.")
    resp = jsonify({'status': 'ok', 'active': False})
    return add_cors_headers(resp)


@app.route('/geofence/status', methods=['GET'])
def api_geofence_status():
    """
    Query geofence state.

    Returns: {active, inside, distance_m, center_lat, center_lon, radius_m}
    """
    with _gf_lock:
        active = _geofence['active']
        gf_lat = _geofence['lat']
        gf_lon = _geofence['lon']
        radius = _geofence['radius']

    with state.lock:
        fix_valid = state.is_fix_valid()
        slat = state.smooth_lat if (state.smooth_lat != 0.0 or state.smooth_lon != 0.0) else state.lat
        slon = state.smooth_lon if (state.smooth_lat != 0.0 or state.smooth_lon != 0.0) else state.lon

    if active and fix_valid and (slat != 0.0 or slon != 0.0):
        dist   = _haversine(slat, slon, gf_lat, gf_lon)
        inside = dist <= radius
    else:
        dist   = 0.0
        inside = True if active else False

    data = {
        'active':     active,
        'inside':     inside,
        'distance_m': round(dist, 2),
        'center_lat': gf_lat,
        'center_lon': gf_lon,
        'radius_m':   radius,
    }
    resp = jsonify(data)
    return add_cors_headers(resp)


# ---------------------------------------------------------------------------
# API Routes — NEW: GPX Export
# ---------------------------------------------------------------------------
@app.route('/export/gpx', methods=['GET'])
def api_export_gpx():
    """
    Export the recorded path as a GPX 1.1 file.

    Returns a downloadable 'swamn_track.gpx' with all path_points as
    <trkpt> elements inside a single track segment.
    """
    with state.lock:
        points = list(state.path_points)  # snapshot — do not hold lock during XML build

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<gpx version="1.1" creator="SWAMN GPS Server"',
        '     xmlns="http://www.topografix.com/GPX/1/1"',
        '     xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"',
        '     xsi:schemaLocation="http://www.topografix.com/GPX/1/1'
        ' http://www.topografix.com/GPX/1/1/gpx.xsd">',
        '  <trk>',
        '    <name>SWAMN Track</name>',
        '    <trkseg>',
    ]

    for pt in points:
        lat_str  = f"{pt.get('lat', 0.0):.8f}"
        lon_str  = f"{pt.get('lon', 0.0):.8f}"
        ms       = pt.get('ms', 0)
        iso_time = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(ms / 1000.0))
        lines.append(
            f'      <trkpt lat="{lat_str}" lon="{lon_str}">'
            f'<time>{iso_time}</time></trkpt>'
        )

    lines += [
        '    </trkseg>',
        '  </trk>',
        '</gpx>',
    ]

    gpx_body = '\n'.join(lines)
    response  = make_response(gpx_body)
    response.headers['Content-Type']        = 'application/gpx+xml'
    response.headers['Content-Disposition'] = 'attachment; filename="swamn_track.gpx"'
    return add_cors_headers(response)


# ---------------------------------------------------------------------------
# API Routes — NEW: Hardware & GPS Configuration Diagnostics
# ---------------------------------------------------------------------------
@app.route('/gps/config', methods=['GET'])
def api_gps_config():
    """Return active GPS hardware port, baud rate, and compass calibration status."""
    with _compass_calib_lock:
        calib = dict(_compass_calib)
        active_calib = _calib_routine['active']
    with state.lock:
        port = getattr(state, 'active_port', GPS_DEFAULT_PORT)
        baud = getattr(state, 'active_baud', GPS_BAUD)
    is_cal = (
        calib.get('offset_x', 0) != 0
        or calib.get('offset_y', 0) != 0
        or calib.get('heading_offset', 0) != 0
        or bool(calib.get('invert', False))
    )
    data = {
        'module':             'HGLRC M100 PRO (u-blox 10th Gen M10 + QMC5883L)',
        'port':               port,
        'baud':               baud,
        'i2c_bus':            COMPASS_I2C_BUS,
        'compass_addr':       hex(COMPASS_ADDR),
        'compass_calibrated': is_cal,
        'calibrating':        active_calib,
        'calibration':        calib,
        'sbas_gagan':         True,
        'rate_hz':            5
    }
    resp = jsonify(data)
    return add_cors_headers(resp)


# ---------------------------------------------------------------------------
# Main Execution
# ---------------------------------------------------------------------------
if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="Raspberry Pi GPS & Compass Server (HGLRC M100 PRO)")
    parser.add_argument('--port',             type=int, default=5003,             help="HTTP server port")
    parser.add_argument('--serial-port',      type=str, default=GPS_DEFAULT_PORT, help="GPS serial port (/dev/serial0, /dev/ttyAMA0)")
    parser.add_argument('--baud',             type=int, default=GPS_BAUD,         help="GPS baud rate (115200 default for M100 PRO)")
    parser.add_argument('--mock',             action='store_true',                help="Force mock mode for GPS and compass")
    parser.add_argument('--assistnow-token',  type=str, default='',              help="u-blox AssistNow token for AGPS (optional, free at u-blox.com)")
    args = parser.parse_args()

    logger.info(f"Starting SWAMN GPS Server on port {args.port} (HGLRC M100 PRO / u-blox M10)")
    if args.mock:
        logger.info("Mock mode forced via command line.")
    if not _SHARED:
        logger.warning("pi_shared not found — using fallback haversine; EKF smoothing disabled.")

    # 1. Load persistent compass calibration from disk
    load_compass_calibration()

    active_port = args.serial_port
    active_baud = args.baud

    # 2. Hardware port & baud rate detection
    if not args.mock and serial is not None:
        active_port, active_baud = detect_gps_port_and_baud(args.serial_port, args.baud)

    state.active_port = active_port
    state.active_baud = active_baud

    # 3. AGPS injection (inject time + last known fix before GPS read thread opens port)
    if _AGPS and not args.mock:
        logger.info("AGPS: Injecting time + cached position into GPS module...")
        inject_agps(
            serial_port     = active_port,
            baud            = active_baud,
            assistnow_token = args.assistnow_token,
        )
        time.sleep(0.5)

    # 4. Start hardware & monitor threads
    threading.Thread(target=compass_thread_func,     args=(args.mock,),                          daemon=True, name='compass').start()
    threading.Thread(target=gps_thread_func,         args=(active_port, active_baud, args.mock), daemon=True, name='gps').start()
    threading.Thread(target=geofence_monitor_thread,                                             daemon=True, name='geofence').start()

    # 5. Run Flask server
    app.run(host='0.0.0.0', port=args.port, threaded=True)
