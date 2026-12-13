"""
camera_server.py  -  SWAMN Raspberry Pi 5 USB Webcam HTTP Server
=================================================================
Serves JPEG snapshots, an MJPEG live stream, optional YOLOv8
object-detection results, and motion-detection metadata over HTTP.

Endpoints
---------
GET /            - HTML help page
GET /capture     - Single JPEG snapshot (image/jpeg)
GET /stream      - MJPEG live stream
GET /detect      - YOLOv8 detection JSON (requires: pip install ultralytics)
GET /save        - Save latest frame to disk, return path JSON
GET /config      - Query/update fps and JPEG quality
GET /status      - Full status JSON
GET /ping        - Alias for /status

CLI Arguments
-------------
--port          HTTP port              (default: 5004)
--resolution    Camera resolution      (default: 1280x720)
--device        OpenCV device index    (default: 0)
--mock          Force mock/PIL mode
"""

import argparse
import io
import os
import time
import socket
import logging
import threading
from datetime import datetime

from flask import Flask, send_file, jsonify, Response, request
from flask_cors import CORS

# ---------------------------------------------------------------------------
# Optional dependency: OpenCV
# ---------------------------------------------------------------------------
try:
    import cv2
    CV2_AVAILABLE = True
except ImportError:
    CV2_AVAILABLE = False

# Optional dependency: Picamera2 (for Pi 5 CSI ribbon Camera Module)
try:
    from picamera2 import Picamera2
    PICAMERA2_AVAILABLE = True
except ImportError:
    PICAMERA2_AVAILABLE = False

# Optional dependency: Pillow (used by mock mode)
try:
    from PIL import Image, ImageDraw, ImageFont
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False

# Optional dependency: Ultralytics YOLOv8
try:
    from ultralytics import YOLO as _YOLO
    _YOLO_AVAILABLE = True
except ImportError:
    _YOLO_AVAILABLE = False
    _YOLO = None

# ---------------------------------------------------------------------------
# Flask app setup
# ---------------------------------------------------------------------------
app = Flask(__name__)
CORS(app)  # Enable CORS for all routes at the extension level
logging.getLogger('werkzeug').setLevel(logging.ERROR)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)

# ---------------------------------------------------------------------------
# Global state - camera setup
# ---------------------------------------------------------------------------
START_TIME: float = time.time()
camera = None                         # cv2.VideoCapture instance
is_mock_mode: bool = False
camera_resolution: tuple = (1280, 720)

# ---------------------------------------------------------------------------
# Global state - background capture thread
# ---------------------------------------------------------------------------
_latest_frame = None      # Most-recent frame as JPEG bytes
_latest_raw = None        # Most-recent frame as numpy BGR array
_frame_lock = threading.RLock()      # Guards _latest_frame and _latest_raw

_frames_captured: int = 0            # Total frames encoded since startup
_motion_detected: bool = False       # True when motion score exceeds threshold
_motion_score: float = 0.0           # Motion score in 0-100 range
_prev_gray = None                    # Previous grayscale frame for diff

_stream_fps: int = 30                # Target capture/stream frame rate
_jpeg_quality: int = 85              # JPEG encode quality (1-100)

# ---------------------------------------------------------------------------
# Global state - YOLOv8 cache
# ---------------------------------------------------------------------------
_yolo_model = None                   # Loaded YOLO model (lazy-init)
_yolo_last_result = None
_yolo_last_time: float = 0.0


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

APP_DIR = os.path.dirname(os.path.abspath(__file__))


def _resolve_yolo_model() -> str:
    """Resolve YOLO detection weights from env override or local repo files."""
    env_model = os.environ.get('SWAMN_YOLO_MODEL', '').strip()
    if env_model:
        return env_model
    repo_root = os.path.dirname(APP_DIR)
    for base_dir in (APP_DIR, repo_root):
        for fname in ('yolov8n.pt', 'yolo26n.pt', 'yolo11n.pt'):
            candidate = os.path.join(base_dir, fname)
            if os.path.isfile(candidate):
                return candidate
    return 'yolov8n.pt'


def get_ip_address() -> str:
    """Attempt to get the primary local IP address of the device."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def generate_mock_image() -> bytes:
    """
    Generate a synthetic gray JPEG with a live timestamp overlay using Pillow.
    Falls back to a minimal hard-coded JPEG if Pillow is unavailable.
    """
    if not PIL_AVAILABLE:
        logging.warning("Pillow not available - returning static blank JPEG for mock mode.")
        return (
            b'\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00`\x00`\x00\x00'
            b'\xff\xdb\x00C\x00\x08\x06\x06\x07\x06\x05\x08\x07\x07\x07\t\t'
            b'\x08\n\x0c\x14\r\x0c\x0b\x0b\x0c\x19\x12\x13\x0f\x14\x1d\x1a'
            b'\xff\xc0\x00\x0b\x08\x00\x01\x00\x01\x01\x01\x11\x00\xff\xc4'
            b'\x00\x1f\x00\x00\x01\x05\x01\x01\x01\x01\x01\x01\x00\x00\x00'
            b'\x00\x00\x00\x00\x00\x01\x02\x03\x04\x05\x06\x07\x08\t\n\x0b'
            b'\xff\xda\x00\x08\x01\x01\x00\x00?\x00\xf5z(\xa2\x8a\xff\xd9'
        )

    img = Image.new('RGB', (640, 480), color=(50, 50, 60))
    draw = ImageDraw.Draw(img)

    timestamp_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    text = f"MOCK CAMERA\n{timestamp_str}"
    try:
        font = ImageFont.truetype("arial.ttf", 36)
    except IOError:
        font = ImageFont.load_default()

    draw.text((20, 200), text, fill=(220, 220, 220), font=font)

    buf = io.BytesIO()
    img.save(buf, format='JPEG', quality=_jpeg_quality)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Camera initialisation
# ---------------------------------------------------------------------------

_force_mock: bool = False
_active_resolution_str: str = '1280x720'
_active_device_id: int = 0
_last_cam_retry_t: float = 0.0

def setup_camera(resolution_str: str, force_mock: bool, device_id: int) -> None:
    """
    Initialise the USB webcam via OpenCV, or activate mock/PIL fallback.
    Parses the resolution string, attempts to open the device, pre-warms it
    with a dummy read, and records the driver-applied resolution.
    """
    global camera, is_mock_mode, camera_resolution
    global _force_mock, _active_resolution_str, _active_device_id
    _force_mock = force_mock
    _active_resolution_str = resolution_str
    _active_device_id = device_id

    # Parse resolution string (e.g. '1280x720')
    try:
        w, h = map(int, resolution_str.lower().split('x'))
        camera_resolution = (w, h)
    except ValueError:
        logging.warning(
            f"Invalid resolution '{resolution_str}', defaulting to 1280x720."
        )
        camera_resolution = (1280, 720)

    if force_mock or not CV2_AVAILABLE:
        logging.info("Starting in MOCK camera mode.")
        is_mock_mode = True
        return

    try:
        logging.info(f"Initialising USB Webcam on device {device_id}...")
        camera = cv2.VideoCapture(device_id)

        if not camera.isOpened():
            if PICAMERA2_AVAILABLE:
                logging.info("USB camera device not opened. Trying Picamera2 (CSI ribbon)...")
                try:
                    picam2 = Picamera2()
                    cfg = picam2.create_video_configuration(main={"size": camera_resolution, "format": "BGR888"})
                    picam2.configure(cfg)
                    picam2.start()
                    camera = picam2
                    is_mock_mode = False
                    logging.info(f"Picamera2 CSI camera started successfully at {camera_resolution[0]}x{camera_resolution[1]}.")
                    return
                except Exception as p_err:
                    logging.warning(f"Picamera2 init failed: {p_err}")
            raise RuntimeError(f"Cannot open webcam with ID {device_id}")

        # Request resolution; driver may clamp to nearest supported mode
        camera.set(cv2.CAP_PROP_FRAME_WIDTH, camera_resolution[0])
        camera.set(cv2.CAP_PROP_FRAME_HEIGHT, camera_resolution[1])

        # Pre-warm the sensor with a dummy read
        ret, _ = camera.read()
        if not ret:
            raise RuntimeError("Cannot read from webcam after open")

        is_mock_mode = False

        # Record the actual resolution applied by the driver
        actual_w = int(camera.get(cv2.CAP_PROP_FRAME_WIDTH))
        actual_h = int(camera.get(cv2.CAP_PROP_FRAME_HEIGHT))
        camera_resolution = (actual_w, actual_h)

        logging.info(
            f"Webcam started at {camera_resolution[0]}x{camera_resolution[1]}."
        )

    except Exception as e:
        logging.error(f"Failed to start webcam: {e}")
        logging.info("Falling back to MOCK camera mode.")
        is_mock_mode = True
        if camera is not None:
            camera.release()
        camera = None


# ---------------------------------------------------------------------------
# Background capture thread
# ---------------------------------------------------------------------------

def capture_thread_func() -> None:
    """
    Continuously read frames from the camera (or mock generator), run motion
    detection via frame differencing, encode to JPEG, and publish the result
    into the shared globals under _frame_lock.

    Runs as a daemon thread; exits automatically when the process exits.
    """
    global _latest_frame, _latest_raw, _frames_captured
    global _motion_detected, _motion_score, _prev_gray
    global _last_cam_retry_t

    while True:
        # ---- Mock mode: periodic auto-detect if real camera gets plugged in ----
        if is_mock_mode or camera is None:
            now = time.time()
            if not _force_mock and (now - _last_cam_retry_t > 4.0):
                _last_cam_retry_t = now
                setup_camera(_active_resolution_str, False, _active_device_id)
                if not is_mock_mode and camera is not None:
                    logging.info("Hardware camera detected! Live streaming activated.")
                    continue

            mock_jpeg = generate_mock_image()
            with _frame_lock:
                _latest_frame = mock_jpeg
                # _latest_raw stays None in mock mode (no numpy array)
            time.sleep(1.0 / _stream_fps)
            continue

        # ---- Live camera capture ----
        if PICAMERA2_AVAILABLE and isinstance(camera, Picamera2):
            try:
                frame = camera.capture_array()
            except Exception as _ce:
                logging.warning(f"Picamera2 capture error: {_ce}")
                time.sleep(0.1)
                continue
        else:
            ret, frame = camera.read()
            if not ret:
                logging.warning("capture_thread: failed to read frame, retrying...")
                time.sleep(0.1)
                continue

        # ---- Motion detection via Gaussian-blurred frame differencing ----
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        gray = cv2.GaussianBlur(gray, (21, 21), 0)

        if _prev_gray is not None:
            diff = cv2.absdiff(_prev_gray, gray)
            thresh = cv2.threshold(diff, 25, 255, cv2.THRESH_BINARY)[1]
            score = cv2.countNonZero(thresh) / thresh.size
            _motion_detected = score > 0.01
            _motion_score = round(score * 100, 2)

        _prev_gray = gray

        # ---- JPEG encode ----
        encode_param = [int(cv2.IMWRITE_JPEG_QUALITY), _jpeg_quality]
        ok, buf = cv2.imencode('.jpg', frame, encode_param)
        if not ok:
            logging.warning("capture_thread: JPEG encode failed, skipping frame.")
            time.sleep(1.0 / _stream_fps)
            continue

        with _frame_lock:
            _latest_frame = buf.tobytes()
            _latest_raw = frame.copy()
            _frames_captured += 1

        time.sleep(1.0 / _stream_fps)


# ---------------------------------------------------------------------------
# CORS: ensure headers appear on every response
# ---------------------------------------------------------------------------

@app.after_request
def apply_cors_headers(response):
    """Append CORS headers to every outgoing response."""
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return response


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.route('/')
def index():
    """Root endpoint - HTML help listing all available routes."""
    return (
        "<html><body>"
        "<h1>Raspberry Pi USB Webcam Server (SWAMN)</h1>"
        "<p>Available Endpoints:</p>"
        "<ul>"
        "<li><code>/capture</code> - Single JPEG snapshot.</li>"
        "<li><code>/stream</code>  - MJPEG live stream.</li>"
        "<li><code>/detect</code>  - YOLOv8 object detection JSON.</li>"
        "<li><code>/save</code>    - Save latest frame to disk.</li>"
        "<li><code>/config</code>  - Query/update fps and quality.</li>"
        "<li><code>/status</code> or <code>/ping</code> - Device status JSON.</li>"
        "</ul>"
        "</body></html>"
    )


@app.route('/capture', methods=['GET'])
def capture():
    """
    Return the most-recent frame as image/jpeg.
    Reads from the background thread's shared buffer when available;
    falls back to a fresh mock image or a direct camera read otherwise.
    """
    with _frame_lock:
        cached = _latest_frame

    if cached is not None:
        # Fast path: serve the already-encoded frame from the background thread
        jpeg_bytes = cached
    elif is_mock_mode or camera is None:
        jpeg_bytes = generate_mock_image()
    else:
        # Slow path: no background frame yet - read directly from camera
        try:
            if PICAMERA2_AVAILABLE and isinstance(camera, Picamera2):
                frame = camera.capture_array()
            else:
                ret, frame = camera.read()
                if not ret:
                    raise RuntimeError("Failed to read frame from USB Webcam")
            encode_param = [int(cv2.IMWRITE_JPEG_QUALITY), _jpeg_quality]
            result, encimg = cv2.imencode('.jpg', frame, encode_param)
            if not result:
                raise RuntimeError("Failed to encode frame to JPEG")
            jpeg_bytes = encimg.tobytes()
        except Exception as e:
            logging.error(f"Error during /capture: {e}")
            return jsonify({"error": str(e)}), 500

    return send_file(
        io.BytesIO(jpeg_bytes),
        mimetype='image/jpeg',
        as_attachment=False,
        download_name='capture.jpg'
    )


@app.route('/stream')
def stream():
    """
    MJPEG live stream endpoint.
    Clients (browsers, VLC, dashboard <img> tags) connect and receive a
    continuous multipart/x-mixed-replace stream of JPEG frames.
    """
    def generate():
        while True:
            with _frame_lock:
                frame = _latest_frame
            if frame is None:
                # Thread not yet started or still warming up
                frame = generate_mock_image()
            yield (
                b'--frame\r\n'
                b'Content-Type: image/jpeg\r\n\r\n'
                + frame +
                b'\r\n'
            )
            time.sleep(1.0 / _stream_fps)

    return Response(
        generate(),
        mimetype='multipart/x-mixed-replace; boundary=frame'
    )


@app.route('/detect')
def detect():
    """
    Run YOLOv8 inference on the latest frame and return detection results.

    Requires: pip install ultralytics

    Results are cached for 200 ms to avoid overloading the CPU on rapid polls.
    Returns JSON containing:
      - available (bool)
      - detections (list of {class_name, confidence, bbox})
      - ms_elapsed (float)
      - frame_width, frame_height (int)
    """
    global _yolo_model, _yolo_last_result, _yolo_last_time

    if not _YOLO_AVAILABLE:
        return jsonify({
            'available': False,
            'detections': [],
            'note': 'YOLOv8 not installed - run: pip install ultralytics'
        })

    try:
        # Lazy-load detection model on first call
        if _yolo_model is None:
            model_path = _resolve_yolo_model()
            logging.info(f"Loading YOLO model from {model_path}...")
            _yolo_model = _YOLO(model_path)

        # Return cached result if still fresh (< 200 ms old)
        now = time.time()
        if now - _yolo_last_time < 0.2 and _yolo_last_result:
            return jsonify(_yolo_last_result)

        with _frame_lock:
            raw = _latest_raw

        if raw is None:
            return jsonify({
                'available': True,
                'detections': [],
                'note': 'No frame available yet'
            })

        t0 = time.time()
        results = _yolo_model(raw, verbose=False)

        dets = []
        for r in results:
            for box in r.boxes:
                dets.append({
                    'class_name': r.names[int(box.cls[0])],
                    'confidence': round(float(box.conf[0]), 3),
                    'bbox': [round(x, 1) for x in box.xyxy[0].tolist()]
                })

        res = {
            'available': True,
            'detections': dets,
            'ms_elapsed': round((time.time() - t0) * 1000, 1),
            'frame_width': raw.shape[1],
            'frame_height': raw.shape[0]
        }
        _yolo_last_result = res
        _yolo_last_time = now
        return jsonify(res)

    except Exception as e:
        logging.error(f"/detect error: {e}")
        return jsonify({
            'available': True,
            'detections': [],
            'error': str(e)
        })


@app.route('/save')
def save():
    """
    Save the latest JPEG frame to disk (SWAMN_CAPTURE_DIR or ~/captures).
    The directory is created automatically if it does not exist.

    Returns JSON: {status, filename, path}
    """
    save_dir = os.environ.get('SWAMN_CAPTURE_DIR') or os.path.join(os.path.expanduser('~'), 'captures')
    try:
        os.makedirs(save_dir, exist_ok=True)
    except OSError as e:
        logging.error(f"/save: cannot create directory {save_dir}: {e}")
        return jsonify({'status': 'error', 'error': str(e)}), 500

    with _frame_lock:
        frame_bytes = _latest_frame

    if frame_bytes is None:
        frame_bytes = generate_mock_image()

    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    filename = f'capture_{timestamp}.jpg'
    filepath = os.path.join(save_dir, filename)

    try:
        with open(filepath, 'wb') as fh:
            fh.write(frame_bytes)
        logging.info(f"Frame saved to {filepath}")
        return jsonify({'status': 'ok', 'filename': filename, 'path': filepath})
    except OSError as e:
        logging.error(f"/save: write failed: {e}")
        return jsonify({'status': 'error', 'error': str(e)}), 500


@app.route('/config')
def config():
    """
    Query or update streaming parameters.

    Query parameters (all optional):
      ?fps=<int>      - Set target frame rate (1-120)
      ?quality=<int>  - Set JPEG quality (1-100)

    Returns the current (potentially updated) config as JSON.
    """
    global _stream_fps, _jpeg_quality

    fps_param = request.args.get('fps')
    quality_param = request.args.get('quality')

    if fps_param is not None:
        try:
            new_fps = int(fps_param)
            if 1 <= new_fps <= 120:
                _stream_fps = new_fps
                logging.info(f"Stream FPS updated to {_stream_fps}")
            else:
                return jsonify({'status': 'error', 'error': 'fps must be 1-120'}), 400
        except ValueError:
            return jsonify({'status': 'error', 'error': 'fps must be an integer'}), 400

    if quality_param is not None:
        try:
            new_quality = int(quality_param)
            if 1 <= new_quality <= 100:
                _jpeg_quality = new_quality
                logging.info(f"JPEG quality updated to {_jpeg_quality}")
            else:
                return jsonify({'status': 'error', 'error': 'quality must be 1-100'}), 400
        except ValueError:
            return jsonify({'status': 'error', 'error': 'quality must be an integer'}), 400

    return jsonify({
        'status': 'ok',
        'fps': _stream_fps,
        'quality': _jpeg_quality
    })


@app.route('/flash', methods=['GET', 'POST'])
def flash():
    """Report unsupported flash LED cleanly instead of returning HTML 404."""
    return jsonify({
        'ok': False,
        'supported': False,
        'error': 'Hardware flash LED is not available on Raspberry Pi camera'
    }), 501


@app.route('/status', methods=['GET'])
@app.route('/ping', methods=['GET'])
def status():
    """
    Return a JSON snapshot of the camera server's current state.

    Fields: uptime, camera health, resolution, network IP, motion detection
    results, streaming parameters, YOLO availability, and cumulative frame count.
    """
    ms_uptime = int((time.time() - START_TIME) * 1000)
    return jsonify({
        # identity & health
        'device': 'Raspberry Pi USB Webcam Server',
        'camera_ok': not is_mock_mode,
        'mock_mode': is_mock_mode,
        'resolution': f'{camera_resolution[0]}x{camera_resolution[1]}',
        'ip': get_ip_address(),
        'ms_uptime': ms_uptime,
        # capture thread stats
        'frames_captured': _frames_captured,
        'stream_fps': _stream_fps,
        'jpeg_quality': _jpeg_quality,
        # motion detection
        'motion_detected': _motion_detected,
        'motion_score': _motion_score,
        # optional features
        'yolo_available': _YOLO_AVAILABLE,
    })


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description="SWAMN Raspberry Pi 5 USB Webcam HTTP Server"
    )
    parser.add_argument(
        '--port', type=int, default=5004,
        help="HTTP server port (default: 5004)"
    )
    parser.add_argument(
        '--resolution', type=str, default='1280x720',
        help="Camera resolution, e.g. '1280x720'"
    )
    parser.add_argument(
        '--device', type=int, default=0,
        help="OpenCV webcam device index (default: 0 -> /dev/video0)"
    )
    parser.add_argument(
        '--mock', action='store_true',
        help="Force mock/PIL mode even if hardware is present"
    )

    args = parser.parse_args()

    # Initialise camera (or mock fallback)
    setup_camera(args.resolution, args.mock, args.device)

    # Start background capture thread (daemon so it exits with the process)
    cap_thread = threading.Thread(
        target=capture_thread_func,
        name='CaptureThread',
        daemon=True
    )
    cap_thread.start()
    logging.info("Background capture thread started.")

    # Launch Flask
    logging.info(f"Starting SWAMN camera server on 0.0.0.0:{args.port}...")
    app.run(host='0.0.0.0', port=args.port, threaded=True)
