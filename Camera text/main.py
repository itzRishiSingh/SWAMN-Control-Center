#!/usr/bin/env python3
"""
YOLO Vision Suite — main.py
============================
A production-quality, single-file Python application for:
  - Live camera feed with FPS/resolution overlay
  - YOLO11 object detection (GPU/CPU auto)
  - Object tracking (ByteTrack via Ultralytics)
  - Monocular distance estimation
  - Custom dataset creation (manual & YOLO-assisted)
  - Custom YOLO model training
  - Weight hot-reload without restart
  - Training / Detection mode with confirmation gating

Architecture (all classes in this file):
  Config, Logger, RoboticsInterface, DistanceEstimator,
  DatasetManager, YOLODetector, ObjectTracker, CameraManager,
  Trainer, CameraWorker, DetectionWorker, TrainingWorker, MainWindow

Required packages (install before running):
  pip install ultralytics opencv-python-headless PyQt5 numpy torch torchvision

Author : SWAMN Project
License: MIT
"""

# ---------------------------------------------------------------------------
# Standard library
# ---------------------------------------------------------------------------
import gc
import glob
import logging
import math
import os
import queue
import random
import shutil
import sys
import threading
import time
import traceback
from datetime import datetime
from enum import Enum, auto
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Third-party
# ---------------------------------------------------------------------------
import cv2
import numpy as np

try:
    import torch
    TORCH_AVAILABLE = True
except ImportError:
    TORCH_AVAILABLE = False

try:
    from ultralytics import YOLO
    from ultralytics.utils.callbacks.base import default_callbacks
    ULTRALYTICS_AVAILABLE = True
except ImportError:
    ULTRALYTICS_AVAILABLE = False

try:
    from PyQt5.QtCore import (
        QMutex, QObject, QPoint, QRect, QSize, Qt, QThread, QTimer,
        pyqtSignal, pyqtSlot,
    )
    from PyQt5.QtGui import (
        QColor, QFont, QIcon, QImage, QPainter, QPen, QPixmap,
        QTextCursor,
    )
    from PyQt5.QtWidgets import (
        QAction, QApplication, QCheckBox, QComboBox, QDialog,
        QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFrame,
        QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
        QMainWindow, QMessageBox, QProgressBar, QPushButton,
        QRubberBand, QScrollArea, QSizePolicy, QSlider, QSpinBox,
        QSplitter, QStatusBar, QTabWidget, QTextEdit, QToolBar,
        QVBoxLayout, QWidget,
    )
    PYQT5_AVAILABLE = True
except ImportError:
    PYQT5_AVAILABLE = False


# ===========================================================================
# Config — all constants and default values
# ===========================================================================
class Config:
    """Central configuration store.  No magic numbers elsewhere."""

    # ── Application ──────────────────────────────────────────────────────────
    APP_NAME: str = "YOLO Vision Suite"
    APP_VERSION: str = "1.0.0"
    WINDOW_MIN_WIDTH: int = 1280
    WINDOW_MIN_HEIGHT: int = 720

    # ── Paths ─────────────────────────────────────────────────────────────────
    BASE_DIR: Path = Path(__file__).parent.resolve()
    LOG_DIR: Path = BASE_DIR / "logs"
    DATASET_DIR: Path = BASE_DIR / "datasets"
    RUNS_DIR: Path = BASE_DIR / "runs"
    DEFAULT_WEIGHTS: str = "yolo11n.pt"

    # ── Camera ────────────────────────────────────────────────────────────────
    CAMERA_MAX_INDEX: int = 8          # scan indices 0..7
    CAMERA_RECONNECT_DELAY: float = 2.0  # seconds between reconnect attempts
    CAMERA_FRAME_QUEUE_SIZE: int = 2   # keep only latest frames
    FRAME_WIDTH: int = 1280
    FRAME_HEIGHT: int = 720
    TARGET_FPS: int = 30

    # ── YOLO defaults ─────────────────────────────────────────────────────────
    DEFAULT_CONF: float = 0.45
    DEFAULT_IOU: float = 0.45
    DEFAULT_IMGSZ: int = 640
    TRACKER_CONFIG: str = "bytetrack.yaml"

    # ── Training defaults ─────────────────────────────────────────────────────
    DEFAULT_EPOCHS: int = 50
    DEFAULT_BATCH: int = 16
    DEFAULT_LR: float = 0.01
    DEFAULT_TRAIN_SPLIT: float = 0.8   # 80 % train / 20 % val

    # ── Distance estimation ───────────────────────────────────────────────────
    DEFAULT_KNOWN_WIDTH_M: float = 0.30   # known object width in metres
    DEFAULT_FOCAL_LENGTH_PX: float = 700.0  # rough estimate; calibrate in app

    # ── UI ────────────────────────────────────────────────────────────────────
    LOG_MAX_LINES: int = 2000
    STATUS_UPDATE_INTERVAL_MS: int = 500
    OVERLAY_FONT_SCALE: float = 0.6
    OVERLAY_THICKNESS: int = 2

    # ── Colours (BGR for OpenCV, hex for Qt) ──────────────────────────────────
    COLOR_DETECTION_BOX: Tuple[int, int, int] = (0, 255, 100)
    COLOR_TRACKING_BOX: Tuple[int, int, int] = (0, 100, 255)
    COLOR_LABEL_BG: Tuple[int, int, int] = (0, 0, 0)

    # ── Stylesheet ────────────────────────────────────────────────────────────
    STYLESHEET: str = """
        QMainWindow, QDialog, QWidget {
            background-color: #1a1a2e;
            color: #e0e0e0;
            font-family: 'Segoe UI', Arial, sans-serif;
            font-size: 13px;
        }
        QGroupBox {
            border: 1px solid #3a3a5c;
            border-radius: 6px;
            margin-top: 10px;
            padding: 8px;
            font-weight: bold;
            color: #7eb3ff;
        }
        QGroupBox::title {
            subcontrol-origin: margin;
            left: 10px;
            padding: 0 4px;
        }
        QPushButton {
            background-color: #16213e;
            color: #e0e0e0;
            border: 1px solid #3a3a5c;
            border-radius: 5px;
            padding: 6px 14px;
            font-size: 12px;
        }
        QPushButton:hover { background-color: #0f3460; border-color: #7eb3ff; }
        QPushButton:pressed { background-color: #0a2a50; }
        QPushButton:disabled { color: #555577; border-color: #2a2a4c; }
        QPushButton#btn_train_mode { background-color: #2a1a4e; border-color: #9b59b6; color: #d1a8ff; }
        QPushButton#btn_train_mode:hover { background-color: #3d2066; }
        QPushButton#btn_detect_mode { background-color: #1a3a2e; border-color: #27ae60; color: #88ffbb; }
        QPushButton#btn_detect_mode:hover { background-color: #1e5038; }
        QPushButton#btn_start_cam { background-color: #1a3040; border-color: #3498db; color: #88d4ff; }
        QPushButton#btn_start_cam:hover { background-color: #1e4060; }
        QPushButton#btn_stop_cam { background-color: #3a1a1a; border-color: #e74c3c; color: #ff8888; }
        QPushButton#btn_stop_cam:hover { background-color: #5a2020; }
        QPushButton#btn_start_training { background-color: #3a2a0a; border-color: #f39c12; color: #ffd080; }
        QPushButton#btn_start_training:hover { background-color: #5a4010; }
        QSlider::groove:horizontal {
            background: #2a2a4c; height: 4px; border-radius: 2px;
        }
        QSlider::handle:horizontal {
            background: #7eb3ff; width: 14px; height: 14px;
            margin: -5px 0; border-radius: 7px;
        }
        QSlider::sub-page:horizontal { background: #3a6aaf; border-radius: 2px; }
        QComboBox {
            background-color: #16213e; border: 1px solid #3a3a5c;
            border-radius: 4px; padding: 4px 8px; color: #e0e0e0;
        }
        QComboBox::drop-down { border: none; }
        QComboBox QAbstractItemView {
            background-color: #16213e; border: 1px solid #3a3a5c;
            selection-background-color: #0f3460;
        }
        QSpinBox, QDoubleSpinBox {
            background-color: #16213e; border: 1px solid #3a3a5c;
            border-radius: 4px; padding: 3px 6px; color: #e0e0e0;
        }
        QTextEdit {
            background-color: #0d0d1a; border: 1px solid #2a2a4c;
            border-radius: 4px; color: #b0c8ff; font-family: Consolas, monospace;
            font-size: 11px;
        }
        QProgressBar {
            border: 1px solid #3a3a5c; border-radius: 4px;
            background-color: #16213e; text-align: center; color: #e0e0e0;
        }
        QProgressBar::chunk { background-color: #3498db; border-radius: 3px; }
        QLabel { color: #c0c8e0; }
        QLabel#lbl_video { background-color: #000010; border: 1px solid #2a2a4c; }
        QStatusBar { background-color: #0d0d1a; color: #8090b0; border-top: 1px solid #2a2a4c; }
        QTabWidget::pane { border: 1px solid #3a3a5c; }
        QTabBar::tab {
            background-color: #16213e; color: #8090b0;
            padding: 6px 14px; border: 1px solid #3a3a5c;
            border-bottom: none; border-radius: 4px 4px 0 0;
        }
        QTabBar::tab:selected { background-color: #1a1a2e; color: #e0e0e0; }
        QScrollBar:vertical {
            background: #16213e; width: 8px; border-radius: 4px;
        }
        QScrollBar::handle:vertical { background: #3a3a5c; border-radius: 4px; min-height: 20px; }
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
        QLineEdit {
            background-color: #16213e; border: 1px solid #3a3a5c;
            border-radius: 4px; padding: 4px 8px; color: #e0e0e0;
        }
        QCheckBox { color: #c0c8e0; }
        QCheckBox::indicator { width: 14px; height: 14px; border: 1px solid #3a3a5c; border-radius: 3px; background: #16213e; }
        QCheckBox::indicator:checked { background-color: #3498db; }
        QSplitter::handle { background-color: #2a2a4c; }
    """


# ===========================================================================
# Application Mode Enum
# ===========================================================================
class AppMode(Enum):
    """Operating modes of the application."""
    IDLE = auto()
    TRAINING = auto()
    DETECTION = auto()


# ===========================================================================
# Logger
# ===========================================================================
class Logger:
    """Thread-safe logger writing to both file and the GUI log panel."""

    _instance: Optional["Logger"] = None
    _lock: threading.Lock = threading.Lock()

    def __new__(cls) -> "Logger":
        with cls._lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(self) -> None:
        if self._initialized:
            return
        self._initialized = True
        self._gui_callback: Optional[Any] = None  # set by MainWindow

        Config.LOG_DIR.mkdir(parents=True, exist_ok=True)
        log_file = Config.LOG_DIR / f"app_{datetime.now().strftime('%Y-%m-%d')}.log"

        self._logger = logging.getLogger("YOLOVisionSuite")
        self._logger.setLevel(logging.DEBUG)

        if not self._logger.handlers:
            fh = logging.FileHandler(log_file, encoding="utf-8")
            fh.setLevel(logging.DEBUG)
            ch = logging.StreamHandler(sys.stdout)
            ch.setLevel(logging.INFO)
            fmt = logging.Formatter(
                "[%(asctime)s] [%(levelname)s] %(message)s",
                datefmt="%H:%M:%S",
            )
            fh.setFormatter(fmt)
            ch.setFormatter(fmt)
            self._logger.addHandler(fh)
            self._logger.addHandler(ch)

    def set_gui_callback(self, callback: Any) -> None:
        """Attach a callable to forward log messages to the GUI log panel."""
        self._gui_callback = callback

    def _emit(self, level: str, msg: str) -> None:
        getattr(self._logger, level)(msg)
        if self._gui_callback is not None:
            try:
                self._gui_callback(f"[{level.upper()}] {msg}")
            except Exception:
                pass

    def info(self, msg: str) -> None:
        self._emit("info", msg)

    def warning(self, msg: str) -> None:
        self._emit("warning", msg)

    def error(self, msg: str) -> None:
        self._emit("error", msg)

    def debug(self, msg: str) -> None:
        self._emit("debug", msg)

    def critical(self, msg: str) -> None:
        self._emit("critical", msg)


# Global logger singleton
log = Logger()


# ===========================================================================
# RoboticsInterface — placeholder for future hardware/ROS2 integration
# ===========================================================================
class RoboticsInterface:
    """
    Placeholder interface for future robotics integration.
    These methods do NOT affect current application functionality.
    They are designed to be implemented when hardware is available.

    Supported future integrations:
      - ESP32 via Serial (USB / Wi-Fi)
      - ROS2 node publishing detection results
      - Autonomous navigation commands
      - Swarm robotics broadcast
    """

    def __init__(self) -> None:
        self._serial_conn: Optional[Any] = None
        self._socket_conn: Optional[Any] = None
        self._ros2_node: Optional[Any] = None
        log.debug("RoboticsInterface initialised (placeholder mode).")

    # ── ESP32 / Serial ────────────────────────────────────────────────────────
    def connect_esp32(self, port: str, baud: int = 115200) -> bool:
        """
        Connect to an ESP32 microcontroller over a serial port.

        Args:
            port: Serial port identifier, e.g. 'COM3' or '/dev/ttyUSB0'.
            baud: Baud rate (default 115200).

        Returns:
            True on success, False otherwise.

        TODO: Implement with `import serial; self._serial_conn = serial.Serial(port, baud)`
        """
        log.info(f"[ROBOTICS] ESP32 connect requested on {port} @ {baud} baud. (placeholder)")
        return False

    def disconnect_esp32(self) -> None:
        """Close the ESP32 serial connection."""
        log.info("[ROBOTICS] ESP32 disconnect requested. (placeholder)")

    def send_serial_command(self, cmd: str) -> bool:
        """
        Send a text command to the connected ESP32.

        Args:
            cmd: Command string, e.g. 'FORWARD:500', 'STOP', 'TRACK:x:y'.

        Returns:
            True if sent successfully.

        TODO: Implement with `self._serial_conn.write(cmd.encode())`
        """
        log.debug(f"[ROBOTICS] Serial command '{cmd}' (placeholder).")
        return False

    # ── Wi-Fi / TCP socket ───────────────────────────────────────────────────
    def connect_wifi(self, host: str, port: int = 8080) -> bool:
        """
        Connect to a robot controller over Wi-Fi TCP.

        Args:
            host: IP address or hostname of the robot controller.
            port: TCP port number.

        Returns:
            True on success, False otherwise.

        TODO: Implement with `import socket; self._socket_conn = socket.create_connection((host, port))`
        """
        log.info(f"[ROBOTICS] Wi-Fi connect requested to {host}:{port}. (placeholder)")
        return False

    def disconnect_wifi(self) -> None:
        """Close the Wi-Fi TCP connection."""
        log.info("[ROBOTICS] Wi-Fi disconnect requested. (placeholder)")

    def send_wifi_command(self, cmd: str) -> bool:
        """Send a command string over the Wi-Fi socket."""
        log.debug(f"[ROBOTICS] Wi-Fi command '{cmd}' (placeholder).")
        return False

    # ── ROS2 ─────────────────────────────────────────────────────────────────
    def init_ros2(self, node_name: str = "yolo_vision_node") -> bool:
        """
        Initialise a ROS2 node.

        Args:
            node_name: Name for the ROS2 node.

        Returns:
            True if ROS2 is available and node started.

        TODO: Implement with `import rclpy; rclpy.init(); self._ros2_node = rclpy.create_node(node_name)`
        """
        log.info(f"[ROBOTICS] ROS2 init for node '{node_name}'. (placeholder)")
        return False

    def publish_detection(self, detections: List[Dict[str, Any]]) -> None:
        """
        Publish detection results as a ROS2 message.

        Args:
            detections: List of dicts with keys: class_name, confidence, bbox, distance.

        TODO: Implement with a custom ROS2 message type or vision_msgs/Detection2DArray.
        """
        log.debug(f"[ROBOTICS] Publish {len(detections)} detections to ROS2. (placeholder)")

    def shutdown_ros2(self) -> None:
        """Shut down the ROS2 node."""
        log.info("[ROBOTICS] ROS2 shutdown requested. (placeholder)")

    # ── Autonomous navigation ─────────────────────────────────────────────────
    def navigate_to(self, x: float, y: float, z: float = 0.0) -> None:
        """
        Send a navigation goal to the robot.

        Args:
            x, y, z: Target position in world coordinates (metres).

        TODO: Implement with ROS2 NavigateToPose action or direct motor control.
        """
        log.debug(f"[ROBOTICS] Navigate to ({x:.2f}, {y:.2f}, {z:.2f}). (placeholder)")

    def stop_navigation(self) -> None:
        """Halt autonomous navigation immediately."""
        log.debug("[ROBOTICS] Stop navigation. (placeholder)")

    # ── Swarm robotics ────────────────────────────────────────────────────────
    def swarm_broadcast(self, msg: str, topic: str = "swarm/cmd") -> None:
        """
        Broadcast a command to all robots in the swarm.

        Args:
            msg:   Message payload.
            topic: Swarm communication topic/channel.

        TODO: Implement with MQTT, ROS2 multi-robot namespacing, or UDP broadcast.
        """
        log.debug(f"[ROBOTICS] Swarm broadcast '{msg}' on '{topic}'. (placeholder)")

    # ── Robot control helpers ─────────────────────────────────────────────────
    def send_track_target(self, cx: float, cy: float, distance: float) -> None:
        """
        Send tracking target coordinates and distance to robot.

        Args:
            cx, cy:   Normalised centre of tracked object (0–1 range).
            distance: Estimated distance in metres.
        """
        cmd = f"TRACK:{cx:.4f}:{cy:.4f}:{distance:.3f}"
        log.debug(f"[ROBOTICS] {cmd} (placeholder)")


# ===========================================================================
# DistanceEstimator
# ===========================================================================
class DistanceEstimator:
    """
    Monocular distance estimator using the known-width triangle similarity.

    Formula:
        distance = (known_width_m × focal_length_px) / pixel_width
    """

    def __init__(
        self,
        known_width_m: float = Config.DEFAULT_KNOWN_WIDTH_M,
        focal_length_px: float = Config.DEFAULT_FOCAL_LENGTH_PX,
    ) -> None:
        self.known_width_m: float = known_width_m
        self.focal_length_px: float = focal_length_px

    def calibrate(self, known_width_m: float, pixel_width: float, true_distance_m: float) -> None:
        """
        Calibrate focal length from a measurement at a known distance.

        Args:
            known_width_m:  Real-world width of the calibration object in metres.
            pixel_width:    Width of the calibration object in pixels as detected.
            true_distance_m: Actual distance to the object in metres.
        """
        if pixel_width <= 0 or true_distance_m <= 0:
            log.warning("Calibration failed: invalid pixel_width or true_distance_m.")
            return
        self.focal_length_px = (pixel_width * true_distance_m) / known_width_m
        self.known_width_m = known_width_m
        log.info(
            f"Distance calibrated: focal_length={self.focal_length_px:.1f}px, "
            f"known_width={self.known_width_m:.3f}m"
        )

    def estimate(self, pixel_width: float) -> float:
        """
        Estimate distance to an object.

        Args:
            pixel_width: Width of the bounding box in pixels.

        Returns:
            Estimated distance in metres (0.0 if unable to estimate).
        """
        if pixel_width <= 0:
            return 0.0
        return (self.known_width_m * self.focal_length_px) / pixel_width


# ===========================================================================
# DatasetManager
# ===========================================================================
class DatasetManager:
    """
    Manages YOLO-format dataset creation, storage, and statistics.

    Directory layout:
        datasets/<project>/
            images/train/
            images/val/
            labels/train/
            labels/val/
            data.yaml
    """

    def __init__(self, project_name: str = "custom_dataset") -> None:
        self.project_name: str = project_name
        self.dataset_dir: Path = Config.DATASET_DIR / project_name
        self.train_split: float = Config.DEFAULT_TRAIN_SPLIT
        self.class_names: List[str] = []
        self._lock = threading.Lock()
        self._ensure_dirs()

    def _ensure_dirs(self) -> None:
        """Create the required dataset directory structure."""
        for split in ("train", "val"):
            (self.dataset_dir / "images" / split).mkdir(parents=True, exist_ok=True)
            (self.dataset_dir / "labels" / split).mkdir(parents=True, exist_ok=True)
        log.info(f"Dataset directory ready: {self.dataset_dir}")

    def set_project(self, project_name: str) -> None:
        """Switch to a different dataset project."""
        self.project_name = project_name
        self.dataset_dir = Config.DATASET_DIR / project_name
        self._ensure_dirs()
        self._load_classes()

    def _load_classes(self) -> None:
        """Load class names from existing data.yaml if present."""
        yaml_path = self.dataset_dir / "data.yaml"
        if yaml_path.exists():
            try:
                import yaml  # type: ignore
                with open(yaml_path, "r") as f:
                    data = yaml.safe_load(f)
                self.class_names = data.get("names", [])
            except Exception as e:
                log.warning(f"Could not load data.yaml: {e}")

    def save_yaml(self) -> Path:
        """Write data.yaml for this dataset."""
        yaml_path = self.dataset_dir / "data.yaml"
        content = (
            f"path: {self.dataset_dir.as_posix()}\n"
            f"train: images/train\n"
            f"val: images/val\n"
            f"nc: {len(self.class_names)}\n"
            f"names: {self.class_names}\n"
        )
        yaml_path.write_text(content)
        log.info(f"data.yaml saved: {yaml_path}")
        return yaml_path

    def add_class(self, name: str) -> int:
        """Add a class and return its index."""
        with self._lock:
            if name not in self.class_names:
                self.class_names.append(name)
            return self.class_names.index(name)

    def save_sample(
        self,
        frame: np.ndarray,
        boxes_xywhn: List[Tuple[int, float, float, float, float]],
        force_split: Optional[str] = None,
    ) -> bool:
        """
        Save an image and its YOLO-format label file.

        Args:
            frame:        BGR image (numpy array).
            boxes_xywhn:  List of (class_id, cx, cy, w, h) in normalised coords.
            force_split:  'train' or 'val'; if None, random split by ratio.

        Returns:
            True on success.
        """
        try:
            with self._lock:
                split = force_split or (
                    "train" if random.random() < self.train_split else "val"
                )
                ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
                img_path = self.dataset_dir / "images" / split / f"img_{ts}.jpg"
                lbl_path = self.dataset_dir / "labels" / split / f"img_{ts}.txt"

                cv2.imwrite(str(img_path), frame)

                lines = [
                    f"{cls_id} {cx:.6f} {cy:.6f} {w:.6f} {h:.6f}"
                    for cls_id, cx, cy, w, h in boxes_xywhn
                ]
                lbl_path.write_text("\n".join(lines))
            return True
        except Exception as e:
            log.error(f"Failed to save dataset sample: {e}")
            return False

    def get_statistics(self) -> Dict[str, Any]:
        """Return image/label counts per split."""
        stats: Dict[str, Any] = {}
        for split in ("train", "val"):
            imgs = list((self.dataset_dir / "images" / split).glob("*.jpg"))
            lbls = list((self.dataset_dir / "labels" / split).glob("*.txt"))
            stats[split] = {"images": len(imgs), "labels": len(lbls)}
        stats["total"] = (
            stats["train"]["images"] + stats["val"]["images"]
        )
        stats["classes"] = self.class_names
        return stats

    def reorganise(self) -> None:
        """Reshuffle all existing samples according to the current train_split."""
        all_images: List[Path] = []
        for split in ("train", "val"):
            all_images.extend((self.dataset_dir / "images" / split).glob("*.jpg"))
        random.shuffle(all_images)
        n_train = int(len(all_images) * self.train_split)
        for i, img_path in enumerate(all_images):
            dest_split = "train" if i < n_train else "val"
            lbl_path = (
                self.dataset_dir / "labels" / img_path.parent.name / img_path.stem
            ).with_suffix(".txt")
            dest_img = self.dataset_dir / "images" / dest_split / img_path.name
            dest_lbl = self.dataset_dir / "labels" / dest_split / img_path.with_suffix(".txt").name
            if img_path != dest_img:
                shutil.move(str(img_path), str(dest_img))
                if lbl_path.exists():
                    shutil.move(str(lbl_path), str(dest_lbl))
        log.info("Dataset reorganised successfully.")


# ===========================================================================
# YOLODetector
# ===========================================================================
class YOLODetector:
    """
    Wraps the Ultralytics YOLO model for inference.
    Auto-selects GPU or CPU.
    """

    def __init__(
        self,
        weights: str = Config.DEFAULT_WEIGHTS,
        conf: float = Config.DEFAULT_CONF,
        iou: float = Config.DEFAULT_IOU,
        imgsz: int = Config.DEFAULT_IMGSZ,
    ) -> None:
        self.weights: str = weights
        self.conf: float = conf
        self.iou: float = iou
        self.imgsz: int = imgsz
        self.model: Optional[Any] = None
        self.device: str = "cpu"
        self._lock = threading.Lock()
        self._detect_device()

    def _detect_device(self) -> None:
        """Determine whether CUDA is available."""
        if TORCH_AVAILABLE and torch.cuda.is_available():
            self.device = "cuda"
            log.info(f"CUDA Available — GPU: {torch.cuda.get_device_name(0)}")
        else:
            self.device = "cpu"
            log.info("CUDA Not Available — using CPU.")

    def load(self, weights: Optional[str] = None) -> bool:
        """
        Load or reload YOLO weights.

        Args:
            weights: Path to .pt file; if None, uses self.weights.

        Returns:
            True on success.
        """
        if not ULTRALYTICS_AVAILABLE:
            log.error("Ultralytics package not installed.")
            return False
        target = weights or self.weights
        try:
            with self._lock:
                self.model = YOLO(target)
                self.weights = target
                # Warm-up pass
                dummy = np.zeros((self.imgsz, self.imgsz, 3), dtype=np.uint8)
                self.model(dummy, verbose=False, device=self.device)
            log.info(f"YOLO Loaded — weights: {target}, device: {self.device}")
            return True
        except Exception as e:
            log.error(f"YOLO loading failure: {e}")
            return False

    def detect(self, frame: np.ndarray) -> Optional[Any]:
        """
        Run inference on a single frame.

        Args:
            frame: BGR image.

        Returns:
            Ultralytics Results object or None.
        """
        if self.model is None:
            return None
        try:
            with self._lock:
                results = self.model(
                    frame,
                    conf=self.conf,
                    iou=self.iou,
                    imgsz=self.imgsz,
                    verbose=False,
                    device=self.device,
                )
            return results[0] if results else None
        except RuntimeError as e:
            if "out of memory" in str(e).lower() and TORCH_AVAILABLE:
                log.error("Out of memory — clearing CUDA cache.")
                torch.cuda.empty_cache()
            else:
                log.error(f"Detection error: {e}")
            return None

    def detect_with_tracker(self, frame: np.ndarray) -> Optional[Any]:
        """
        Run inference + ByteTrack tracking on a single frame.

        Returns:
            Ultralytics Results object or None.
        """
        if self.model is None:
            return None
        try:
            with self._lock:
                results = self.model.track(
                    frame,
                    conf=self.conf,
                    iou=self.iou,
                    imgsz=self.imgsz,
                    persist=True,
                    tracker=Config.TRACKER_CONFIG,
                    verbose=False,
                    device=self.device,
                )
            return results[0] if results else None
        except Exception as e:
            log.error(f"Tracking error: {e}")
            return None

    def reload_weights(self, weights_path: str) -> bool:
        """Hot-reload new weights without restarting."""
        log.info(f"Reloading weights: {weights_path}")
        success = self.load(weights_path)
        if success:
            log.info("Weights Reloaded successfully.")
        return success

    def set_conf(self, conf: float) -> None:
        self.conf = max(0.01, min(0.99, conf))

    def set_iou(self, iou: float) -> None:
        self.iou = max(0.01, min(0.99, iou))

    def set_imgsz(self, imgsz: int) -> None:
        self.imgsz = imgsz

    def class_names(self) -> List[str]:
        """Return class names from the loaded model."""
        if self.model and hasattr(self.model, "names"):
            return list(self.model.names.values())
        return []

    def release(self) -> None:
        """Release model resources."""
        with self._lock:
            self.model = None
        if TORCH_AVAILABLE:
            torch.cuda.empty_cache()
        gc.collect()
        log.debug("YOLODetector released.")


# ===========================================================================
# ObjectTracker
# ===========================================================================
class ObjectTracker:
    """
    Manages selection and tracking of a single target object.
    The actual frame-level tracking is done by ByteTrack inside YOLODetector.
    This class tracks which track_id the user has selected.
    """

    def __init__(self) -> None:
        self.target_id: Optional[int] = None
        self.target_class: str = ""
        self.target_conf: float = 0.0
        self.last_bbox: Optional[Tuple[int, int, int, int]] = None  # x1,y1,x2,y2
        self.lost_frames: int = 0
        self.MAX_LOST: int = 30
        self.is_tracking: bool = False

    def select(self, track_id: int, class_name: str, conf: float) -> None:
        """Select a new target to track."""
        self.target_id = track_id
        self.target_class = class_name
        self.target_conf = conf
        self.lost_frames = 0
        self.is_tracking = True
        log.info(f"Object Selected — ID:{track_id} class:{class_name} conf:{conf:.2f}")
        log.info("Tracking Started")

    def update(self, results: Optional[Any]) -> Optional[Tuple[int, int, int, int]]:
        """
        Find the selected track in the latest results.

        Args:
            results: Ultralytics Results object with .boxes.

        Returns:
            (x1, y1, x2, y2) bbox of the tracked object, or None if lost.
        """
        if not self.is_tracking or self.target_id is None or results is None:
            return None

        boxes = results.boxes
        if boxes is None or boxes.id is None:
            self.lost_frames += 1
            if self.lost_frames >= self.MAX_LOST:
                self._handle_lost()
            return None

        ids = boxes.id.cpu().numpy().astype(int)
        xyxys = boxes.xyxy.cpu().numpy().astype(int)
        confs = boxes.conf.cpu().numpy()

        for idx, tid in enumerate(ids):
            if tid == self.target_id:
                self.lost_frames = 0
                self.last_bbox = tuple(xyxys[idx])  # type: ignore
                self.target_conf = float(confs[idx])
                return self.last_bbox

        self.lost_frames += 1
        if self.lost_frames >= self.MAX_LOST:
            self._handle_lost()
        return self.last_bbox  # return last known position during brief occlusion

    def _handle_lost(self) -> None:
        """Called when target is definitively lost."""
        log.warning(f"Tracking Lost — ID:{self.target_id} class:{self.target_class}")
        self.is_tracking = False
        self.last_bbox = None

    def clear(self) -> None:
        """Deselect current target."""
        self.target_id = None
        self.is_tracking = False
        self.last_bbox = None
        self.lost_frames = 0


# ===========================================================================
# CameraManager
# ===========================================================================
class CameraManager:
    """
    Detects available cameras, handles switching, and reconnection.
    """

    def __init__(self) -> None:
        self.cap: Optional[cv2.VideoCapture] = None
        self.current_index: int = -1
        self.available_cameras: List[int] = []
        self._running: bool = False
        self._lock = threading.Lock()

    def scan_cameras(self) -> List[int]:
        """Scan for available camera indices."""
        found: List[int] = []
        for i in range(Config.CAMERA_MAX_INDEX):
            cap = cv2.VideoCapture(i, cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY)
            if cap.isOpened():
                found.append(i)
                cap.release()
        self.available_cameras = found
        log.info(f"Cameras found: {found}")
        return found

    def open(self, index: int) -> bool:
        """Open a camera by index."""
        with self._lock:
            self._close_internal()
            backend = cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY
            cap = cv2.VideoCapture(index, backend)
            if not cap.isOpened():
                log.error(f"Camera {index} unavailable.")
                return False
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, Config.FRAME_WIDTH)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, Config.FRAME_HEIGHT)
            cap.set(cv2.CAP_PROP_FPS, Config.TARGET_FPS)
            self.cap = cap
            self.current_index = index
            self._running = True
        log.info(f"Camera Started — index {index}")
        log.info(f"Camera Connected — {int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))}x"
                 f"{int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))}")
        return True

    def read(self) -> Tuple[bool, Optional[np.ndarray]]:
        """Read a frame from the current camera."""
        with self._lock:
            if self.cap is None or not self._running:
                return False, None
            ret, frame = self.cap.read()
        return ret, frame if ret else None

    def resolution(self) -> Tuple[int, int]:
        """Return (width, height) of the current camera."""
        if self.cap and self.cap.isOpened():
            w = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            h = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            return w, h
        return 0, 0

    def _close_internal(self) -> None:
        if self.cap is not None:
            self.cap.release()
            self.cap = None
        self._running = False

    def close(self) -> None:
        """Release the current camera."""
        with self._lock:
            self._close_internal()
        log.info("Camera Disconnected.")

    def is_opened(self) -> bool:
        with self._lock:
            return self.cap is not None and self.cap.isOpened()


# ===========================================================================
# Trainer
# ===========================================================================
class Trainer:
    """
    Wraps the Ultralytics training API.
    Emits progress via a callback dictionary.
    """

    def __init__(self) -> None:
        self._stop_requested: bool = False
        self.last_run_dir: Optional[Path] = None

    def train(
        self,
        data_yaml: str,
        base_weights: str,
        epochs: int,
        batch: int,
        lr: float,
        imgsz: int,
        project_name: str,
        on_epoch: Optional[Any] = None,
        on_complete: Optional[Any] = None,
        on_error: Optional[Any] = None,
    ) -> None:
        """
        Launch training. Intended to be run in a QThread.

        Args:
            data_yaml:    Path to data.yaml.
            base_weights: Starting weights (e.g. 'yolo11n.pt').
            epochs:       Number of epochs.
            batch:        Batch size.
            lr:           Initial learning rate.
            imgsz:        Input image size.
            project_name: Run directory name under Config.RUNS_DIR.
            on_epoch:     Callback(epoch, total, loss) called each epoch.
            on_complete:  Callback(best_weights_path) on success.
            on_error:     Callback(error_str) on failure.
        """
        if not ULTRALYTICS_AVAILABLE:
            if on_error:
                on_error("Ultralytics not installed.")
            return

        self._stop_requested = False
        log.info("Training Started")

        try:
            model = YOLO(base_weights)

            # Patch trainer callback to emit per-epoch progress
            _on_epoch = on_epoch  # closure capture

            def _epoch_end_callback(trainer: Any) -> None:
                if _on_epoch is None:
                    return
                ep = trainer.epoch + 1
                tot = trainer.epochs
                loss = float(trainer.loss.item()) if hasattr(trainer, "loss") else 0.0
                _on_epoch(ep, tot, loss)

            model.add_callback("on_train_epoch_end", _epoch_end_callback)

            results = model.train(
                data=data_yaml,
                epochs=epochs,
                batch=batch,
                lr0=lr,
                imgsz=imgsz,
                project=str(Config.RUNS_DIR),
                name=project_name,
                verbose=False,
                exist_ok=True,
            )

            # Locate best.pt
            best = Path(str(Config.RUNS_DIR)) / project_name / "weights" / "best.pt"
            if not best.exists():
                # Try to find it under save_dir
                save_dir = getattr(results, "save_dir", None)
                if save_dir:
                    best = Path(save_dir) / "weights" / "best.pt"

            self.last_run_dir = best.parent.parent if best.exists() else None

            log.info(f"Training Complete — best weights: {best}")
            if on_complete:
                on_complete(str(best))

        except Exception as e:
            msg = f"Training interrupted: {e}\n{traceback.format_exc()}"
            log.error(msg)
            if on_error:
                on_error(str(e))
        finally:
            gc.collect()
            if TORCH_AVAILABLE:
                torch.cuda.empty_cache()


# ===========================================================================
# Worker Threads
# ===========================================================================

class CameraWorker(QThread):
    """
    Continuously captures frames from CameraManager and emits them.
    Reconnects automatically on disconnection.
    """

    frame_ready = pyqtSignal(np.ndarray)
    fps_updated = pyqtSignal(float)
    status_changed = pyqtSignal(str)   # "connected" | "disconnected" | "reconnecting"
    resolution_changed = pyqtSignal(int, int)

    def __init__(self, camera: CameraManager, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.camera = camera
        self._running: bool = False
        self._pause: bool = False

    def run(self) -> None:
        self._running = True
        fps_counter = FPSCounter()
        reconnect_needed = False

        while self._running:
            if self._pause:
                time.sleep(0.05)
                continue

            if not self.camera.is_opened():
                if not reconnect_needed:
                    log.warning("Camera Disconnected.")
                    self.status_changed.emit("disconnected")
                    reconnect_needed = True
                log.info("Camera Reconnecting…")
                self.status_changed.emit("reconnecting")
                time.sleep(Config.CAMERA_RECONNECT_DELAY)
                self.camera.open(self.camera.current_index)
                if self.camera.is_opened():
                    log.info("Camera Reconnected.")
                    self.status_changed.emit("connected")
                    reconnect_needed = False
                continue

            ret, frame = self.camera.read()
            if not ret or frame is None:
                time.sleep(0.01)
                continue

            fps = fps_counter.tick()
            self.frame_ready.emit(frame.copy())
            self.fps_updated.emit(fps)

            w, h = self.camera.resolution()
            if w > 0:
                self.resolution_changed.emit(w, h)

    def stop(self) -> None:
        self._running = False
        self.wait(3000)

    def set_pause(self, paused: bool) -> None:
        self._pause = paused


class DetectionWorker(QThread):
    """
    Runs YOLO inference on frames pulled from a queue.
    Emits annotated frames and detection metadata.
    """

    annotated_frame = pyqtSignal(np.ndarray)
    detections_ready = pyqtSignal(object)   # Ultralytics Results
    fps_updated = pyqtSignal(float)

    def __init__(
        self,
        detector: YOLODetector,
        tracker: ObjectTracker,
        estimator: DistanceEstimator,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.detector = detector
        self.tracker = tracker
        self.estimator = estimator
        self.frame_queue: queue.Queue = queue.Queue(maxsize=Config.CAMERA_FRAME_QUEUE_SIZE)
        self._running: bool = False
        self.use_tracker: bool = True

    def push_frame(self, frame: np.ndarray) -> None:
        """Push a new frame, dropping the oldest if queue is full."""
        if self.frame_queue.full():
            try:
                self.frame_queue.get_nowait()
            except queue.Empty:
                pass
        try:
            self.frame_queue.put_nowait(frame)
        except queue.Full:
            pass

    def run(self) -> None:
        self._running = True
        fps_counter = FPSCounter()

        while self._running:
            try:
                frame = self.frame_queue.get(timeout=0.1)
            except queue.Empty:
                continue

            try:
                if self.use_tracker:
                    results = self.detector.detect_with_tracker(frame)
                else:
                    results = self.detector.detect(frame)
            except Exception as e:
                log.error(f"Inference error: {e}")
                continue

            if results is not None:
                annotated = self._draw(frame, results)
                self.detections_ready.emit(results)
                fps = fps_counter.tick()
                self.fps_updated.emit(fps)
                self.annotated_frame.emit(annotated)
            else:
                self.annotated_frame.emit(frame)

    def _draw(self, frame: np.ndarray, results: Any) -> np.ndarray:
        """Draw bounding boxes, labels, tracking highlights, and distance."""
        out = frame.copy()
        boxes = results.boxes
        if boxes is None:
            return out

        has_ids = boxes.id is not None
        xyxys = boxes.xyxy.cpu().numpy().astype(int)
        confs = boxes.conf.cpu().numpy()
        classes = boxes.cls.cpu().numpy().astype(int)
        ids = boxes.id.cpu().numpy().astype(int) if has_ids else [None] * len(xyxys)
        names = results.names

        tracked_bbox = self.tracker.update(results) if self.tracker.is_tracking else None

        for xyxy, conf, cls_id, tid in zip(xyxys, confs, classes, ids):
            x1, y1, x2, y2 = xyxy
            label = f"{names.get(int(cls_id), '?')} {conf:.2f}"
            if tid is not None:
                label = f"ID:{tid} {label}"

            is_target = (
                self.tracker.is_tracking and tid is not None
                and tid == self.tracker.target_id
            )
            color = Config.COLOR_TRACKING_BOX if is_target else Config.COLOR_DETECTION_BOX
            thickness = 3 if is_target else 2

            cv2.rectangle(out, (x1, y1), (x2, y2), color, thickness)

            # Label background
            (tw, th), _ = cv2.getTextSize(
                label, cv2.FONT_HERSHEY_SIMPLEX, Config.OVERLAY_FONT_SCALE, 1
            )
            cv2.rectangle(out, (x1, y1 - th - 6), (x1 + tw + 4, y1), color, -1)
            cv2.putText(
                out, label, (x1 + 2, y1 - 4),
                cv2.FONT_HERSHEY_SIMPLEX, Config.OVERLAY_FONT_SCALE,
                (255, 255, 255), Config.OVERLAY_THICKNESS,
            )

            if is_target:
                # Distance overlay
                pixel_w = x2 - x1
                dist = self.estimator.estimate(pixel_w)
                dist_label = f"Dist: {dist:.2f} m"
                cy_box = (y1 + y2) // 2
                cv2.putText(
                    out, dist_label, (x1, cy_box),
                    cv2.FONT_HERSHEY_SIMPLEX, Config.OVERLAY_FONT_SCALE,
                    (0, 255, 255), Config.OVERLAY_THICKNESS,
                )

        return out

    def stop(self) -> None:
        self._running = False
        self.wait(3000)


class TrainingWorker(QThread):
    """Runs Trainer.train() in a background thread and relays callbacks."""

    epoch_progress = pyqtSignal(int, int, float)   # epoch, total, loss
    training_complete = pyqtSignal(str)             # best weights path
    training_error = pyqtSignal(str)

    def __init__(self, trainer: Trainer, train_kwargs: Dict[str, Any], parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.trainer = trainer
        self.train_kwargs = train_kwargs

    def run(self) -> None:
        self.trainer.train(
            **self.train_kwargs,
            on_epoch=lambda ep, tot, loss: self.epoch_progress.emit(ep, tot, loss),
            on_complete=lambda path: self.training_complete.emit(path),
            on_error=lambda err: self.training_error.emit(err),
        )


# ===========================================================================
# FPS Counter (utility)
# ===========================================================================
class FPSCounter:
    """Rolling-window FPS estimator."""

    def __init__(self, window: int = 30) -> None:
        self._times: queue.deque = __import__("collections").deque(maxlen=window)  # type: ignore
        self._last = time.perf_counter()

    def tick(self) -> float:
        now = time.perf_counter()
        self._times.append(now - self._last)
        self._last = now
        if len(self._times) < 2:
            return 0.0
        return 1.0 / (sum(self._times) / len(self._times))


# ===========================================================================
# BBoxDrawWidget — camera view with rubber-band drawing support
# ===========================================================================
class BBoxDrawWidget(QLabel):
    """
    A QLabel subclass that supports mouse-driven bounding box drawing
    and click-to-select for tracking.
    """

    box_drawn = pyqtSignal(QRect)       # emitted when user finishes drawing
    point_clicked = pyqtSignal(QPoint)  # emitted when user clicks (for tracking select)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self._drawing: bool = False
        self._draw_mode: bool = False   # True = draw boxes; False = click to track
        self._origin: QPoint = QPoint()
        self._rubber_band: QRubberBand = QRubberBand(QRubberBand.Rectangle, self)

    def set_draw_mode(self, enabled: bool) -> None:
        """Switch between draw mode and click-to-track mode."""
        self._draw_mode = enabled
        self.setCursor(Qt.CrossCursor if enabled else Qt.ArrowCursor)

    def mousePressEvent(self, event: Any) -> None:  # type: ignore
        if event.button() == Qt.LeftButton:
            if self._draw_mode:
                self._origin = event.pos()
                self._rubber_band.setGeometry(QRect(self._origin, QSize()))
                self._rubber_band.show()
                self._drawing = True
            else:
                self.point_clicked.emit(event.pos())

    def mouseMoveEvent(self, event: Any) -> None:  # type: ignore
        if self._drawing:
            self._rubber_band.setGeometry(
                QRect(self._origin, event.pos()).normalized()
            )

    def mouseReleaseEvent(self, event: Any) -> None:  # type: ignore
        if event.button() == Qt.LeftButton and self._drawing:
            self._rubber_band.hide()
            self._drawing = False
            rect = QRect(self._origin, event.pos()).normalized()
            if rect.width() > 5 and rect.height() > 5:
                self.box_drawn.emit(rect)


# ===========================================================================
# Calibration Dialog
# ===========================================================================
class CalibrationDialog(QDialog):
    """Dialog for calibrating monocular distance estimation."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Distance Calibration")
        self.setMinimumWidth(380)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        info = QLabel(
            "Place an object of known width at a known distance.\n"
            "Draw its bounding box, then enter the values below."
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        grid = QGridLayout()
        grid.addWidget(QLabel("Known object width (m):"), 0, 0)
        self.spin_width = QDoubleSpinBox()
        self.spin_width.setRange(0.01, 10.0)
        self.spin_width.setSingleStep(0.05)
        self.spin_width.setValue(Config.DEFAULT_KNOWN_WIDTH_M)
        grid.addWidget(self.spin_width, 0, 1)

        grid.addWidget(QLabel("Pixel width of drawn box:"), 1, 0)
        self.spin_px = QSpinBox()
        self.spin_px.setRange(1, 5000)
        self.spin_px.setValue(200)
        grid.addWidget(self.spin_px, 1, 1)

        grid.addWidget(QLabel("True distance to object (m):"), 2, 0)
        self.spin_dist = QDoubleSpinBox()
        self.spin_dist.setRange(0.1, 100.0)
        self.spin_dist.setSingleStep(0.1)
        self.spin_dist.setValue(1.0)
        grid.addWidget(self.spin_dist, 2, 1)

        layout.addLayout(grid)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self) -> Tuple[float, int, float]:
        return (
            self.spin_width.value(),
            self.spin_px.value(),
            self.spin_dist.value(),
        )


# ===========================================================================
# YOLOAssistedLabelDialog
# ===========================================================================
class YOLOAssistedLabelDialog(QDialog):
    """
    Shows YOLO-predicted boxes for a frozen frame.
    User can accept, modify class name, or reject each prediction.
    """

    def __init__(
        self,
        frame: np.ndarray,
        results: Any,
        class_names: List[str],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("YOLO-Assisted Labelling")
        self.setMinimumSize(900, 600)
        self._frame = frame
        self._results = results
        self._class_names = class_names
        self.accepted_boxes: List[Tuple[int, float, float, float, float]] = []
        self._box_widgets: List[Dict[str, Any]] = []
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QHBoxLayout(self)

        # Left: annotated frame preview
        self._img_label = QLabel()
        self._img_label.setMinimumSize(560, 420)
        self._img_label.setAlignment(Qt.AlignCenter)
        self._img_label.setStyleSheet("background-color: #000010;")
        layout.addWidget(self._img_label, 3)

        # Right: box list
        right = QVBoxLayout()
        right.addWidget(QLabel("<b>Predicted Boxes</b>"))

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        container = QWidget()
        self._box_layout = QVBoxLayout(container)
        scroll.setWidget(container)
        right.addWidget(scroll)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._on_accept)
        btns.rejected.connect(self.reject)
        right.addWidget(btns)

        layout.addLayout(right, 2)

        self._populate_boxes()
        self._refresh_image()

    def _populate_boxes(self) -> None:
        boxes = self._results.boxes
        if boxes is None:
            return
        xyxys = boxes.xyxy.cpu().numpy().astype(int)
        confs = boxes.conf.cpu().numpy()
        classes = boxes.cls.cpu().numpy().astype(int)
        names = self._results.names

        for i, (xyxy, conf, cls_id) in enumerate(zip(xyxys, confs, classes)):
            row = QFrame()
            row.setFrameShape(QFrame.StyledPanel)
            row_layout = QHBoxLayout(row)

            chk = QCheckBox("Accept")
            chk.setChecked(True)

            lbl_info = QLabel(
                f"#{i} {names.get(int(cls_id), '?')} {conf:.2f}"
            )

            cls_edit = QLineEdit(names.get(int(cls_id), "object"))
            cls_edit.setPlaceholderText("Class name")
            cls_edit.setMaximumWidth(120)

            row_layout.addWidget(chk)
            row_layout.addWidget(lbl_info)
            row_layout.addWidget(QLabel("→"))
            row_layout.addWidget(cls_edit)

            self._box_layout.addWidget(row)
            self._box_widgets.append({
                "check": chk,
                "cls_edit": cls_edit,
                "xyxy": xyxy,
                "conf": conf,
            })

    def _refresh_image(self) -> None:
        img = self._frame.copy()
        h, w = img.shape[:2]
        for widget in self._box_widgets:
            if widget["check"].isChecked():
                x1, y1, x2, y2 = widget["xyxy"]
                cv2.rectangle(img, (x1, y1), (x2, y2), (0, 255, 100), 2)
        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        qimg = QImage(rgb.data, w, h, w * 3, QImage.Format_RGB888)
        self._img_label.setPixmap(
            QPixmap.fromImage(qimg).scaled(
                self._img_label.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
            )
        )

    def _on_accept(self) -> None:
        h, w = self._frame.shape[:2]
        for widget in self._box_widgets:
            if not widget["check"].isChecked():
                continue
            x1, y1, x2, y2 = widget["xyxy"]
            cx = ((x1 + x2) / 2) / w
            cy = ((y1 + y2) / 2) / h
            bw = (x2 - x1) / w
            bh = (y2 - y1) / h
            cls_name = widget["cls_edit"].text().strip() or "object"
            self.accepted_boxes.append((cls_name, cx, cy, bw, bh))
        self.accept()


# ===========================================================================
# MainWindow
# ===========================================================================
class MainWindow(QMainWindow):
    """
    Primary application window.
    Manages all widgets, worker threads, signals, and application logic.
    """

    # Internal signals for thread-safe GUI updates
    _log_signal = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"{Config.APP_NAME} v{Config.APP_VERSION}")
        self.setMinimumSize(Config.WINDOW_MIN_WIDTH, Config.WINDOW_MIN_HEIGHT)

        # Core objects
        self.camera = CameraManager()
        self.detector = YOLODetector()
        self.tracker = ObjectTracker()
        self.estimator = DistanceEstimator()
        self.dataset_mgr = DatasetManager()
        self.trainer = Trainer()
        self.robotics = RoboticsInterface()

        # State
        self.mode: AppMode = AppMode.IDLE
        self._current_frame: Optional[np.ndarray] = None
        self._frozen_frame: Optional[np.ndarray] = None   # for dataset capture
        self._fps_display: float = 0.0

        # Workers
        self.camera_worker: Optional[CameraWorker] = None
        self.detection_worker: Optional[DetectionWorker] = None
        self.training_worker: Optional[TrainingWorker] = None

        # Connect logger to GUI
        log.set_gui_callback(self._receive_log)

        self._build_ui()
        self._connect_signals()
        self._scan_cameras_async()
        self._load_default_model()

        log.info(f"{Config.APP_NAME} {Config.APP_VERSION} started.")

    # ── UI Construction ───────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        """Construct all widgets and layout."""
        self.setStyleSheet(Config.STYLESHEET)

        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setSpacing(4)
        root_layout.setContentsMargins(6, 6, 6, 4)

        # Toolbar
        self._build_toolbar()

        # Main splitter: video | controls
        splitter_h = QSplitter(Qt.Horizontal)

        # Video pane
        self._video_label = BBoxDrawWidget()
        self._video_label.setObjectName("lbl_video")
        self._video_label.setAlignment(Qt.AlignCenter)
        self._video_label.setText("No Camera Feed")
        self._video_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._video_label.setMinimumSize(640, 480)
        splitter_h.addWidget(self._video_label)

        # Controls pane
        controls_widget = self._build_controls_panel()
        controls_widget.setMaximumWidth(340)
        splitter_h.addWidget(controls_widget)
        splitter_h.setStretchFactor(0, 4)
        splitter_h.setStretchFactor(1, 1)

        # Main vertical splitter: top (video+controls) | log panel
        splitter_v = QSplitter(Qt.Vertical)
        splitter_v.addWidget(splitter_h)

        # Log panel
        log_widget = self._build_log_panel()
        splitter_v.addWidget(log_widget)
        splitter_v.setStretchFactor(0, 4)
        splitter_v.setStretchFactor(1, 1)

        root_layout.addWidget(splitter_v)

        # Status bar
        self._build_status_bar()

    def _build_toolbar(self) -> None:
        tb = QToolBar("Main Toolbar")
        tb.setMovable(False)
        tb.setIconSize(QSize(20, 20))
        self.addToolBar(tb)

        self._btn_start_cam = QPushButton("▶ Start Camera")
        self._btn_start_cam.setObjectName("btn_start_cam")
        tb.addWidget(self._btn_start_cam)

        self._btn_stop_cam = QPushButton("■ Stop Camera")
        self._btn_stop_cam.setObjectName("btn_stop_cam")
        self._btn_stop_cam.setEnabled(False)
        tb.addWidget(self._btn_stop_cam)

        tb.addSeparator()

        self._btn_train_mode = QPushButton("🎓 Training Mode")
        self._btn_train_mode.setObjectName("btn_train_mode")
        tb.addWidget(self._btn_train_mode)

        self._btn_detect_mode = QPushButton("🔍 Detection Mode")
        self._btn_detect_mode.setObjectName("btn_detect_mode")
        tb.addWidget(self._btn_detect_mode)

        tb.addSeparator()

        self._btn_load_weights = QPushButton("📂 Load Weights")
        self._btn_load_weights.setObjectName("btn_load_weights")
        tb.addWidget(self._btn_load_weights)

        tb.addSeparator()

        self._lbl_gpu = QLabel()
        self._lbl_gpu.setStyleSheet("padding: 4px 10px; border-radius: 4px;")
        self._update_gpu_label()
        tb.addWidget(self._lbl_gpu)

    def _update_gpu_label(self) -> None:
        if self.detector.device == "cuda":
            self._lbl_gpu.setText("⚡ GPU")
            self._lbl_gpu.setStyleSheet(
                "color: #88ffbb; background-color: #1a3a2e; "
                "border: 1px solid #27ae60; border-radius: 4px; padding: 4px 10px;"
            )
        else:
            self._lbl_gpu.setText("💻 CPU")
            self._lbl_gpu.setStyleSheet(
                "color: #ffd080; background-color: #3a2a0a; "
                "border: 1px solid #f39c12; border-radius: 4px; padding: 4px 10px;"
            )

    def _build_controls_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setSpacing(6)

        # Tabs: Detection / Training / Dataset
        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_detection_tab(), "Detection")
        self._tabs.addTab(self._build_training_tab(), "Training")
        self._tabs.addTab(self._build_dataset_tab(), "Dataset")
        layout.addWidget(self._tabs)

        layout.addStretch()
        return panel

    def _build_detection_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        # Camera group
        grp_cam = QGroupBox("Camera")
        cam_layout = QGridLayout(grp_cam)

        cam_layout.addWidget(QLabel("Camera:"), 0, 0)
        self._combo_camera = QComboBox()
        cam_layout.addWidget(self._combo_camera, 0, 1)

        self._btn_refresh_cams = QPushButton("⟳ Refresh")
        cam_layout.addWidget(self._btn_refresh_cams, 0, 2)

        layout.addWidget(grp_cam)

        # YOLO settings group
        grp_yolo = QGroupBox("YOLO Settings")
        yolo_layout = QGridLayout(grp_yolo)

        yolo_layout.addWidget(QLabel("Confidence:"), 0, 0)
        self._slider_conf = QSlider(Qt.Horizontal)
        self._slider_conf.setRange(1, 99)
        self._slider_conf.setValue(int(Config.DEFAULT_CONF * 100))
        self._lbl_conf_val = QLabel(f"{Config.DEFAULT_CONF:.2f}")
        yolo_layout.addWidget(self._slider_conf, 0, 1)
        yolo_layout.addWidget(self._lbl_conf_val, 0, 2)

        yolo_layout.addWidget(QLabel("IOU:"), 1, 0)
        self._slider_iou = QSlider(Qt.Horizontal)
        self._slider_iou.setRange(1, 99)
        self._slider_iou.setValue(int(Config.DEFAULT_IOU * 100))
        self._lbl_iou_val = QLabel(f"{Config.DEFAULT_IOU:.2f}")
        yolo_layout.addWidget(self._slider_iou, 1, 1)
        yolo_layout.addWidget(self._lbl_iou_val, 1, 2)

        yolo_layout.addWidget(QLabel("Image size:"), 2, 0)
        self._combo_imgsz = QComboBox()
        for sz in [320, 416, 480, 640, 768, 1024, 1280]:
            self._combo_imgsz.addItem(str(sz), sz)
        self._combo_imgsz.setCurrentText(str(Config.DEFAULT_IMGSZ))
        yolo_layout.addWidget(self._combo_imgsz, 2, 1, 1, 2)

        layout.addWidget(grp_yolo)

        # Tracking / Distance group
        grp_track = QGroupBox("Tracking & Distance")
        track_layout = QGridLayout(grp_track)

        self._lbl_track_status = QLabel("Not tracking")
        self._lbl_track_status.setStyleSheet("color: #8090b0;")
        track_layout.addWidget(QLabel("Status:"), 0, 0)
        track_layout.addWidget(self._lbl_track_status, 0, 1)

        self._lbl_track_id = QLabel("—")
        track_layout.addWidget(QLabel("Track ID:"), 1, 0)
        track_layout.addWidget(self._lbl_track_id, 1, 1)

        self._lbl_distance = QLabel("— m")
        self._lbl_distance.setStyleSheet("font-size: 16px; font-weight: bold; color: #ffd080;")
        track_layout.addWidget(QLabel("Distance:"), 2, 0)
        track_layout.addWidget(self._lbl_distance, 2, 1)

        self._btn_calibrate = QPushButton("⚖ Calibrate Distance")
        track_layout.addWidget(self._btn_calibrate, 3, 0, 1, 2)

        self._btn_clear_track = QPushButton("✖ Clear Tracking")
        track_layout.addWidget(self._btn_clear_track, 4, 0, 1, 2)

        layout.addWidget(grp_track)
        layout.addStretch()
        return tab

    def _build_training_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        grp = QGroupBox("Training Configuration")
        g_layout = QGridLayout(grp)

        g_layout.addWidget(QLabel("Epochs:"), 0, 0)
        self._spin_epochs = QSpinBox()
        self._spin_epochs.setRange(1, 1000)
        self._spin_epochs.setValue(Config.DEFAULT_EPOCHS)
        g_layout.addWidget(self._spin_epochs, 0, 1)

        g_layout.addWidget(QLabel("Batch size:"), 1, 0)
        self._spin_batch = QSpinBox()
        self._spin_batch.setRange(1, 256)
        self._spin_batch.setValue(Config.DEFAULT_BATCH)
        g_layout.addWidget(self._spin_batch, 1, 1)

        g_layout.addWidget(QLabel("Learning rate:"), 2, 0)
        self._spin_lr = QDoubleSpinBox()
        self._spin_lr.setRange(0.00001, 0.1)
        self._spin_lr.setSingleStep(0.001)
        self._spin_lr.setDecimals(5)
        self._spin_lr.setValue(Config.DEFAULT_LR)
        g_layout.addWidget(self._spin_lr, 2, 1)

        g_layout.addWidget(QLabel("Image size:"), 3, 0)
        self._combo_train_imgsz = QComboBox()
        for sz in [320, 416, 480, 640, 768, 1024]:
            self._combo_train_imgsz.addItem(str(sz), sz)
        self._combo_train_imgsz.setCurrentText("640")
        g_layout.addWidget(self._combo_train_imgsz, 3, 1)

        g_layout.addWidget(QLabel("Base weights:"), 4, 0)
        self._lbl_base_weights = QLabel("yolo11n.pt")
        self._lbl_base_weights.setStyleSheet("color: #7eb3ff;")
        g_layout.addWidget(self._lbl_base_weights, 4, 1)

        layout.addWidget(grp)

        # Progress
        grp_prog = QGroupBox("Training Progress")
        prog_layout = QVBoxLayout(grp_prog)

        self._lbl_epoch_info = QLabel("Epoch: — / —")
        prog_layout.addWidget(self._lbl_epoch_info)

        self._lbl_loss_info = QLabel("Loss: —")
        prog_layout.addWidget(self._lbl_loss_info)

        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        prog_layout.addWidget(self._progress_bar)

        layout.addWidget(grp_prog)

        self._btn_start_training = QPushButton("🚀 Start Training")
        self._btn_start_training.setObjectName("btn_start_training")
        self._btn_start_training.setEnabled(False)
        layout.addWidget(self._btn_start_training)

        self._btn_stop_training = QPushButton("⏹ Stop Training")
        self._btn_stop_training.setEnabled(False)
        layout.addWidget(self._btn_stop_training)

        layout.addStretch()
        return tab

    def _build_dataset_tab(self) -> QWidget:
        """
        Dataset collection tab.

        Workflow:
          1. Set project name → Create / Open Project.
          2. Enter a class name.
          3. Capture Frame  → camera feed freezes.
          4. Click "Draw Box" → drag on the image to draw a region.
          5. Repeat step 4 for every object in the frame (multiple boxes per image).
          6. Click "✅ Save Image" to write all boxes + the frame to disk.
          7. Click "🗑 Discard" to throw away the current frame and start over.
        """
        tab = QWidget()
        layout = QVBoxLayout(tab)

        # ── Project setup ─────────────────────────────────────────────────────
        grp_proj = QGroupBox("Project")
        proj_layout = QGridLayout(grp_proj)
        proj_layout.addWidget(QLabel("Project name:"), 0, 0)
        self._edit_project = QLineEdit("custom_dataset")
        proj_layout.addWidget(self._edit_project, 0, 1)

        proj_layout.addWidget(QLabel("Train split:"), 1, 0)
        self._spin_split = QDoubleSpinBox()
        self._spin_split.setRange(0.5, 0.95)
        self._spin_split.setSingleStep(0.05)
        self._spin_split.setDecimals(2)
        self._spin_split.setValue(Config.DEFAULT_TRAIN_SPLIT)
        proj_layout.addWidget(self._spin_split, 1, 1)

        self._btn_create_project = QPushButton("📁 Create / Open Project")
        proj_layout.addWidget(self._btn_create_project, 2, 0, 1, 2)
        layout.addWidget(grp_proj)

        # ── Class selector ────────────────────────────────────────────────────
        grp_class = QGroupBox("Class")
        cls_layout = QHBoxLayout(grp_class)
        self._edit_class_name = QLineEdit()
        self._edit_class_name.setPlaceholderText("Enter class name…")
        self._btn_add_class = QPushButton("+ Add")
        cls_layout.addWidget(self._edit_class_name)
        cls_layout.addWidget(self._btn_add_class)
        layout.addWidget(grp_class)

        # ── Manual region selection ───────────────────────────────────────────
        grp_label = QGroupBox("Manual Region Selection")
        lbl_layout = QVBoxLayout(grp_label)

        hint = QLabel(
            "① Capture a frame.\n"
            "② Click \"Draw Box\" and drag on the image.\n"
            "③ Repeat for every object in the frame.\n"
            "④ Save Image — all boxes are written at once."
        )
        hint.setStyleSheet("color: #8090b0; font-size: 11px;")
        hint.setWordWrap(True)
        lbl_layout.addWidget(hint)

        self._btn_freeze_frame = QPushButton("📸 Capture Frame")
        self._btn_freeze_frame.setToolTip("Freeze the live feed for labelling")
        lbl_layout.addWidget(self._btn_freeze_frame)

        self._btn_manual_label = QPushButton("✏ Draw Box")
        self._btn_manual_label.setToolTip(
            "Click then drag on the image to draw a bounding box"
        )
        self._btn_manual_label.setEnabled(False)
        lbl_layout.addWidget(self._btn_manual_label)

        # Pending-box counter shown while labelling
        self._lbl_pending_boxes = QLabel("Boxes drawn: 0")
        self._lbl_pending_boxes.setStyleSheet("color: #ffd080; font-size: 12px;")
        lbl_layout.addWidget(self._lbl_pending_boxes)

        btn_row = QHBoxLayout()
        self._btn_save_image = QPushButton("✅ Save Image")
        self._btn_save_image.setEnabled(False)
        self._btn_save_image.setStyleSheet(
            "background-color: #1a3a2e; border-color: #27ae60; color: #88ffbb;"
        )
        self._btn_discard_image = QPushButton("🗑 Discard")
        self._btn_discard_image.setEnabled(False)
        self._btn_discard_image.setStyleSheet(
            "background-color: #3a1a1a; border-color: #e74c3c; color: #ff8888;"
        )
        btn_row.addWidget(self._btn_save_image)
        btn_row.addWidget(self._btn_discard_image)
        lbl_layout.addLayout(btn_row)

        layout.addWidget(grp_label)

        # ── Dataset statistics ────────────────────────────────────────────────
        grp_stats = QGroupBox("Dataset Statistics")
        stats_layout = QGridLayout(grp_stats)
        self._lbl_stat_train = QLabel("Train images: 0")
        self._lbl_stat_val = QLabel("Val images:   0")
        self._lbl_stat_total = QLabel("Total:        0")
        self._lbl_stat_classes = QLabel("Classes:      []")
        stats_layout.addWidget(self._lbl_stat_train, 0, 0)
        stats_layout.addWidget(self._lbl_stat_val, 1, 0)
        stats_layout.addWidget(self._lbl_stat_total, 2, 0)
        stats_layout.addWidget(self._lbl_stat_classes, 3, 0)
        self._btn_refresh_stats = QPushButton("⟳ Refresh Stats")
        stats_layout.addWidget(self._btn_refresh_stats, 4, 0)
        layout.addWidget(grp_stats)

        layout.addStretch()
        return tab

    def _build_log_panel(self) -> QWidget:
        panel = QGroupBox("Application Log")
        layout = QVBoxLayout(panel)
        self._log_view = QTextEdit()
        self._log_view.setReadOnly(True)
        self._log_view.setMaximumHeight(160)
        layout.addWidget(self._log_view)
        return panel

    def _build_status_bar(self) -> None:
        sb: QStatusBar = self.statusBar()
        self._sb_mode = QLabel("Mode: Idle")
        self._sb_cam = QLabel("Camera: None")
        self._sb_fps = QLabel("FPS: —")
        self._sb_res = QLabel("Res: —")
        for lbl in (self._sb_mode, self._sb_cam, self._sb_fps, self._sb_res):
            lbl.setStyleSheet("padding: 0 8px;")
            sb.addWidget(lbl)

    # ── Signal Wiring ─────────────────────────────────────────────────────────

    def _connect_signals(self) -> None:
        # Logger signal (thread-safe GUI log)
        self._log_signal.connect(self._append_log)

        # Toolbar
        self._btn_start_cam.clicked.connect(self._on_start_camera)
        self._btn_stop_cam.clicked.connect(self._on_stop_camera)
        self._btn_train_mode.clicked.connect(self._on_switch_training_mode)
        self._btn_detect_mode.clicked.connect(self._on_switch_detection_mode)
        self._btn_load_weights.clicked.connect(self._on_load_weights)

        # Detection tab
        self._btn_refresh_cams.clicked.connect(self._scan_cameras_async)
        self._slider_conf.valueChanged.connect(self._on_conf_changed)
        self._slider_iou.valueChanged.connect(self._on_iou_changed)
        self._combo_imgsz.currentIndexChanged.connect(self._on_imgsz_changed)
        self._btn_calibrate.clicked.connect(self._on_calibrate)
        self._btn_clear_track.clicked.connect(self._on_clear_tracking)

        # Video label interactions
        self._video_label.point_clicked.connect(self._on_video_clicked)
        self._video_label.box_drawn.connect(self._on_box_drawn)

        # Training tab
        self._btn_start_training.clicked.connect(self._on_start_training)
        self._btn_stop_training.clicked.connect(self._on_stop_training)

        # Dataset tab
        self._btn_create_project.clicked.connect(self._on_create_project)
        self._btn_freeze_frame.clicked.connect(self._on_freeze_frame)
        self._btn_manual_label.clicked.connect(self._on_draw_next_box)
        self._btn_save_image.clicked.connect(self._on_save_labelled_image)
        self._btn_discard_image.clicked.connect(self._on_discard_labelled_image)
        self._btn_add_class.clicked.connect(self._on_add_class)
        self._btn_refresh_stats.clicked.connect(self._on_refresh_stats)

        # Status timer
        self._status_timer = QTimer(self)
        self._status_timer.timeout.connect(self._on_status_timer)
        self._status_timer.start(Config.STATUS_UPDATE_INTERVAL_MS)

    # ── Async Camera Scanning ─────────────────────────────────────────────────

    def _scan_cameras_async(self) -> None:
        def _scan() -> None:
            cams = self.camera.scan_cameras()
            self._combo_camera.clear()
            for idx in cams:
                self._combo_camera.addItem(f"Camera {idx}", idx)
            if not cams:
                self._combo_camera.addItem("No cameras found", -1)
        t = threading.Thread(target=_scan, daemon=True)
        t.start()

    def _load_default_model(self) -> None:
        def _load() -> None:
            success = self.detector.load()
            if success:
                self._update_gpu_label()
        t = threading.Thread(target=_load, daemon=True)
        t.start()

    # ── Camera Slots ──────────────────────────────────────────────────────────

    @pyqtSlot()
    def _on_start_camera(self) -> None:
        idx = self._combo_camera.currentData()
        if idx is None or idx < 0:
            QMessageBox.warning(self, "No Camera", "No camera selected or available.")
            return
        if self.camera_worker and self.camera_worker.isRunning():
            self.camera_worker.stop()

        ok = self.camera.open(idx)
        if not ok:
            QMessageBox.critical(self, "Camera Error", f"Cannot open camera {idx}.")
            return

        self.camera_worker = CameraWorker(self.camera)
        self.camera_worker.frame_ready.connect(self._on_new_frame)
        self.camera_worker.fps_updated.connect(self._on_fps_updated)
        self.camera_worker.status_changed.connect(self._on_cam_status)
        self.camera_worker.resolution_changed.connect(self._on_resolution_changed)
        self.camera_worker.start()

        self._btn_start_cam.setEnabled(False)
        self._btn_stop_cam.setEnabled(True)
        self._sb_cam.setText(f"Camera: {idx}")

        # Start detection worker if model loaded
        self._start_detection_worker()

    @pyqtSlot()
    def _on_stop_camera(self) -> None:
        self._stop_detection_worker()
        if self.camera_worker:
            self.camera_worker.stop()
            self.camera_worker = None
        self.camera.close()
        self._btn_start_cam.setEnabled(True)
        self._btn_stop_cam.setEnabled(False)
        self._sb_cam.setText("Camera: None")
        self._video_label.setText("No Camera Feed")

    @pyqtSlot(np.ndarray)
    def _on_new_frame(self, frame: np.ndarray) -> None:
        self._current_frame = frame
        if self.detection_worker and self.detection_worker.isRunning():
            self.detection_worker.push_frame(frame)
        else:
            # Show raw frame when no detection active
            self._display_frame(frame)

    @pyqtSlot(float)
    def _on_fps_updated(self, fps: float) -> None:
        self._fps_display = fps
        self._sb_fps.setText(f"FPS: {fps:.1f}")

    @pyqtSlot(str)
    def _on_cam_status(self, status: str) -> None:
        self._sb_cam.setText(f"Camera: {status}")

    @pyqtSlot(int, int)
    def _on_resolution_changed(self, w: int, h: int) -> None:
        self._sb_res.setText(f"Res: {w}×{h}")

    # ── Detection Worker ──────────────────────────────────────────────────────

    def _start_detection_worker(self) -> None:
        if self.detector.model is None:
            log.warning("Model not loaded, skipping detection worker.")
            return
        if self.detection_worker and self.detection_worker.isRunning():
            return
        self.detection_worker = DetectionWorker(self.detector, self.tracker, self.estimator)
        self.detection_worker.annotated_frame.connect(self._display_frame)
        self.detection_worker.detections_ready.connect(self._on_detections_ready)
        self.detection_worker.fps_updated.connect(self._on_detection_fps)
        self.detection_worker.start()

    def _stop_detection_worker(self) -> None:
        if self.detection_worker:
            self.detection_worker.stop()
            self.detection_worker = None

    @pyqtSlot(object)
    def _on_detections_ready(self, results: Any) -> None:
        """Update tracking info and distance display."""
        if self.tracker.is_tracking:
            bbox = self.tracker.update(results)
            if bbox:
                x1, y1, x2, y2 = bbox
                px_w = x2 - x1
                dist = self.estimator.estimate(px_w)
                self._lbl_distance.setText(f"{dist:.2f} m")
                log.debug(f"Distance Updated: {dist:.2f} m")
                self._lbl_track_status.setText("✅ Tracking")
                self._lbl_track_status.setStyleSheet("color: #88ffbb;")
                self._lbl_track_id.setText(str(self.tracker.target_id))
            else:
                if not self.tracker.is_tracking:
                    self._lbl_track_status.setText("❌ Target Lost")
                    self._lbl_track_status.setStyleSheet("color: #ff8888;")
                    self._lbl_distance.setText("— m")

    @pyqtSlot(float)
    def _on_detection_fps(self, fps: float) -> None:
        self._sb_fps.setText(f"Inf FPS: {fps:.1f}")

    # ── Frame Display ─────────────────────────────────────────────────────────

    @pyqtSlot(np.ndarray)
    def _display_frame(self, frame: np.ndarray) -> None:
        """Convert and display a BGR frame in the video label."""
        h, w = frame.shape[:2]
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        qimg = QImage(rgb.data, w, h, w * 3, QImage.Format_RGB888)
        pixmap = QPixmap.fromImage(qimg).scaled(
            self._video_label.size(),
            Qt.KeepAspectRatio,
            Qt.SmoothTransformation,
        )
        self._video_label.setPixmap(pixmap)

    # ── Click-to-Track ────────────────────────────────────────────────────────

    @pyqtSlot(QPoint)
    def _on_video_clicked(self, pt: QPoint) -> None:
        """Select the detection box under the click for tracking."""
        if self.mode != AppMode.DETECTION:
            return
        if not self.detection_worker or not self.detection_worker.isRunning():
            return

        # Map widget coords to frame coords
        frame = self._current_frame
        if frame is None:
            return
        lbl_w, lbl_h = self._video_label.width(), self._video_label.height()
        f_h, f_w = frame.shape[:2]

        # Account for aspect-ratio scaling
        scale = min(lbl_w / f_w, lbl_h / f_h)
        off_x = (lbl_w - f_w * scale) / 2
        off_y = (lbl_h - f_h * scale) / 2
        fx = int((pt.x() - off_x) / scale)
        fy = int((pt.y() - off_y) / scale)

        # Ask detection worker's last results
        results = getattr(self.detection_worker, "_last_results", None)
        if results is None:
            # Try to run a fresh detection on the frozen frame
            results = self.detector.detect_with_tracker(frame)

        if results is None or results.boxes is None or results.boxes.id is None:
            log.warning("No tracked objects to select.")
            return

        boxes = results.boxes
        xyxys = boxes.xyxy.cpu().numpy().astype(int)
        ids = boxes.id.cpu().numpy().astype(int)
        confs = boxes.conf.cpu().numpy()
        classes = boxes.cls.cpu().numpy().astype(int)
        names = results.names

        for xyxy, tid, conf, cls_id in zip(xyxys, ids, confs, classes):
            x1, y1, x2, y2 = xyxy
            if x1 <= fx <= x2 and y1 <= fy <= y2:
                cls_name = names.get(int(cls_id), "unknown")
                self.tracker.select(int(tid), cls_name, float(conf))
                self._lbl_track_status.setText("✅ Tracking")
                self._lbl_track_status.setStyleSheet("color: #88ffbb;")
                self._lbl_track_id.setText(str(tid))
                break

    # ── Mode Switching ────────────────────────────────────────────────────────

    @pyqtSlot()
    def _on_switch_training_mode(self) -> None:
        if self.mode == AppMode.TRAINING:
            log.info("Already in Training Mode.")
            return
        reply = QMessageBox.question(
            self,
            "Switch to Training Mode",
            "Switch to Training Mode?\n\nDetection and tracking will be paused.",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        self._stop_detection_worker()
        self.tracker.clear()
        self.mode = AppMode.TRAINING
        self._sb_mode.setText("Mode: Training")
        self._tabs.setCurrentIndex(2)  # Dataset tab
        self._btn_start_training.setEnabled(True)
        self._video_label.set_draw_mode(False)
        log.info("Switched to Training Mode.")

    @pyqtSlot()
    def _on_switch_detection_mode(self) -> None:
        if self.mode == AppMode.DETECTION:
            log.info("Already in Detection Mode.")
            return
        reply = QMessageBox.question(
            self,
            "Switch to Detection Mode",
            "Switch to Detection Mode?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        self._enter_detection_mode()

    def _enter_detection_mode(self) -> None:
        """Internal helper — enter detection mode unconditionally."""
        self.mode = AppMode.DETECTION
        self._sb_mode.setText("Mode: Detection")
        self._tabs.setCurrentIndex(0)
        self._video_label.set_draw_mode(False)
        if self.camera.is_opened() and self.detector.model is not None:
            self._start_detection_worker()
        log.info("Switched to Detection Mode.")

    # ── Load Weights ──────────────────────────────────────────────────────────

    @pyqtSlot()
    def _on_load_weights(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select YOLO Weights", str(Config.RUNS_DIR), "PyTorch weights (*.pt)"
        )
        if not path:
            return
        ok = self.detector.reload_weights(path)
        if ok:
            self._lbl_base_weights.setText(Path(path).name)
            self._update_gpu_label()
            QMessageBox.information(self, "Weights Loaded", f"Weights loaded:\n{path}")
        else:
            QMessageBox.critical(self, "Load Failed", f"Failed to load weights:\n{path}")

    # ── Detection Settings ────────────────────────────────────────────────────

    @pyqtSlot(int)
    def _on_conf_changed(self, val: int) -> None:
        conf = val / 100.0
        self.detector.set_conf(conf)
        self._lbl_conf_val.setText(f"{conf:.2f}")

    @pyqtSlot(int)
    def _on_iou_changed(self, val: int) -> None:
        iou = val / 100.0
        self.detector.set_iou(iou)
        self._lbl_iou_val.setText(f"{iou:.2f}")

    @pyqtSlot(int)
    def _on_imgsz_changed(self, _: int) -> None:
        sz = self._combo_imgsz.currentData()
        if sz:
            self.detector.set_imgsz(sz)

    # ── Calibration ───────────────────────────────────────────────────────────

    @pyqtSlot()
    def _on_calibrate(self) -> None:
        dlg = CalibrationDialog(self)
        if dlg.exec_() == QDialog.Accepted:
            known_w, px_w, true_dist = dlg.values()
            self.estimator.calibrate(known_w, px_w, true_dist)
            QMessageBox.information(
                self,
                "Calibration Done",
                f"Focal length set to {self.estimator.focal_length_px:.1f} px",
            )

    @pyqtSlot()
    def _on_clear_tracking(self) -> None:
        self.tracker.clear()
        self._lbl_track_status.setText("Not tracking")
        self._lbl_track_status.setStyleSheet("color: #8090b0;")
        self._lbl_track_id.setText("—")
        self._lbl_distance.setText("— m")
        log.info("Tracking cleared.")

    # ── Dataset: Project Setup ────────────────────────────────────────────────

    @pyqtSlot()
    def _on_create_project(self) -> None:
        name = self._edit_project.text().strip()
        if not name:
            QMessageBox.warning(self, "Invalid Name", "Please enter a project name.")
            return
        self.dataset_mgr.set_project(name)
        self.dataset_mgr.train_split = self._spin_split.value()
        self._on_refresh_stats()
        log.info(f"Dataset project set: {name}")

    @pyqtSlot()
    def _on_refresh_stats(self) -> None:
        stats = self.dataset_mgr.get_statistics()
        self._lbl_stat_train.setText(f"Train images: {stats['train']['images']}")
        self._lbl_stat_val.setText(f"Val images:   {stats['val']['images']}")
        self._lbl_stat_total.setText(f"Total:        {stats['total']}")
        self._lbl_stat_classes.setText(f"Classes:      {stats['classes']}")

    # ── Dataset: Frame Capture ────────────────────────────────────────────────

    @pyqtSlot()
    def _on_freeze_frame(self) -> None:
        """Freeze the current camera frame for manual labelling."""
        if self._current_frame is None:
            QMessageBox.warning(self, "No Frame", "Start the camera first.")
            return
        self._frozen_frame = self._current_frame.copy()
        self._pending_boxes: List[Tuple[int, float, float, float, float]] = []
        self._display_frame(self._frozen_frame)

        # Enable labelling controls, disable save until at least one box is drawn
        self._btn_manual_label.setEnabled(True)
        self._btn_save_image.setEnabled(False)
        self._btn_discard_image.setEnabled(True)
        self._lbl_pending_boxes.setText("Boxes drawn: 0")
        log.info("Frame captured for labelling — draw boxes then click Save Image.")

    # ── Dataset: Manual Region Selection ─────────────────────────────────────

    @pyqtSlot()
    def _on_draw_next_box(self) -> None:
        """
        Activate rubber-band draw mode so the user can drag a region on the
        frozen frame.  Called each time the user clicks "Draw Box".
        The box is NOT saved immediately; it is accumulated in _pending_boxes.
        The entire frame (with all pending boxes) is saved when the user
        clicks "Save Image".
        """
        if self._frozen_frame is None:
            QMessageBox.warning(self, "No Frame", "Capture a frame first.")
            return
        cls_name = self._edit_class_name.text().strip()
        if not cls_name:
            QMessageBox.warning(
                self,
                "No Class",
                "Enter a class name before drawing a box.",
            )
            return
        self._video_label.set_draw_mode(True)
        self.statusBar().showMessage(
            f"Drag on the image to draw a box for class '{cls_name}'.  Release mouse to confirm."
        )
        log.info(f"Draw mode active — class: '{cls_name}'. Drag on the image.")

    @pyqtSlot(QRect)
    def _on_box_drawn(self, rect: QRect) -> None:
        """
        Called when the user releases the mouse after drawing a region.
        The normalised YOLO box is added to self._pending_boxes and a
        coloured overlay is drawn on the displayed frozen frame so the
        user can see all accumulated boxes before saving.
        """
        self._video_label.set_draw_mode(False)
        self.statusBar().clearMessage()

        frame = self._frozen_frame
        if frame is None:
            return

        # ── Map widget rect → frame pixel coords ──────────────────────────────
        lbl_w = self._video_label.width()
        lbl_h = self._video_label.height()
        f_h, f_w = frame.shape[:2]
        scale = min(lbl_w / f_w, lbl_h / f_h)
        off_x = (lbl_w - f_w * scale) / 2
        off_y = (lbl_h - f_h * scale) / 2

        fx1 = max(0.0, (rect.left()  - off_x) / scale)
        fy1 = max(0.0, (rect.top()   - off_y) / scale)
        fx2 = min(float(f_w), (rect.right()  - off_x) / scale)
        fy2 = min(float(f_h), (rect.bottom() - off_y) / scale)

        if fx2 - fx1 < 4 or fy2 - fy1 < 4:
            log.warning("Drawn region too small — ignored.")
            return

        # ── Normalised YOLO format (cx, cy, w, h) ─────────────────────────────
        cx = ((fx1 + fx2) / 2.0) / f_w
        cy = ((fy1 + fy2) / 2.0) / f_h
        bw = (fx2 - fx1) / f_w
        bh = (fy2 - fy1) / f_h

        cls_name = self._edit_class_name.text().strip() or "object"
        cls_id = self.dataset_mgr.add_class(cls_name)

        if not hasattr(self, "_pending_boxes") or self._pending_boxes is None:
            self._pending_boxes = []
        self._pending_boxes.append((cls_id, cx, cy, bw, bh, cls_name))

        n = len(self._pending_boxes)
        self._lbl_pending_boxes.setText(f"Boxes drawn: {n}")
        self._btn_save_image.setEnabled(True)
        log.info(
            f"Box #{n} added — class: '{cls_name}' "
            f"({cx:.3f}, {cy:.3f}, {bw:.3f}, {bh:.3f})"
        )

        # ── Redraw the frozen frame with ALL pending boxes overlaid ────────────
        self._refresh_frozen_overlay()

    def _refresh_frozen_overlay(self) -> None:
        """
        Redraw the frozen frame with coloured boxes for every pending annotation,
        each labelled with its class name, so the user has live visual feedback.
        """
        frame = self._frozen_frame
        if frame is None:
            return
        overlay = frame.copy()
        f_h, f_w = overlay.shape[:2]

        # Cycle through distinct colours per class index
        palette = [
            (0, 220, 120),   # green
            (60, 140, 255),  # blue
            (255, 180, 0),   # amber
            (220, 60, 220),  # magenta
            (0, 210, 210),   # cyan
            (255, 100, 60),  # orange
        ]

        if not hasattr(self, "_pending_boxes"):
            self._pending_boxes = []

        for i, box in enumerate(self._pending_boxes):
            cls_id, cx, cy, bw, bh, cls_name = box
            color = palette[cls_id % len(palette)]

            x1 = int((cx - bw / 2) * f_w)
            y1 = int((cy - bh / 2) * f_h)
            x2 = int((cx + bw / 2) * f_w)
            y2 = int((cy + bh / 2) * f_h)

            cv2.rectangle(overlay, (x1, y1), (x2, y2), color, 2)

            label = f"#{i + 1} {cls_name}"
            (tw, th), _ = cv2.getTextSize(
                label, cv2.FONT_HERSHEY_SIMPLEX, Config.OVERLAY_FONT_SCALE, 1
            )
            cv2.rectangle(overlay, (x1, y1 - th - 6), (x1 + tw + 4, y1), color, -1)
            cv2.putText(
                overlay, label, (x1 + 2, y1 - 4),
                cv2.FONT_HERSHEY_SIMPLEX, Config.OVERLAY_FONT_SCALE,
                (0, 0, 0), Config.OVERLAY_THICKNESS,
            )

        self._display_frame(overlay)

    @pyqtSlot()
    def _on_save_labelled_image(self) -> None:
        """
        Write the frozen frame and ALL accumulated pending boxes to disk
        in YOLO format, then reset for the next capture.
        """
        frame = self._frozen_frame
        if frame is None or not getattr(self, "_pending_boxes", None):
            QMessageBox.warning(
                self, "Nothing to Save",
                "Capture a frame and draw at least one box first."
            )
            return

        # Strip the extra cls_name field from each tuple before saving
        boxes_for_save: List[Tuple[int, float, float, float, float]] = [
            (cls_id, cx, cy, bw, bh)
            for cls_id, cx, cy, bw, bh, _ in self._pending_boxes
        ]

        ok = self.dataset_mgr.save_sample(frame, boxes_for_save)
        if ok:
            n = len(boxes_for_save)
            log.info(f"Image saved with {n} box(es) — project: {self.dataset_mgr.project_name}")
            self._on_refresh_stats()
        else:
            QMessageBox.warning(self, "Save Failed", "Could not write the image/label files.")
            return

        # Reset state for the next image
        self._frozen_frame = None
        self._pending_boxes = []
        self._btn_manual_label.setEnabled(False)
        self._btn_save_image.setEnabled(False)
        self._btn_discard_image.setEnabled(False)
        self._lbl_pending_boxes.setText("Boxes drawn: 0")

        # Resume live feed
        if self._current_frame is not None:
            self._display_frame(self._current_frame)

    @pyqtSlot()
    def _on_discard_labelled_image(self) -> None:
        """Throw away the current frozen frame and all pending boxes."""
        self._frozen_frame = None
        self._pending_boxes = []
        self._video_label.set_draw_mode(False)
        self._btn_manual_label.setEnabled(False)
        self._btn_save_image.setEnabled(False)
        self._btn_discard_image.setEnabled(False)
        self._lbl_pending_boxes.setText("Boxes drawn: 0")
        self.statusBar().clearMessage()

        # Resume live feed
        if self._current_frame is not None:
            self._display_frame(self._current_frame)
        log.info("Labelling frame discarded.")

    @pyqtSlot()
    def _on_add_class(self) -> None:
        name = self._edit_class_name.text().strip()
        if not name:
            return
        idx = self.dataset_mgr.add_class(name)
        log.info(f"Class added: '{name}' (id {idx})")
        self._on_refresh_stats()

    # ── Training ──────────────────────────────────────────────────────────────

    @pyqtSlot()
    def _on_start_training(self) -> None:
        if self.mode != AppMode.TRAINING:
            QMessageBox.warning(self, "Wrong Mode", "Switch to Training Mode first.")
            return
        if not self.dataset_mgr.class_names:
            QMessageBox.warning(self, "No Classes", "Add at least one class before training.")
            return
        stats = self.dataset_mgr.get_statistics()
        if stats["train"]["images"] == 0:
            QMessageBox.warning(
                self, "No Training Data", "No training images found. Add images first."
            )
            return

        # Save yaml
        yaml_path = self.dataset_mgr.save_yaml()

        epochs = self._spin_epochs.value()
        batch = self._spin_batch.value()
        lr = self._spin_lr.value()
        imgsz = self._combo_train_imgsz.currentData() or 640
        project_name = self.dataset_mgr.project_name

        train_kwargs = {
            "data_yaml": str(yaml_path),
            "base_weights": self.detector.weights or Config.DEFAULT_WEIGHTS,
            "epochs": epochs,
            "batch": batch,
            "lr": lr,
            "imgsz": imgsz,
            "project_name": project_name,
        }

        self.training_worker = TrainingWorker(self.trainer, train_kwargs, self)
        self.training_worker.epoch_progress.connect(self._on_epoch_progress)
        self.training_worker.training_complete.connect(self._on_training_complete)
        self.training_worker.training_error.connect(self._on_training_error)
        self.training_worker.start()

        self._btn_start_training.setEnabled(False)
        self._btn_stop_training.setEnabled(True)
        self._progress_bar.setValue(0)
        log.info(f"Training Started — {epochs} epochs, batch {batch}, lr {lr}, imgsz {imgsz}")

    @pyqtSlot()
    def _on_stop_training(self) -> None:
        if self.training_worker and self.training_worker.isRunning():
            self.training_worker.terminate()
            self.training_worker.wait(5000)
            self.training_worker = None
        self._btn_start_training.setEnabled(True)
        self._btn_stop_training.setEnabled(False)
        log.warning("Training stopped by user.")

    @pyqtSlot(int, int, float)
    def _on_epoch_progress(self, epoch: int, total: int, loss: float) -> None:
        pct = int((epoch / total) * 100)
        self._progress_bar.setValue(pct)
        self._lbl_epoch_info.setText(f"Epoch: {epoch} / {total}")
        self._lbl_loss_info.setText(f"Loss: {loss:.4f}")
        log.info(f"Epoch {epoch}/{total} — loss: {loss:.4f}")

    @pyqtSlot(str)
    def _on_training_complete(self, best_path: str) -> None:
        self._progress_bar.setValue(100)
        self._btn_start_training.setEnabled(True)
        self._btn_stop_training.setEnabled(False)
        log.info(f"Training Complete — best weights: {best_path}")

        # Auto-reload new weights
        if os.path.exists(best_path):
            self.detector.reload_weights(best_path)
            self._lbl_base_weights.setText(Path(best_path).name)

        # Prompt user to switch mode
        reply = QMessageBox.question(
            self,
            "Training Completed Successfully",
            "Training completed successfully.\n\nWould you like to switch to Detection Mode?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self._enter_detection_mode()

    @pyqtSlot(str)
    def _on_training_error(self, error: str) -> None:
        self._btn_start_training.setEnabled(True)
        self._btn_stop_training.setEnabled(False)
        log.error(f"Training Error: {error}")
        QMessageBox.critical(
            self, "Training Error",
            f"Training interrupted:\n\n{error}\n\nCheck the log for details."
        )

    # ── Status Timer ──────────────────────────────────────────────────────────

    @pyqtSlot()
    def _on_status_timer(self) -> None:
        """Periodic status bar and tracking UI refresh."""
        if self.tracker.is_tracking:
            if not self.tracker.is_tracking:  # lost since last tick
                self._lbl_track_status.setText("❌ Target Lost")
                self._lbl_track_status.setStyleSheet("color: #ff8888;")

    # ── Logging ───────────────────────────────────────────────────────────────

    def _receive_log(self, msg: str) -> None:
        """Called from any thread; uses signal to update GUI safely."""
        try:
            self._log_signal.emit(msg)
        except Exception:
            pass

    @pyqtSlot(str)
    def _append_log(self, msg: str) -> None:
        """Append a log line to the GUI log panel."""
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        cursor = self._log_view.textCursor()
        cursor.movePosition(QTextCursor.End)
        self._log_view.setTextCursor(cursor)
        self._log_view.insertPlainText(line + "\n")
        # Trim to max lines
        doc = self._log_view.document()
        while doc.blockCount() > Config.LOG_MAX_LINES:
            cursor = self._log_view.textCursor()
            cursor.movePosition(QTextCursor.Start)
            cursor.select(QTextCursor.BlockUnderCursor)
            cursor.removeSelectedText()
            cursor.deleteChar()
        self._log_view.ensureCursorVisible()

    # ── Application Lifecycle ─────────────────────────────────────────────────

    def closeEvent(self, event: Any) -> None:  # type: ignore
        """Graceful shutdown: stop threads, release resources."""
        log.info("Program Closed — shutting down…")

        self._stop_detection_worker()

        if self.training_worker and self.training_worker.isRunning():
            self.training_worker.terminate()
            self.training_worker.wait(3000)

        if self.camera_worker and self.camera_worker.isRunning():
            self.camera_worker.stop()

        self.camera.close()
        self.detector.release()

        if TORCH_AVAILABLE:
            torch.cuda.empty_cache()
        gc.collect()

        event.accept()


# ===========================================================================
# Global Exception Hook
# ===========================================================================
def _exception_hook(exc_type: type, exc_value: BaseException, exc_tb: Any) -> None:
    """Catch uncaught exceptions, log them, and show a dialog."""
    tb_str = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    log.critical(f"Uncaught exception:\n{tb_str}")
    app = QApplication.instance()
    if app:
        QMessageBox.critical(
            None,
            "Unexpected Error",
            f"An unexpected error occurred:\n\n{exc_value}\n\nSee log for full details.",
        )
    sys.__excepthook__(exc_type, exc_value, exc_tb)


# ===========================================================================
# Entry Point
# ===========================================================================
def main() -> None:
    """Application entry point."""
    # Validate critical dependencies
    missing: List[str] = []
    if not PYQT5_AVAILABLE:
        missing.append("PyQt5")
    if not ULTRALYTICS_AVAILABLE:
        missing.append("ultralytics")
    if missing:
        print(
            f"ERROR: Missing required packages: {', '.join(missing)}\n"
            "Install them with:\n"
            "  pip install ultralytics opencv-python PyQt5 torch torchvision numpy\n",
            file=sys.stderr,
        )
        sys.exit(1)

    # High-DPI support
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    app = QApplication(sys.argv)
    app.setApplicationName(Config.APP_NAME)
    app.setApplicationVersion(Config.APP_VERSION)

    # Install global exception hook
    sys.excepthook = _exception_hook

    window = MainWindow()
    window.show()

    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
