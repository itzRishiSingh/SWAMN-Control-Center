"""
pi_shared.py — SWAMN Shared Library
=====================================
Shared utility module used by all four SWAMN Flask servers running on the
Raspberry Pi 5. Provides:

  - Kalman2D       : 2-D Extended Kalman Filter for GPS lat/lon smoothing
  - PID            : Full PID controller with anti-windup and derivative on error
  - SlewLimiter    : Rate-of-change limiter for smooth actuator commands
  - TelemetryLogger: SQLite-backed thread-safe command/telemetry logger
  - get_local_ip   : Detect the Pi LAN IP address
  - haversine      : Great-circle distance between two GPS points (metres)
  - bearing        : True bearing between two GPS points (degrees, 0-360)
  - signed_angle_error : Shortest signed angular difference (-180 to +180)

No third-party dependencies — only Python standard library.
"""

import math
import time
import threading
import sqlite3
import socket
import csv
import io


# ---------------------------------------------------------------------------
# Kalman2D — 2-D position Extended Kalman Filter
# ---------------------------------------------------------------------------

class Kalman2D:
    """
    A 2-D position EKF that smooths noisy GPS (lat, lon) readings.

    State vector  x = [lat, lon, v_lat, v_lon]  (4 x 1)
    Motion model  : constant-velocity (linear), so F depends on dt.
    Measurement   : direct lat/lon observation, H selects rows 0 and 1.

    All matrix operations are implemented as local pure-Python helpers so
    that this module has zero NumPy dependency.
    """

    # ------------------------------------------------------------------
    # Pure-Python matrix helpers (all operate on list-of-lists)
    # ------------------------------------------------------------------

    @staticmethod
    def _zeros(r, c):
        """Return an r x c zero matrix."""
        return [[0.0] * c for _ in range(r)]

    @staticmethod
    def _eye(n):
        """Return an n x n identity matrix."""
        m = [[0.0] * n for _ in range(n)]
        for i in range(n):
            m[i][i] = 1.0
        return m

    @staticmethod
    def _add(A, B):
        """Element-wise addition of two same-shape matrices."""
        rows = len(A)
        cols = len(A[0])
        return [[A[i][j] + B[i][j] for j in range(cols)] for i in range(rows)]

    @staticmethod
    def _sub(A, B):
        """Element-wise subtraction A - B for same-shape matrices."""
        rows = len(A)
        cols = len(A[0])
        return [[A[i][j] - B[i][j] for j in range(cols)] for i in range(rows)]

    @staticmethod
    def _mul(A, B):
        """Matrix multiplication A @ B."""
        rA, cA = len(A), len(A[0])
        rB, cB = len(B), len(B[0])
        if cA != rB:
            raise ValueError(f"Shape mismatch: ({rA},{cA}) @ ({rB},{cB})")
        C = [[0.0] * cB for _ in range(rA)]
        for i in range(rA):
            for k in range(cA):
                if A[i][k] == 0.0:
                    continue
                for j in range(cB):
                    C[i][j] += A[i][k] * B[k][j]
        return C

    @staticmethod
    def _T(A):
        """Transpose of matrix A."""
        rows, cols = len(A), len(A[0])
        return [[A[r][c] for r in range(rows)] for c in range(cols)]

    @staticmethod
    def _inv2(M):
        """Inverse of a 2 x 2 matrix."""
        a, b = M[0][0], M[0][1]
        c, d = M[1][0], M[1][1]
        det = a * d - b * c
        if abs(det) < 1e-18:
            raise ValueError("Singular 2x2 matrix — cannot invert.")
        inv_det = 1.0 / det
        return [
            [ d * inv_det, -b * inv_det],
            [-c * inv_det,  a * inv_det],
        ]

    @staticmethod
    def _scale(A, s):
        """Multiply every element of matrix A by scalar s."""
        return [[A[i][j] * s for j in range(len(A[0]))] for i in range(len(A))]

    # ------------------------------------------------------------------
    # EKF implementation
    # ------------------------------------------------------------------

    def __init__(self, process_noise: float = 1e-4, measurement_noise: float = 5.0):
        """
        Initialise the filter.

        Args:
            process_noise    : Q diagonal scale — models motion model uncertainty.
                               Lower -> smoother but slower to react to real movement.
            measurement_noise: R diagonal scale — models GPS measurement noise (metres^2
                               expressed in degree^2 equivalent via rough scale factor).
        """
        # State vector [lat, lon, v_lat, v_lon] as a 4x1 column matrix.
        self._x: list = [[0.0], [0.0], [0.0], [0.0]]

        # Covariance matrix P (4x4), start with large uncertainty.
        self._P: list = self._scale(self._eye(4), 1.0)

        # Process-noise covariance Q (4x4 diagonal).
        self._Q: list = self._scale(self._eye(4), process_noise)

        # Measurement-noise covariance R (2x2 diagonal).
        self._R: list = [
            [measurement_noise, 0.0],
            [0.0, measurement_noise],
        ]

        # Observation matrix H (2x4): directly measures lat and lon.
        self._H: list = [
            [1.0, 0.0, 0.0, 0.0],
            [0.0, 1.0, 0.0, 0.0],
        ]

        self._initialised: bool = False

    def update(self, lat: float, lon: float, dt: float) -> tuple:
        """
        Run one predict + update cycle.

        On the very first call the state is seeded from the GPS fix directly,
        which avoids a large initial transient.

        Args:
            lat : GPS latitude  (decimal degrees)
            lon : GPS longitude (decimal degrees)
            dt  : Elapsed time since last call (seconds). Clamped to [0.001, 10.0].

        Returns:
            (smoothed_lat, smoothed_lon) as floats.
        """
        dt = max(0.001, min(dt, 10.0))

        # Seed state on first call.
        if not self._initialised:
            self._x[0][0] = lat
            self._x[1][0] = lon
            self._x[2][0] = 0.0   # v_lat
            self._x[3][0] = 0.0   # v_lon
            self._initialised = True
            return lat, lon

        # ------ PREDICT step ------
        # State transition matrix F for constant-velocity model.
        #   lat_k   = lat   + v_lat * dt
        #   lon_k   = lon   + v_lon * dt
        #   v_lat_k = v_lat
        #   v_lon_k = v_lon
        F = [
            [1.0, 0.0,  dt, 0.0],
            [0.0, 1.0, 0.0,  dt],
            [0.0, 0.0, 1.0, 0.0],
            [0.0, 0.0, 0.0, 1.0],
        ]

        # Predicted state.
        x_pred = self._mul(F, self._x)

        # Predicted covariance: P_pred = F @ P @ F^T + Q
        FT = self._T(F)
        P_pred = self._add(self._mul(self._mul(F, self._P), FT), self._Q)

        # ------ UPDATE step ------
        # Innovation (measurement residual): y = z - H @ x_pred
        z = [[lat], [lon]]
        H = self._H
        HT = self._T(H)

        Hx = self._mul(H, x_pred)            # 2x1
        y  = self._sub(z, Hx)                # 2x1

        # Innovation covariance: S = H @ P_pred @ H^T + R
        S = self._add(self._mul(self._mul(H, P_pred), HT), self._R)  # 2x2

        # Kalman gain: K = P_pred @ H^T @ S^-1            (4x2)
        S_inv = self._inv2(S)
        K = self._mul(self._mul(P_pred, HT), S_inv)                  # 4x2

        # Updated state: x = x_pred + K @ y
        self._x = self._add(x_pred, self._mul(K, y))

        # Updated covariance: P = (I - K @ H) @ P_pred
        I4   = self._eye(4)
        KH   = self._mul(K, H)               # 4x4
        I_KH = self._sub(I4, KH)
        self._P = self._mul(I_KH, P_pred)

        return self._x[0][0], self._x[1][0]


# ---------------------------------------------------------------------------
# PID — Full PID controller
# ---------------------------------------------------------------------------

class PID:
    """
    Standard PID controller with:
      - Derivative action on the error signal (not the measurement).
      - Integral anti-windup via clamping the accumulated integral.
      - Symmetric output clamping.

    Usage example::

        pid = PID(kp=1.2, ki=0.05, kd=0.3)
        output = pid.compute(error=setpoint - feedback, dt=loop_dt)
    """

    def __init__(
        self,
        kp: float,
        ki: float,
        kd: float,
        output_limit: float = 100.0,
        integral_limit: float = 500.0,
    ):
        """
        Args:
            kp             : Proportional gain.
            ki             : Integral gain.
            kd             : Derivative gain.
            output_limit   : Symmetric output clamp (+-output_limit).
            integral_limit : Symmetric clamp on the raw integral accumulator,
                             preventing runaway wind-up.
        """
        self.kp = kp
        self.ki = ki
        self.kd = kd
        self.output_limit  = abs(output_limit)
        self.integral_limit = abs(integral_limit)

        self._integral:   float = 0.0
        self._last_error: float = 0.0
        self._first_call: bool  = True

    def compute(self, error: float, dt: float) -> float:
        """
        Compute the PID output for the given error and time delta.

        Args:
            error : Current error (setpoint - process_variable).
            dt    : Time elapsed since last call (seconds). Clamped to 1 ms min.

        Returns:
            Controller output, clamped to +-output_limit.
        """
        dt = max(dt, 1e-3)

        # Proportional term.
        p_term = self.kp * error

        # Integral term with anti-windup clamping.
        self._integral += error * dt
        self._integral  = max(
            -self.integral_limit,
            min(self.integral_limit, self._integral),
        )
        i_term = self.ki * self._integral

        # Derivative term — skip on first call to avoid derivative kick.
        if self._first_call:
            d_term = 0.0
            self._first_call = False
        else:
            d_term = self.kd * (error - self._last_error) / dt

        self._last_error = error

        raw = p_term + i_term + d_term
        return max(-self.output_limit, min(self.output_limit, raw))

    def reset(self):
        """
        Reset the controller state.
        Call this whenever the control loop is re-armed or the setpoint changes
        discontinuously to avoid integral wind-up and derivative spikes.
        """
        self._integral   = 0.0
        self._last_error = 0.0
        self._first_call = True


# ---------------------------------------------------------------------------
# SlewLimiter — Rate-of-change limiter
# ---------------------------------------------------------------------------

class SlewLimiter:
    """
    Limits the rate at which a value can change.

    Useful for preventing abrupt thruster commands that could mechanically
    stress the motors or cause the hull to pitch suddenly.

    Example::

        slew = SlewLimiter(rate_per_sec=150.0)
        cmd  = slew.update(target=100.0, dt=0.05)   # moves toward 100 at <=150/s
    """

    def __init__(self, rate_per_sec: float = 200.0):
        """
        Args:
            rate_per_sec : Maximum change in output units per second.
        """
        self.rate_per_sec          = abs(rate_per_sec)
        self._current: float | None = None

    def update(self, target: float, dt: float) -> float:
        """
        Move the internal value toward *target* by at most rate_per_sec * dt.

        Args:
            target : Desired value.
            dt     : Time elapsed since last call (seconds). Clamped to 1 ms min.

        Returns:
            New (rate-limited) value.
        """
        dt = max(dt, 1e-3)

        # Seed on first call so there is no initial step discontinuity.
        if self._current is None:
            self._current = target
            return self._current

        max_step = self.rate_per_sec * dt
        delta    = target - self._current
        delta    = max(-max_step, min(max_step, delta))
        self._current += delta
        return self._current

    def reset(self, value: float = 0.0):
        """
        Reset the limiter's internal state to *value*.

        Args:
            value : Value to seed the limiter with (default 0.0).
        """
        self._current = value


# ---------------------------------------------------------------------------
# TelemetryLogger — SQLite-backed command logger
# ---------------------------------------------------------------------------

class TelemetryLogger:
    """
    Thread-safe SQLite-backed logger for motor commands and telemetry events.

    Schema::

        commands(
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            ts          REAL,    -- Unix timestamp (seconds)
            source      TEXT,    -- Who issued the command (e.g. manual, autopilot)
            left_speed  REAL,    -- Left thruster speed  (-100 to +100)
            right_speed REAL,    -- Right thruster speed (-100 to +100)
            note        TEXT     -- Optional free-form annotation
        )

    All public methods are safe to call from multiple threads simultaneously.
    """

    _DDL = """
        CREATE TABLE IF NOT EXISTS commands (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            ts          REAL    NOT NULL,
            source      TEXT    NOT NULL,
            left_speed  REAL    NOT NULL,
            right_speed REAL    NOT NULL,
            note        TEXT    NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_commands_ts ON commands(ts);
    """

    def __init__(self, db_path: str):
        """
        Open (or create) the SQLite database at *db_path*.

        A single connection is cached for the lifetime of this object.
        This is essential for ':memory:' databases (where each new
        sqlite3.connect() call creates a separate, empty in-memory DB)
        and is also more efficient for file-backed databases.

        Args:
            db_path : Filesystem path to the .db file.
                      Use ':memory:' for an in-process ephemeral store.
        """
        self._db_path = db_path
        self._lock    = threading.Lock()

        # Open one persistent connection. check_same_thread=False is safe
        # because every public method serialises access via self._lock.
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row

        # Initialise schema.
        self._conn.executescript(self._DDL)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        """Return the cached shared connection."""
        return self._conn

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def log(
        self,
        source: str,
        left:   float,
        right:  float,
        note:   str = "",
    ) -> None:
        """
        Insert one telemetry row with the current wall-clock timestamp.

        Args:
            source : Identifier for the command origin (e.g. manual, wp_nav).
            left   : Left thruster speed.
            right  : Right thruster speed.
            note   : Optional free-form string for extra context.
        """
        ts = time.time()
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    "INSERT INTO commands (ts, source, left_speed, right_speed, note) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (ts, source, float(left), float(right), note),
                )
                conn.commit()

    def recent(self, n: int = 100) -> list:
        """
        Return the most recent *n* rows as a list of dicts, newest-first.

        Args:
            n : Maximum number of rows to return.

        Returns:
            List of dicts with keys: id, ts, source, left_speed, right_speed, note.
        """
        with self._lock:
            with self._connect() as conn:
                cursor = conn.execute(
                    "SELECT id, ts, source, left_speed, right_speed, note "
                    "FROM commands ORDER BY ts DESC LIMIT ?",
                    (n,),
                )
                return [dict(row) for row in cursor.fetchall()]

    def export_csv(self) -> str:
        """
        Dump the entire commands table as a CSV string (oldest-first).

        Returns:
            UTF-8 CSV text including header row.
        """
        with self._lock:
            with self._connect() as conn:
                cursor = conn.execute(
                    "SELECT id, ts, source, left_speed, right_speed, note "
                    "FROM commands ORDER BY ts ASC"
                )
                rows = cursor.fetchall()

        buf    = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["id", "ts", "source", "left_speed", "right_speed", "note"])
        for row in rows:
            writer.writerow([
                row["id"], row["ts"], row["source"],
                row["left_speed"], row["right_speed"], row["note"],
            ])
        return buf.getvalue()


# ---------------------------------------------------------------------------
# Networking helpers
# ---------------------------------------------------------------------------

def get_local_ip() -> str:
    """
    Determine the Pi's primary LAN IPv4 address.

    Uses a UDP connect trick: opening a UDP socket to an external address
    (8.8.8.8:80) forces the OS to select the appropriate outbound interface
    without sending any packets. We then read the local socket name.

    Returns:
        LAN IP address string, or '127.0.0.1' if the probe fails.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


# ---------------------------------------------------------------------------
# Geospatial helpers
# ---------------------------------------------------------------------------

_EARTH_RADIUS_M = 6_371_000.0   # Mean radius of the Earth in metres


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """
    Calculate the great-circle distance between two GPS coordinates.

    Uses the Haversine formula, which is accurate for short and medium
    distances on a spherical Earth model.

    Args:
        lat1, lon1 : Origin point (decimal degrees).
        lat2, lon2 : Destination point (decimal degrees).

    Returns:
        Distance in metres (float).
    """
    rlat1 = math.radians(lat1)
    rlat2 = math.radians(lat2)
    dlat  = math.radians(lat2 - lat1)
    dlon  = math.radians(lon2 - lon1)

    a = (
        math.sin(dlat / 2.0) ** 2
        + math.cos(rlat1) * math.cos(rlat2) * math.sin(dlon / 2.0) ** 2
    )
    a = max(0.0, min(1.0, a))
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return _EARTH_RADIUS_M * c


def bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """
    Compute the initial true bearing from point 1 to point 2.

    Args:
        lat1, lon1 : Origin point (decimal degrees).
        lat2, lon2 : Destination point (decimal degrees).

    Returns:
        Bearing in degrees, normalised to [0, 360).
    """
    rlat1 = math.radians(lat1)
    rlat2 = math.radians(lat2)
    dlon  = math.radians(lon2 - lon1)

    x = math.sin(dlon) * math.cos(rlat2)
    y = (
        math.cos(rlat1) * math.sin(rlat2)
        - math.sin(rlat1) * math.cos(rlat2) * math.cos(dlon)
    )
    brng = math.degrees(math.atan2(x, y))
    return brng % 360.0


def signed_angle_error(target: float, current: float) -> float:
    """
    Compute the shortest signed angular difference from *current* to *target*.

    The result is wrapped to the interval (-180, +180].  A positive value
    means the boat should turn right (clockwise); negative means turn left.

    Args:
        target  : Desired heading (degrees).
        current : Current heading (degrees).

    Returns:
        Signed error in degrees, in the range (-180, +180].
    """
    diff = (target - current) % 360.0
    if diff > 180.0:
        diff -= 360.0
    return diff
