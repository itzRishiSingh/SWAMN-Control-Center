"""
SWAMN Control Center  v4.0
==========================
Water-body cleaning vessel — pond / river / harbour / ocean

4 ESP boards (all on the same Wi-Fi network, PC on same network):

  Motor ESP32   – tank-drive  GET /drive?left=N&right=N  /stop  /status
  Net   ESP32   – servo winch GET /net?cmd=expand|contract|stop  /status
  GPS   ESP8266 – NEO-6M      GET /gps/smooth  /record/start?clear=1  /record/stop
                               GET /path  (→ {points:[{lat,lon,ms}]})
                               POST /waypoints
                               GET /path/clear
  ESP32-CAM     – MJPEG stream GET /stream  /status

Install:
    pip install PyQt5 folium PyQtWebEngine requests

Run:
    python swamn_control_center.py
"""

import json
import math
import os
import queue
import random
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import concurrent.futures
from datetime import datetime
from pathlib import Path

import requests
import folium
from PyQt5.QtWebEngineWidgets import QWebEngineView, QWebEnginePage

from PyQt5.QtCore import QByteArray, QEvent, QObject, QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import (
    QBrush, QColor, QConicalGradient, QFont, QIcon, QImage, QLinearGradient,
    QPainter, QPainterPath, QPen, QPixmap, QRadialGradient,
)
from PyQt5.QtSvg import QSvgRenderer
from PyQt5.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
    QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QProgressBar, QPushButton, QSlider,
    QScrollArea, QSizePolicy, QSpinBox, QStackedWidget, QTableWidget, QTableWidgetItem,
    QTextEdit, QVBoxLayout, QWidget,
)

# ─────────────────────────────────────────────────────────────────────────────
#  Paths  (supports source run & PyInstaller frozen executable)
# ─────────────────────────────────────────────────────────────────────────────
def _resolve_paths():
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
CONFIG_PATH     = DATA_DIR / "swamn_config.json"
PATHS_DIR       = DATA_DIR / "saved_paths"
CAPTURES_DIR    = DATA_DIR / "captures"

MODE_MANUAL = "manual"
MODE_RECORD = "record"
MODE_REPLAY = "replay"
MODE_RTH    = "rth"

DEFAULT_CONFIG = {
    # ── Raspberry Pi 5 (all servers run on the same Pi, different ports) ──
    "motor_url":          "http://192.168.1.10:5001",
    "net_url":            "http://192.168.1.10:5002",
    "gps_url":            "http://192.168.1.10:5003",
    "camera_url":         "http://192.168.1.10:5004",
    "remote_url":         "http://192.168.1.10:5005",   # tile_server (optional)
    "ap_url":             "http://192.168.1.10:5006",   # reserved
    # ── FIELD network (SWAMN_NET AP, pond testing — 10.42.0.x) ────────
    # Switch URLs in Settings if connecting via SWAMN_NET hotspot.
    "camera_interval_s":  2.0,
    "manual_speed":       40,
    "manual_speed_left":  40,
    "manual_speed_right": 40,
    "auto_speed":         28,
    "waypoint_radius_m":  5.0,   # covers M10 95% error + Esri tile georef offset
    "avoidance_speed":    35,
    "avoidance_turn_s":   2.5,
    "keyboard_enabled":   True,
    "last_path_file":     "",
    "home_lat":           0.0,
    "home_lon":           0.0,
    "ui_theme":           "light",
}

# ─────────────────────────────────────────────────────────────────────────────
#  Theme System — Warm Analog Hardware (Teenage Engineering / Braun)
#    "light" : Matte Stone Cream Chassis (default)
#    "dark"  : TX-6 Charcoal Field Edition
# ─────────────────────────────────────────────────────────────────────────────
THEMES = {
    "light": {
        "BG": "#ECEAE4",
        "GRAIN": (0, 0, 0, 6),            # 1px rgba(0,0,0,0.018-0.024) on 4x4 grid
        "GRILLE": (24, 24, 22, 34),       # perforated speaker grille dot
        "TICK": "#A8A397",
        "PANEL": "#F4F2ED",
        "CARD": "#F4F2ED",
        "CARD2": "#DFDCD4",
        "KEYCAP": "#F6F4EF",
        "KEYCAP_HOVER": "#FFFFFF",
        "KEYCAP_LIP": "#B8B3A6",
        "KEYCAP_TOP": "rgba(255,255,255,216)",
        "BORDER": "#C9C5BA",
        "BORDER2": "#A8A397",
        "AZURE": "#B53609",
        "AZURE2": "#F2541B",
        "ACCENT": "#F2541B",
        "ACCENT_HOVER": "#FF652C",
        "ACCENT_PRESSED": "#D94412",
        "ACCENT_LIP": "#B53609",
        "ACCENT_SOFT": "rgba(242,84,27,30)",
        "ACCENT2": "#D94412",
        "LCD_BG": "#1B1E1A",
        "LCD_BORDER": "#333731",
        "LCD_TEXT": "#B7D3A8",
        "LCD_DIM": "#6C7D63",
        "SUCCESS": "#2E9B52",
        "WARN": "#E08A0D",
        "DANGER": "#D63A2E",
        "TEXT": "#181816",
        "INK2": "#58554E",
        "DIM": "#858178",
        "MUTED": "#DFDCD4",
        "GLOW": "rgba(242,84,27,0.12)",
        "PRIMARY_TEXT": "#FFFBF7",
        "NOTCH": "#FFFFFF",
    },
    "dark": {
        "BG": "#1C1C1A",
        "GRAIN": (255, 255, 255, 6),
        "GRILLE": (242, 240, 234, 28),
        "TICK": "#505049",
        "PANEL": "#242421",
        "CARD": "#242421",
        "CARD2": "#141412",
        "KEYCAP": "#2C2C28",
        "KEYCAP_HOVER": "#363631",
        "KEYCAP_LIP": "#0F0F0D",
        "KEYCAP_TOP": "rgba(255,255,255,22)",
        "BORDER": "#383833",
        "BORDER2": "#505049",
        "AZURE": "#8E2806",
        "AZURE2": "#F2541B",
        "ACCENT": "#F2541B",
        "ACCENT_HOVER": "#FF652C",
        "ACCENT_PRESSED": "#D94412",
        "ACCENT_LIP": "#8E2806",
        "ACCENT_SOFT": "rgba(242,84,27,36)",
        "ACCENT2": "#F2541B",
        "LCD_BG": "#0F120E",
        "LCD_BORDER": "#2E322C",
        "LCD_TEXT": "#B7D3A8",
        "LCD_DIM": "#6C7D63",
        "SUCCESS": "#2E9B52",
        "WARN": "#E08A0D",
        "DANGER": "#D63A2E",
        "TEXT": "#F2F0EA",
        "INK2": "#ABA89E",
        "DIM": "#79766D",
        "MUTED": "#141412",
        "GLOW": "rgba(242,84,27,0.16)",
        "PRIMARY_TEXT": "#FFFBF7",
        "NOTCH": "#F2F0EA",
    },
}

CURRENT_THEME = "light"
MONO_FONT = "'IBM Plex Mono', 'Cascadia Code', 'JetBrains Mono', Consolas, monospace"
UI_FONT = "'Space Grotesk', 'Segoe UI', 'Inter', Arial, sans-serif"

# Active theme palette globals (kept in sync by apply_theme)
BG = PANEL = CARD = CARD2 = KEYCAP = KEYCAP_HOVER = KEYCAP_LIP = KEYCAP_TOP = ""
BORDER = BORDER2 = AZURE = AZURE2 = ACCENT = ACCENT_HOVER = ACCENT_PRESSED = ""
ACCENT_LIP = ACCENT_SOFT = ACCENT2 = LCD_BG = LCD_BORDER = LCD_TEXT = LCD_DIM = ""
SUCCESS = WARN = DANGER = TEXT = INK2 = DIM = MUTED = GLOW = PRIMARY_TEXT = ""
NOTCH = TICK = ""
GRAIN_RGBA = (0, 0, 0, 6)
GRILLE_RGBA = (24, 24, 22, 34)
STYLE = ""


def _build_stylesheet() -> str:
    return f"""
* {{
    font-family: {UI_FONT};
    font-size: 12.5px;
}}

QMainWindow, QStackedWidget {{ background: {BG}; }}
QDialog     {{ background: {BG}; color: {TEXT}; }}
QWidget     {{ background: transparent; color: {TEXT}; }}

QScrollBar:vertical {{
    background: {CARD2}; width: 6px; border-radius: 3px;
}}
QScrollBar::handle:vertical {{
    background: {BORDER2}; border-radius: 3px; min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{ background: {ACCENT}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{
    background: {CARD2}; height: 6px; border-radius: 3px;
}}
QScrollBar::handle:horizontal {{
    background: {BORDER2}; border-radius: 3px; min-width: 24px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}

/* ── Left Tool Rail & Top Titlebar ──────────────────────────────────────── */
QFrame#sidebar {{
    background: {PANEL};
    border-right: 1px solid {BORDER};
}}
QFrame#header_bar {{
    background: {PANEL};
    border-bottom: 1px solid {BORDER};
}}
QFrame#status_bar {{
    background: {PANEL};
    border-top: 1px solid {BORDER};
}}

/* ── Raised Module Panels (Cards) ───────────────────────────────────────── */
QFrame#card {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-bottom: 2px solid {BORDER2};
    border-radius: 6px;
}}
QFrame#card_accent {{
    background: {ACCENT_SOFT};
    border: 1px solid {ACCENT};
    border-radius: 6px;
}}

/* ── Recessed Wells ─────────────────────────────────────────────────────── */
QFrame#recessed_well {{
    background: {CARD2};
    border: 1px solid {BORDER};
    border-radius: 5px;
}}

/* ── Labels ─────────────────────────────────────────────────────────────── */
QLabel#brand {{
    color: {TEXT};
    font-family: {UI_FONT};
    font-size: 16px;
    font-weight: 800;
    letter-spacing: 3px;
}}
QLabel#tagline {{
    color: {ACCENT};
    font-family: {MONO_FONT};
    font-size: 9px;
    font-weight: 700;
    letter-spacing: 1.5px;
}}
QLabel#title {{
    color: {TEXT};
    font-family: {UI_FONT};
    font-size: 18px;
    font-weight: 700;
    letter-spacing: -0.2px;
}}
QLabel#section {{
    color: {DIM};
    font-family: {MONO_FONT};
    font-size: 9.5px;
    font-weight: 700;
    letter-spacing: 1.4px;
}}
QLabel#metric {{
    color: {TEXT};
    font-family: {MONO_FONT};
    font-size: 18px;
    font-weight: 700;
}}
QLabel#metric_sub {{
    color: {INK2};
    font-family: {MONO_FONT};
    font-size: 10px;
    letter-spacing: 0.4px;
}}

/* ── Physical Keycap Buttons (default) ──────────────────────────────────── */
QPushButton {{
    background: {KEYCAP};
    color: {TEXT};
    border: 1px solid {BORDER2};
    border-top: 1px solid {KEYCAP_TOP};
    border-bottom: 3px solid {KEYCAP_LIP};
    border-radius: 5px;
    padding: 5px 12px 4px 12px;
    font-family: {UI_FONT};
    font-weight: 600;
    font-size: 11.5px;
}}
QPushButton:hover {{
    background: {KEYCAP_HOVER};
    border-color: {BORDER2};
    border-bottom: 3px solid {KEYCAP_LIP};
    color: {TEXT};
}}
QPushButton:pressed {{
    background: {CARD2};
    border: 1px solid {BORDER2};
    border-bottom: 1px solid {KEYCAP_LIP};
    padding-top: 7px;
    padding-bottom: 2px;
}}
QPushButton:disabled {{
    background: {CARD2};
    color: {DIM};
    border: 1px solid {BORDER};
    border-bottom: 1px solid {BORDER};
}}

/* ── Left Tool Rail Nav Keycaps ─────────────────────────────────────────── */
QPushButton#nav {{
    background: transparent;
    border: 1px solid transparent;
    border-bottom: 2px solid transparent;
    border-left: 3px solid transparent;
    border-radius: 5px;
    color: {INK2};
    text-align: left;
    padding: 0 10px;
    font-family: {MONO_FONT};
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.8px;
}}
QPushButton#nav:hover {{
    background: {CARD2};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-left: 3px solid {BORDER2};
}}
QPushButton#nav[active="true"] {{
    background: {KEYCAP};
    border: 1px solid {BORDER2};
    border-bottom: 2px solid {KEYCAP_LIP};
    border-left: 3px solid {ACCENT};
    color: {TEXT};
    font-weight: 700;
}}

/* ── Accent Keycap Variants ─────────────────────────────────────────────── */
QPushButton#primary {{
    background: {ACCENT};
    color: {PRIMARY_TEXT};
    border: 1px solid {ACCENT_LIP};
    border-top: 1px solid rgba(255,255,255,80);
    border-bottom: 3px solid {ACCENT_LIP};
    font-weight: 700;
    border-radius: 5px;
}}
QPushButton#primary:hover {{
    background: {ACCENT_HOVER};
    color: {PRIMARY_TEXT};
    border-bottom: 3px solid {ACCENT_LIP};
}}
QPushButton#primary:pressed {{
    background: {ACCENT_PRESSED};
    border-bottom: 1px solid {ACCENT_LIP};
    padding-top: 7px;
    padding-bottom: 2px;
}}

QPushButton#aqua {{
    background: {KEYCAP};
    color: {ACCENT2};
    border: 1px solid {ACCENT};
    border-bottom: 3px solid {ACCENT_LIP};
    font-weight: 700;
    border-radius: 5px;
}}
QPushButton#aqua:hover {{
    background: {ACCENT_SOFT};
    color: {ACCENT2};
}}
QPushButton#aqua:pressed {{
    border-bottom: 1px solid {ACCENT_LIP};
    padding-top: 7px;
    padding-bottom: 2px;
}}

QPushButton#danger {{
    background: {KEYCAP};
    color: {DANGER};
    border: 1px solid {DANGER};
    border-bottom: 3px solid #8F221A;
    font-weight: 700;
    border-radius: 5px;
}}
QPushButton#danger:hover {{
    background: rgba(214,58,46,24);
    color: {DANGER};
}}
QPushButton#danger:pressed {{
    border-bottom: 1px solid #8F221A;
    padding-top: 7px;
    padding-bottom: 2px;
}}

QPushButton#success {{
    background: {KEYCAP};
    color: {SUCCESS};
    border: 1px solid {SUCCESS};
    border-bottom: 3px solid #1E6B37;
    font-weight: 700;
    border-radius: 5px;
}}
QPushButton#success:hover {{
    background: rgba(46,155,82,24);
    color: {SUCCESS};
}}
QPushButton#success:pressed {{
    border-bottom: 1px solid #1E6B37;
    padding-top: 7px;
    padding-bottom: 2px;
}}

QPushButton#warn {{
    background: {KEYCAP};
    color: {WARN};
    border: 1px solid {WARN};
    border-bottom: 3px solid #965B05;
    font-weight: 700;
    border-radius: 5px;
}}
QPushButton#warn:hover {{
    background: rgba(224,138,13,26);
    color: {WARN};
}}
QPushButton#warn:pressed {{
    border-bottom: 1px solid #965B05;
    padding-top: 7px;
    padding-bottom: 2px;
}}

/* ── Recessed Inputs ────────────────────────────────────────────────────── */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {CARD2};
    border: 1px solid {BORDER2};
    border-radius: 4px;
    color: {TEXT};
    padding: 5px 9px;
    font-family: {MONO_FONT};
    font-size: 11.5px;
    selection-background-color: {ACCENT};
    selection-color: {PRIMARY_TEXT};
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border: 1px solid {ACCENT};
    background: {KEYCAP};
}}
QComboBox::drop-down {{ border: none; padding-right: 6px; }}
QComboBox QAbstractItemView {{
    background: {PANEL};
    border: 1px solid {BORDER2};
    color: {TEXT};
    selection-background-color: {ACCENT};
    selection-color: {PRIMARY_TEXT};
    border-radius: 4px;
}}

/* ── Recessed OLED/LCD Log Terminal ─────────────────────────────────────── */
QTextEdit {{
    background: {LCD_BG};
    border: 1px solid {LCD_BORDER};
    border-radius: 5px;
    color: {LCD_TEXT};
    font-family: {MONO_FONT};
    font-size: 11px;
    padding: 6px 10px;
}}

/* ── Data Tables ────────────────────────────────────────────────────────── */
QTableWidget {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: 5px;
    gridline-color: {BORDER};
    color: {TEXT};
    font-family: {MONO_FONT};
    font-size: 11px;
}}
QHeaderView::section {{
    background: {CARD2};
    color: {INK2};
    border: none;
    border-bottom: 1px solid {BORDER2};
    padding: 6px 8px;
    font-family: {MONO_FONT};
    font-weight: 700;
    font-size: 9.5px;
    letter-spacing: 1px;
}}

/* ── Checkboxes ─────────────────────────────────────────────────────────── */
QCheckBox {{
    color: {TEXT};
    spacing: 7px;
    font-family: {MONO_FONT};
    font-size: 11px;
}}
QCheckBox::indicator {{
    width: 14px; height: 14px;
    border: 1px solid {BORDER2};
    border-radius: 3px;
    background: {CARD2};
}}
QCheckBox::indicator:checked {{
    background: {ACCENT};
    border-color: {ACCENT_LIP};
}}

/* ── Mixing-Console Fader Sliders ───────────────────────────────────────── */
QSlider::groove:horizontal {{
    background: {CARD2};
    border: 1px solid {BORDER};
    height: 6px;
    border-radius: 3px;
}}
QSlider::sub-page:horizontal {{
    background: {ACCENT};
    height: 6px;
    border-radius: 3px;
}}
QSlider::handle:horizontal {{
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
        stop:0 {TEXT}, stop:0.42 {TEXT},
        stop:0.45 {NOTCH}, stop:0.55 {NOTCH},
        stop:0.58 {TEXT}, stop:1 {TEXT});
    border: 1px solid {BORDER2};
    width: 16px;
    height: 20px;
    margin: -8px 0;
    border-radius: 2px;
}}
QSlider::handle:horizontal:hover {{
    border-color: {ACCENT};
}}

/* ── Progress / Signal Bar ──────────────────────────────────────────────── */
QProgressBar {{
    background: {CARD2};
    border: 1px solid {BORDER2};
    border-radius: 4px;
    color: {TEXT};
    text-align: center;
    font-family: {MONO_FONT};
    font-size: 10px;
    font-weight: 700;
}}
QProgressBar::chunk {{
    background: {ACCENT};
    border-radius: 3px;
}}
"""


def apply_theme(name: str) -> str:
    """Activate 'light' (Matte Stone Cream) or 'dark' (TX-6 Charcoal) theme."""
    global CURRENT_THEME, BG, PANEL, CARD, CARD2, KEYCAP, KEYCAP_HOVER, KEYCAP_LIP
    global KEYCAP_TOP, BORDER, BORDER2, AZURE, AZURE2, ACCENT, ACCENT_HOVER
    global ACCENT_PRESSED, ACCENT_LIP, ACCENT_SOFT, ACCENT2, LCD_BG, LCD_BORDER
    global LCD_TEXT, LCD_DIM, SUCCESS, WARN, DANGER, TEXT, INK2, DIM, MUTED
    global GLOW, PRIMARY_TEXT, NOTCH, TICK, GRAIN_RGBA, GRILLE_RGBA, STYLE
    key = "dark" if str(name).lower() == "dark" else "light"
    t = THEMES[key]
    CURRENT_THEME = key
    BG = t["BG"]; PANEL = t["PANEL"]; CARD = t["CARD"]; CARD2 = t["CARD2"]
    KEYCAP = t["KEYCAP"]; KEYCAP_HOVER = t["KEYCAP_HOVER"]; KEYCAP_LIP = t["KEYCAP_LIP"]
    KEYCAP_TOP = t["KEYCAP_TOP"]; BORDER = t["BORDER"]; BORDER2 = t["BORDER2"]
    AZURE = t["AZURE"]; AZURE2 = t["AZURE2"]; ACCENT = t["ACCENT"]
    ACCENT_HOVER = t["ACCENT_HOVER"]; ACCENT_PRESSED = t["ACCENT_PRESSED"]
    ACCENT_LIP = t["ACCENT_LIP"]; ACCENT_SOFT = t["ACCENT_SOFT"]; ACCENT2 = t["ACCENT2"]
    LCD_BG = t["LCD_BG"]; LCD_BORDER = t["LCD_BORDER"]; LCD_TEXT = t["LCD_TEXT"]
    LCD_DIM = t["LCD_DIM"]; SUCCESS = t["SUCCESS"]; WARN = t["WARN"]; DANGER = t["DANGER"]
    TEXT = t["TEXT"]; INK2 = t["INK2"]; DIM = t["DIM"]; MUTED = t["MUTED"]
    GLOW = t["GLOW"]; PRIMARY_TEXT = t["PRIMARY_TEXT"]; NOTCH = t["NOTCH"]
    TICK = t["TICK"]; GRAIN_RGBA = t["GRAIN"]; GRILLE_RGBA = t["GRILLE"]
    STYLE = _build_stylesheet()
    return key


apply_theme("light")


# ─────────────────────────────────────────────────────────────────────────────
#  Network helpers — all synced to exact ESP endpoints
# ─────────────────────────────────────────────────────────────────────────────
def ensure_dirs():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PATHS_DIR.mkdir(parents=True, exist_ok=True)
    CAPTURES_DIR.mkdir(parents=True, exist_ok=True)


def load_config():
    ensure_dirs()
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
        cfg  = DEFAULT_CONFIG.copy(); cfg.update(data); return cfg
    except Exception:
        return DEFAULT_CONFIG.copy()


def save_config(cfg):
    ensure_dirs()
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def _build_url(base, path, params=None):
    url = base.strip().rstrip("/") + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    return url


def http_bytes(base, path, params=None, timeout=2.0):
    req = urllib.request.Request(_build_url(base, path, params))
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def http_json(base, path, params=None, timeout=2.0):
    return json.loads(http_bytes(base, path, params, timeout).decode())


def http_post_json(base, path, payload=None, params=None, timeout=3.0):
    """Send a JSON POST request and return parsed JSON (falls back to status ok)."""
    url = _build_url(base, path, params)
    resp = requests.post(url, json=(payload if payload is not None else {}), timeout=timeout)
    resp.raise_for_status()
    try:
        return resp.json()
    except Exception:
        return {"status": "ok"}


def http_get_or_post(base, path, params=None, payload=None, timeout=2.5):
    """Send GET with query params; on HTTP 405 retry as POST JSON."""
    try:
        return http_json(base, path, params=params, timeout=timeout)
    except urllib.error.HTTPError as exc:
        if exc.code == 405:
            return http_post_json(base, path, payload=(payload or params or {}), params=None, timeout=timeout)
        raise


_SVG_PATHS = {
    "navigation": '<polygon points="3 11 22 2 13 21 11 13 3 11"/>',
    "map":        '<polygon points="1 6 1 22 8 18 16 22 23 18 23 2 16 6 8 2 1 6"/><line x1="8" y1="2" x2="8" y2="18"/><line x1="16" y1="6" x2="16" y2="22"/>',
    "compass":    '<circle cx="12" cy="12" r="10"/><polygon points="16.24 7.76 14.12 14.12 7.76 16.24 9.88 9.88 16.24 7.76"/>',
    "camera":     '<path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/>',
    "cpu":        '<rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><line x1="9" y1="1" x2="9" y2="4"/><line x1="15" y1="1" x2="15" y2="4"/><line x1="9" y1="20" x2="9" y2="23"/><line x1="15" y1="20" x2="15" y2="23"/><line x1="20" y1="9" x2="23" y2="9"/><line x1="20" y1="14" x2="23" y2="14"/><line x1="1" y1="9" x2="4" y2="9"/><line x1="1" y1="14" x2="4" y2="14"/>',
    "activity":   '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
    "settings":   '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
    "crosshair":  '<circle cx="12" cy="12" r="10"/><line x1="22" y1="12" x2="18" y2="12"/><line x1="6" y1="12" x2="2" y2="12"/><line x1="12" y1="6" x2="12" y2="2"/><line x1="12" y1="22" x2="12" y2="18"/>',
    "shield":     '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
    "home":       '<path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><polyline points="9 22 9 12 15 12 15 22"/>',
    "maximize":   '<polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/><line x1="21" y1="3" x2="14" y2="10"/><line x1="3" y1="21" x2="10" y2="14"/>',
    "minimize":   '<polyline points="4 14 10 14 10 20"/><polyline points="20 10 14 10 14 4"/><line x1="14" y1="10" x2="21" y2="3"/><line x1="3" y1="21" x2="10" y2="14"/>',
    "refresh":    '<polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/>',
    "play":       '<polygon points="5 3 19 12 5 21 5 3"/>',
    "square":     '<rect x="5" y="5" width="14" height="14" rx="2"/>',
    "circle":     '<circle cx="12" cy="12" r="7"/>',
    "trash":      '<polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
    "save":       '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><polyline points="17 21 17 13 7 13 7 21"/><polyline points="7 3 7 8 15 8"/>',
    "folder":     '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>',
    "download":   '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/>',
    "anchor":     '<circle cx="12" cy="5" r="3"/><line x1="12" y1="22" x2="12" y2="8"/><path d="M5 12H2a10 10 0 0 0 20 0h-3"/>',
    "send":       '<line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/>',
    "x":          '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>',
    "pin":        '<path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/>',
    "undo":       '<polyline points="9 14 4 9 9 4"/><path d="M20 20v-7a4 4 0 0 0-4-4H4"/>',
    "search":     '<circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>',
}

_SVG_ICON_CACHE: dict = {}


def _svg_icon(name: str, color: str = TEXT, size: int = 16) -> QIcon:
    """Render a crisp Lucide-style vector SVG icon with caching."""
    key = (name, color, size)
    cached = _SVG_ICON_CACHE.get(key)
    if cached is not None:
        return cached
    body = _SVG_PATHS.get(name, "")
    if not body:
        return QIcon()
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
        f'viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.9" '
        f'stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
    )
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    p = QPainter(pix)
    renderer.render(p)
    p.end()
    icon = QIcon(pix)
    _SVG_ICON_CACHE[key] = icon
    return icon


def _asset_path(filename: str) -> Path:
    """Resolve a bundled read-only asset from _MEIPASS (frozen) or APP_DIR."""
    p = BUNDLE_DIR / filename
    return p if p.exists() else (APP_DIR / filename)


def _matte_white_to_dark_banner(img: QImage, recolor_wordmark: bool = True) -> QImage:
    """Remove white backdrop cleanly via smooth alpha matting; optionally brighten navy wordmark for dark UI."""
    src = img.convertToFormat(QImage.Format_ARGB32)
    w, h = src.width(), src.height()
    if w <= 0 or h <= 0:
        return src

    try:
        import numpy as np
        ptr = src.bits()
        ptr.setsize(src.byteCount())
        # QImage Format_ARGB32 on little-endian x86/x64 is BGRA in memory
        arr = np.frombuffer(ptr, dtype=np.uint8).reshape((h, src.bytesPerLine() // 4, 4))[:, :w, :].copy()
        b = arr[:, :, 0].astype(np.int16)
        g = arr[:, :, 1].astype(np.int16)
        r = arr[:, :, 2].astype(np.int16)

        non_white = (r < 244) | (g < 244) | (b < 244)
        ys, xs = np.where(non_white)
        if xs.size == 0 or ys.size == 0:
            return src
        pad = 6
        min_x = max(0, int(xs.min()) - pad)
        max_x = min(w - 1, int(xs.max()) + pad)
        min_y = max(0, int(ys.min()) - pad)
        max_y = min(h - 1, int(ys.max()) + pad)

        sub = arr[min_y:max_y + 1, min_x:max_x + 1]
        ch, cw, _ = sub.shape
        split_x = int(cw * 0.255)

        sb = sub[:, :, 0].astype(np.float32)
        sg = sub[:, :, 1].astype(np.float32)
        sr = sub[:, :, 2].astype(np.float32)
        min_c = np.minimum(np.minimum(sr, sg), sb)

        alpha = np.clip(((248.0 - min_c) * 3.8).astype(np.int32), 0, 255)
        alpha[(min_c >= 246.0) | (alpha < 8)] = 0

        out_arr = np.zeros((ch, cw, 4), dtype=np.uint8)
        mask = alpha > 0
        a_f = np.where(mask, alpha / 255.0, 1.0)

        ur = np.clip(((sr - 255.0 * (1.0 - a_f)) / a_f).astype(np.int32), 0, 255)
        ug = np.clip(((sg - 255.0 * (1.0 - a_f)) / a_f).astype(np.int32), 0, 255)
        ub = np.clip(((sb - 255.0 * (1.0 - a_f)) / a_f).astype(np.int32), 0, 255)

        if recolor_wordmark and split_x < cw:
            wm = mask.copy()
            wm[:, :split_x] = False
            wm &= (ug < 95) & (ub < 165)
            ur[wm] = 241
            ug[wm] = 245
            ub[wm] = 249

        out_arr[mask, 0] = ub[mask].astype(np.uint8)
        out_arr[mask, 1] = ug[mask].astype(np.uint8)
        out_arr[mask, 2] = ur[mask].astype(np.uint8)
        out_arr[mask, 3] = alpha[mask].astype(np.uint8)

        out = QImage(out_arr.data, cw, ch, cw * 4, QImage.Format_ARGB32).copy()
        return out
    except Exception:
        pass

    # Fallback pixel loop if numpy is unavailable
    min_x, min_y, max_x, max_y = w, h, -1, -1
    for y in range(h):
        for x in range(w):
            c = src.pixelColor(x, y)
            if c.red() < 244 or c.green() < 244 or c.blue() < 244:
                if x < min_x: min_x = x
                if x > max_x: max_x = x
                if y < min_y: min_y = y
                if y > max_y: max_y = y
    if max_x <= min_x or max_y <= min_y:
        return src
    pad = 6
    min_x = max(0, min_x - pad)
    min_y = max(0, min_y - pad)
    max_x = min(w - 1, max_x + pad)
    max_y = min(h - 1, max_y + pad)
    cropped = src.copy(min_x, min_y, max_x - min_x + 1, max_y - min_y + 1)
    cw, ch = cropped.width(), cropped.height()
    split_x = int(cw * 0.255)

    out = QImage(cw, ch, QImage.Format_ARGB32)
    out.fill(Qt.transparent)
    for y in range(ch):
        for x in range(cw):
            c = cropped.pixelColor(x, y)
            r, g, b = c.red(), c.green(), c.blue()
            min_c = min(r, g, b)
            if min_c >= 246:
                continue
            alpha = min(255, max(0, int((248 - min_c) * 3.8)))
            if alpha < 8:
                continue
            a_f = alpha / 255.0
            ur = max(0, min(255, int((r - 255.0 * (1.0 - a_f)) / a_f)))
            ug = max(0, min(255, int((g - 255.0 * (1.0 - a_f)) / a_f)))
            ub = max(0, min(255, int((b - 255.0 * (1.0 - a_f)) / a_f)))
            if recolor_wordmark and x >= split_x and ug < 95 and ub < 165:
                ur, ug, ub = 241, 245, 249
            out.setPixelColor(x, y, QColor(ur, ug, ub, alpha))
    return out


_BANNER_DARK_CACHE = None
_LOGO_PIX_CACHE: dict[tuple[int, int], QPixmap] = {}


def _load_banner_logo_dark() -> QPixmap:
    """Load the full attached SWAMN banner logo matted transparently for dark UI."""
    global _BANNER_DARK_CACHE
    if _BANNER_DARK_CACHE is not None:
        return _BANNER_DARK_CACHE
    path = _asset_path("swamn_banner_logo.jpg")
    if not path.exists():
        path = _asset_path("swamn_logo.jpg")
    img = QImage(str(path))
    if img.isNull():
        return QPixmap()
    matted = _matte_white_to_dark_banner(img, recolor_wordmark=True)
    _BANNER_DARK_CACHE = QPixmap.fromImage(matted)
    return _BANNER_DARK_CACHE


def _load_logo_pixmap(size: int = 44, radius: int = 10) -> QPixmap:
    """Load the SWAMN ocean-vortex icon with a clean transparent background for dark surfaces."""
    key = (size, radius)
    if key in _LOGO_PIX_CACHE:
        return _LOGO_PIX_CACHE[key]
    banner_path = _asset_path("swamn_banner_logo.jpg")
    if banner_path.exists():
        img = QImage(str(banner_path))
        if not img.isNull():
            # Crop the left wave-vortex mark cleanly (x: 152..322, y: 292..458 in 1024x764)
            w, h = img.width(), img.height()
            mark_crop = img.copy(int(w * 0.148), int(h * 0.382), int(w * 0.168), int(h * 0.218))
            matted = _matte_white_to_dark_banner(mark_crop, recolor_wordmark=False)
            pix = QPixmap.fromImage(matted)
            if not pix.isNull():
                scaled = pix.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                _LOGO_PIX_CACHE[key] = scaled
                return scaled
    logo_path = _asset_path("swamn_logo.jpg")
    src = QPixmap(str(logo_path))
    if src.isNull():
        return QPixmap()
    matted = _matte_white_to_dark_banner(src.toImage(), recolor_wordmark=False)
    scaled = QPixmap.fromImage(matted).scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    _LOGO_PIX_CACHE[key] = scaled
    return scaled


def is_valid_ip_url(url: str) -> bool:
    """True if url is http(s)://<ipv4-or-hostname>[:port] with a non-placeholder host."""
    if not url:
        return False
    u = url.strip()
    if not (u.startswith("http://") or u.startswith("https://")):
        return False
    parsed = urllib.parse.urlparse(u)
    host = (parsed.hostname or "").strip().lower()
    if not host or host == "0.0.0.0":
        return False
    parts = host.split(".")
    if len(parts) == 4:
        try:
            nums = [int(p) for p in parts]
            return all(0 <= n <= 255 for n in nums)
        except ValueError:
            # Allow hostnames like a.b.c.local, reject IP placeholders like 192.168.x.y
            if any(p in ("x", "y", "z", "*") for p in parts):
                return False
            return all(bool(p) and not p.startswith("-") and not p.endswith("-") for p in parts)
    if any(ch.isspace() for ch in host):
        return False
    return host == "localhost" or "." in host


# ─────────────────────────────────────────────────────────────────────────────
#  Math helpers
# ─────────────────────────────────────────────────────────────────────────────
def clamp(v, lo, hi):
    return max(lo, min(hi, int(v)))


def distance_m(a, b):
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    h = min(1.0, max(0.0, h))
    return 6_371_000.0 * 2.0 * math.atan2(math.sqrt(h), math.sqrt(1.0 - h))


def bearing_deg(a, b):
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlon = lon2 - lon1
    y = math.sin(dlon) * math.cos(lat2)
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlon)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def signed_angle_error(target, current):
    return (target - current + 540.0) % 360.0 - 180.0


# ─────────────────────────────────────────────────────────────────────────────
#  Path file I/O — save/load GPS paths to local JSON files
# ─────────────────────────────────────────────────────────────────────────────
def list_saved_paths():
    """Return list of (filename, path_count, timestamp) for all saved paths."""
    PATHS_DIR.mkdir(exist_ok=True)
    results = []
    for f in sorted(PATHS_DIR.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            pts = data.get("points", [])
            ts = data.get("saved_at", "")
            name = data.get("name", f.stem)
            results.append({"file": f, "name": name, "count": len(pts), "saved_at": ts})
        except Exception:
            pass
    return results


def save_path_to_file(points, name=None):
    """Save a list of (lat, lon) tuples to a JSON file in saved_paths/."""
    PATHS_DIR.mkdir(exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = f"{name or 'path'}_{ts}.json"
    data = {
        "name": name or f"path_{ts}",
        "saved_at": datetime.now().isoformat(),
        "point_count": len(points),
        "points": [{"lat": lat, "lon": lon} for lat, lon in points],
    }
    fpath = PATHS_DIR / fname
    fpath.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return fpath


def load_path_from_file(filepath):
    """Load a list of (lat, lon) tuples from a saved JSON file."""
    data = json.loads(Path(filepath).read_text(encoding="utf-8-sig"))
    points = []
    for p in data.get("points", []):
        try:
            points.append((float(p["lat"]), float(p["lon"])))
        except (KeyError, ValueError, TypeError):
            continue
    return points, data.get("name", "unknown")


# ─────────────────────────────────────────────────────────────────────────────
#  Qt Signals
# ─────────────────────────────────────────────────────────────────────────────
class Signals(QObject):
    log                = pyqtSignal(str, str)
    board_status       = pyqtSignal(str, bool, str, str)
    gps_update         = pyqtSignal(dict)
    path_status        = pyqtSignal(str)
    path_loaded        = pyqtSignal(list)
    mode_changed       = pyqtSignal(str)
    # ── Auto-scan signals (emitted from background thread, handled on main thread)
    scan_found         = pyqtSignal(str, str, str)  # cfg_key, full_url, device_name
    scan_done          = pyqtSignal(int)             # total devices found
    request_set_mode   = pyqtSignal(str)             # thread-safe mode change from workers
    home_updated       = pyqtSignal(float, float)    # lat, lon
    rth_status         = pyqtSignal(str)             # status message from RTH thread
    motor_telemetry    = pyqtSignal(dict)
    ui_task            = pyqtSignal(object)          # run callable safely on GUI thread


# ─────────────────────────────────────────────────────────────────────────────
#  Small reusable widgets
# ─────────────────────────────────────────────────────────────────────────────
# ─────────────────────────────────────────────────────────────────────────────
#  Tactile Hardware Widgets (Teenage Engineering / Braun)
# ─────────────────────────────────────────────────────────────────────────────
_DOT_FONT_3X5 = {
    "A": ["010", "101", "111", "101", "101"],
    "B": ["110", "101", "110", "101", "110"],
    "C": ["011", "100", "100", "100", "011"],
    "D": ["110", "101", "101", "101", "110"],
    "E": ["111", "100", "110", "100", "111"],
    "F": ["111", "100", "110", "100", "100"],
    "G": ["011", "100", "101", "101", "011"],
    "H": ["101", "101", "111", "101", "101"],
    "I": ["111", "010", "010", "010", "111"],
    "J": ["001", "001", "001", "101", "010"],
    "K": ["101", "101", "110", "101", "101"],
    "L": ["100", "100", "100", "100", "111"],
    "M": ["101", "111", "101", "101", "101"],
    "N": ["110", "101", "101", "101", "101"],
    "O": ["010", "101", "101", "101", "010"],
    "P": ["110", "101", "110", "100", "100"],
    "Q": ["010", "101", "101", "111", "001"],
    "R": ["110", "101", "110", "101", "101"],
    "S": ["011", "100", "010", "001", "110"],
    "T": ["111", "010", "010", "010", "010"],
    "U": ["101", "101", "101", "101", "010"],
    "V": ["101", "101", "101", "101", "010"],
    "W": ["101", "101", "101", "111", "101"],
    "X": ["101", "101", "010", "101", "101"],
    "Y": ["101", "101", "010", "010", "010"],
    "Z": ["111", "001", "010", "100", "111"],
    "0": ["111", "101", "101", "101", "111"],
    "1": ["010", "110", "010", "010", "111"],
    "2": ["110", "001", "010", "100", "111"],
    "3": ["110", "001", "010", "001", "110"],
    "4": ["101", "101", "111", "001", "001"],
    "5": ["111", "100", "110", "001", "110"],
    "6": ["011", "100", "111", "101", "111"],
    "7": ["111", "001", "010", "010", "010"],
    "8": ["111", "101", "111", "101", "111"],
    "9": ["111", "101", "111", "001", "110"],
    ":": ["0", "1", "0", "1", "0"],
    "-": ["00", "00", "11", "00", "00"],
    ".": ["0", "0", "0", "0", "1"],
    "/": ["001", "001", "010", "100", "100"],
    " ": ["00", "00", "00", "00", "00"],
}


class ChassisWidget(QWidget):
    """Matte hardware chassis with 4x4 radial dot grain and corner ticks."""
    def __init__(self, corner_ticks: bool = False, parent=None):
        super().__init__(parent)
        self._corner_ticks = corner_ticks
        self._grain_tile = None
        self._grain_theme = None

    def _ensure_grain_tile(self):
        if self._grain_tile is not None and self._grain_theme == CURRENT_THEME:
            return self._grain_tile
        tile = QPixmap(4, 4)
        tile.fill(QColor(BG))
        p = QPainter(tile)
        r, g, b, a = GRAIN_RGBA
        p.fillRect(0, 0, 1, 1, QColor(r, g, b, a))
        p.end()
        self._grain_tile = tile
        self._grain_theme = CURRENT_THEME
        return tile

    def paintEvent(self, event):
        p = QPainter(self)
        p.drawTiledPixmap(self.rect(), self._ensure_grain_tile())
        if self._corner_ticks:
            p.setPen(QPen(QColor(TICK), 1))
            w, h = self.width(), self.height()
            d, m = 9, 5
            # Top-left
            p.drawLine(m, m, m + d, m); p.drawLine(m, m, m, m + d)
            # Top-right
            p.drawLine(w - m, m, w - m - d, m); p.drawLine(w - m, m, w - m, m + d)
            # Bottom-left
            p.drawLine(m, h - m, m + d, h - m); p.drawLine(m, h - m, m, h - m - d)
            # Bottom-right
            p.drawLine(w - m, h - m, w - m - d, h - m); p.drawLine(w - m, h - m, w - m, h - m - d)
        p.end()


class SpeakerGrille(QWidget):
    """Perforated 5x5 hardware speaker grille pattern."""
    def __init__(self, height: int = 24, parent=None):
        super().__init__(parent)
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r, g, b, a = GRILLE_RGBA
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(r, g, b, a))
        step = 5
        for y in range(4, self.height() - 2, step):
            for x in range(4, self.width() - 2, step):
                p.drawEllipse(QPointF(x, y), 1.0, 1.0)
        p.end()


class DotMatrixDisplay(QWidget):
    """Interactive 31x7 circular LED dot-matrix display (~12 fps, pauses when hidden)."""
    MODES = ("TEXT", "WAVE", "CLOCK", "SCAN")

    def __init__(self, text: str = "SWAMN  UNIT:SW-01  READY  ", parent=None):
        super().__init__(parent)
        self._cols = 31
        self._rows = 7
        self._mode_idx = 0
        self._tick = 0
        self._text = text
        self._bitmap = self._encode_text(text)
        self.setFixedSize(156, 36)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("31×7 LED Matrix — click to cycle mode (TEXT / WAVE / CLOCK / SCAN)")
        self._timer = QTimer(self)
        self._timer.setInterval(85)  # ~12 fps
        self._timer.timeout.connect(self._step)
        self._timer.start()

    def set_text(self, text: str):
        self._text = text
        self._bitmap = self._encode_text(text)
        self.update()

    def _encode_text(self, text: str):
        cols = []
        for ch in text.upper():
            glyph = _DOT_FONT_3X5.get(ch, _DOT_FONT_3X5[" "])
            w = len(glyph[0])
            for x in range(w):
                cols.append([glyph[y][x] == "1" for y in range(5)])
            cols.append([False] * 5)
        return cols if cols else [[False] * 5]

    def mousePressEvent(self, event):
        self._mode_idx = (self._mode_idx + 1) % len(self.MODES)
        self._tick = 0
        self.update()
        super().mousePressEvent(event)

    def _step(self):
        if not self.isVisible():
            return
        win = self.window()
        if win is not None and win.isMinimized():
            return
        self._tick += 1
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        # Recessed bezel
        p.setBrush(QColor(LCD_BG))
        p.setPen(QPen(QColor(LCD_BORDER), 1))
        p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 4, 4)

        pad_x, pad_y = 6.0, 5.0
        cell_w = (self.width() - pad_x * 2) / self._cols
        cell_h = (self.height() - pad_y * 2) / self._rows
        radius = min(cell_w, cell_h) * 0.34

        unlit = QColor(183, 211, 168, 28)
        lit_sage = QColor("#B7D3A8")
        lit_orange = QColor("#F2541B")
        mode = self.MODES[self._mode_idx]
        clock_bmp = None
        if mode == "CLOCK":
            clock_bmp = self._encode_text(datetime.now().strftime("%H:%M:%S"))

        for r in range(self._rows):
            for c in range(self._cols):
                on_color = unlit
                if mode == "TEXT":
                    if 1 <= r <= 5:
                        src_c = (c + self._tick) % len(self._bitmap)
                        if self._bitmap[src_c][r - 1]:
                            on_color = lit_orange if (c < 2 or c > self._cols - 3) else lit_sage
                elif mode == "WAVE":
                    center = 3.0 + math.sin((c * 0.42) + self._tick * 0.45) * 2.2
                    dist = abs(r - center)
                    if dist < 0.7:
                        on_color = lit_orange if c == (self._tick % self._cols) else lit_sage
                    elif dist < 1.35:
                        on_color = QColor(183, 211, 168, 120)
                elif mode == "CLOCK" and clock_bmp:
                    if 1 <= r <= 5 and c < len(clock_bmp):
                        if clock_bmp[c][r - 1]:
                            on_color = lit_orange if (self._tick // 6) % 2 == 0 and c in (7, 8, 17, 18) else lit_sage
                elif mode == "SCAN":
                    pos = self._tick % (self._cols * 2 - 2)
                    head = pos if pos < self._cols else (self._cols * 2 - 2 - pos)
                    dist = abs(c - head)
                    if dist == 0 and 1 <= r <= 5:
                        on_color = lit_orange
                    elif dist <= 2 and 2 <= r <= 4:
                        on_color = QColor(183, 211, 168, 150)
                    elif dist <= 4 and r == 3:
                        on_color = QColor(183, 211, 168, 80)

                cx = pad_x + (c + 0.5) * cell_w
                cy = pad_y + (r + 0.5) * cell_h
                p.setPen(Qt.NoPen)
                p.setBrush(on_color)
                p.drawEllipse(QPointF(cx, cy), radius, radius)
        p.end()


class OledTelemetryStrip(QWidget):
    """Recessed OLED/LCD telemetry strip with dot grid, scanlines, and mini signal meter."""
    def __init__(self, text: str = "IDLE RTH: --:--", parent=None):
        super().__init__(parent)
        self._text = text
        self._level = 0.0
        self._phase = 0
        self.setFixedSize(152, 30)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._timer = QTimer(self)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def setText(self, text: str):
        self._text = str(text)
        self.update()

    def set_level(self, level: float):
        self._level = max(0.0, min(1.0, float(level)))
        self.update()

    def setStyleSheet(self, _):
        # Preserve compatibility with existing callers; visual style is painted.
        self.update()

    def _tick(self):
        if not self.isVisible():
            return
        self._phase += 1
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        # Recessed screen body
        p.setBrush(QColor(LCD_BG))
        p.setPen(QPen(QColor(LCD_BORDER), 1))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 4, 4)

        # Subtle 3x3 pixel grid + faint scanlines
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(183, 211, 168, 12))
        for y in range(2, h - 1, 3):
            p.drawRect(1, y, w - 2, 1)

        # Mini animated signal meter (5 bars) on right
        bars = 5
        bx = w - 24
        for i in range(bars):
            bh = 4 + i * 3
            by = h - 6 - bh
            active = (self._level * bars > i) or (self._level == 0.0 and i == (self._phase // 3) % bars)
            p.setBrush(QColor("#F2541B" if (active and i == 4) else ("#B7D3A8" if active else "#333731")))
            p.drawRect(bx + i * 4, by, 2, bh)

        # Phosphor glow readout text
        f = QFont("IBM Plex Mono", 9, QFont.Bold)
        f.setStyleHint(QFont.Monospace)
        p.setFont(f)
        p.setPen(QColor(183, 211, 168, 65))
        p.drawText(QRectF(9, 1, w - 36, h), Qt.AlignVCenter | Qt.AlignLeft, self._text)
        p.setPen(QColor(LCD_TEXT))
        p.drawText(QRectF(8, 0, w - 36, h), Qt.AlignVCenter | Qt.AlignLeft, self._text)
        p.end()


class StatusDot(QWidget):
    """Inset 6px hardware LED lamp with soft glow when active."""
    def __init__(self, color=None):
        super().__init__()
        self.color = QColor(color if color is not None else DIM)
        self.setFixedSize(12, 12)

    def set_color(self, c):
        self.color = QColor(c)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        active = self.color.name().lower() not in (DIM.lower(), "#858178", "#79766d")
        # Recessed bezel ring
        p.setBrush(QColor(CARD2))
        p.setPen(QPen(QColor(BORDER2), 1))
        p.drawEllipse(QRectF(1, 1, 10, 10))
        if active:
            glow = QColor(self.color)
            glow.setAlpha(75)
            p.setBrush(glow)
            p.setPen(Qt.NoPen)
            p.drawEllipse(QRectF(0.5, 0.5, 11, 11))
        # Crisp 6px core lamp
        p.setBrush(self.color if active else QColor(BORDER))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QRectF(3, 3, 6, 6))
        if active:
            p.setBrush(QColor(255, 255, 255, 145))
            p.drawEllipse(QRectF(4.2, 4.0, 2.0, 1.6))


class MetricCard(QFrame):
    """Compact analog telemetry module card with machined orange/status tick."""
    def __init__(self, title, value="--", subtitle=""):
        super().__init__()
        self.setObjectName("card")
        self.setMinimumWidth(115)
        lo = QVBoxLayout(self)
        lo.setContentsMargins(12, 8, 12, 8)
        lo.setSpacing(2)

        self._accent_color = ACCENT
        self._title_lbl = QLabel(title.upper())
        self._title_lbl.setObjectName("section")
        self._val = QLabel(value)
        self._val.setObjectName("metric")
        self._val_color = None
        self._sub = QLabel(subtitle)
        self._sub.setObjectName("metric_sub")
        for w in [self._title_lbl, self._val, self._sub]:
            lo.addWidget(w)

    def set_value(self, value, subtitle=None, color=None):
        self._val.setText(str(value))
        if subtitle is not None:
            self._sub.setText(str(subtitle))
        self._val_color = color
        if color:
            self._val.setStyleSheet(f"color:{color};font-family:{MONO_FONT};font-size:17px;font-weight:700;")
        else:
            self._val.setStyleSheet("")

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(ACCENT))
        p.drawRect(1, 8, 3, max(8, self.height() - 18))


class ModeIndicator(QFrame):
    """Recessed OLED mode readout inside the left tool rail."""
    def __init__(self):
        super().__init__()
        self.setObjectName("recessed_well")
        lo = QVBoxLayout(self)
        lo.setContentsMargins(10, 8, 10, 8)
        lo.setSpacing(2)
        self._lbl = QLabel("SW-01 // MODE")
        self._lbl.setAlignment(Qt.AlignCenter)
        self._lbl.setObjectName("section")
        self._mode = QLabel("MANUAL")
        self._mode.setAlignment(Qt.AlignCenter)
        self._sub = QLabel("")
        self._sub.setAlignment(Qt.AlignCenter)
        for w in [self._lbl, self._mode, self._sub]:
            lo.addWidget(w)
        self._current_mode = MODE_MANUAL
        self.set(MODE_MANUAL)

    def refresh_theme(self):
        self.setStyleSheet(
            f"QFrame#recessed_well {{ background: {LCD_BG}; border: 1px solid {LCD_BORDER}; border-radius: 5px; }}"
        )
        self._lbl.setStyleSheet(f"color:{LCD_DIM};font-family:{MONO_FONT};font-size:8.5px;font-weight:700;letter-spacing:1.2px;")
        self._sub.setStyleSheet(f"color:{LCD_DIM};font-family:{MONO_FONT};font-size:9px;letter-spacing:0.6px;")
        self.set(self._current_mode)

    def set(self, mode):
        self._current_mode = mode
        self.setStyleSheet(
            f"QFrame#recessed_well {{ background: {LCD_BG}; border: 1px solid {LCD_BORDER}; border-radius: 5px; }}"
        )
        self._lbl.setStyleSheet(f"color:{LCD_DIM};font-family:{MONO_FONT};font-size:8.5px;font-weight:700;letter-spacing:1.2px;")
        c = {MODE_MANUAL: LCD_TEXT, MODE_RECORD: "#E08A0D", MODE_REPLAY: "#F2541B", MODE_RTH: "#D63A2E"}.get(mode, LCD_TEXT)
        s = {
            MODE_MANUAL: "MANUAL OVERRIDE",
            MODE_RECORD: "RECORDING PATH",
            MODE_REPLAY: "AUTOPILOT ACTIVE",
            MODE_RTH:    "RETURN TO HOME",
        }.get(mode, "")
        self._mode.setText(mode.upper())
        self._mode.setStyleSheet(f"color:{c};font-family:{MONO_FONT};font-size:14px;font-weight:700;letter-spacing:1.6px;")
        self._sub.setStyleSheet(f"color:{LCD_DIM};font-family:{MONO_FONT};font-size:9px;letter-spacing:0.6px;")
        self._sub.setText(s)


def card(title=None):
    """Create a raised hardware module panel. Returns (frame, layout)."""
    frame = QFrame()
    frame.setObjectName("card")
    lo = QVBoxLayout(frame)
    lo.setContentsMargins(12, 10, 12, 10)
    lo.setSpacing(8)
    if title:
        lbl = QLabel(title.upper())
        lbl.setObjectName("section")
        lbl.setWordWrap(True)
        lo.addWidget(lbl)
    return frame, lo


def small_label(text, color=None):
    lbl = QLabel(text)
    if color is not None:
        lbl.setStyleSheet(f"color:{color};font-size:11px;")
    else:
        lbl.setObjectName("metric_sub")
    lbl.setWordWrap(True)
    return lbl


def section_label(text):
    lbl = QLabel(text)
    lbl.setObjectName("title")
    return lbl


# ─────────────────────────────────────────────────────────────────────────────
#  Left Tool Rail (Sidebar)
# ─────────────────────────────────────────────────────────────────────────────
class Sidebar(QFrame):
    page_changed = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.setObjectName("sidebar")
        self.setFixedWidth(226)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self._buttons = []
        self._active_idx = 0
        self._build()

    def _build(self):
        lo = QVBoxLayout(self)
        lo.setContentsMargins(0, 0, 0, 0)
        lo.setSpacing(0)

        # ── Header / brand ────────────────────────────────────────────────
        self._hdr = QWidget()
        self._hdr.setObjectName("sidebar_hdr")
        self._hdr.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        hdr_lo = QHBoxLayout(self._hdr)
        hdr_lo.setContentsMargins(14, 12, 14, 10)
        hdr_lo.setSpacing(10)

        # Machined badge holding SWAMN vortex mark
        logo_wrap = QFrame()
        logo_wrap.setFixedSize(40, 40)
        logo_wrap.setStyleSheet(
            f"background:{LCD_BG};border:1px solid {LCD_BORDER};border-radius:5px;"
        )
        self._logo_wrap = logo_wrap
        lw_lo = QVBoxLayout(logo_wrap)
        lw_lo.setContentsMargins(3, 3, 3, 3)
        logo_lbl = QLabel()
        _px = _load_logo_pixmap(32, 0)
        if not _px.isNull():
            logo_lbl.setPixmap(_px)
            logo_lbl.setAlignment(Qt.AlignCenter)
        lw_lo.addWidget(logo_lbl)
        hdr_lo.addWidget(logo_wrap)

        txt_col = QVBoxLayout()
        txt_col.setSpacing(1)
        brand = QLabel("SWAMN")
        brand.setObjectName("brand")
        brand.setTextFormat(Qt.PlainText)
        tag = QLabel("UNIT: SW-01 // v4.1")
        tag.setObjectName("tagline")
        tag.setTextFormat(Qt.PlainText)
        txt_col.addWidget(brand)
        txt_col.addWidget(tag)
        hdr_lo.addLayout(txt_col)
        hdr_lo.addStretch()
        lo.addWidget(self._hdr)

        # ── Recessed OLED mode indicator ──────────────────────────────────
        mi_wrap = QWidget()
        mw_lo = QVBoxLayout(mi_wrap)
        mw_lo.setContentsMargins(12, 10, 12, 8)
        self.mode_indicator = ModeIndicator()
        mw_lo.addWidget(self.mode_indicator)
        lo.addWidget(mi_wrap)

        # ── Nav section label ─────────────────────────────────────────────
        self._nav_lbl = QLabel("MODULES")
        self._nav_lbl.setObjectName("section")
        lo.addWidget(self._nav_lbl)

        # ── Module keycap nav buttons ─────────────────────────────────────
        nav_container = QWidget()
        nav_lo = QVBoxLayout(nav_container)
        nav_lo.setContentsMargins(10, 2, 10, 2)
        nav_lo.setSpacing(4)
        pages = [
            ("navigation", "01 / LIVE",      0),
            ("map",        "02 / PATHS",     1),
            ("compass",    "03 / AUTOPILOT", 2),
            ("activity",   "04 / BOARDS",    3),
            ("settings",   "05 / CONFIG",    4),
            ("crosshair",  "06 / AI_LOCK",   5),
        ]
        for icon_name, label, idx in pages:
            btn = QPushButton(f"  {label}")
            btn.setObjectName("nav")
            btn.setMinimumHeight(34)
            btn.setIcon(_svg_icon(icon_name, ACCENT if idx == 0 else INK2, 14))
            btn.setIconSize(QSize(14, 14))
            btn.setProperty("nav_icon", icon_name)
            btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            btn.clicked.connect(lambda _=False, i=idx: self.select(i))
            nav_lo.addWidget(btn)
            self._buttons.append(btn)
        lo.addWidget(nav_container)

        lo.addStretch()

        # ── Perforated speaker grille hardware margin ─────────────────────
        grille_wrap = QWidget()
        gw_lo = QVBoxLayout(grille_wrap)
        gw_lo.setContentsMargins(14, 6, 14, 6)
        gw_lo.addWidget(SpeakerGrille(20))
        lo.addWidget(grille_wrap)

        # ── Footer info ───────────────────────────────────────────────────
        self._foot_widget = QWidget()
        self._foot_widget.setObjectName("sidebar_foot")
        self._foot_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        foot = QVBoxLayout(self._foot_widget)
        foot.setContentsMargins(14, 8, 14, 12)
        foot.setSpacing(2)
        self.kb_hint = small_label("WASD/ARROWS DRIVE  ·  Q/Z E/C SPD", DIM)
        self.kb_hint.setTextFormat(Qt.PlainText)
        self.kb_hint.setWordWrap(True)
        self.kb_hint.setMinimumWidth(0)
        foot.addWidget(self.kb_hint)
        lo.addWidget(self._foot_widget)
        self.refresh_theme()
        self.select(0)

    def refresh_theme(self):
        self._hdr.setStyleSheet(
            f"QWidget#sidebar_hdr {{ background: {PANEL}; border-bottom: 1px solid {BORDER}; }}"
        )
        self._logo_wrap.setStyleSheet(
            f"background:{LCD_BG};border:1px solid {LCD_BORDER};border-radius:5px;"
        )
        self._nav_lbl.setStyleSheet(
            f"padding: 6px 14px 4px 14px; color:{DIM}; font-family:{MONO_FONT}; font-size:9px; font-weight:700; letter-spacing:1.6px;"
        )
        self._foot_widget.setStyleSheet(
            f"QWidget#sidebar_foot {{ border-top: 1px solid {BORDER}; }}"
        )
        self.mode_indicator.refresh_theme()
        self._repolish_buttons()

    def _repolish_buttons(self):
        for i, btn in enumerate(self._buttons):
            active = (i == self._active_idx)
            btn.setProperty("active", str(active).lower())
            icon_name = btn.property("nav_icon")
            if icon_name:
                btn.setIcon(_svg_icon(icon_name, ACCENT if active else INK2, 14))
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def select(self, idx):
        self._active_idx = idx
        self._repolish_buttons()
        self.page_changed.emit(idx)


# ─────────────────────────────────────────────────────────────────────────────
#  Main window
# ─────────────────────────────────────────────────────────────────────────────
class MapWebPage(QWebEnginePage):
    def __init__(self, click_cb, wp_delete_cb=None, wp_move_cb=None, set_home_cb=None, parent=None):
        super().__init__(parent)
        self.click_cb     = click_cb
        self.wp_delete_cb = wp_delete_cb
        self.wp_move_cb   = wp_move_cb
        self.set_home_cb  = set_home_cb

    def javaScriptAlert(self, securityOrigin, msg):
        if msg.startswith("SWAMN_CLICK:"):
            payload = msg[len("SWAMN_CLICK:"):]
            lat, lon = payload.split(",", 1)
            self.click_cb(float(lat), float(lon))
        elif msg.startswith("SWAMN_WP_DELETE:"):
            idx = int(msg.split(":")[1])
            if self.wp_delete_cb:
                self.wp_delete_cb(idx)
        elif msg.startswith("SWAMN_WP_MOVE:"):
            parts = msg.split(":")
            idx   = int(parts[1])
            lat, lon = parts[2].split(",", 1)
            if self.wp_move_cb:
                self.wp_move_cb(idx, float(lat), float(lon))
        elif msg.startswith("SWAMN_SET_HOME:"):
            payload = msg[len("SWAMN_SET_HOME:"):]
            lat, lon = payload.split(",", 1)
            if self.set_home_cb:
                self.set_home_cb(float(lat), float(lon))
        else:
            super().javaScriptAlert(securityOrigin, msg)

class SwamnControlCenter(QMainWindow):

    def __init__(self):
        super().__init__()
        ensure_dirs()
        self.cfg     = load_config()
        self.signals = Signals()

        self.mode               = MODE_MANUAL
        self.autopilot_running  = False
        self._autopilot_gen     = 0
        self.path_points: list  = []
        self.path_name          = ""
        self.target_index       = 0
        self.last_gps_pos       = None
        self.last_heading       = None
        self.last_heading_src   = "gps"   # "mag" or "gps"
        self.avoid_until        = 0.0
        self.drive_cmd          = (0, 0)
        self.net_cmd            = "stop"
        self._keys_held: set    = set()
        self._last_drive_sent   = 0.0      # timestamp of last drive HTTP call
        # ── Home / RTH state ──────────────────────────────────────────────────
        _hlat = float(self.cfg.get("home_lat", 0.0))
        _hlon = float(self.cfg.get("home_lon", 0.0))
        self.home_point         = (_hlat, _hlon) if (_hlat != 0.0 or _hlon != 0.0) else None
        self.rth_active         = False
        # ── Failsafe / 5-min idle Auto-RTH & Quick Command state ──────────────
        self._fs_state = {
            "idle_rth_s":      300,
            "idle_rem_s":      None,
            "link_rth_s":      60,
            "auto_home":       True,
            "mission_rth":     True,
            "geofence_rth":    True,
            "trim":            0,
            "cruise_speed":    45,
            "failsafe_reason": "none",
            "extra_mode":      "none",
            "hold_heading":    None,
            "geofence_active": False,
        }
        self._motor_online      = False
        self._motor_last_rx     = 0.0
        self._last_fs_reason    = "none"
        self._geofence_center   = None
        self._geofence_radius_m = 60.0
        # ── Live Command AI heading-lock state ────────────────────────────────
        self._ai_enabled        = False   # is heading-lock active?
        self._ai_locked_heading = None    # the captured target heading (degrees)
        self._ai_Kp             = 1.2     # proportional gain (tunable via slider)
        self._ai_Ki             = 0.008   # integral gain (small, prevents wind windup)
        self._ai_integral       = 0.0     # accumulated integral error
        # ── GPS/Compass continuous poller ─────────────────────────────────────
        self.gps_poll_running   = False   # started after UI is built
        self._gps_stop_event    = threading.Event()
        self._closing           = False
        self._is_minimized      = False
        self._last_gps_rx       = 0.0
        self._ping_in_flight    = False
        self._cmd_queue         = queue.Queue(maxsize=4)
        self._last_board_ui     = {}
        self._last_fs_ui        = {}
        self._pending_map_js    = []
        threading.Thread(target=self._cmd_worker_loop, daemon=True, name="swamn-cmd").start()

        self.setWindowTitle("SWAMN Control Center  v4.1  ·  UNIT: SW-01")
        self.setAttribute(Qt.WA_StyledBackground, True)
        apply_theme(self.cfg.get("ui_theme", "light"))
        app_inst = QApplication.instance()
        if app_inst is not None:
            app_inst.setStyleSheet(STYLE)
        self.setStyleSheet(STYLE)
        self.resize(1460, 900)
        self.setMinimumSize(1100, 700)

        self._build_ui()
        self._bind_signals()
        self.signals.motor_telemetry.connect(self._on_motor_telemetry)

        # Timers
        self._drive_timer = QTimer(self); self._drive_timer.timeout.connect(self._repeat_drive)
        self._net_timer   = QTimer(self)   # no repeat needed — ESP manages its own timer
        self._ping_timer  = QTimer(self); self._ping_timer.timeout.connect(self.ping_all)
        self._ping_timer.start(2000)       # ping every 2s
        self._idle_ui_timer = QTimer(self); self._idle_ui_timer.timeout.connect(self._tick_idle_countdown)
        self._idle_ui_timer.start(1000)    # smooth 1s idle-RTH pill tick
        self._kb_timer    = QTimer(self); self._kb_timer.timeout.connect(self._kb_tick)
        self._kb_timer.start(80)
        # Defer heavy work until AFTER window is painted
        QTimer.singleShot(800,  self.ping_all)               # first ping after window shows
        QTimer.singleShot(2000, self._start_gps_poller)       # start persistent GPS/compass poller

        QApplication.instance().installEventFilter(self)

    # ─────────────────────────────────────────────────────────────────────────
    #  UI build
    # ─────────────────────────────────────────────────────────────────────────
    def _build_ui(self):
        central = ChassisWidget(corner_ticks=False)
        self._central_chassis = central
        self.setCentralWidget(central)
        outer   = QHBoxLayout(central); outer.setContentsMargins(0,0,0,0); outer.setSpacing(0)
        main_col = ChassisWidget(corner_ticks=False)
        main_lo = QVBoxLayout(main_col)
        main_lo.setContentsMargins(0,0,0,0); main_lo.setSpacing(0)

        self.sidebar = Sidebar()
        self._work_bay = ChassisWidget(corner_ticks=True)
        wb_lo = QVBoxLayout(self._work_bay)
        wb_lo.setContentsMargins(8, 8, 8, 8)
        wb_lo.setSpacing(0)

        self.stack   = QStackedWidget()
        self.stack.setAttribute(Qt.WA_StyledBackground, False)
        self.stack.setStyleSheet("QStackedWidget { background: transparent; }")
        self.stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        for page in [
            self._page_live(),
            self._page_path(),
            self._page_autopilot(),
            self._page_status(),
            self._page_settings(),
            self._page_live_ai(),
        ]:
            self.stack.addWidget(page)
        wb_lo.addWidget(self.stack, 1)

        main_lo.addWidget(self._build_header_bar())
        main_lo.addWidget(self._work_bay, 1)
        main_lo.addWidget(self._build_status_bar())
        outer.addWidget(self.sidebar)
        outer.addWidget(main_col, 1)
        self.sidebar.page_changed.connect(self.stack.setCurrentIndex)
        self.stack.setCurrentIndex(0)

    # ── Top Hardware Titlebar & Safety Strip ─────────────────────────────────
    def _build_header_bar(self):
        hdr = QFrame()
        hdr.setObjectName("header_bar")
        hdr.setFixedHeight(56)
        self._header_bar = hdr
        lo = QHBoxLayout(hdr)
        lo.setContentsMargins(14, 6, 14, 6)
        lo.setSpacing(8)

        # Machined SWAMN wordmark badge (works cleanly on both cream & dark)
        badge_wrap = QFrame()
        badge_wrap.setStyleSheet(
            f"background:{LCD_BG};border:1px solid {LCD_BORDER};border-radius:5px;"
        )
        self._hdr_logo_wrap = badge_wrap
        bw_lo = QHBoxLayout(badge_wrap)
        bw_lo.setContentsMargins(8, 3, 8, 3)
        bw_lo.setSpacing(0)
        banner_lbl = QLabel()
        banner_pix = _load_banner_logo_dark()
        if not banner_pix.isNull():
            scaled_b = banner_pix.scaled(118, 26, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            banner_lbl.setPixmap(scaled_b)
            banner_lbl.setFixedSize(scaled_b.width(), 26)
            banner_lbl.setAlignment(Qt.AlignCenter)
            badge_wrap.setFixedSize(scaled_b.width() + 18, 34)
        bw_lo.addWidget(banner_lbl)
        lo.addWidget(badge_wrap)

        # Interactive 31×7 LED dot-matrix telemetry display (click to cycle modes)
        self._dot_matrix = DotMatrixDisplay("SWAMN  UNIT:SW-01  LIVE  ")
        lo.addWidget(self._dot_matrix)

        self._hdr_extra_pill = QLabel("")
        self._hdr_extra_pill.setVisible(False)
        self._hdr_extra_pill.setStyleSheet(
            f"background:{ACCENT_SOFT};color:{ACCENT2};"
            f"border:1px solid {ACCENT};border-radius:4px;padding:3px 9px;"
            f"font-family:{MONO_FONT};font-size:10.5px;font-weight:700;letter-spacing:0.8px;"
        )
        lo.addWidget(self._hdr_extra_pill)

        lo.addStretch()

        self._hdr_link_btn = QPushButton("LINK: --")
        self._hdr_link_btn.setFixedHeight(30)
        self._hdr_link_btn.setStyleSheet("padding: 4px 8px 3px 8px; font-size: 10.5px;")
        self._hdr_link_btn.setToolTip("Active Shore<->Boat radio link (click to switch between LoRa and ESP-NOW)")
        self._hdr_link_btn.clicked.connect(self._open_radio_link_dialog)
        lo.addWidget(self._hdr_link_btn)

        self._hdr_fs_banner = QLabel("SAFE")
        self._hdr_fs_banner.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._hdr_fs_banner.setStyleSheet(
            f"background:rgba(46,155,82,22);color:{SUCCESS};"
            f"border:1px solid {SUCCESS};border-radius:4px;padding:4px 9px;"
            f"font-family:{MONO_FONT};font-size:10.5px;font-weight:700;letter-spacing:0.8px;"
        )
        lo.addWidget(self._hdr_fs_banner)

        # Recessed OLED/LCD Telemetry Strip for Idle RTH countdown
        self._hdr_idle_pill = OledTelemetryStrip("IDLE RTH: --:--")
        self._hdr_idle_pill.setToolTip("Time remaining before 5-min no-command Auto-RTH triggers")
        lo.addWidget(self._hdr_idle_pill)

        self._btn_hdr_ping = QPushButton("PING")
        self._btn_hdr_ping.setObjectName("aqua")
        self._btn_hdr_ping.setFixedHeight(30)
        self._btn_hdr_ping.setToolTip("Reset Idle Auto-RTH countdown timer (/failsafe/ping)")
        self._btn_hdr_ping.clicked.connect(self._ping_idle_timer)
        lo.addWidget(self._btn_hdr_ping)

        self._btn_hdr_fs = QPushButton("FAILSAFE")
        self._btn_hdr_fs.setFixedHeight(30)
        self._btn_hdr_fs.setToolTip("Open Failsafe & 5-Min Idle Auto-RTH Settings")
        self._btn_hdr_fs.clicked.connect(self._open_failsafe_dialog)
        lo.addWidget(self._btn_hdr_fs)

        self._btn_hdr_rth = QPushButton("RTH")
        self._btn_hdr_rth.setObjectName("warn")
        self._btn_hdr_rth.setFixedHeight(30)
        self._btn_hdr_rth.setToolTip("Trigger Return-to-Home immediately")
        self._btn_hdr_rth.clicked.connect(lambda: self._set_mode(MODE_RTH))
        lo.addWidget(self._btn_hdr_rth)

        self._btn_hdr_inspector = QPushButton("SPEC_PANEL")
        self._btn_hdr_inspector.setFixedHeight(30)
        self._btn_hdr_inspector.setToolTip("Collapse or expand the right inspector panel")
        self._btn_hdr_inspector.clicked.connect(self._toggle_inspector)
        lo.addWidget(self._btn_hdr_inspector)

        self._btn_hdr_theme = QPushButton("TX-6" if CURRENT_THEME == "light" else "CREAM")
        self._btn_hdr_theme.setFixedHeight(30)
        self._btn_hdr_theme.setToolTip("Toggle Matte Stone Cream / TX-6 Charcoal theme")
        self._btn_hdr_theme.clicked.connect(self._toggle_theme)
        lo.addWidget(self._btn_hdr_theme)

        self._btn_hdr_fullscreen = QPushButton("FULL")
        self._btn_hdr_fullscreen.setFixedHeight(30)
        self._btn_hdr_fullscreen.setToolTip("Toggle Full Screen Mode (F11 / Esc to exit)")
        self._btn_hdr_fullscreen.clicked.connect(self._toggle_fullscreen)
        lo.addWidget(self._btn_hdr_fullscreen)
        self._inspector_open = True
        return hdr

    def _toggle_inspector(self):
        if hasattr(self, "_live_inspector") and self._live_inspector is not None:
            self._inspector_open = not getattr(self, "_inspector_open", True)
            self._live_inspector.setVisible(self._inspector_open)
            self._btn_hdr_inspector.setObjectName("" if self._inspector_open else "aqua")
            self._btn_hdr_inspector.style().unpolish(self._btn_hdr_inspector)
            self._btn_hdr_inspector.style().polish(self._btn_hdr_inspector)

    def _toggle_theme(self):
        new_theme = "dark" if CURRENT_THEME == "light" else "light"
        apply_theme(new_theme)
        self.cfg["ui_theme"] = new_theme
        save_config(self.cfg)
        app_inst = QApplication.instance()
        if app_inst is not None:
            app_inst.setStyleSheet(STYLE)
        self.setStyleSheet(STYLE)
        if hasattr(self, "sidebar"):
            self.sidebar.refresh_theme()
        if hasattr(self, "_hdr_logo_wrap"):
            self._hdr_logo_wrap.setStyleSheet(
                f"background:{LCD_BG};border:1px solid {LCD_BORDER};border-radius:5px;"
            )
        if hasattr(self, "_btn_hdr_theme"):
            self._btn_hdr_theme.setText("TX-6" if new_theme == "light" else "CREAM")
        if hasattr(self, "_status_bar"):
            self._status_bar.setStyleSheet(
                f"QFrame#status_bar {{ background: {PANEL}; border-top: 1px solid {BORDER}; }}"
            )
        for name, (dot, state, ip) in getattr(self, "_status_bar_widgets", {}).items():
            state.setStyleSheet(f"color:{INK2};font-family:{MONO_FONT};font-size:10px;")
            ip.setStyleSheet(f"color:{DIM};font-family:{MONO_FONT};font-size:9.5px;")
            dot.update()
        for lbl in getattr(self, "_status_bar_labels", []):
            lbl.setStyleSheet(f"color:{TEXT};font-family:{MONO_FONT};font-weight:700;font-size:10px;letter-spacing:0.8px;")
        if hasattr(self, "_live_hud_spd"):
            self._live_hud_spd.setStyleSheet(f"color:{TEXT};font-family:{MONO_FONT};font-size:11px;font-weight:700;")
        if hasattr(self, "home_lbl"):
            self.home_lbl.setStyleSheet(f"color:{TEXT};font-size:11px;")
        for mc in self.findChildren(MetricCard):
            if mc._val_color:
                mc._val.setStyleSheet(f"color:{mc._val_color};font-family:{MONO_FONT};font-size:17px;font-weight:700;")
            else:
                mc._val.setStyleSheet(f"color:{TEXT};font-family:{MONO_FONT};font-size:17px;font-weight:700;")
            mc.update()
        if hasattr(self, "_mode_bar"):
            self._mode_bar.setStyleSheet(
                f"color:{ACCENT};font-family:{MONO_FONT};font-size:10.5px;font-weight:700;letter-spacing:1.2px;"
            )
        if hasattr(self, "_clock"):
            self._clock.setStyleSheet(f"color:{INK2};font-family:{MONO_FONT};font-size:10.5px;")
        if hasattr(self, "_dot_matrix"):
            self._dot_matrix.update()
        if hasattr(self, "_hdr_idle_pill"):
            self._hdr_idle_pill.update()
        self.update()
        for w in self.findChildren(ChassisWidget):
            w.update()
        for w in self.findChildren(SpeakerGrille):
            w.update()

    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
            self._btn_hdr_fullscreen.setText("FULL")
        else:
            self.showFullScreen()
            self._btn_hdr_fullscreen.setText("EXIT")

    def _map_js(self, js: str, active_only: bool = False):
        """Run a map JS command on the Map tab and/or Live Command tactical map."""
        if active_only:
            if self.isMinimized():
                # Keep at most latest boat + accuracy update to flush on restore
                if len(self._pending_map_js) >= 2:
                    self._pending_map_js.pop(0)
                self._pending_map_js.append(js)
                return
            idx = self.stack.currentIndex() if hasattr(self, "stack") else -1
            if idx == 0 and hasattr(self, "live_map_view"):
                self.live_map_view.page().runJavaScript(js)
            elif idx == 1 and hasattr(self, "map_view"):
                self.map_view.page().runJavaScript(js)
            return

        if hasattr(self, "map_view"):
            self.map_view.page().runJavaScript(js)
        if hasattr(self, "live_map_view"):
            self.live_map_view.page().runJavaScript(js)

    def _center_live_map(self):
        pt = self.last_gps_pos or self.home_point
        if pt and (pt[0] != 0.0 or pt[1] != 0.0):
            self._map_js(f"centerMapOn({pt[0]}, {pt[1]});")
        else:
            self._log("No GPS fix or Home position yet to center map.", WARN)

    # ── Status bar (Hardware LED Strip) ──────────────────────────────────────
    def _build_status_bar(self):
        bar = QFrame()
        bar.setObjectName("status_bar")
        bar.setStyleSheet(
            "QFrame#status_bar {"
            f"background: {PANEL};"
            f"border-top: 1px solid {BORDER};"
            "}"
        )
        bar.setFixedHeight(36)
        self._status_bar = bar
        lo = QHBoxLayout(bar)
        lo.setContentsMargins(16, 0, 16, 0)
        lo.setSpacing(18)
        self._status_bar_widgets: dict = {}
        self._status_bar_labels: list = []
        for idx, (name, short) in enumerate([
            ("Motor Controller",  "CH.01 MOT"),
            ("Servo / Net Winch", "CH.02 NET"),
            ("GPS + Compass",     "CH.03 GPS"),
            ("Camera Control",    "CH.04 CAM"),
            ("WiFi Access Point", "CH.05 AP"),
        ]):
            dot   = StatusDot()
            lbl   = QLabel(short)
            lbl.setStyleSheet(f"color:{TEXT};font-family:{MONO_FONT};font-weight:700;font-size:10px;letter-spacing:0.8px;")
            self._status_bar_labels.append(lbl)
            state = QLabel("OFF")
            state.setStyleSheet(f"color:{INK2};font-family:{MONO_FONT};font-size:10px;")
            ip    = QLabel("")
            ip.setStyleSheet(f"color:{DIM};font-family:{MONO_FONT};font-size:9.5px;")
            row   = QHBoxLayout(); row.setSpacing(5)
            for w in [dot, lbl, state, ip]:
                row.addWidget(w)
            lo.addLayout(row)
            self._status_bar_widgets[name] = (dot, state, ip)
        lo.addStretch()
        self._mode_bar = QLabel("MODE: MANUAL")
        self._mode_bar.setStyleSheet(
            f"color:{ACCENT};font-family:{MONO_FONT};font-size:10.5px;font-weight:700;letter-spacing:1.2px;"
        )
        lo.addWidget(self._mode_bar)
        self._clock = QLabel(datetime.now().strftime("%H:%M:%S"))
        self._clock.setStyleSheet(f"color:{INK2};font-family:{MONO_FONT};font-size:10.5px;")
        lo.addWidget(self._clock)
        self._clock_timer = QTimer(self)
        self._clock_timer.timeout.connect(lambda: self._clock.setText(datetime.now().strftime("%H:%M:%S")))
        self._clock_timer.start(1000)
        return bar

    # ── Live command page ────────────────────────────────────────────────────
    def _page_live(self):
        page = QWidget(); lo = QVBoxLayout(page)
        lo.setContentsMargins(16, 10, 16, 8); lo.setSpacing(8)

        # Top bar
        top = QHBoxLayout()
        tb  = QVBoxLayout(); tb.setSpacing(2)
        tb.addWidget(section_label("Live Command"))
        sub = small_label("Manual / Record / Replay · live tactical map & boat commands")
        sub.setWordWrap(False)
        tb.addWidget(sub)
        top.addLayout(tb); top.addStretch()

        # Mode buttons
        self._btn_manual = QPushButton(" MANUAL");  self._btn_manual.setObjectName("primary")
        self._btn_manual.setIcon(_svg_icon("navigation", "#FFFFFF", 13))
        self._btn_record = QPushButton(" RECORD");  self._btn_record.setObjectName("warn")
        self._btn_record.setIcon(_svg_icon("circle", "#FCD34D", 13))
        self._btn_replay = QPushButton(" REPLAY");  self._btn_replay.setObjectName("success")
        self._btn_replay.setIcon(_svg_icon("play", "#6EE7B7", 13))
        for b in [self._btn_manual, self._btn_record, self._btn_replay]:
            b.setIconSize(QSize(13, 13))
            b.setMinimumWidth(104); b.setFixedHeight(34); top.addWidget(b)
        self._btn_manual.clicked.connect(lambda: self._set_mode(MODE_MANUAL))
        self._btn_record.clicked.connect(lambda: self._set_mode(MODE_RECORD))
        self._btn_replay.clicked.connect(lambda: self._set_mode(MODE_REPLAY))
        lo.addLayout(top)

        # Metrics
        mrow = QHBoxLayout()
        self.m_speed     = MetricCard("Speed", "0.0 km/h", "standby")
        self.m_compass   = MetricCard("Compass", "---", "no fix")
        self.m_gps       = MetricCard("GPS", "--", "waiting")
        self.m_motors    = MetricCard("Motors / Home", "L 0% · R 0%", "home: --")
        self.m_path      = MetricCard("Path", "0", "waypoints")
        self.m_mode      = MetricCard("Mode", "manual", "standby")
        for m in [self.m_speed, self.m_compass, self.m_gps, self.m_motors, self.m_path, self.m_mode]:
            mrow.addWidget(m)
        lo.addLayout(mrow)

        # Main two-column area
        main = QHBoxLayout(); main.setSpacing(14)

        # Left column: Live Tactical Map & Nav HUD
        left_col = QVBoxLayout(); left_col.setSpacing(10)

        live_map_card, live_map_lo = card("Live Tactical Map & Navigation Telemetry")
        hud_row = QHBoxLayout(); hud_row.setSpacing(10)
        self._live_hud_hdg  = small_label("HDG: ---°", ACCENT2)
        self._live_hud_spd  = small_label("SPD: 0.0 km/h", TEXT)
        self._live_hud_home = small_label("HOME: --", DIM)
        self._live_hud_mot  = small_label("MOT: L 0% R 0%", DIM)
        self._live_hud_pos  = small_label("POS: --, --", DIM)
        for lbl in (self._live_hud_hdg, self._live_hud_spd, self._live_hud_home, self._live_hud_mot, self._live_hud_pos):
            lbl.setStyleSheet("font-family:'Cascadia Code','Consolas',monospace;font-size:11px;font-weight:700;")
            hud_row.addWidget(lbl)
        hud_row.addStretch()
        b_live_center = QPushButton(" Center")
        b_live_center.setIcon(_svg_icon("crosshair", TEXT, 13))
        b_live_center.setIconSize(QSize(13, 13))
        b_live_center.setFixedHeight(26)
        b_live_center.setToolTip("Center live map on boat (or home)")
        b_live_center.clicked.connect(self._center_live_map)
        b_live_home = QPushButton(" Set Home")
        b_live_home.setObjectName("aqua")
        b_live_home.setIcon(_svg_icon("home", ACCENT2, 13))
        b_live_home.setIconSize(QSize(13, 13))
        b_live_home.setFixedHeight(26)
        b_live_home.setToolTip("Set Home to current boat GPS position")
        b_live_home.clicked.connect(self._set_home_here)
        hud_row.addWidget(b_live_center)
        hud_row.addWidget(b_live_home)
        live_map_lo.addLayout(hud_row)

        self.live_map_view = QWebEngineView()
        self.live_map_view.setMinimumHeight(400)
        self.live_map_page = MapWebPage(
            self._on_map_clicked,
            wp_delete_cb=self._wp_delete_by_index,
            wp_move_cb=self._wp_move_by_index,
            set_home_cb=self._set_home_from_map,
            parent=self.live_map_view,
        )
        self.live_map_page.setBackgroundColor(QColor("#1B1E1A"))
        self.live_map_view.setPage(self.live_map_page)
        self.live_map_view.setHtml(self._generate_map_html())
        live_map_lo.addWidget(self.live_map_view, 1)
        left_col.addWidget(live_map_card, 1)

        # Quick Boat Commands & Steering Trim card
        cmd_card, cmd_lo = card("01 / Quick Commands & Trim")
        trim_row = QHBoxLayout(); trim_row.setSpacing(6)
        trim_row.addWidget(small_label("Trim:"))
        self._trim_slider = QSlider(Qt.Horizontal)
        self._trim_slider.setRange(-20, 20)
        self._trim_slider.setValue(0)
        self._trim_slider.setToolTip("Differential steering trim (-20 Left .. +20 Right)")
        self._trim_val_lbl = QLabel("0 (Bal)")
        self._trim_val_lbl.setStyleSheet(f"color:{ACCENT2};font-weight:700;min-width:52px;")
        self._trim_slider.valueChanged.connect(self._on_trim_slider_changed)
        self._trim_slider.sliderReleased.connect(self._send_trim_from_slider)
        b_trim_zero = QPushButton("0"); b_trim_zero.setFixedWidth(36); b_trim_zero.setStyleSheet("padding:4px 4px;")
        b_trim_zero.clicked.connect(lambda: self._apply_trim(0))
        b_trim_set = QPushButton("Set"); b_trim_set.setObjectName("aqua"); b_trim_set.setFixedWidth(48); b_trim_set.setStyleSheet("padding:4px 6px;")
        b_trim_set.clicked.connect(self._send_trim_from_slider)
        trim_row.addWidget(self._trim_slider, 1)
        trim_row.addWidget(self._trim_val_lbl)
        trim_row.addWidget(b_trim_zero)
        trim_row.addWidget(b_trim_set)
        cmd_lo.addLayout(trim_row)

        qcmd_params = QGridLayout(); qcmd_params.setSpacing(6)
        qcmd_params.addWidget(small_label("Cmd Speed:", DIM), 0, 0)
        self._cmd_speed_spin = QSpinBox()
        self._cmd_speed_spin.setRange(0, 100); self._cmd_speed_spin.setValue(35); self._cmd_speed_spin.setSuffix("%")
        self._cmd_speed_spin.setFixedWidth(82)
        qcmd_params.addWidget(self._cmd_speed_spin, 0, 1)

        qcmd_params.addWidget(small_label("Orbit R:", DIM), 0, 2)
        self._cmd_orbit_rad = QDoubleSpinBox()
        self._cmd_orbit_rad.setRange(3.0, 100.0); self._cmd_orbit_rad.setValue(10.0); self._cmd_orbit_rad.setSuffix(" m")
        self._cmd_orbit_rad.setDecimals(1); self._cmd_orbit_rad.setFixedWidth(92)
        qcmd_params.addWidget(self._cmd_orbit_rad, 0, 3)

        self._cmd_hdg_cur_cb = QCheckBox("Lock Current Hdg")
        self._cmd_hdg_cur_cb.setChecked(True)
        qcmd_params.addWidget(self._cmd_hdg_cur_cb, 1, 0, 1, 2)

        self._cmd_hdg_spin = QSpinBox()
        self._cmd_hdg_spin.setRange(0, 359); self._cmd_hdg_spin.setValue(0); self._cmd_hdg_spin.setSuffix("°")
        self._cmd_hdg_spin.setFixedWidth(82)
        self._cmd_hdg_spin.setEnabled(False)
        self._cmd_hdg_cur_cb.toggled.connect(lambda chk: self._cmd_hdg_spin.setEnabled(not chk))
        qcmd_params.addWidget(self._cmd_hdg_spin, 1, 2)
        qcmd_params.setColumnStretch(4, 1)
        cmd_lo.addLayout(qcmd_params)

        qcmd_btns = QGridLayout(); qcmd_btns.setSpacing(6)
        b_hdg_hold = QPushButton(" Heading Hold"); b_hdg_hold.setObjectName("primary")
        b_hdg_hold.setIcon(_svg_icon("compass", "#FFFFFF", 13))
        b_cruise   = QPushButton(" Straight Cruise"); b_cruise.setObjectName("aqua")
        b_cruise.setIcon(_svg_icon("navigation", ACCENT2, 13))
        b_orbit    = QPushButton(" Orbit"); b_orbit.setObjectName("success")
        b_orbit.setIcon(_svg_icon("anchor", "#6EE7B7", 13))
        b_cmd_stop = QPushButton(" Stop"); b_cmd_stop.setObjectName("danger")
        b_cmd_stop.setIcon(_svg_icon("square", "#FCA5A5", 13))
        for b in [b_hdg_hold, b_cruise, b_orbit, b_cmd_stop]:
            b.setIconSize(QSize(13, 13))
            b.setFixedHeight(32)
        b_hdg_hold.clicked.connect(self._cmd_heading_hold)
        b_cruise.clicked.connect(self._cmd_cruise)
        b_orbit.clicked.connect(self._cmd_orbit)
        b_cmd_stop.clicked.connect(self._cmd_stop_extra_modes)
        qcmd_btns.addWidget(b_hdg_hold, 0, 0)
        qcmd_btns.addWidget(b_cruise,   0, 1)
        qcmd_btns.addWidget(b_orbit,    1, 0)
        qcmd_btns.addWidget(b_cmd_stop, 1, 1)
        cmd_lo.addLayout(qcmd_btns)

        self._extra_mode_lbl = small_label("Active Mode: MANUAL / STANDBY  |  Trim: 0", DIM)
        cmd_lo.addWidget(self._extra_mode_lbl)
        main.addLayout(left_col, 3)

        # Right column (wrapped in scroll area so 1100x700 stays spacious)
        right = QVBoxLayout(); right.setSpacing(10); right.setContentsMargins(0, 0, 6, 0)

        # Hidden motor-speed state used by WASD/arrow steering.
        fallback_speed = int(self.cfg.get("manual_speed", 40))
        left_speed = int(self.cfg.get("manual_speed_left", fallback_speed))
        right_speed = int(self.cfg.get("manual_speed_right", fallback_speed))
        self.speed_slider_left = QSlider(Qt.Horizontal, self)
        self.speed_slider_left.setRange(10, 90)
        self.speed_slider_left.setValue(left_speed)
        self.speed_slider_left.hide()
        self.speed_slider_right = QSlider(Qt.Horizontal, self)
        self.speed_slider_right.setRange(10, 90)
        self.speed_slider_right.setValue(right_speed)
        self.speed_slider_right.hide()
        self.speed_slider = self.speed_slider_left

        # Return to Home & 5-Min Idle Failsafe Center
        rc_card, rc_layout = card("02 / Home & Failsafe RTH")
        rc_layout.addWidget(small_label(
            "Auto-RTH engages after idle timeout (default 5 min), link loss (60s), or geofence breach.", DIM))

        home_row = QHBoxLayout(); home_row.setSpacing(5)
        b_set_home = QPushButton("Home")
        b_set_home.setObjectName("primary")
        b_set_home.setIcon(_svg_icon("pin", "#FFFFFF", 12))
        b_set_home.setIconSize(QSize(12, 12))
        b_set_home.setStyleSheet("padding:5px 6px;")
        b_set_home.clicked.connect(self._set_home_here)

        b_trigger_rth = QPushButton("RTH")
        b_trigger_rth.setObjectName("warn")
        b_trigger_rth.setIcon(_svg_icon("home", "#E08A0D", 12))
        b_trigger_rth.setIconSize(QSize(12, 12))
        b_trigger_rth.setStyleSheet("padding:5px 6px;")
        b_trigger_rth.clicked.connect(lambda: self._set_mode(MODE_RTH))

        b_cancel_rth = QPushButton("Cancel")
        b_cancel_rth.setObjectName("danger")
        b_cancel_rth.setIcon(_svg_icon("x", "#D63A2E", 12))
        b_cancel_rth.setIconSize(QSize(12, 12))
        b_cancel_rth.setStyleSheet("padding:5px 6px;")
        b_cancel_rth.clicked.connect(lambda: self.signals.request_set_mode.emit(MODE_MANUAL))

        home_row.addWidget(b_set_home, 1)
        home_row.addWidget(b_trigger_rth, 1)
        home_row.addWidget(b_cancel_rth, 1)
        rc_layout.addLayout(home_row)

        self.home_lbl = small_label(f"Current Home: {self.home_point[0]:.6f}, {self.home_point[1]:.6f}" if self.home_point else "Current Home: Not Set", TEXT)
        rc_layout.addWidget(self.home_lbl)

        # Live Idle RTH & Failsafe reason row
        self._fs_card_status = small_label("Idle RTH: --:--  |  Failsafe: SAFE", ACCENT2)
        self._fs_card_status.setStyleSheet(f"color:{ACCENT2};font-size:12px;font-weight:700;padding:2px 0;")
        rc_layout.addWidget(self._fs_card_status)

        idle_row = QHBoxLayout(); idle_row.setSpacing(6)
        idle_row.addWidget(small_label("Idle Timeout:", DIM))
        self._fs_idle_combo = QComboBox()
        for label_txt, sec_val in [("1 min", 60), ("3 min", 180), ("5 min", 300), ("10 min", 600), ("OFF", 0)]:
            self._fs_idle_combo.addItem(label_txt, sec_val)
        self._fs_idle_combo.setCurrentIndex(2)  # 5 min default
        self._fs_idle_combo.currentIndexChanged.connect(self._on_idle_combo_changed)
        idle_row.addWidget(self._fs_idle_combo)

        b_ping_idle = QPushButton(" Reset Idle (Ping)")
        b_ping_idle.setObjectName("aqua")
        b_ping_idle.setIcon(_svg_icon("refresh", ACCENT2, 13))
        b_ping_idle.setIconSize(QSize(13, 13))
        b_ping_idle.clicked.connect(self._ping_idle_timer)
        idle_row.addWidget(b_ping_idle, 1)
        rc_layout.addLayout(idle_row)

        toggles_row = QHBoxLayout(); toggles_row.setSpacing(10)
        self._fs_auto_home_cb = QCheckBox("Auto-Home on GPS Fix")
        self._fs_auto_home_cb.setChecked(True)
        self._fs_auto_home_cb.toggled.connect(lambda v: self._apply_failsafe_patch({"auto_home": bool(v)}))
        self._fs_mission_rth_cb = QCheckBox("Mission-End Auto-RTH")
        self._fs_mission_rth_cb.setChecked(True)
        self._fs_mission_rth_cb.toggled.connect(self._on_mission_rth_toggled)
        toggles_row.addWidget(self._fs_auto_home_cb)
        toggles_row.addWidget(self._fs_mission_rth_cb)
        rc_layout.addLayout(toggles_row)

        gf_row = QHBoxLayout(); gf_row.setSpacing(6)
        gf_row.addWidget(small_label("Fence:", DIM))
        self._gf_radius_spin = QDoubleSpinBox()
        self._gf_radius_spin.setRange(15.0, 500.0); self._gf_radius_spin.setValue(60.0)
        self._gf_radius_spin.setSingleStep(10.0); self._gf_radius_spin.setDecimals(0); self._gf_radius_spin.setSuffix(" m")
        self._gf_radius_spin.setFixedWidth(72)
        b_gf_arm = QPushButton(" Arm"); b_gf_arm.setObjectName("success")
        b_gf_arm.setIcon(_svg_icon("shield", "#6EE7B7", 13))
        b_gf_arm.setIconSize(QSize(13, 13))
        b_gf_arm.setStyleSheet("padding:6px 10px;")
        b_gf_arm.clicked.connect(self._arm_geofence)
        b_gf_off = QPushButton("Disarm"); b_gf_off.setObjectName("danger")
        b_gf_off.setStyleSheet("padding:6px 10px;")
        b_gf_off.clicked.connect(self._disarm_geofence)
        b_fs_cfg = QPushButton(" More"); b_fs_cfg.clicked.connect(self._open_failsafe_dialog)
        b_fs_cfg.setIcon(_svg_icon("settings", TEXT, 13))
        b_fs_cfg.setIconSize(QSize(13, 13))
        b_fs_cfg.setStyleSheet("padding:6px 10px;")
        gf_row.addWidget(self._gf_radius_spin)
        gf_row.addWidget(b_gf_arm, 1)
        gf_row.addWidget(b_gf_off, 1)
        gf_row.addWidget(b_fs_cfg, 1)
        rc_layout.addLayout(gf_row)

        right.addWidget(rc_card)
        right.addWidget(cmd_card)

        # Path quick controls
        pc, pl = card("Path Actions  (GPS + Compass)")
        pr = QHBoxLayout(); pr.setSpacing(6)
        blp = QPushButton("Load Bot"); blp.setStyleSheet("padding:6px 8px;"); blp.clicked.connect(self.load_path_from_bot)
        bsp = QPushButton("Save PC"); bsp.setObjectName("success"); bsp.setStyleSheet("padding:6px 8px;"); bsp.clicked.connect(self.save_path_to_pc)
        bcp = QPushButton("Clear Path"); bcp.setObjectName("danger"); bcp.setStyleSheet("padding:6px 8px;"); bcp.clicked.connect(self.clear_path)
        pr.addWidget(blp, 1); pr.addWidget(bsp, 1); pr.addWidget(bcp, 1)
        pl.addLayout(pr)
        self._path_quick_info = small_label("No path loaded.")
        pl.addWidget(self._path_quick_info)
        right.addWidget(pc)
        right.addStretch()

        right_wrap = QWidget(); right_wrap.setLayout(right)
        right_scroll = QScrollArea()
        right_scroll.setWidget(right_wrap)
        right_scroll.setWidgetResizable(True)
        right_scroll.setFrameShape(QFrame.NoFrame)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        right_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        right_scroll.setStyleSheet(
            f"QScrollArea {{ background: transparent; border: none; }}"
            f"QScrollBar:vertical {{ background:{CARD}; width:5px; border-radius:3px; }}"
            f"QScrollBar::handle:vertical {{ background:{BORDER2}; border-radius:3px; min-height:20px; }}"
            f"QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}"
        )
        right_scroll.setMinimumWidth(450)
        right_scroll.setMaximumWidth(520)
        self._live_inspector = right_scroll
        main.addWidget(right_scroll, 2)
        lo.addLayout(main, 1)

        # Log
        self.log_box = QTextEdit(); self.log_box.setReadOnly(True); self.log_box.setFixedHeight(54)
        lo.addWidget(self.log_box)
        return page



    def _page_path(self):
        page = QWidget(); lo = QVBoxLayout(page)
        lo.setContentsMargins(22, 16, 22, 14); lo.setSpacing(10)
        lo.addWidget(section_label("Interactive Map & Path Manager"))
        lo.addWidget(small_label(
            "Click on the map to add waypoints, drag markers to adjust, or generate a quick survey pattern. "
            "Launch autonomous Boat Patrol (/patrol) with Loop & Auto-RTH options or run PC Replay."
        ))

        # Row 1: Replay & Boat Patrol settings
        sc, sl = card("Mission & Patrol Settings")
        row = QHBoxLayout(); row.setSpacing(10)
        self.auto_speed  = QSpinBox();       self.auto_speed.setRange(10, 90);  self.auto_speed.setValue(int(self.cfg["auto_speed"]));          self.auto_speed.setSuffix(" %")
        self.wp_radius   = QDoubleSpinBox(); self.wp_radius.setRange(1.0, 20.0); self.wp_radius.setValue(float(self.cfg["waypoint_radius_m"])); self.wp_radius.setSuffix(" m"); self.wp_radius.setSingleStep(0.5)
        self.avoid_speed = QSpinBox();       self.avoid_speed.setRange(10, 80); self.avoid_speed.setValue(int(self.cfg["avoidance_speed"]));     self.avoid_speed.setSuffix(" %")
        self.avoid_secs  = QDoubleSpinBox(); self.avoid_secs.setRange(0.5, 8.0); self.avoid_secs.setValue(float(self.cfg["avoidance_turn_s"])); self.avoid_secs.setSuffix(" s"); self.avoid_secs.setSingleStep(0.5)
        for lbl, w in [("Cruise/Auto", self.auto_speed), ("WP radius", self.wp_radius),
                        ("Avoid speed", self.avoid_speed), ("Avoid turn", self.avoid_secs)]:
            row.addWidget(small_label(lbl)); row.addWidget(w)

        row.addWidget(small_label(" | ", DIM))
        self.patrol_loop_cb = QCheckBox("Loop Patrol")
        self.patrol_loop_cb.setChecked(False)
        self.patrol_rth_cb = QCheckBox("Auto-RTH on Completion")
        self.patrol_rth_cb.setChecked(True)
        self.patrol_rth_cb.toggled.connect(self._on_patrol_rth_toggled)
        row.addWidget(self.patrol_loop_cb)
        row.addWidget(self.patrol_rth_cb)
        row.addStretch(); sl.addLayout(row)
        lo.addWidget(sc)

        # Row 2: Waypoint, Quick Pattern Helper & Mission Launch Actions
        ac, al = card("Waypoint Editor, Pattern Helper & Patrol Launch")
        br = QHBoxLayout(); br.setSpacing(6)

        b_add_gps = QPushButton(" Add GPS")
        b_add_gps.setIcon(_svg_icon("pin", TEXT, 13))
        b_add_gps.clicked.connect(self._wp_add_gps)
        b_del_last = QPushButton(" Undo WP")
        b_del_last.setIcon(_svg_icon("undo", TEXT, 13))
        b_del_last.clicked.connect(self._wp_delete_last)
        b_clear = QPushButton(" Clear")
        b_clear.setObjectName("danger")
        b_clear.setIcon(_svg_icon("trash", "#FCA5A5", 13))
        b_clear.clicked.connect(self.clear_path)

        for b in [b_add_gps, b_del_last, b_clear]:
            b.setIconSize(QSize(13, 13))
            br.addWidget(b)

        br.addWidget(small_label(" | ", DIM))

        b_launch_patrol = QPushButton(" Launch Boat Patrol")
        b_launch_patrol.setObjectName("primary")
        b_launch_patrol.setIcon(_svg_icon("send", "#FFFFFF", 13))
        b_launch_patrol.setIconSize(QSize(13, 13))
        b_launch_patrol.setToolTip("Send waypoints + Loop/Auto-RTH flags directly to Motor Controller /patrol")
        b_launch_patrol.clicked.connect(self._launch_boat_patrol)

        b_cancel_patrol = QPushButton(" Cancel Patrol")
        b_cancel_patrol.setObjectName("danger")
        b_cancel_patrol.setIcon(_svg_icon("x", "#FCA5A5", 13))
        b_cancel_patrol.setIconSize(QSize(13, 13))
        b_cancel_patrol.clicked.connect(self._cancel_boat_patrol)

        br.addWidget(b_launch_patrol)
        br.addWidget(b_cancel_patrol)
        br.addWidget(small_label(" | ", DIM))

        for txt, slot, obj, ico in [
            (" PC Replay",    lambda: self._set_mode(MODE_REPLAY), "aqua",    "play"),
            (" Stop Replay",  lambda: self._set_mode(MODE_MANUAL), "warn",    "square"),
            (" From Bot",     self.load_path_from_bot,             "",        "download"),
            (" Save PC",      self.save_path_to_pc,                "success", "save"),
            (" Load PC",      self.load_path_from_pc,              "",        "folder"),
        ]:
            b = QPushButton(txt)
            if obj: b.setObjectName(obj)
            b.setIcon(_svg_icon(ico, TEXT, 13))
            b.setIconSize(QSize(13, 13))
            b.clicked.connect(slot); br.addWidget(b)
        br.addStretch(); al.addLayout(br)

        # Pattern helper + Saved paths row
        pat_row = QHBoxLayout(); pat_row.setSpacing(6)
        pat_row.addWidget(small_label("Pattern Helper:", ACCENT2))
        self._pattern_anchor_combo = QComboBox()
        self._pattern_anchor_combo.addItems(["Boat / Home / Map", "Boat GPS", "Home Point", "Map Center"])
        self._pattern_anchor_combo.setFixedWidth(145)
        self._pattern_size_spin = QDoubleSpinBox()
        self._pattern_size_spin.setRange(5.0, 250.0); self._pattern_size_spin.setValue(24.0)
        self._pattern_size_spin.setSingleStep(5.0); self._pattern_size_spin.setDecimals(0); self._pattern_size_spin.setSuffix(" m")
        self._pattern_size_spin.setFixedWidth(82)
        self._pattern_size_spin.setToolTip("Box side length, Out-and-Back distance, or Circle diameter")
        b_pat_box = QPushButton("⬜ Box"); b_pat_box.setObjectName("aqua")
        b_pat_box.clicked.connect(lambda: self._generate_pattern("box"))
        b_pat_oob = QPushButton("⇄ Out & Back"); b_pat_oob.setObjectName("aqua")
        b_pat_oob.clicked.connect(lambda: self._generate_pattern("outback"))
        b_pat_cir = QPushButton("⭕ Circle"); b_pat_cir.setObjectName("aqua")
        b_pat_cir.clicked.connect(lambda: self._generate_pattern("circle"))

        pat_row.addWidget(self._pattern_anchor_combo)
        pat_row.addWidget(small_label("Span:", DIM))
        pat_row.addWidget(self._pattern_size_spin)
        pat_row.addWidget(b_pat_box)
        pat_row.addWidget(b_pat_oob)
        pat_row.addWidget(b_pat_cir)

        pat_row.addWidget(small_label(" | Saved:", DIM))
        self._path_combo = QComboBox()
        self._path_combo.setMinimumWidth(210)
        pat_row.addWidget(self._path_combo, 1)
        b_load_sel = QPushButton("📂 Load"); b_load_sel.clicked.connect(self._load_selected_path)
        b_del_sel  = QPushButton("🗑"); b_del_sel.setObjectName("danger"); b_del_sel.clicked.connect(self._delete_selected_path)
        b_refresh  = QPushButton("🔄"); b_refresh.clicked.connect(self._refresh_saved_paths)
        pat_row.addWidget(b_load_sel); pat_row.addWidget(b_del_sel); pat_row.addWidget(b_refresh)
        al.addLayout(pat_row)
        lo.addWidget(ac)

        # Main area: Map (left) + Telemetry (right)
        main_area = QHBoxLayout()

        self.map_view = QWebEngineView()
        self.map_page = MapWebPage(
            self._on_map_clicked,
            wp_delete_cb=self._wp_delete_by_index,
            wp_move_cb=self._wp_move_by_index,
            set_home_cb=self._set_home_from_map,
            parent=self.map_view
        )
        self.map_page.setBackgroundColor(QColor("#1B1E1A"))
        self.map_view.setPage(self.map_page)
        self.map_view.setHtml(self._generate_map_html())

        main_area.addWidget(self.map_view, 3)

        # Telemetry panel
        tel_card, tel_lo = card("Live Telemetry & Mission Status")
        self.tel_slew = small_label("Slew Rate: --", TEXT)
        self.tel_pid = small_label("PID: --", TEXT)
        self.tel_mot = small_label("Motors: --", TEXT)
        self.tel_gps = small_label("GPS: --", TEXT)
        self.tel_patrol = small_label("Boat Patrol: INACTIVE", DIM)
        self.tel_failsafe = small_label("Idle RTH: --:--  |  Trim: 0", ACCENT2)

        for w in [self.tel_slew, self.tel_pid, self.tel_mot, self.tel_gps, self.tel_patrol, self.tel_failsafe]:
            w.setStyleSheet(f"color:{TEXT};font-size:12px;font-family:monospace;padding:3px;")
            tel_lo.addWidget(w)

        self.path_info = small_label("No path loaded.")
        tel_lo.addWidget(small_label("Path Info:", DIM))
        tel_lo.addWidget(self.path_info)

        tel_lo.addStretch()

        main_area.addWidget(tel_card, 1)
        lo.addLayout(main_area, 1)

        QTimer.singleShot(500, self._refresh_saved_paths)
        return page

    def _generate_map_html(self):
        pos    = getattr(self, "last_gps_pos", None) or (0.0, 0.0)
        lat0, lon0 = pos
        # Prefer home_point as centre when GPS is not yet available
        home = getattr(self, "home_point", None)
        if lat0 == 0.0 and lon0 == 0.0 and home and (home[0] != 0.0 or home[1] != 0.0):
            lat0, lon0 = home
        has_fix   = (lat0 != 0.0 or lon0 != 0.0)
        init_zoom = 18 if has_fix else 3
        return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<title>SWAMN Map</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
  html, body, #map {{ margin:0; padding:0; width:100%; height:100%; background:#0B0D12; }}

  /* ════ Frosted Glassmorphism with Dynamic Backdrop Blur ════ */
  
  /* -- Leaflet Layer Selector (Frosted Glass) -- */
  .leaflet-control-layers {{
    background: rgba(10, 24, 46, 0.80) !important;
    backdrop-filter: blur(16px) saturate(190%) brightness(105%) !important;
    -webkit-backdrop-filter: blur(16px) saturate(190%) brightness(105%) !important;
    border: 1px solid rgba(20, 200, 247, 0.30) !important;
    border-radius: 12px !important;
    box-shadow: 0 10px 32px rgba(0, 0, 0, 0.45), inset 0 1px 0 rgba(255, 255, 255, 0.12) !important;
    color: #F0F8FF !important;
    font-size: 12px !important;
    padding: 10px 14px !important;
  }}
  .leaflet-control-layers label {{ color: #F0F8FF !important; cursor: pointer; }}
  .leaflet-control-layers-separator {{ border-top: 1px solid rgba(20, 200, 247, 0.22) !important; margin: 8px 0 !important; }}

  /* -- Zoom Buttons (Glass) -- */
  .leaflet-control-zoom {{
    border: none !important;
    border-radius: 10px !important;
    overflow: hidden;
    box-shadow: 0 8px 24px rgba(0,0,0,0.4) !important;
  }}
  .leaflet-control-zoom a {{
    background: rgba(10, 24, 46, 0.82) !important;
    backdrop-filter: blur(14px) saturate(180%) !important;
    -webkit-backdrop-filter: blur(14px) saturate(180%) !important;
    color: #14C8F7 !important;
    border: 1px solid rgba(20, 200, 247, 0.28) !important;
    font-size: 16px !important;
    transition: all 0.2s ease !important;
  }}
  .leaflet-control-zoom a:hover {{
    background: rgba(0, 122, 217, 0.55) !important;
    color: #ffffff !important;
    box-shadow: 0 0 12px rgba(20, 200, 247, 0.55) !important;
  }}

  /* -- Scale Bar (Glass pill) -- */
  .leaflet-control-scale-line {{
    background: rgba(10, 24, 46, 0.78) !important;
    backdrop-filter: blur(12px) !important;
    -webkit-backdrop-filter: blur(12px) !important;
    border: 1px solid rgba(20, 200, 247, 0.35) !important;
    border-top: none !important;
    color: #7CA2C9 !important;
    font-weight: 700 !important;
    font-size: 10px !important;
    border-radius: 0 0 4px 4px !important;
  }}

  /* -- Attribution (Subtle Glass) -- */
  .leaflet-control-attribution {{
    background: rgba(4, 11, 24, 0.72) !important;
    backdrop-filter: blur(8px) !important;
    -webkit-backdrop-filter: blur(8px) !important;
    color: #7CA2C9 !important;
    font-size: 9px !important;
    border-top-left-radius: 6px !important;
  }}

  /* -- Waypoint Popups (Frosted Glass Floating Card) -- */
  .leaflet-popup-content-wrapper {{
    background: rgba(10, 24, 46, 0.86) !important;
    backdrop-filter: blur(20px) saturate(200%) brightness(110%) !important;
    -webkit-backdrop-filter: blur(20px) saturate(200%) brightness(110%) !important;
    border: 1px solid rgba(20, 200, 247, 0.35) !important;
    color: #F0F8FF !important;
    border-radius: 12px !important;
    box-shadow: 0 12px 36px rgba(0,0,0,0.55), inset 0 1px 0 rgba(255, 255, 255, 0.15) !important;
  }}
  .leaflet-popup-tip {{
    background: rgba(10, 24, 46, 0.86) !important;
  }}
  .wp-popup {{ font-size: 12px; line-height: 1.6; }}
  .wp-popup strong {{ color: #14C8F7; font-weight: 700; }}
  .wp-del-btn {{
    display: block; width: 100%; margin-top: 8px; padding: 5px 10px;
    background: rgba(239, 68, 68, 0.25); color: #fca5a5;
    border: 1px solid rgba(239, 68, 68, 0.5); border-radius: 6px;
    cursor: pointer; font-size: 11px; font-weight: 700;
    transition: all 0.2s;
  }}
  .wp-del-btn:hover {{ background: #ef4444; color: #ffffff; box-shadow: 0 0 12px rgba(239,68,68,0.5); }}

  /* -- Right-Click Context Menu (Frosted Glass) -- */
  #swamn-ctx-menu {{
    display: none; position: absolute; z-index: 9999;
    background: rgba(10, 24, 46, 0.88) !important;
    backdrop-filter: blur(20px) saturate(200%) !important;
    -webkit-backdrop-filter: blur(20px) saturate(200%) !important;
    border: 1px solid rgba(20, 200, 247, 0.35) !important;
    border-radius: 12px !important;
    padding: 6px 0; min-width: 200px;
    box-shadow: 0 12px 36px rgba(0,0,0,0.6), inset 0 1px 0 rgba(255,255,255,0.12) !important;
  }}
  #swamn-ctx-menu div {{
    padding: 9px 18px; color: #F0F8FF; font-size: 12px; cursor: pointer;
    font-weight: 600; transition: all 0.15s ease;
  }}
  #swamn-ctx-menu div:hover {{
    background: rgba(0, 122, 217, 0.32);
    color: #14C8F7;
    padding-left: 22px;
  }}
  #swamn-ctx-menu .ctx-sep {{
    height: 1px; background: rgba(20, 200, 247, 0.20); margin: 5px 0; padding: 0 !important;
  }}

  /* -- Mission Tracker Top Bar (Glassmorphic Pill) -- */
  #swamn-top-bar {{
    position: absolute; top: 14px; left: 50%; transform: translateX(-50%);
    z-index: 800; display: flex; gap: 8px;
    background: rgba(4, 11, 24, 0.78) !important;
    backdrop-filter: blur(18px) saturate(200%) brightness(105%) !important;
    -webkit-backdrop-filter: blur(18px) saturate(200%) brightness(105%) !important;
    border: 1px solid rgba(20, 200, 247, 0.32) !important;
    border-radius: 30px !important; padding: 5px 10px !important;
    box-shadow: 0 10px 32px rgba(0, 0, 0, 0.55), inset 0 1px 0 rgba(255, 255, 255, 0.15) !important;
  }}
  .tb-btn {{
    background: transparent; border: 1px solid transparent;
    border-radius: 20px; padding: 5px 14px; color: #7CA2C9;
    font-size: 11px; cursor: pointer; user-select: none;
    font-family: monospace; font-weight: 700; transition: all 0.2s cubic-bezier(0.4, 0, 0.2, 1);
  }}
  .tb-btn:hover {{
    background: rgba(255, 255, 255, 0.08); color: #F0F8FF;
  }}
  .tb-btn.active {{
    background: rgba(0, 122, 217, 0.35) !important;
    border-color: #14C8F7 !important;
    color: #2CE0FF !important;
    box-shadow: 0 0 14px rgba(20, 200, 247, 0.40) !important;
  }}
  .tb-btn.warn {{
    background: rgba(245, 158, 11, 0.18) !important;
    border-color: #f59e0b !important;
    color: #fbbf24 !important;
    box-shadow: 0 0 12px rgba(245, 158, 11, 0.25) !important;
  }}
  .tb-btn.danger:hover {{
    background: rgba(239, 68, 68, 0.35); border-color: #ef4444; color: #fca5a5;
    box-shadow: 0 0 12px rgba(239, 68, 68, 0.3);
  }}

  /* -- Telemetry & Heartbeat HUD (Frosted Glass Panel) -- */
  #swamn-hud {{
    position: absolute; bottom: 24px; left: 14px; z-index: 800;
    background: rgba(4, 11, 24, 0.80) !important;
    backdrop-filter: blur(18px) saturate(200%) brightness(108%) !important;
    -webkit-backdrop-filter: blur(18px) saturate(200%) brightness(108%) !important;
    border: 1px solid rgba(20, 200, 247, 0.32) !important;
    border-radius: 14px !important; padding: 12px 16px !important;
    color: #F0F8FF; font-size: 11px;
    font-family: 'SF Mono', 'Fira Code', Consolas, monospace; line-height: 1.75;
    pointer-events: auto; min-width: 220px;
    box-shadow: 0 12px 36px rgba(0, 0, 0, 0.55), inset 0 1px 0 rgba(255, 255, 255, 0.14) !important;
  }}
  #swamn-hud span.lbl {{ color: #7CA2C9; font-weight: 600; }}
  #swamn-hud span.val {{ color: #14C8F7; font-weight: 700; }}
  #swamn-hud span.ok  {{ color: #10E5A4; font-weight: 700; }}

  /* -- Vessel pulsing radar wave animation -- */
  @keyframes boat-pulse {{
    0%   {{ box-shadow: 0 0 0 0 rgba(20, 200, 247, 0.85), 0 0 12px #14C8F7; }}
    70%  {{ box-shadow: 0 0 0 14px rgba(20, 200, 247, 0), 0 0 20px #007AD9; }}
    100% {{ box-shadow: 0 0 0 0 rgba(20, 200, 247, 0), 0 0 12px #14C8F7; }}
  }}
  .vessel-pulse-icon {{
    width: 16px; height: 16px; border-radius: 50%;
    background: #007AD9; border: 2.5px solid #ffffff;
    box-shadow: 0 0 12px #14C8F7;
    animation: boat-pulse 2.2s infinite;
  }}
</style>
</head>
<body>
<div id="map"></div>
<div id="swamn-top-bar">
  <button id="swamn-buf-toggle" class="tb-btn warn" title="5m Shoreline Safety Margin Buffer">\u26a0 Buffer: ON</button>
  <button id="swamn-follow-toggle" class="tb-btn active" title="Automatically keep boat in view [F]">\U0001f3af Follow: ON</button>
  <button id="swamn-trail-toggle" class="tb-btn active" title="Show live breadcrumb track [T]">\u3030 Trail: ON</button>
  <button id="swamn-clear-trail" class="tb-btn danger" title="Clear recorded tracker trail">\U0001f5d1 Clear Trail</button>
</div>
<div id="swamn-hud">
  <div><span class="lbl">Tracker</span><span class="val ok" id="hud-tracker">\u25cf ACTIVE (2.5s)</span></div>
  <div><span class="lbl">Ping   </span><span class="val" id="hud-ping">--</span></div>
  <div><span class="lbl">Trail  </span><span class="val" id="hud-trail">0.0 m (0 pts)</span></div>
  <div><span class="lbl">Speed  </span><span class="val" id="hud-speed">0.0 km/h</span></div>
  <div><span class="lbl">GPS    </span><span class="val" id="hud-gps">--</span></div>
  <div><span class="lbl">HDG    </span><span class="val" id="hud-hdg">---\u00b0</span></div>
  <div><span class="lbl">Acc    </span><span class="val" id="hud-acc">-- m</span></div>
  <div><span class="lbl">Quality</span><span class="val" id="hud-qual">--</span></div>
  <div><span class="lbl">WPs    </span><span class="val" id="hud-wps">0</span></div>
  <div><span class="lbl">PathLen</span><span class="val" id="hud-path-len">0.0 m</span></div>
  <div><span class="lbl">Zoom   </span><span class="val" id="hud-zoom">--</span></div>
  <div><span class="lbl">Cursor </span><span class="val" id="hud-cursor"> --</span></div>
  <div style="margin-top:6px;"><button onclick="panToBoat()" style="width:100%;padding:4px 0;background:#1e3a5f;color:#60a5fa;border:1px solid #2d4a6e;border-radius:4px;font-size:10px;cursor:pointer;font-family:monospace;" title="Keyboard: C">\U0001f3af Centre on Boat [C]</button></div>
</div>
<div id="swamn-ctx-menu">
  <div id="ctx-add-wp">\U0001f4cd Add Waypoint here</div>
  <div class="ctx-sep"></div>
  <div id="ctx-set-home">\U0001f3e0 Set as Home</div>
  <div id="ctx-zoom-in">\U0001f50d Zoom In</div>
  <div class="ctx-sep"></div>
  <div id="ctx-demo-track">\u25b6 Start 2.5s Demo Tracker</div>
  <div id="ctx-stop-demo">\u25a0 Stop Demo Tracker</div>
</div>
<script>
// ── Tile layers ──────────────────────────────────────────────────────
var esriSat = L.tileLayer(
  'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{{z}}/{{y}}/{{x}}',
  {{ attribution: 'Esri World Imagery \u00a9 Esri, Maxar, Earthstar Geographics', maxZoom: 21, maxNativeZoom: 20 }}
);
var esriLabels = L.tileLayer(
  'https://services.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{{z}}/{{y}}/{{x}}',
  {{ attribution: 'Esri Labels', maxZoom: 21, maxNativeZoom: 20, opacity: 0.9 }}
);
var googleSat = L.tileLayer(
  'https://mt1.google.com/vt/lyrs=s&x={{x}}&y={{y}}&z={{z}}',
  {{ attribution: '\u00a9 Google', maxZoom: 21, maxNativeZoom: 20 }}
);
var osmStreet = L.tileLayer(
  'https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png',
  {{ attribution: '\u00a9 OpenStreetMap contributors', maxZoom: 19 }}
);

// ── Map init ─────────────────────────────────────────────────────────
var swamn_map = L.map('map', {{
  center: [{lat0}, {lon0}],
  zoom: {init_zoom},
  maxZoom: 21,
  zoomControl: true,
  layers: [esriSat]
}});

L.control.layers({{
  '\U0001f6f0 Esri World Imagery': esriSat,
  '\U0001f30d Google Satellite': googleSat,
  '\U0001f5fa OpenStreetMap': osmStreet
}}, {{
  '\U0001f3f7 Esri Labels': esriLabels
}}, {{ position: 'topright', collapsed: false }}).addTo(swamn_map);

// Add metric scale bar (essential for visualising 1.5m - 5m accuracy buffer)
L.control.scale({{ metric: true, imperial: false, position: 'bottomright' }}).addTo(swamn_map);

// ── Layer groups ─────────────────────────────────────────────────────
var swamn_path_layer     = L.layerGroup().addTo(swamn_map);
var swamn_buffer_layer   = L.layerGroup().addTo(swamn_map);
var swamn_wp_layer       = L.layerGroup().addTo(swamn_map);
var swamn_track_layer    = L.layerGroup().addTo(swamn_map); // Live 2-3s tracker breadcrumb trail
var swamn_geofence_layer = L.layerGroup().addTo(swamn_map);

// ── State ────────────────────────────────────────────────────────────
var swamn_boat_marker  = null;
var swamn_boat_heading = null;
var swamn_home_marker  = null;
var swamn_wp_markers   = [];
var swamn_path_points  = [];
var buffer_visible     = true;
var BUFFER_M           = 5.0;   // 5m covers M10 95% error + Esri georef offset
var ctx_latlng         = null;

// ── Live 2-3s Tracker State ──────────────────────────────────────────
var swamn_track_pts    = [];
var swamn_track_line   = null;
var auto_follow        = true;
var trail_visible      = true;
var last_track_sample  = 0;
var TRACK_INTERVAL_MS  = 2500;   // updates bot trail every 2.5 seconds
var total_track_dist_m = 0;
var last_ping_ts       = Date.now();
var demo_timer         = null;

// Live ping freshness heartbeat (paused when tab/window hidden)
setInterval(function() {{
  if (document.hidden) return;
  if (last_ping_ts > 0) {{
    var sec = ((Date.now() - last_ping_ts) / 1000.0).toFixed(1);
    var pel = document.getElementById('hud-ping');
    if (pel) {{
      pel.textContent = sec + 's ago';
      pel.style.color = (sec < 4.0) ? '#10b981' : ((sec < 8.0) ? '#f59e0b' : '#ef4444');
    }}
  }}
}}, 1000);

// ── HUD helpers ───────────────────────────────────────────────────────
function setHud(id, val) {{ var el = document.getElementById(id); if (el) el.textContent = val; }}
swamn_map.on('zoomend', function() {{ setHud('hud-zoom', swamn_map.getZoom()); }});
swamn_map.on('mousemove', function(e) {{ setHud('hud-cursor', e.latlng.lat.toFixed(6) + ', ' + e.latlng.lng.toFixed(6)); }});
setHud('hud-zoom', swamn_map.getZoom());

// ── Safety buffer toggle ──────────────────────────────────────────────
// ── Top Bar Handlers ──────────────────────────────────────────────
var btnBuf = document.getElementById('swamn-buf-toggle');
if (btnBuf) {{
  btnBuf.onclick = function() {{
    buffer_visible = !buffer_visible;
    if (buffer_visible) {{
      swamn_buffer_layer.addTo(swamn_map);
      this.textContent = '\u26a0 Buffer: ON';
      this.className = 'tb-btn warn';
    }} else {{
      swamn_map.removeLayer(swamn_buffer_layer);
      this.textContent = '\u26a0 Buffer: OFF';
      this.className = 'tb-btn';
    }}
  }};
}}

var btnFollow = document.getElementById('swamn-follow-toggle');
function setAutoFollow(val) {{
  auto_follow = val;
  if (btnFollow) {{
    btnFollow.textContent = auto_follow ? '\U0001f3af Follow: ON' : '\U0001f3af Follow: OFF';
    btnFollow.className = auto_follow ? 'tb-btn active' : 'tb-btn';
  }}
}}
if (btnFollow) {{
  btnFollow.onclick = function() {{ setAutoFollow(!auto_follow); }};
}}

var btnTrail = document.getElementById('swamn-trail-toggle');
function setTrailVisible(val) {{
  trail_visible = val;
  if (trail_visible) {{
    swamn_track_layer.addTo(swamn_map);
    if (btnTrail) {{ btnTrail.textContent = '\u3030 Trail: ON'; btnTrail.className = 'tb-btn active'; }}
  }} else {{
    swamn_map.removeLayer(swamn_track_layer);
    if (btnTrail) {{ btnTrail.textContent = '\u3030 Trail: OFF'; btnTrail.className = 'tb-btn'; }}
  }}
}}
if (btnTrail) {{
  btnTrail.onclick = function() {{ setTrailVisible(!trail_visible); }};
}}

var btnClearTrail = document.getElementById('swamn-clear-trail');
if (btnClearTrail) {{
  btnClearTrail.onclick = function() {{
    swamn_track_pts = [];
    total_track_dist_m = 0;
    if (swamn_track_line) {{
      swamn_track_layer.removeLayer(swamn_track_line);
      swamn_track_line = null;
    }}
    setHud('hud-trail', '0.0 m (0 pts)');
  }};
}}

// ── Waypoint icon factory ────────────────────────────────────────────
function wpIcon(index, isFirst, isLast) {{
  var bg = isFirst ? '#10b981' : (isLast ? '#ef4444' : '#3b82f6');
  var border = isFirst ? '#065f46' : (isLast ? '#7f1d1d' : '#1e3a8a');
  var html = '<div style="width:22px;height:22px;border-radius:50%;background:' + bg
    + ';border:2px solid ' + border
    + ';display:flex;align-items:center;justify-content:center;font-size:10px;'
    + 'font-weight:900;color:#fff;box-shadow:0 2px 8px rgba(0,0,0,0.6);">'
    + (index + 1) + '</div>';
  return L.divIcon({{ html: html, iconSize: [22, 22], iconAnchor: [11, 11], popupAnchor: [0, -14], className: '' }});
}}

function wpPopup(i, lat, lon) {{
  return '<div class="wp-popup"><strong>Waypoint #' + (i+1) + '</strong><br>'
    + 'Lat: ' + lat.toFixed(7) + '<br>Lon: ' + lon.toFixed(7) + '<br>'
    + '<button class="wp-del-btn" onclick="deleteWaypoint(' + i + ')">\U0001f5d1 Remove WP #' + (i+1) + '</button></div>';
}}

// ── Redraw all ───────────────────────────────────────────────────────
function redrawAll() {{
  swamn_path_layer.clearLayers();
  swamn_buffer_layer.clearLayers();
  swamn_wp_layer.clearLayers();
  swamn_wp_markers = [];
  var pts = swamn_path_points;
  if (pts.length === 0) {{ setHud('hud-wps', '0'); return; }}

  // Polyline (dotted & semi-transparent so it doesn't block the map)
  L.polyline(pts.map(function(p) {{ return [p[0], p[1]]; }}), {{
    color: '#ef4444', weight: 2.5, opacity: 0.65, dashArray: '6 8', lineJoin: 'round'
  }}).addTo(swamn_path_layer);

  // Directional arrows between segments
  for (var i = 0; i < pts.length - 1; i++) {{
    var midLat = (pts[i][0] + pts[i+1][0]) / 2;
    var midLon = (pts[i][1] + pts[i+1][1]) / 2;
    var dLat   = pts[i+1][0] - pts[i][0];
    var dLon   = pts[i+1][1] - pts[i][1];
    var len    = Math.sqrt(dLat*dLat + dLon*dLon);
    if (len < 1e-10) continue;
    var scale  = 0.00003 / len;
    var arrLat = midLat + dLat * scale * 0.4;
    var arrLon = midLon + dLon * scale * 0.4;
    L.polyline([
      [midLat - dLon*scale*0.7 - dLat*scale*0.7, midLon + dLat*scale*0.7 - dLon*scale*0.7],
      [arrLat, arrLon],
      [midLat + dLon*scale*0.7 - dLat*scale*0.7, midLon - dLat*scale*0.7 - dLon*scale*0.7]
    ], {{ color: '#f87171', weight: 1.5, opacity: 0.7, interactive: false }}).addTo(swamn_path_layer);
  }}

  // Markers and buffers
  for (var j = 0; j < pts.length; j++) {{
    (function(idx) {{
      var lat = pts[idx][0], lon = pts[idx][1];
      L.circle([lat, lon], {{
        radius: BUFFER_M, color: '#fbbf24', weight: 1.5,
        fillColor: '#fbbf24', fillOpacity: 0.08, dashArray: '4 4', interactive: false
      }}).addTo(swamn_buffer_layer);

      var mk = L.marker([lat, lon], {{
        icon: wpIcon(idx, idx===0, idx===pts.length-1),
        draggable: true,
        title: 'WP #' + (idx+1)
      }});
      mk.bindPopup(wpPopup(idx, lat, lon), {{ maxWidth: 200 }});
      mk.on('dragend', function(ev) {{
        var ll = ev.target.getLatLng();
        swamn_path_points[idx] = [ll.lat, ll.lng];
        redrawAll();
        alert('SWAMN_WP_MOVE:' + idx + ':' + ll.lat + ',' + ll.lng);
      }});
      mk.addTo(swamn_wp_layer);
      swamn_wp_markers.push(mk);
    }})(j);
  }}
  // Calculate total path length in metres
  var totalDist = 0;
  for (var k = 0; k < pts.length - 1; k++) {{
    totalDist += swamn_map.distance([pts[k][0], pts[k][1]], [pts[k+1][0], pts[k+1][1]]);
  }}
  setHud('hud-wps', pts.length);
  setHud('hud-path-len', totalDist.toFixed(1) + ' m');
}}

// ── Public functions called from Python ──────────────────────────────
function updatePath(points) {{
  swamn_path_points = points;
  redrawAll();
}}

var _swamn_first_fix   = true;
var _swamn_acc_circle  = null;
var _swamn_acc_m       = null;

function qualityColor(q) {{
  return {{excellent:'#10b981',good:'#60a5fa',marginal:'#f59e0b',poor:'#ef4444',no_fix:'#6b7280'}}[q] || '#6b7280';
}}
function updateGpsQuality(acc_m, quality) {{
  var el = document.getElementById('hud-acc');
  var ql = document.getElementById('hud-qual');
  if (el) {{ el.textContent = acc_m.toFixed(1) + ' m'; el.style.color = qualityColor(quality); }}
  if (ql) {{ ql.textContent = quality.replace('_',' '); ql.style.color = qualityColor(quality); }}
}}
function updateAccuracy(acc_m, quality) {{
  _swamn_acc_m = (typeof acc_m === 'number' && !isNaN(acc_m)) ? acc_m : null;
  updateGpsQuality(Number(acc_m) || 0, quality || 'no_fix');
}}

function updateBoat(lat, lon, heading_deg, speed_kmph) {{
  var now = Date.now();
  last_ping_ts = now;

  // Auto-pan & zoom to boat on very first GPS fix
  if (_swamn_first_fix && lat !== 0.0 && lon !== 0.0) {{
    swamn_map.setView([lat, lon], 18);
    _swamn_first_fix = false;
  }}

  if (swamn_boat_heading) {{
    swamn_map.removeLayer(swamn_boat_heading);
    swamn_boat_heading = null;
  }}

  // Update GPS accuracy uncertainty circle
  if (typeof _swamn_acc_m === 'number' && _swamn_acc_m > 0) {{
    if (_swamn_acc_circle) {{
      _swamn_acc_circle.setLatLng([lat, lon]);
      _swamn_acc_circle.setRadius(_swamn_acc_m);
    }} else {{
      _swamn_acc_circle = L.circle([lat, lon], {{
        radius: _swamn_acc_m,
        color: '#0284c7', weight: 1.5, fillColor: '#0284c7', fillOpacity: 0.10,
        dashArray: '3 4', interactive: false
      }}).addTo(swamn_map);
    }}
  }}

  // High-visibility vessel marker with pulse animation
  if (!swamn_boat_marker) {{
    var icon = L.divIcon({{
      html: '<div class="vessel-pulse-icon"></div>',
      iconSize: [16, 16],
      iconAnchor: [8, 8],
      className: ''
    }});
    swamn_boat_marker = L.marker([lat, lon], {{ icon: icon, zIndexOffset: 1000 }}).addTo(swamn_map);
    swamn_boat_marker.bindPopup('<b style="color:#60a5fa">SWAMN Bot</b><br>Lat: ' + lat.toFixed(6) + '<br>Lon: ' + lon.toFixed(6));
  }} else {{
    swamn_boat_marker.setLatLng([lat, lon]);
    if (swamn_boat_marker.getPopup()) {{
      var spdText = (typeof speed_kmph === 'number' && !isNaN(speed_kmph)) ? '<br>Speed: ' + speed_kmph.toFixed(1) + ' km/h' : '';
      swamn_boat_marker.setPopupContent('<b style="color:#60a5fa">SWAMN Bot</b><br>Lat: ' + lat.toFixed(6) + '<br>Lon: ' + lon.toFixed(6) + spdText);
    }}
  }}

  // Heading vector arrow ray
  if (typeof heading_deg === 'number' && !isNaN(heading_deg)) {{
    var rad = heading_deg * Math.PI / 180.0;
    var arrowLen = 0.000055;
    swamn_boat_heading = L.polyline([[lat, lon], [lat + Math.cos(rad) * arrowLen, lon + Math.sin(rad) * arrowLen]], {{
      color: '#38bdf8', weight: 3.5, opacity: 0.95
    }}).addTo(swamn_map);
    setHud('hud-hdg', heading_deg.toFixed(1) + '\u00b0');
  }}

  setHud('hud-gps', lat.toFixed(6) + ', ' + lon.toFixed(6));
  if (typeof speed_kmph === 'number' && !isNaN(speed_kmph)) {{
    setHud('hud-speed', speed_kmph.toFixed(1) + ' km/h');
  }}

  // ── 2-3 Second Cadence Tracker Sampling ─────────────────────────
  var timeSinceLast = now - last_track_sample;
  if (timeSinceLast >= TRACK_INTERVAL_MS && lat !== 0.0 && lon !== 0.0) {{
    last_track_sample = now;
    var curPos = [lat, lon];

    if (swamn_track_pts.length > 0) {{
      var prevPos = swamn_track_pts[swamn_track_pts.length - 1];
      var stepM = swamn_map.distance(prevPos, curPos);
      if (stepM >= 0.25) {{
        total_track_dist_m += stepM;
        swamn_track_pts.push(curPos);
      }}
    }} else {{
      swamn_track_pts.push(curPos);
    }}

    // Ring buffer: keep last 1000 points
    if (swamn_track_pts.length > 1000) {{
      swamn_track_pts.shift();
    }}

    if (trail_visible && swamn_track_pts.length > 1) {{
      if (!swamn_track_line) {{
        swamn_track_line = L.polyline(swamn_track_pts, {{
          color: '#06b6d4',
          weight: 2.5,
          opacity: 0.65,
          dashArray: '4 6',
          lineJoin: 'round'
        }}).addTo(swamn_track_layer);
      }} else {{
        swamn_track_line.setLatLngs(swamn_track_pts);
      }}
    }}

    setHud('hud-trail', total_track_dist_m.toFixed(1) + ' m (' + swamn_track_pts.length + ' pts)');

    // Smooth auto-follow camera keeps boat centered
    if (auto_follow) {{
      swamn_map.panTo([lat, lon], {{ animate: true, duration: 1.0 }});
    }}
  }}
}}

function updateHome(lat, lon) {{
  if (!swamn_home_marker) {{
    var icon = L.divIcon({{
      html: '<div style="width:18px;height:18px;border-radius:50%;background:#10b981;border:2px solid #065f46;box-shadow:0 0 0 3px rgba(16,185,129,0.3);display:flex;align-items:center;justify-content:center;font-size:10px;color:#fff;">H</div>',
      iconSize:[18,18], iconAnchor:[9,9], className:''
    }});
    swamn_home_marker = L.marker([lat,lon],{{icon:icon,zIndexOffset:900}}).addTo(swamn_map);
    swamn_home_marker.bindPopup('<b style="color:#10b981">\U0001f3e0 Home</b><br>Lat: ' + lat.toFixed(6) + '<br>Lon: ' + lon.toFixed(6));
  }} else {{
    swamn_home_marker.setLatLng([lat,lon]);
    swamn_home_marker.setPopupContent && swamn_home_marker.setPopupContent('<b style="color:#10b981">\U0001f3e0 Home</b><br>Lat: ' + lat.toFixed(6) + '<br>Lon: ' + lon.toFixed(6));
  }}
}}

function panToBoat() {{ if (swamn_boat_marker) swamn_map.panTo(swamn_boat_marker.getLatLng()); }}
function centerMapOn(lat, lon) {{ swamn_map.setView([lat, lon], Math.max(swamn_map.getZoom(), 18)); }}
function setBufferRadius(metres) {{ BUFFER_M = metres; redrawAll(); }}

function updateGeofence(lat, lon, radius_m) {{
  swamn_geofence_layer.clearLayers();
  L.circle([lat, lon], {{
    radius: radius_m,
    color: '#14C8F7',
    weight: 2,
    dashArray: '8 6',
    fillColor: '#007AD9',
    fillOpacity: 0.08,
    interactive: false
  }}).addTo(swamn_geofence_layer);
}}
function clearGeofence() {{
  swamn_geofence_layer.clearLayers();
}}

function deleteWaypoint(index) {{
  swamn_path_points.splice(index, 1);
  swamn_map.closePopup();
  redrawAll();
  alert('SWAMN_WP_DELETE:' + index);
}}

// ── Map click → add waypoint ─────────────────────────────────────────
swamn_map.on('click', function(e) {{ hideCtxMenu(); alert('SWAMN_CLICK:' + e.latlng.lat + ',' + e.latlng.lng); }});

// ── Right-click context menu ─────────────────────────────────────────
var ctxMenu = document.getElementById('swamn-ctx-menu');
function hideCtxMenu() {{ ctxMenu.style.display = 'none'; ctx_latlng = null; }}
swamn_map.on('contextmenu', function(e) {{
  L.DomEvent.stopPropagation(e);
  ctx_latlng = e.latlng;
  ctxMenu.style.left = (e.originalEvent.pageX) + 'px';
  ctxMenu.style.top  = (e.originalEvent.pageY) + 'px';
  ctxMenu.style.display = 'block';
}});
document.addEventListener('click', hideCtxMenu);
document.getElementById('ctx-add-wp').onclick = function() {{
  if (ctx_latlng) alert('SWAMN_CLICK:' + ctx_latlng.lat + ',' + ctx_latlng.lng);
  hideCtxMenu();
}};
document.getElementById('ctx-set-home').onclick = function() {{
  if (ctx_latlng) alert('SWAMN_SET_HOME:' + ctx_latlng.lat + ',' + ctx_latlng.lng);
  hideCtxMenu();
}};
document.getElementById('ctx-zoom-in').onclick = function() {{
  if (ctx_latlng) swamn_map.setView(ctx_latlng, swamn_map.getZoom()+1);
  hideCtxMenu();
}};
document.addEventListener('keydown', function(ev) {{
  if (ev.key === 'c' || ev.key === 'C') panToBoat();
  if (ev.key === 'f' || ev.key === 'F') setAutoFollow(!auto_follow);
  if (ev.key === 't' || ev.key === 'T') setTrailVisible(!trail_visible);
}});

// Offline / Bench Demo Tracker
var demoBtn = document.getElementById('ctx-demo-track');
if (demoBtn) {{
  demoBtn.onclick = function() {{
    hideCtxMenu();
    if (demo_timer) clearInterval(demo_timer);
    var centerLat = swamn_boat_marker ? swamn_boat_marker.getLatLng().lat : swamn_map.getCenter().lat;
    var centerLon = swamn_boat_marker ? swamn_boat_marker.getLatLng().lng : swamn_map.getCenter().lng;
    if (centerLat === 0 && centerLon === 0) {{ centerLat = 13.0827; centerLon = 80.2707; }}
    var angle = 0;
    demo_timer = setInterval(function() {{
      angle += 0.15;
      var dLat = 0.00035 * Math.sin(angle);
      var dLon = 0.00045 * Math.cos(angle);
      var simLat = centerLat + dLat;
      var simLon = centerLon + dLon;
      var simHdg = ((Math.atan2(Math.cos(angle), -Math.sin(angle)) * 180 / Math.PI) + 360) % 360;
      updateBoat(simLat, simLon, simHdg, 3.8);
    }}, 2500); // 2.5 second live update cadence!
  }};
}}

var demoStopBtn = document.getElementById('ctx-stop-demo');
if (demoStopBtn) {{
  demoStopBtn.onclick = function() {{
    hideCtxMenu();
    if (demo_timer) {{
      clearInterval(demo_timer);
      demo_timer = null;
    }}
  }};
}}
</script>
</body>
</html>"""


    def _on_map_clicked(self, lat, lon):
        self._log(f"Map clicked: {lat:.6f}, {lon:.6f}", SUCCESS)
        self.path_points.append((lat, lon))
        self._update_map_path()
        threading.Thread(target=self._push_waypoints, daemon=True).start()

    def _push_waypoints(self, pts_snapshot=None):
        base = self._url("gps_url")
        if not is_valid_ip_url(base):
            return
        pts = list(pts_snapshot) if pts_snapshot is not None else list(self.path_points)
        try:
            pts_list = [{"lat": p[0], "lon": p[1]} for p in pts]
            url = _build_url(base, "/waypoints")
            resp = requests.post(url, json=pts_list, timeout=2.0)
            if resp.status_code == 400:
                resp = requests.post(url, json={"points": pts_list}, timeout=2.0)
            resp.raise_for_status()
            self._log("Waypoints pushed to bot.", SUCCESS)
        except Exception as exc:
            self._log(f"Waypoint push skipped/failed: {exc}", WARN)

    def _on_motor_telemetry(self, data):
        self._motor_online = True
        self._motor_last_rx = time.time()

        link_mode = str(data.get("link", "") or "").upper()
        if link_mode in ("LORA", "ESP-NOW"):
            self._active_radio_link = link_mode
            self._update_radio_link_ui(link_mode, bool(data.get("link_ok", True)))

        if hasattr(self, "tel_slew"):
            self.tel_slew.setText(f"Slew Rate: {data.get('slew_rate', '--')}")
            self.tel_pid.setText(f"PID: P={data.get('pid_p', '--')} I={data.get('pid_i', '--')} D={data.get('pid_d', '--')}")
            self.tel_mot.setText(f"Motors: L={data.get('left', '--')} R={data.get('right', '--')}")

        try:
            l_pct = int(round(float(data.get("left", 0) or 0)))
            r_pct = int(round(float(data.get("right", 0) or 0)))
        except (TypeError, ValueError):
            l_pct, r_pct = 0, 0
        if hasattr(self, "_live_hud_mot"):
            self._live_hud_mot.setText(f"MOT: L {l_pct:+d}% R {r_pct:+d}%")
        if hasattr(self, "m_motors"):
            sub = self.m_motors._sub.text() if hasattr(self.m_motors, "_sub") else "online"
            col = ACCENT2 if (l_pct != 0 or r_pct != 0) else TEXT
            self.m_motors.set_value(f"L {l_pct}% · R {r_pct}%", sub or "online", col)

        # ── Failsafe & 5-Min Idle Auto-RTH telemetry (safe defaults if absent) ──
        if "idle_rth_s" in data and data.get("idle_rth_s") is not None:
            try:
                self._fs_state["idle_rth_s"] = int(data["idle_rth_s"])
            except (TypeError, ValueError):
                pass
        if "idle_rem_s" in data and data.get("idle_rem_s") is not None:
            try:
                self._fs_state["idle_rem_s"] = max(0, int(float(data["idle_rem_s"])))
            except (TypeError, ValueError):
                self._fs_state["idle_rem_s"] = None
        else:
            # Older motor_server without idle_rem_s
            if "idle_rem_s" not in data:
                self._fs_state["idle_rem_s"] = None

        if "link_rth_s" in data and data.get("link_rth_s") is not None:
            try:
                self._fs_state["link_rth_s"] = int(data["link_rth_s"])
            except (TypeError, ValueError):
                pass
        if "auto_home" in data and data.get("auto_home") is not None:
            self._fs_state["auto_home"] = bool(data["auto_home"])
        if "mission_rth" in data and data.get("mission_rth") is not None:
            self._fs_state["mission_rth"] = bool(data["mission_rth"])
        if "geofence_rth" in data and data.get("geofence_rth") is not None:
            self._fs_state["geofence_rth"] = bool(data["geofence_rth"])
        if "geofence_active" in data and data.get("geofence_active") is not None:
            self._fs_state["geofence_active"] = bool(data["geofence_active"])
        if "trim" in data and data.get("trim") is not None:
            try:
                self._fs_state["trim"] = clamp(round(float(data["trim"])), -20, 20)
            except (TypeError, ValueError):
                pass
        if "cruise_speed" in data and data.get("cruise_speed") is not None:
            try:
                self._fs_state["cruise_speed"] = int(float(data["cruise_speed"]))
            except (TypeError, ValueError):
                pass

        fs_reason = str(data.get("failsafe_reason", data.get("fs_reason", "none")) or "none").strip().lower()
        self._fs_state["failsafe_reason"] = fs_reason
        if fs_reason not in ("", "none") and fs_reason != self._last_fs_reason:
            self._log(f"⚠ FAILSAFE TRIGGERED: {fs_reason.upper().replace('_', ' ')}", WARN)
        self._last_fs_reason = fs_reason

        extra_mode = str(data.get("extra_mode", "none") or "none").strip().lower()
        hold_hdg = data.get("hold_heading", data.get("hold_hdg"))
        self._fs_state["extra_mode"] = extra_mode
        self._fs_state["hold_heading"] = hold_hdg

        # Sync Auto-Home if boat captured shore coordinates automatically
        if data.get("home_set"):
            try:
                hlat = float(data.get("home_lat") or 0.0)
                hlon = float(data.get("home_lon") or 0.0)
                if (hlat != 0.0 or hlon != 0.0) and (
                    self.home_point is None
                    or abs(self.home_point[0] - hlat) > 1e-6
                    or abs(self.home_point[1] - hlon) > 1e-6
                ):
                    self._on_home_updated(hlat, hlon)
            except (TypeError, ValueError):
                pass

        # Sync remote/boat-triggered RTH state
        boat_rth = bool(data.get("rth_active", False))
        if boat_rth and not self.rth_active:
            self.rth_active = True
            if self.mode != MODE_RTH:
                if self.mode == MODE_RECORD:
                    threading.Thread(target=self._gps_stop_record, daemon=True).start()
                if self.autopilot_running:
                    self.autopilot_running = False
                    self._autopilot_gen += 1
                self.mode = MODE_RTH
                self._on_mode_changed(MODE_RTH)
        elif not boat_rth and self.rth_active and self.mode == MODE_RTH:
            self.rth_active = False
            self.mode = MODE_MANUAL
            self._on_mode_changed(MODE_MANUAL)

        # Sync UI toggles without firing HTTP writes back
        if hasattr(self, "_fs_auto_home_cb"):
            self._fs_auto_home_cb.blockSignals(True)
            self._fs_auto_home_cb.setChecked(bool(self._fs_state["auto_home"]))
            self._fs_auto_home_cb.blockSignals(False)
        if hasattr(self, "_fs_mission_rth_cb"):
            self._fs_mission_rth_cb.blockSignals(True)
            self._fs_mission_rth_cb.setChecked(bool(self._fs_state["mission_rth"]))
            self._fs_mission_rth_cb.blockSignals(False)
        if hasattr(self, "patrol_rth_cb") and "mission_rth" in data:
            self.patrol_rth_cb.blockSignals(True)
            self.patrol_rth_cb.setChecked(bool(self._fs_state["mission_rth"]))
            self.patrol_rth_cb.blockSignals(False)
        if hasattr(self, "_fs_idle_combo") and "idle_rth_s" in data:
            target_s = int(self._fs_state["idle_rth_s"])
            idx_found = self._fs_idle_combo.findData(target_s)
            if idx_found >= 0 and self._fs_idle_combo.currentIndex() != idx_found:
                self._fs_idle_combo.blockSignals(True)
                self._fs_idle_combo.setCurrentIndex(idx_found)
                self._fs_idle_combo.blockSignals(False)
        if hasattr(self, "_trim_slider") and not self._trim_slider.isSliderDown():
            tval = int(self._fs_state["trim"])
            if self._trim_slider.value() != tval:
                self._trim_slider.blockSignals(True)
                self._trim_slider.setValue(tval)
                self._trim_slider.blockSignals(False)
                self._on_trim_slider_changed(tval)

        # Refresh header pills, quick-command readout, and telemetry panel
        self._refresh_failsafe_ui()

        if hasattr(self, "tel_patrol"):
            pat_act = bool(data.get("patrol_active", False))
            p_idx = int(data.get("patrol_index", 0) or 0)
            p_tot = int(data.get("patrol_total", 0) or 0)
            p_loop = bool(data.get("patrol_loop", False))
            p_rth = bool(data.get("patrol_rth_after", self._fs_state["mission_rth"]))
            if pat_act and p_tot > 0:
                flags_txt = (" [LOOP]" if p_loop else "") + (" [RTH]" if p_rth else "")
                self.tel_patrol.setText(f"Boat Patrol: WP {p_idx+1}/{p_tot}{flags_txt}")
                self.tel_patrol.setStyleSheet(f"color:{ACCENT2};font-size:12px;font-family:monospace;padding:3px;font-weight:700;")
            else:
                self.tel_patrol.setText("Boat Patrol: INACTIVE")
                self.tel_patrol.setStyleSheet(f"color:{DIM};font-size:12px;font-family:monospace;padding:3px;")

        # ── Virtual Anchor live drift readout ─────────────────────────────
        if hasattr(self, '_loiter_drift_lbl'):
            loiter_active = data.get('loiter_active', False)
            drift_m       = data.get('loiter_drift_m', 0.0)
            radius        = data.get('radius_m', self._loiter_radius_spin.value()
                                     if hasattr(self, '_loiter_radius_spin') else 2.0)
            if loiter_active:
                status_icon = "🟢" if drift_m <= radius else "🟡"
                self._loiter_drift_lbl.setText(
                    f"{status_icon}  Anchor ACTIVE  |  Drift: {drift_m:.1f} m  "
                    f"(radius {radius:.1f} m)"
                )
                self._loiter_drift_lbl.setStyleSheet(
                    f"color:{SUCCESS if drift_m <= radius else WARN};"
                    f"font-size:12px;font-weight:700;padding:2px 0;"
                )
            else:
                self._loiter_drift_lbl.setText("⚓  Anchor: INACTIVE")
                self._loiter_drift_lbl.setStyleSheet(
                    f"color:{DIM};font-size:12px;font-weight:700;padding:2px 0;"
                )

        # ── Grid Patrol live progress ─────────────────────────────────────
        if hasattr(self, '_patrol_progress_lbl'):
            patrol_active = data.get('patrol_active', False)
            idx           = data.get('patrol_index', 0)
            total         = data.get('patrol_total', 0)
            pct           = int(idx / total * 100) if total > 0 else 0

            if patrol_active:
                self._patrol_progress_lbl.setText(
                    f"🗺  Patrol: waypoint {idx + 1} / {total}  ({pct}%)"
                )
                self._patrol_progress_lbl.setStyleSheet(
                    f"color:{ACCENT};font-size:12px;font-weight:700;padding:2px 0;"
                )
                self._patrol_bar.setValue(pct)
            else:
                if self._patrol_bar.value() == 100:
                    self._patrol_progress_lbl.setText("🗺  Patrol: COMPLETE ✓")
                    self._patrol_progress_lbl.setStyleSheet(
                        f"color:{SUCCESS};font-size:12px;font-weight:700;padding:2px 0;"
                    )
                elif self._patrol_bar.value() > 0:
                    pass  # Leave cancelled state text as-is
                else:
                    self._patrol_progress_lbl.setText("🗺  Patrol: INACTIVE")
                    self._patrol_progress_lbl.setStyleSheet(
                        f"color:{DIM};font-size:12px;font-weight:700;padding:2px 0;"
                    )

    # ── Failsafe, Idle-RTH & Quick-Command helpers ───────────────────────────
    @staticmethod
    def _fmt_mmss(seconds):
        s = max(0, int(seconds))
        return f"{s // 60:02d}:{s % 60:02d}"

    def _tick_idle_countdown(self):
        """Smooth 1-second UI tick for the live IDLE RTH pill between 2s polls."""
        if not self._motor_online or (time.time() - self._motor_last_rx) > 6.5:
            self._motor_online = False
            self._refresh_failsafe_ui()
            return
        idle_s = int(self._fs_state.get("idle_rth_s") or 0)
        rem_s = self._fs_state.get("idle_rem_s")
        if idle_s > 0 and rem_s is not None and rem_s > 0 and not self.rth_active:
            self._fs_state["idle_rem_s"] = rem_s - 1
        self._refresh_failsafe_ui()

    def _refresh_failsafe_ui(self):
        idle_s = int(self._fs_state.get("idle_rth_s") or 0)
        rem_s = self._fs_state.get("idle_rem_s")
        fs_reason = str(self._fs_state.get("failsafe_reason") or "none").lower()
        extra = str(self._fs_state.get("extra_mode") or "none").lower()
        hold_hdg = self._fs_state.get("hold_heading")
        trim_v = int(self._fs_state.get("trim") or 0)

        # Idle countdown text & severity color
        if not self._motor_online:
            pill_txt = "IDLE RTH: --:--"
            pill_fg, pill_bg, pill_bd = DIM, CARD2, BORDER2
            card_idle_txt = "Idle RTH: --:-- (motor offline)"
        elif idle_s <= 0:
            pill_txt = "IDLE RTH: OFF"
            pill_fg, pill_bg, pill_bd = DIM, CARD2, BORDER2
            card_idle_txt = "Idle RTH: OFF"
        elif rem_s is None:
            pill_txt = f"IDLE RTH: {self._fmt_mmss(idle_s)}"
            pill_fg, pill_bg, pill_bd = ACCENT2, CARD2, BORDER2
            card_idle_txt = f"Idle RTH: {self._fmt_mmss(idle_s)} (legacy fw)"
        else:
            mmss = self._fmt_mmss(rem_s)
            pill_txt = f"IDLE RTH: {mmss}"
            card_idle_txt = f"Idle RTH: {mmss} / {self._fmt_mmss(idle_s)}"
            if rem_s <= 15 or fs_reason == "idle_timeout":
                pill_fg, pill_bg, pill_bd = "#FFFFFF", "rgba(239,68,68,85)", DANGER
            elif rem_s <= 60:
                pill_fg, pill_bg, pill_bd = WARN, "rgba(245,158,11,36)", WARN
            else:
                pill_fg, pill_bg, pill_bd = ACCENT2, "rgba(0,122,217,32)", ACCENT

        if hasattr(self, "_hdr_idle_pill"):
            if self._last_fs_ui.get("pill_txt") != pill_txt:
                self._hdr_idle_pill.setText(pill_txt)
                self._last_fs_ui["pill_txt"] = pill_txt
            if rem_s is not None and idle_lim > 0:
                self._hdr_idle_pill.set_level(max(0.0, min(1.0, rem_s / float(idle_lim))))
            else:
                self._hdr_idle_pill.set_level(0.0)

        # Failsafe reason banner
        has_fs = fs_reason not in ("", "none")
        reason_label = fs_reason.upper().replace("_", " ") if has_fs else "SAFE"
        if hasattr(self, "_hdr_fs_banner"):
            if has_fs:
                banner_key = ("fs", reason_label)
                if self._last_fs_ui.get("banner") != banner_key:
                    self._hdr_fs_banner.setText(f"FAILSAFE: {reason_label}")
                    self._hdr_fs_banner.setStyleSheet(
                        f"background:rgba(214,58,46,28);color:{DANGER};"
                        f"border:1px solid {DANGER};border-radius:4px;padding:4px 9px;"
                        f"font-family:{MONO_FONT};font-size:10px;font-weight:800;letter-spacing:0.8px;"
                    )
                    self._last_fs_ui["banner"] = banner_key
            elif self._fs_state.get("geofence_active"):
                banner_key = ("gf", "GEOFENCE ARMED")
                if self._last_fs_ui.get("banner") != banner_key:
                    self._hdr_fs_banner.setText("GEOFENCE ARMED")
                    self._hdr_fs_banner.setStyleSheet(
                        f"background:{ACCENT_SOFT};color:{ACCENT2};"
                        f"border:1px solid {ACCENT};border-radius:4px;padding:4px 9px;"
                        f"font-family:{MONO_FONT};font-size:10px;font-weight:700;letter-spacing:0.8px;"
                    )
                    self._last_fs_ui["banner"] = banner_key
            else:
                banner_key = ("safe", "SAFE")
                if self._last_fs_ui.get("banner") != banner_key:
                    self._hdr_fs_banner.setText("SAFE")
                    self._hdr_fs_banner.setStyleSheet(
                        f"background:rgba(46,155,82,22);color:{SUCCESS};"
                        f"border:1px solid {SUCCESS};border-radius:4px;padding:4px 9px;"
                        f"font-family:{MONO_FONT};font-size:10px;font-weight:700;letter-spacing:0.8px;"
                    )
                    self._last_fs_ui["banner"] = banner_key

        if hasattr(self, "_fs_card_status"):
            card_txt = f"{card_idle_txt}  |  Failsafe: {reason_label}"
            if self._last_fs_ui.get("card_txt") != card_txt:
                self._fs_card_status.setText(card_txt)
                self._last_fs_ui["card_txt"] = card_txt
            card_fg = DANGER if has_fs else pill_fg
            if self._last_fs_ui.get("card_fg") != card_fg:
                self._fs_card_status.setStyleSheet(
                    f"color:{card_fg};font-size:12px;font-weight:700;padding:2px 0;"
                )
                self._last_fs_ui["card_fg"] = card_fg

        if hasattr(self, "tel_failsafe"):
            self.tel_failsafe.setText(
                f"Idle RTH: {self._fmt_mmss(rem_s) if rem_s is not None else '--:--'}  |  Trim: {trim_v:+d}"
            )

        # Extra mode pill + quick command readout
        extra_labels = {
            "hdg_hold": "HDG HOLD" + (f" ({float(hold_hdg):.0f}°)" if hold_hdg is not None else ""),
            "cruise":   "STRAIGHT CRUISE",
            "orbit":    "ORBIT",
        }
        if hasattr(self, "_hdr_extra_pill"):
            if extra in extra_labels:
                self._hdr_extra_pill.setText(extra_labels[extra])
                self._hdr_extra_pill.setVisible(True)
            else:
                self._hdr_extra_pill.setVisible(False)
        if hasattr(self, "_extra_mode_lbl"):
            mode_txt = extra_labels.get(extra, f"{str(self.mode).upper()} / STANDBY")
            self._extra_mode_lbl.setText(f"Active Mode: {mode_txt}  |  Trim: {trim_v:+d}")
            self._extra_mode_lbl.setStyleSheet(
                f"color:{ACCENT2 if extra in extra_labels else DIM};font-size:11px;font-weight:700;"
            )

    def _ping_idle_timer(self):
        base = self._url("motor_url")
        if not is_valid_ip_url(base):
            self._log("Motor Controller URL not configured.", WARN)
            return
        def _do():
            try:
                res = http_get_or_post(base, "/failsafe/ping", timeout=2.0)
                def _apply():
                    if "idle_rth_s" in res:
                        self._fs_state["idle_rth_s"] = int(res["idle_rth_s"])
                    if "idle_rem_s" in res:
                        self._fs_state["idle_rem_s"] = int(float(res["idle_rem_s"]))
                    else:
                        self._fs_state["idle_rem_s"] = self._fs_state.get("idle_rth_s", 300)
                    self._motor_online = True
                    self._motor_last_rx = time.time()
                    self._refresh_failsafe_ui()
                    self._log("✋ Idle Auto-RTH timer reset (/failsafe/ping).", SUCCESS)
                self.signals.ui_task.emit(_apply)
            except Exception as exc:
                self._log(f"Idle timer ping failed: {exc}", DANGER)
        threading.Thread(target=_do, daemon=True).start()

    def _apply_failsafe_patch(self, patch: dict, log_msg: str = None):
        self._fs_state.update(patch)
        base = self._url("motor_url")
        if not is_valid_ip_url(base):
            return
        def _do():
            try:
                res = http_post_json(base, "/failsafe", payload=patch, timeout=2.5)
                def _apply():
                    if isinstance(res, dict):
                        for k in ("idle_rth_s", "idle_rem_s", "link_rth_s", "auto_home", "mission_rth", "geofence_rth", "trim", "cruise_speed"):
                            if k in res and res[k] is not None:
                                self._fs_state[k] = res[k]
                    self._refresh_failsafe_ui()
                    self._log(log_msg or f"🛡 Failsafe updated: {patch}", SUCCESS)
                self.signals.ui_task.emit(_apply)
            except Exception as exc:
                self._log(f"Failsafe update failed: {exc}", WARN)
        threading.Thread(target=_do, daemon=True).start()

    def _on_idle_combo_changed(self, _idx):
        sec = int(self._fs_idle_combo.currentData() or 0)
        lbl = "OFF" if sec == 0 else f"{sec // 60} min"
        self._apply_failsafe_patch({"idle_rth_s": sec}, f"⏱ Idle Auto-RTH timeout set to {lbl}.")

    def _on_mission_rth_toggled(self, checked: bool):
        if hasattr(self, "patrol_rth_cb") and self.patrol_rth_cb.isChecked() != checked:
            self.patrol_rth_cb.blockSignals(True)
            self.patrol_rth_cb.setChecked(checked)
            self.patrol_rth_cb.blockSignals(False)
        self._apply_failsafe_patch({"mission_rth": bool(checked)}, f"🏠 Mission-End Auto-RTH {'ENABLED' if checked else 'DISABLED'}.")

    def _on_patrol_rth_toggled(self, checked: bool):
        self._rt_rth = bool(checked)
        if hasattr(self, "_fs_mission_rth_cb") and self._fs_mission_rth_cb.isChecked() != checked:
            self._fs_mission_rth_cb.blockSignals(True)
            self._fs_mission_rth_cb.setChecked(checked)
            self._fs_mission_rth_cb.blockSignals(False)
        self._apply_failsafe_patch({"mission_rth": bool(checked)})

    def _arm_geofence(self):
        anchor = self.home_point or self.last_gps_pos
        if not anchor:
            self._log("No Home or GPS fix yet — cannot arm Geofence.", WARN)
            return
        lat, lon = anchor
        radius = float(self._gf_radius_spin.value()) if hasattr(self, "_gf_radius_spin") else 60.0
        self._geofence_center = (lat, lon)
        self._geofence_radius_m = radius
        self._map_js(f"updateGeofence({lat}, {lon}, {radius});")

        def _do():
            motor_base = self._url("motor_url")
            gps_base = self._url("gps_url")
            ok = False
            if is_valid_ip_url(motor_base):
                try:
                    res = http_get_or_post(motor_base, "/geofence/set", params={"lat": lat, "lon": lon, "radius": radius}, timeout=2.5)
                    if not (isinstance(res, dict) and (res.get("status") == "error" or res.get("ok") is False)):
                        ok = True
                        try:
                            http_post_json(motor_base, "/failsafe", payload={"geofence_rth": True}, timeout=2.0)
                        except Exception:
                            pass
                except Exception:
                    pass
            if is_valid_ip_url(gps_base) and gps_base.rstrip("/") != motor_base.rstrip("/"):
                try:
                    http_json(gps_base, "/geofence/set", {"lat": lat, "lon": lon, "radius": radius}, timeout=2.0)
                    ok = True
                except Exception:
                    pass
            if ok:
                def _ui():
                    self._fs_state["geofence_active"] = True
                    self._fs_state["geofence_rth"] = True
                    self._refresh_failsafe_ui()
                    self._log(f"🛡 Geofence ARMED around ({lat:.6f}, {lon:.6f}), radius {radius:.0f} m.", SUCCESS)
                self.signals.ui_task.emit(_ui)
            else:
                self._log("Geofence arm failed — check Motor/GPS connection.", DANGER)
        threading.Thread(target=_do, daemon=True).start()

    def _disarm_geofence(self):
        self._map_js("clearGeofence();")
        def _do():
            motor_base = self._url("motor_url")
            gps_base = self._url("gps_url")
            if is_valid_ip_url(motor_base):
                try:
                    http_get_or_post(motor_base, "/geofence/off", timeout=2.5)
                except Exception:
                    pass
                try:
                    http_post_json(motor_base, "/failsafe", payload={"geofence_rth": False}, timeout=2.0)
                except Exception:
                    pass
            if is_valid_ip_url(gps_base) and gps_base.rstrip("/") != motor_base.rstrip("/"):
                try:
                    http_get_or_post(gps_base, "/geofence/off", timeout=2.0)
                except Exception:
                    pass
            def _ui():
                self._fs_state["geofence_active"] = False
                self._fs_state["geofence_rth"] = False
                self._refresh_failsafe_ui()
                self._log("🛡 Geofence DISARMED.", WARN)
            self.signals.ui_task.emit(_ui)
        threading.Thread(target=_do, daemon=True).start()

    def _update_radio_link_ui(self, link_mode: str, link_ok: bool = True):
        is_lora = (link_mode == "LORA")
        fg = ACCENT2 if is_lora else SUCCESS
        bg = ACCENT_SOFT if is_lora else "rgba(46,155,82,22)"
        bd = ACCENT if is_lora else SUCCESS
        lip = ACCENT_LIP if is_lora else "#1E6B37"
        if hasattr(self, "_hdr_link_btn"):
            self._hdr_link_btn.setText(f"LINK: {link_mode}")
            self._hdr_link_btn.setStyleSheet(
                f"background:{bg};color:{fg};border:1px solid {bd};border-bottom:3px solid {lip};"
                f"border-radius:5px;padding:4px 10px;font-family:{MONO_FONT};font-size:10px;font-weight:700;letter-spacing:0.6px;"
            )
        if hasattr(self, "_settings_link_lbl"):
            state_txt = "connected" if link_ok else "waiting for boat"
            self._settings_link_lbl.setText(f"Active Link: {link_mode}  ({state_txt})")
            self._settings_link_lbl.setStyleSheet(f"color:{fg};font-size:12px;font-weight:700;")

    def _switch_radio_link(self, mode: str, local_only: bool = False):
        mode_norm = mode.strip().lower()
        label = "LoRa" if mode_norm == "lora" else "ESP-NOW"
        base = self._url("motor_url")
        if not is_valid_ip_url(base):
            base = self._url("ap_url")
        if not is_valid_ip_url(base):
            self._log("Radio link switch failed: configure Motor / Shore Remote URL (e.g. http://192.168.4.1) first.", DANGER)
            return

        scope = "Shore Remote only" if local_only else "Boat + Shore Remote"
        self._log(f"Switching {scope} radio link -> {label}...", ACCENT2)

        def _do():
            try:
                res = http_json(
                    base,
                    "/api/link",
                    params={"mode": mode_norm, "local_only": "1" if local_only else "0"},
                    timeout=3.0,
                )
                if isinstance(res, dict) and res.get("ok"):
                    st = res.get("status", "")
                    if st == "switched_local":
                        self._log(f"Shore Remote switched to {label}.", SUCCESS)
                    elif st == "already_active":
                        self._log(f"Radio link is already {label}.", SUCCESS)
                    else:
                        self._log(f"Sent {label} switch command to Boat (waiting ACK)...", ACCENT2)
                    time.sleep(0.9 if local_only else 1.8)
                    if not self._closing:
                        self.signals.ui_task.emit(self.ping_all)
                else:
                    err = res.get("error", str(res)) if isinstance(res, dict) else str(res)
                    self._log(f"Radio link switch failed: {err}", DANGER)
            except Exception as exc:
                self._log(f"Radio link switch error: {exc}", DANGER)

        threading.Thread(target=_do, daemon=True, name="swamn-link-switch").start()

    def _open_radio_link_dialog(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Radio Link Switcher (LoRa <-> ESP-NOW)")
        dlg.setMinimumWidth(420)
        lo = QVBoxLayout(dlg)
        lo.setSpacing(10)
        lo.setContentsMargins(16, 16, 16, 16)

        cur = getattr(self, "_active_radio_link", "Unknown")
        hdr = QLabel(f"Current Active Link:  {cur}")
        hdr.setStyleSheet(f"color:{ACCENT2};font-size:14px;font-weight:800;")
        lo.addWidget(hdr)

        desc = small_label(
            "Switch Both commands the Boat ESP32 over the current link first, then switches the Shore Remote.\n"
            "Use Remote Only if Boat & Shore Remote are out of sync.",
            DIM,
        )
        lo.addWidget(desc)

        r1 = QHBoxLayout()
        b_both_lora = QPushButton("Switch Both -> LoRa")
        b_both_lora.setObjectName("primary")
        b_both_lora.setMinimumHeight(36)
        b_both_esp = QPushButton("Switch Both -> ESP-NOW")
        b_both_esp.setObjectName("success")
        b_both_esp.setMinimumHeight(36)
        r1.addWidget(b_both_lora)
        r1.addWidget(b_both_esp)
        lo.addLayout(r1)

        r2 = QHBoxLayout()
        b_loc_lora = QPushButton("Remote Only -> LoRa")
        b_loc_lora.setMinimumHeight(32)
        b_loc_esp = QPushButton("Remote Only -> ESP-NOW")
        b_loc_esp.setMinimumHeight(32)
        r2.addWidget(b_loc_lora)
        r2.addWidget(b_loc_esp)
        lo.addLayout(r2)

        b_both_lora.clicked.connect(lambda: (self._switch_radio_link("lora", False), dlg.accept()))
        b_both_esp.clicked.connect(lambda: (self._switch_radio_link("espnow", False), dlg.accept()))
        b_loc_lora.clicked.connect(lambda: (self._switch_radio_link("lora", True), dlg.accept()))
        b_loc_esp.clicked.connect(lambda: (self._switch_radio_link("espnow", True), dlg.accept()))

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.reject)
        lo.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec_()

    def _open_failsafe_dialog(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("SWAMN Failsafe & 5-Min Idle Auto-RTH Controls")
        dlg.setMinimumWidth(460)
        lo = QVBoxLayout(dlg)
        lo.setContentsMargins(18, 18, 18, 18)
        lo.setSpacing(12)

        hdr = QLabel("FAILSAFE & RETURN-TO-HOME CONFIGURATION")
        hdr.setStyleSheet(f"color:{ACCENT2};font-size:13px;font-weight:800;letter-spacing:1px;")
        lo.addWidget(hdr)

        rem = self._fs_state.get("idle_rem_s")
        rem_str = self._fmt_mmss(rem) if rem is not None else "--:--"
        reason_str = str(self._fs_state.get("failsafe_reason") or "none").upper()
        live_lbl = small_label(f"Live Idle Countdown: {rem_str}   |   Last Failsafe Reason: {reason_str}", TEXT)
        live_lbl.setStyleSheet(f"background:{CARD};border:1px solid {BORDER};border-radius:8px;padding:8px 10px;color:{ACCENT2};font-weight:700;")
        lo.addWidget(live_lbl)

        grid = QGridLayout(); grid.setSpacing(8)
        grid.addWidget(small_label("Command-Idle Auto-RTH:", TEXT), 0, 0)
        idle_cb = QComboBox()
        for t, s in [("1 min (60s)", 60), ("3 min (180s)", 180), ("5 min (300s)", 300), ("10 min (600s)", 600), ("OFF (0s)", 0)]:
            idle_cb.addItem(t, s)
        cur_idle = int(self._fs_state.get("idle_rth_s", 300))
        if idle_cb.findData(cur_idle) >= 0:
            idle_cb.setCurrentIndex(idle_cb.findData(cur_idle))
        grid.addWidget(idle_cb, 0, 1)

        grid.addWidget(small_label("Link-Lost Auto-RTH (s):", TEXT), 1, 0)
        link_spin = QSpinBox()
        link_spin.setRange(0, 600); link_spin.setValue(int(self._fs_state.get("link_rth_s", 60))); link_spin.setSuffix(" s")
        link_spin.setSpecialValueText("OFF")
        grid.addWidget(link_spin, 1, 1)

        grid.addWidget(small_label("Default Cruise Speed:", TEXT), 2, 0)
        cruise_spin = QSpinBox()
        cruise_spin.setRange(10, 100); cruise_spin.setValue(int(self._fs_state.get("cruise_speed", 45))); cruise_spin.setSuffix(" %")
        grid.addWidget(cruise_spin, 2, 1)

        grid.addWidget(small_label("Steering Trim (-20..+20):", TEXT), 3, 0)
        trim_spin = QSpinBox()
        trim_spin.setRange(-20, 20); trim_spin.setValue(int(self._fs_state.get("trim", 0)))
        grid.addWidget(trim_spin, 3, 1)

        grid.addWidget(small_label("Geofence Radius (m):", TEXT), 4, 0)
        gf_spin = QDoubleSpinBox()
        gf_spin.setRange(15.0, 500.0); gf_spin.setValue(float(self._gf_radius_spin.value()) if hasattr(self, "_gf_radius_spin") else 60.0)
        gf_spin.setSuffix(" m"); gf_spin.setDecimals(0)
        grid.addWidget(gf_spin, 4, 1)
        lo.addLayout(grid)

        cb_auto_home = QCheckBox("Auto-Home on valid GPS fix")
        cb_auto_home.setChecked(bool(self._fs_state.get("auto_home", True)))
        cb_mission_rth = QCheckBox("Mission-End Auto-RTH (return home after patrol)")
        cb_mission_rth.setChecked(bool(self._fs_state.get("mission_rth", True)))
        cb_gf_rth = QCheckBox("Geofence Breach Auto-RTH")
        cb_gf_rth.setChecked(bool(self._fs_state.get("geofence_rth", True)))
        for w in (cb_auto_home, cb_mission_rth, cb_gf_rth):
            lo.addWidget(w)

        btn_row1 = QHBoxLayout(); btn_row1.setSpacing(8)
        b_ping = QPushButton("✋ Reset Idle Timer (Ping)"); b_ping.setObjectName("aqua")
        def _ping_from_dlg():
            self._ping_idle_timer()
            rst_s = int(idle_cb.currentData() or 0)
            live_lbl.setText(f"Live Idle Countdown: {self._fmt_mmss(rst_s) if rst_s > 0 else 'OFF'}   |   Ping sent ✓")
        b_ping.clicked.connect(_ping_from_dlg)
        b_gf = QPushButton("🛡 Arm Geofence"); b_gf.setObjectName("success")
        def _arm_from_dlg():
            if hasattr(self, "_gf_radius_spin"):
                self._gf_radius_spin.setValue(gf_spin.value())
            self._arm_geofence()
        b_gf.clicked.connect(_arm_from_dlg)
        b_gf_off = QPushButton("Disarm Geofence"); b_gf_off.setObjectName("danger")
        b_gf_off.clicked.connect(self._disarm_geofence)
        btn_row1.addWidget(b_ping); btn_row1.addWidget(b_gf); btn_row1.addWidget(b_gf_off)
        lo.addLayout(btn_row1)

        btn_row2 = QHBoxLayout(); btn_row2.setSpacing(8)
        b_apply = QPushButton("💾 Apply Failsafe Settings"); b_apply.setObjectName("primary")
        b_close = QPushButton("Close")
        def _apply_dlg():
            patch = {
                "idle_rth_s":   int(idle_cb.currentData()),
                "link_rth_s":   int(link_spin.value()),
                "cruise_speed": int(cruise_spin.value()),
                "trim":         int(trim_spin.value()),
                "auto_home":    bool(cb_auto_home.isChecked()),
                "mission_rth":  bool(cb_mission_rth.isChecked()),
                "geofence_rth": bool(cb_gf_rth.isChecked()),
            }
            self._apply_failsafe_patch(patch, "💾 Full failsafe configuration applied to Motor Controller.")
            dlg.accept()
        b_apply.clicked.connect(_apply_dlg)
        b_close.clicked.connect(dlg.reject)
        btn_row2.addStretch(); btn_row2.addWidget(b_apply); btn_row2.addWidget(b_close)
        lo.addLayout(btn_row2)

        # Fetch fresh /failsafe state if Motor Controller is online
        base = self._url("motor_url")
        if is_valid_ip_url(base):
            def _fetch():
                try:
                    d = http_json(base, "/failsafe", timeout=1.5)
                    def _pop():
                        try:
                            if not dlg.isVisible():
                                return
                        except RuntimeError:
                            return
                        if "idle_rth_s" in d and idle_cb.findData(int(d["idle_rth_s"])) >= 0:
                            idle_cb.setCurrentIndex(idle_cb.findData(int(d["idle_rth_s"])))
                        if "link_rth_s" in d: link_spin.setValue(int(d["link_rth_s"]))
                        if "cruise_speed" in d: cruise_spin.setValue(int(float(d["cruise_speed"])))
                        if "trim" in d: trim_spin.setValue(int(float(d["trim"])))
                        if "auto_home" in d: cb_auto_home.setChecked(bool(d["auto_home"]))
                        if "mission_rth" in d: cb_mission_rth.setChecked(bool(d["mission_rth"]))
                        if "geofence_rth" in d: cb_gf_rth.setChecked(bool(d["geofence_rth"]))
                    self.signals.ui_task.emit(_pop)
                except Exception:
                    pass
            threading.Thread(target=_fetch, daemon=True).start()

        dlg.exec_()

    def _on_trim_slider_changed(self, val: int):
        if val == 0:
            txt = "0 (Balanced)"
        elif val < 0:
            txt = f"{val} (Left)"
        else:
            txt = f"+{val} (Right)"
        if hasattr(self, "_trim_val_lbl"):
            self._trim_val_lbl.setText(txt)

    def _send_trim_from_slider(self):
        if hasattr(self, "_trim_slider"):
            self._apply_trim(int(self._trim_slider.value()))

    def _apply_trim(self, val: int):
        val = clamp(val, -20, 20)
        if hasattr(self, "_trim_slider") and self._trim_slider.value() != val:
            self._trim_slider.blockSignals(True)
            self._trim_slider.setValue(val)
            self._trim_slider.blockSignals(False)
            self._on_trim_slider_changed(val)
        self._fs_state["trim"] = val
        base = self._url("motor_url")
        if not is_valid_ip_url(base):
            return
        def _do():
            try:
                http_get_or_post(base, "/trim", params={"val": val}, payload={"val": val}, timeout=2.0)
                self._log(f"⚖ Steering trim set to {val:+d} (/trim).", SUCCESS)
            except Exception as exc:
                self._log(f"Trim update failed: {exc}", WARN)
        threading.Thread(target=_do, daemon=True).start()

    def _cmd_heading_hold(self):
        base = self._url("motor_url")
        spd = int(self._cmd_speed_spin.value()) if hasattr(self, "_cmd_speed_spin") else 35
        lock_cur = self._cmd_hdg_cur_cb.isChecked() if hasattr(self, "_cmd_hdg_cur_cb") else True
        params = {"speed": spd}
        if not lock_cur and hasattr(self, "_cmd_hdg_spin"):
            params["deg"] = int(self._cmd_hdg_spin.value())
        else:
            params["deg"] = -1
        def _do():
            try:
                res = http_get_or_post(base, "/heading_hold", params=params, payload=params, timeout=2.5)
                if isinstance(res, dict) and (res.get("status") == "error" or res.get("ok") is False):
                    self._log(f"Heading Hold failed: {res.get('error', res)}", DANGER)
                    return
                hdg = res.get("hold_heading", res.get("deg", params["deg"]))
                self._log(f"🧭 Heading Hold active (target={hdg}°, speed={spd}%).", SUCCESS)
            except Exception as exc:
                self._log(f"Heading Hold failed: {exc}", DANGER)
        threading.Thread(target=_do, daemon=True).start()

    def _cmd_cruise(self):
        base = self._url("motor_url")
        spd = int(self._cmd_speed_spin.value()) if hasattr(self, "_cmd_speed_spin") else 45
        if spd <= 0:
            spd = 35
        params = {"speed": spd}
        def _do():
            try:
                res = http_get_or_post(base, "/cruise", params=params, payload=params, timeout=2.5)
                if isinstance(res, dict) and (res.get("status") == "error" or res.get("ok") is False):
                    self._log(f"Straight Cruise failed: {res.get('error', res)}", DANGER)
                    return
                self._log(f"🚢 Straight Cruise engaged at {spd}%.", SUCCESS)
            except Exception as exc:
                self._log(f"Straight Cruise failed: {exc}", DANGER)
        threading.Thread(target=_do, daemon=True).start()

    def _cmd_orbit(self):
        base = self._url("motor_url")
        spd = int(self._cmd_speed_spin.value()) if hasattr(self, "_cmd_speed_spin") else 40
        if spd <= 0:
            spd = 40
        rad = float(self._cmd_orbit_rad.value()) if hasattr(self, "_cmd_orbit_rad") else 10.0
        params = {"radius": rad, "speed": spd}
        anchor = self.last_gps_pos or self.home_point
        if anchor:
            params["lat"] = anchor[0]
            params["lon"] = anchor[1]
        def _do():
            try:
                res = http_get_or_post(base, "/orbit", params=params, payload=params, timeout=2.5)
                if isinstance(res, dict) and (res.get("status") == "error" or res.get("ok") is False):
                    self._log(f"Orbit failed: {res.get('error', res)}", DANGER)
                    return
                self._log(f"🌀 Orbit engaged (radius={rad:.1f} m, speed={spd}%).", SUCCESS)
            except Exception as exc:
                self._log(f"Orbit failed: {exc}", DANGER)
        threading.Thread(target=_do, daemon=True).start()

    def _cmd_stop_extra_modes(self):
        self.stop_drive()
        base = self._url("motor_url")
        def _do():
            for path in ("/heading_hold", "/cruise", "/orbit"):
                try:
                    http_get_or_post(base, path, params={"cancel": 1}, payload={"cancel": 1}, timeout=1.2)
                except Exception:
                    pass
            self._log("■ Extra motion modes stopped.", WARN)
        threading.Thread(target=_do, daemon=True).start()

    def _launch_boat_patrol(self):
        if len(self.path_points) < 2:
            self._log("Patrol requires at least 2 waypoints on the map.", WARN)
            return
        loop_flag = bool(self.patrol_loop_cb.isChecked()) if hasattr(self, "patrol_loop_cb") else False
        rth_flag  = bool(self.patrol_rth_cb.isChecked()) if hasattr(self, "patrol_rth_cb") else True
        spd       = float(self.auto_speed.value()) if hasattr(self, "auto_speed") else 35.0
        radius_m  = float(self.wp_radius.value()) if hasattr(self, "wp_radius") else 5.0
        wps = [{"lat": float(lat), "lon": float(lon)} for lat, lon in self.path_points]
        payload = {
            "waypoints": wps,
            "loop": loop_flag,
            "rth_after": rth_flag,
            "speed": spd,
            "arrival_radius": radius_m,
        }
        motor_base = self._url("motor_url")
        def _do():
            self._push_waypoints()
            try:
                res = http_post_json(motor_base, "/patrol", payload=payload, timeout=5.0)
                if res.get("status") == "ok" or res.get("ok") is True:
                    n = res.get("waypoints", len(wps))
                    self._log(
                        f"🚀 Boat Patrol launched ({n} WPs, loop={loop_flag}, auto-RTH={rth_flag}, speed={spd:.0f}%).",
                        SUCCESS,
                    )
                else:
                    self._log(f"Boat Patrol failed: {res.get('error', res)}", DANGER)
            except Exception as exc:
                self._log(f"Boat Patrol launch error: {exc}", DANGER)
        threading.Thread(target=_do, daemon=True).start()

    def _cancel_boat_patrol(self):
        motor_base = self._url("motor_url")
        def _do():
            try:
                http_get_or_post(motor_base, "/patrol/cancel", timeout=2.5)
                self._log("✕ Boat Patrol cancelled.", WARN)
            except Exception as exc:
                self._log(f"Cancel Boat Patrol error: {exc}", DANGER)
        threading.Thread(target=_do, daemon=True).start()

    def _generate_pattern(self, kind: str):
        anchor_mode = self._pattern_anchor_combo.currentText() if hasattr(self, "_pattern_anchor_combo") else "Boat / Home / Map"
        span_m = float(self._pattern_size_spin.value()) if hasattr(self, "_pattern_size_spin") else 24.0

        def _build_around(clat: float, clon: float):
            if clat == 0.0 and clon == 0.0:
                self._log("No GPS, Home, or valid map center — pan map to your pond first.", WARN)
                return
            m_per_deg_lat = 111_320.0
            m_per_deg_lon = 111_320.0 * max(0.15, math.cos(math.radians(clat)))
            def _offset(north_m: float, east_m: float):
                return (clat + north_m / m_per_deg_lat, clon + east_m / m_per_deg_lon)

            pts = []
            if kind == "box":
                half = span_m / 2.0
                pts = [
                    _offset(+half, -half),
                    _offset(+half, +half),
                    _offset(-half, +half),
                    _offset(-half, -half),
                    _offset(+half, -half),
                ]
            elif kind == "outback":
                hdg = math.radians(self.last_heading) if self.last_heading is not None else 0.0
                n_out = math.cos(hdg) * span_m
                e_out = math.sin(hdg) * span_m
                pts = [
                    (clat, clon),
                    _offset(n_out * 0.5, e_out * 0.5),
                    _offset(n_out, e_out),
                    (clat, clon),
                ]
            elif kind == "circle":
                rad = max(3.0, span_m / 2.0)
                n_pts = 12
                for i in range(n_pts):
                    ang = (2.0 * math.pi * i) / n_pts
                    pts.append(_offset(math.cos(ang) * rad, math.sin(ang) * rad))

            self.path_points = pts
            self.target_index = 0
            self._update_map_path()
            self._map_js(f"centerMapOn({clat}, {clon});")
            threading.Thread(target=self._push_waypoints, daemon=True).start()
            self._log(f"📐 Generated '{kind}' pattern ({len(pts)} WPs, span={span_m:.0f} m).", SUCCESS)

        anchor = None
        if anchor_mode == "Boat GPS":
            anchor = self.last_gps_pos
        elif anchor_mode == "Home Point":
            anchor = self.home_point
        elif anchor_mode == "Boat / Home / Map":
            anchor = self.last_gps_pos or self.home_point

        if anchor and (anchor[0] != 0.0 or anchor[1] != 0.0):
            _build_around(anchor[0], anchor[1])
        elif hasattr(self, "map_view"):
            self.map_view.page().runJavaScript(
                "[swamn_map.getCenter().lat, swamn_map.getCenter().lng]",
                lambda res: _build_around(float(res[0]), float(res[1])) if isinstance(res, list) and len(res) == 2 else None,
            )
        else:
            self._log("No anchor position available for pattern.", WARN)


    # ── Autopilot HUD page ───────────────────────────────────────────────────
    def _page_autopilot(self):
        page = QWidget(); lo = QVBoxLayout(page)
        lo.setContentsMargins(22, 18, 22, 14); lo.setSpacing(16)

        # ── Title row ──────────────────────────────────────────────────────
        title_row = QHBoxLayout()
        title_row.addWidget(section_label("Autopilot HUD"))
        title_row.addStretch()
        self._ap_mode_badge = QLabel("MANUAL")
        self._ap_mode_badge.setStyleSheet(
            f"color:{DIM};background:{CARD};border:1px solid {BORDER};"
            "border-radius:10px;padding:4px 14px;font-size:11px;font-weight:700;"
            "letter-spacing:1px;"
        )
        title_row.addWidget(self._ap_mode_badge)
        lo.addLayout(title_row)

        # ── Top row: compass rose + bearing stats ─────────────────────────
        top_row = QHBoxLayout(); top_row.setSpacing(16)

        # Left: Compass rose (current heading)
        rose_card, rose_lo = card("Current Heading")
        self._ap_compass_rose = QLabel("N\n|\nW—+—E\n|\nS")
        self._ap_compass_rose.setAlignment(Qt.AlignCenter)
        self._ap_compass_rose.setStyleSheet(
            f"font-family:monospace;font-size:14px;color:{ACCENT};"
            f"background:{BG};border:1px solid {BORDER};border-radius:8px;"
            "padding:16px;min-height:160px;letter-spacing:2px;"
        )
        self._ap_heading_deg = QLabel("---°")
        self._ap_heading_deg.setAlignment(Qt.AlignCenter)
        self._ap_heading_deg.setStyleSheet(
            f"font-size:38px;font-weight:900;color:{ACCENT};letter-spacing:2px;"
        )
        self._ap_heading_src = QLabel("source: ---")
        self._ap_heading_src.setAlignment(Qt.AlignCenter)
        self._ap_heading_src.setStyleSheet(f"color:{DIM};font-size:11px;")
        rose_lo.addWidget(self._ap_compass_rose)
        rose_lo.addWidget(self._ap_heading_deg)
        rose_lo.addWidget(self._ap_heading_src)
        top_row.addWidget(rose_card, 1)

        # Centre: Target bearing
        bear_card, bear_lo = card("Target Bearing")
        self._ap_target_rose = QLabel("N\n|\nW—+—E\n|\nS")
        self._ap_target_rose.setAlignment(Qt.AlignCenter)
        self._ap_target_rose.setStyleSheet(
            f"font-family:monospace;font-size:14px;color:{WARN};"
            f"background:{BG};border:1px solid {BORDER};border-radius:8px;"
            "padding:16px;min-height:160px;letter-spacing:2px;"
        )
        self._ap_target_deg = QLabel("---°")
        self._ap_target_deg.setAlignment(Qt.AlignCenter)
        self._ap_target_deg.setStyleSheet(
            "font-size:38px;font-weight:900;color:#f59e0b;letter-spacing:2px;"
        )
        self._ap_target_lbl = QLabel("to next waypoint")
        self._ap_target_lbl.setAlignment(Qt.AlignCenter)
        self._ap_target_lbl.setStyleSheet(f"color:{DIM};font-size:11px;")
        bear_lo.addWidget(self._ap_target_rose)
        bear_lo.addWidget(self._ap_target_deg)
        bear_lo.addWidget(self._ap_target_lbl)
        top_row.addWidget(bear_card, 1)

        # Right: Error + distance
        err_card, err_lo = card("Steering Error")
        self._ap_error_deg = QLabel("---°")
        self._ap_error_deg.setAlignment(Qt.AlignCenter)
        self._ap_error_deg.setStyleSheet(
            "font-size:38px;font-weight:900;color:#10b981;letter-spacing:2px;"
        )
        self._ap_error_lbl = QLabel("heading error")
        self._ap_error_lbl.setAlignment(Qt.AlignCenter)
        self._ap_error_lbl.setStyleSheet(f"color:{DIM};font-size:11px;")
        self._ap_dist_lbl = QLabel("--- m to target")
        self._ap_dist_lbl.setAlignment(Qt.AlignCenter)
        self._ap_dist_lbl.setStyleSheet(
            f"font-size:20px;font-weight:700;color:#ffffff;margin-top:8px;"
        )
        self._ap_wp_lbl = QLabel("WP ---/---")
        self._ap_wp_lbl.setAlignment(Qt.AlignCenter)
        self._ap_wp_lbl.setStyleSheet(f"color:{DIM};font-size:12px;margin-top:4px;")
        err_lo.addWidget(self._ap_error_deg)
        err_lo.addWidget(self._ap_error_lbl)
        err_lo.addWidget(self._ap_dist_lbl)
        err_lo.addWidget(self._ap_wp_lbl)
        top_row.addWidget(err_card, 1)

        lo.addLayout(top_row)

        # ── Stats table ────────────────────────────────────────────────────
        stats_card, stats_lo = card("Navigation Stats")
        self._ap_stats_table = QTableWidget(0, 2)
        self._ap_stats_table.setHorizontalHeaderLabels(["Parameter", "Value"])
        self._ap_stats_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self._ap_stats_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._ap_stats_table.setSelectionMode(QTableWidget.NoSelection)
        self._ap_stats_table.setAlternatingRowColors(True)
        self._ap_stats_table.setMaximumHeight(260)
        self._ap_stats_table.setStyleSheet(
            f"QTableWidget {{ background:{BG}; color:{TEXT}; "
            f"gridline-color:{BORDER}; font-size:12px; border:none; }}"
            f"QHeaderView::section {{ background:{CARD2}; color:{DIM}; "
            f"border:none; padding:6px; font-size:11px; font-weight:600; }}"
            f"QTableWidget::item:alternate {{ background:{CARD}; }}"
        )
        stats_lo.addWidget(self._ap_stats_table)
        lo.addWidget(stats_card)

        # ── RTH status banner ──────────────────────────────────────────────
        self._ap_rth_banner = QLabel("  RTH INACTIVE")
        self._ap_rth_banner.setAlignment(Qt.AlignCenter)
        self._ap_rth_banner.setStyleSheet(
            f"background:{CARD};color:{DIM};border:1px solid {BORDER};"
            "border-radius:8px;padding:10px;font-size:13px;font-weight:700;"
        )
        lo.addWidget(self._ap_rth_banner)
        lo.addStretch()
        return page

    def _compass_rose_str(self, deg):
        """Generate a tiny ASCII compass rose with an arrow pointing in deg direction."""
        if deg is None:
            return "N\n|\nW—+—E\n|\nS"
        # 8 directions → arrow character
        arrows = ["↑", "↗", "→", "↘", "↓", "↙", "←", "↖"]
        idx = int((deg + 22.5) / 45.0) % 8
        arrow = arrows[idx]
        dirs = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
        cardinal = dirs[idx]
        return (
            f"      N\n"
            f"    ╱ | ╲\n"
            f"W ——  {arrow}  —— E\n"
            f"    ╲ | ╱\n"
            f"      S\n"
            f"  {cardinal}  ({deg:.0f}°)"
        )

    def _update_autopilot_page(self):
        """Called from _on_gps_update every 500ms to refresh the Autopilot HUD."""
        hdg   = self.last_heading
        src   = getattr(self, "last_heading_src", None)
        pos   = self.last_gps_pos
        mode  = getattr(self, "mode", "MANUAL")
        rth   = getattr(self, "rth_active", False)
        ap    = getattr(self, "autopilot_running", False)
        idx   = getattr(self, "target_index", 0)
        pts   = getattr(self, "path_points", [])

        # ── Mode badge ────────────────────────────────────────────────────
        mode_upper = str(mode).upper()
        mode_colours = {
            "MANUAL":  (DIM,      "● MANUAL"),
            "RECORD":  ("#ef4444", "⏺ RECORDING"),
            "REPLAY":  ("#10b981", "▶ AUTOPILOT"),
            "RTH":     ("#f59e0b", "⚡ RTH ACTIVE"),
        }
        mc, ml = mode_colours.get(mode_upper, (DIM, f"● {mode_upper}"))
        self._ap_mode_badge.setText(ml)
        self._ap_mode_badge.setStyleSheet(
            f"color:{mc};background:{CARD};border:1px solid {mc};"
            "border-radius:10px;padding:4px 14px;font-size:11px;font-weight:700;"
            "letter-spacing:1px;"
        )

        # ── Current heading rose ───────────────────────────────────────────
        if hdg is not None:
            self._ap_compass_rose.setText(self._compass_rose_str(hdg))
            self._ap_heading_deg.setText(f"{hdg:.0f}°")
            src_txt = {"fused": "🧭 fused (mag+GPS)", "mag": "🧲 magnetometer", "gps": "📡 GPS course"}.get(src, f"? {src}")
            self._ap_heading_src.setText(f"source: {src_txt}")
            self._ap_heading_src.setStyleSheet(
                f"color:{'#10b981' if src in ('mag', 'fused') else '#f59e0b'};font-size:11px;"
            )
        else:
            self._ap_compass_rose.setText("N\n|\nW—+—E\n|\nS")
            self._ap_heading_deg.setText("---°")
            self._ap_heading_src.setText("source: no data")
            self._ap_heading_src.setStyleSheet(f"color:{DIM};font-size:11px;")

        # ── Target bearing ─────────────────────────────────────────────────
        target_bearing = None
        dist_m = None
        target_label = "idle"
        if rth:
            home = getattr(self, "home_point", None)
            if home and pos:
                target_bearing = bearing_deg(pos, home)
                dist_m = distance_m(pos, home)
                target_label = "→ Home"
        elif ap and pts and pos:
            safe_idx = min(idx, len(pts) - 1)
            target = pts[safe_idx]
            target_bearing = bearing_deg(pos, target)
            dist_m = distance_m(pos, target)
            target_label = f"→ WP {safe_idx + 1}/{len(pts)}"

        if target_bearing is not None:
            self._ap_target_rose.setText(self._compass_rose_str(target_bearing))
            self._ap_target_deg.setText(f"{target_bearing:.0f}°")
        else:
            self._ap_target_rose.setText("N\n|\nW—+—E\n|\nS")
            self._ap_target_deg.setText("---°")
        self._ap_target_lbl.setText(target_label)

        # ── Heading error ──────────────────────────────────────────────────
        if hdg is not None and target_bearing is not None:
            err = signed_angle_error(target_bearing, hdg)
            err_colour = "#10b981" if abs(err) < 15 else ("#f59e0b" if abs(err) < 45 else "#ef4444")
            self._ap_error_deg.setText(f"{err:+.0f}°")
            self._ap_error_deg.setStyleSheet(
                f"font-size:38px;font-weight:900;color:{err_colour};letter-spacing:2px;"
            )
        else:
            self._ap_error_deg.setText("---°")
            self._ap_error_deg.setStyleSheet(
                f"font-size:38px;font-weight:900;color:{DIM};letter-spacing:2px;"
            )

        # ── Distance + WP counter ──────────────────────────────────────────
        if dist_m is not None:
            self._ap_dist_lbl.setText(f"{dist_m:.1f} m  to target")
        else:
            self._ap_dist_lbl.setText("--- m to target")
        if pts:
            safe_idx = min(idx, len(pts) - 1)
            self._ap_wp_lbl.setText(f"WP {safe_idx + 1} / {len(pts)}")
        else:
            self._ap_wp_lbl.setText("no path loaded")

        # ── Stats table ────────────────────────────────────────────────────
        gps_pos_str = f"{pos[0]:.6f}, {pos[1]:.6f}" if pos else "no fix"
        home = getattr(self, "home_point", None)
        home_str = f"{home[0]:.6f}, {home[1]:.6f}" if home else "not set"
        speed_str = "---"
        last_gps = getattr(self, "_last_gps_raw", {})
        if last_gps:
            spd = last_gps.get("speed_kmph", last_gps.get("speed_kmh"))
            if spd is not None:
                speed_str = f"{float(spd):.1f} km/h"
        rows = [
            ("Mode",              str(mode)),
            ("Current Position",  gps_pos_str),
            ("Current Heading",   f"{hdg:.0f}° ({src or '?'})" if hdg is not None else "---"),
            ("Target Bearing",    f"{target_bearing:.0f}°" if target_bearing is not None else "---"),
            ("Heading Error",     f"{err:+.0f}°" if (hdg is not None and target_bearing is not None) else "---"),
            ("Distance to Target",f"{dist_m:.1f} m" if dist_m is not None else "---"),
            ("Waypoint Index",    f"{min(idx, len(pts)-1)+1} / {len(pts)}" if pts else "---"),
            ("Speed",             speed_str),
            ("Home Position",     home_str),
            ("RTH Active",        "YES ⚡" if rth else "no"),
            ("Autopilot Running", "YES ▶" if ap else "no"),
        ]
        self._ap_stats_table.setRowCount(len(rows))
        for r, (k, v) in enumerate(rows):
            ki = QTableWidgetItem(k)
            vi = QTableWidgetItem(v)
            ki.setForeground(__import__("PyQt5.QtGui", fromlist=["QColor"]).QColor(DIM))
            vi.setForeground(__import__("PyQt5.QtGui", fromlist=["QColor"]).QColor("#ffffff"))
            ki.setFont(__import__("PyQt5.QtGui", fromlist=["QFont"]).QFont("", -1, weight=600))
            self._ap_stats_table.setItem(r, 0, ki)
            self._ap_stats_table.setItem(r, 1, vi)

        # ── RTH banner ─────────────────────────────────────────────────────
        if rth:
            self._ap_rth_banner.setText("  ⚡ RETURN TO HOME ACTIVE — Bot navigating home autonomously")
            self._ap_rth_banner.setStyleSheet(
                "background:#422006;color:#f59e0b;border:1px solid #f59e0b;"
                "border-radius:8px;padding:10px;font-size:13px;font-weight:700;"
            )
        elif ap:
            self._ap_rth_banner.setText("  ▶ AUTOPILOT ACTIVE — Following recorded path")
            self._ap_rth_banner.setStyleSheet(
                "background:#052e16;color:#10b981;border:1px solid #10b981;"
                "border-radius:8px;padding:10px;font-size:13px;font-weight:700;"
            )
        elif mode_upper == "RECORD":
            self._ap_rth_banner.setText("  ⏺ RECORDING PATH — Bot position captured every 2 s")
            self._ap_rth_banner.setStyleSheet(
                "background:#450a0a;color:#ef4444;border:1px solid #ef4444;"
                "border-radius:8px;padding:10px;font-size:13px;font-weight:700;"
            )
        else:
            self._ap_rth_banner.setText("  ● STANDBY — No autonomous operation active")
            self._ap_rth_banner.setStyleSheet(
                f"background:{CARD};color:{DIM};border:1px solid {BORDER};"
                "border-radius:8px;padding:10px;font-size:13px;font-weight:700;"
            )

    # ── Board status page ────────────────────────────────────────────────────
    def _page_status(self):
        page = QWidget(); lo = QVBoxLayout(page)
        lo.setContentsMargins(22, 18, 22, 14); lo.setSpacing(14)
        lo.addWidget(section_label("Board Status"))
        lo.addWidget(small_label("Live connectivity and endpoint map for all active SWAMN boards."))

        grid = QGridLayout(); grid.setSpacing(10)
        boards = [
            ("Motor Controller",  "motor_url",
             "Tank-drive (BTS7960 / L298N dual H-bridge)\n"
             "GET /drive?left=N&right=N   N = -100..100\n"
             "GET /stop  |  GET /patrol  |  GET /rth\n"
             "GET /status → {device, left, right, ip, ms_since_command}"),
            ("Servo / Net Winch", "net_url",
             "Dual continuous-rotation servo net winch\n"
             "GET /net?cmd=expand|contract|stop\n"
             "GET /status → {device, state, phase, ip}"),
            ("GPS + Compass",  "gps_url",
             "NEO-6M GPS + QMC5883L Magnetometer\n"
             "GET /gps/smooth → {fix, lat, lon, sats, hdop, speed_kmph}\n"
             "GET /record/start?clear=1  /record/stop\n"
             "GET /path → {points:[{lat,lon,ms}]}  |  GET /path/clear"),
            ("Camera Control",    "camera_url",
             "USB Webcam / Pi Camera Module\n"
             "GET /capture → JPEG bytes\n"
             "GET /status → {device, ip, camera_ok, resolution}"),
            ("WiFi Access Point", "ap_url",
             "ESP32 Field Access Point & Mast Telemetry\n"
             "SSID: SWAMN_AP (192.168.4.x)\n"
             "GET /status → {device, ip, clients, rssi}"),
        ]
        self._board_cards: dict = {}
        for i, (name, key, desc) in enumerate(boards):
            bc, bl = card(name)
            dot = StatusDot(); bl.addWidget(dot)
            sl  = QLabel("offline"); sl.setStyleSheet(f"color:{DIM};font-size:13px;font-weight:700;")
            bl.addWidget(sl)
            dl = QLabel(desc); dl.setStyleSheet(f"color:{DIM};font-size:10px;font-family:Consolas,'Courier New',monospace;")
            dl.setWordWrap(True); bl.addWidget(dl)
            grid.addWidget(bc, i // 2, i % 2)
            self._board_cards[name] = (dot, sl)
        lo.addLayout(grid)
        b_ping = QPushButton(" Ping All Boards"); b_ping.setObjectName("primary")
        b_ping.setIcon(_svg_icon("refresh", "#FFFFFF", 14)); b_ping.setIconSize(QSize(14, 14))
        b_ping.clicked.connect(self.ping_all)
        lo.addWidget(b_ping)
        lo.addStretch()
        return page

    # ── Settings page ────────────────────────────────────────────────────────
    def _page_settings(self):
        page = QWidget(); lo = QVBoxLayout(page)
        lo.setContentsMargins(22, 18, 22, 14); lo.setSpacing(14)
        top = QHBoxLayout(); top.addWidget(section_label("Settings")); top.addStretch()
        bs = QPushButton(" Save & Apply"); bs.setObjectName("primary")
        bs.setIcon(_svg_icon("save", "#FFFFFF", 14)); bs.setIconSize(QSize(14, 14))
        bs.clicked.connect(self.save_settings)
        top.addWidget(bs); lo.addLayout(top)

        # ── Network profile quick-fill ───────────────────────────────────────
        npc, npl = card("Network Profile  (quick-fill all IPs)")
        npl.addWidget(small_label(
            "HOME = your indoor router (192.168.1.x)\n"
            "FIELD = SWAMN_AP mast ESP32 (192.168.4.x)  \u2014  use when testing at the pond.\n"
            "2-ESP32 LoRa = Shore Remote ESP32 AP (192.168.4.1)  \u2014  single-IP bridge.", DIM))
        nprow = QHBoxLayout()
        btn_home  = QPushButton(" HOME  (192.168.1.x)");  btn_home.setObjectName("primary")
        btn_home.setIcon(_svg_icon("home", "#FFFFFF", 14)); btn_home.setIconSize(QSize(14, 14))
        btn_field = QPushButton(" FIELD (192.168.4.x)"); btn_field.setObjectName("success")
        btn_field.setIcon(_svg_icon("navigation", "#6EE7B7", 14)); btn_field.setIconSize(QSize(14, 14))
        btn_lora  = QPushButton(" Use 2-ESP32 LoRa (192.168.4.1)"); btn_lora.setObjectName("success")
        btn_lora.setIcon(_svg_icon("cpu", "#6EE7B7", 14)); btn_lora.setIconSize(QSize(14, 14))
        self._btn_lora_preset = btn_lora
        btn_scan  = QPushButton(" Auto-Scan Network"); btn_scan.setObjectName("warn")
        btn_scan.setIcon(_svg_icon("search", "#FCD34D", 14)); btn_scan.setIconSize(QSize(14, 14))
        self._scan_btn = btn_scan   # keep ref so the worker can re-enable it
        nprow.addWidget(btn_home); nprow.addWidget(btn_field); nprow.addWidget(btn_lora); nprow.addWidget(btn_scan); nprow.addStretch()
        npl.addLayout(nprow)
        lo.addWidget(npc)

        # ── Runtime Radio Link Switcher (LoRa <-> ESP-NOW) ───────────────────
        rlc, rll = card("Radio Link  (Shore Remote \u2194 Boat ESP32)")
        cur_lnk = getattr(self, "_active_radio_link", "Unknown")
        self._settings_link_lbl = QLabel(f"Active Link: {cur_lnk}")
        self._settings_link_lbl.setStyleSheet(f"color:{ACCENT2};font-size:12px;font-weight:700;")
        rll.addWidget(self._settings_link_lbl)
        rll.addWidget(small_label(
            "Switch between E220 LoRa and built-in 2.4 GHz ESP-NOW at runtime without reflashing.\n"
            "\"Switch Both\" updates Boat first, then Shore Remote. Use \"Remote Only\" if out of sync.", DIM))
        rlrow1 = QHBoxLayout()
        b_rl_lora = QPushButton("Switch Both \u2192 LoRa"); b_rl_lora.setObjectName("primary")
        b_rl_esp  = QPushButton("Switch Both \u2192 ESP-NOW"); b_rl_esp.setObjectName("success")
        b_rl_loc_lora = QPushButton("Remote Only \u2192 LoRa")
        b_rl_loc_esp  = QPushButton("Remote Only \u2192 ESP-NOW")
        b_rl_lora.clicked.connect(lambda: self._switch_radio_link("lora", False))
        b_rl_esp.clicked.connect(lambda: self._switch_radio_link("espnow", False))
        b_rl_loc_lora.clicked.connect(lambda: self._switch_radio_link("lora", True))
        b_rl_loc_esp.clicked.connect(lambda: self._switch_radio_link("espnow", True))
        rlrow1.addWidget(b_rl_lora); rlrow1.addWidget(b_rl_esp)
        rlrow1.addWidget(b_rl_loc_lora); rlrow1.addWidget(b_rl_loc_esp); rlrow1.addStretch()
        rll.addLayout(rlrow1)
        lo.addWidget(rlc)

        # ── Board IP fields ──────────────────────────────────────────────────
        ic, il = card("Board IP Addresses")
        il.setSpacing(8)          # breathing room between rows
        self._ip_fields: dict = {}
        for lbl, key in [
            ("Motor Controller  (tank drive)",    "motor_url"),
            ("Net Winch  (servo control)",        "net_url"),
            ("GPS + Compass  (navigation)",       "gps_url"),
            ("Camera Control  (JPEG capture)",    "camera_url"),
            ("WiFi Access Point  (AP mast)",      "ap_url"),
        ]:
            r = QHBoxLayout(); r.setSpacing(14)
            row_label = QLabel(lbl)
            row_label.setStyleSheet(f"color:{TEXT};font-size:12px;")
            row_label.setFixedWidth(230)
            row_label.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
            f = QLineEdit(str(self.cfg.get(key, "")))
            f.setPlaceholderText("http://192.168.x.y")
            f.setMinimumHeight(36)   # was 24 — now tall enough to read comfortably
            self._ip_fields[key] = f
            r.addWidget(row_label)
            r.addWidget(f, 1)
            il.addLayout(r)
        bp = QPushButton("Ping All"); bp.setMinimumHeight(34); bp.clicked.connect(self.ping_all); il.addWidget(bp)
        lo.addWidget(ic)


        # Wire profile buttons AFTER _ip_fields is populated
        def _fill_home():
            defaults = {"motor_url": "http://192.168.1.101", "net_url": "http://192.168.1.102",
                        "gps_url": "http://192.168.1.103", "camera_url": "http://192.168.1.104",
                        "ap_url": "http://192.168.1.106"}
            for k, v in defaults.items():
                if k in self._ip_fields: self._ip_fields[k].setText(v)
            self._log("Profile \u2192 HOME (192.168.1.x)  — click Save & Apply to confirm.", WARN)
        def _fill_field():
            defaults = {"motor_url": "http://192.168.4.101", "net_url": "http://192.168.4.102",
                        "gps_url": "http://192.168.4.103", "camera_url": "http://192.168.4.104",
                        "ap_url": "http://192.168.4.1"}
            for k, v in defaults.items():
                if k in self._ip_fields: self._ip_fields[k].setText(v)
            self._log("Profile \u2192 FIELD (192.168.4.x)  — click Save & Apply to confirm.", SUCCESS)
        def _fill_lora():
            defaults = {"motor_url": "http://192.168.4.1", "gps_url": "http://192.168.4.1",
                        "ap_url": "http://192.168.4.1", "net_url": "", "camera_url": ""}
            for k, v in defaults.items():
                if k in self._ip_fields: self._ip_fields[k].setText(v)
            self._log("Profile \u2192 2-ESP32 LoRa (192.168.4.1)  — click Save & Apply to confirm.", SUCCESS)
        btn_home.clicked.connect(_fill_home)
        btn_field.clicked.connect(_fill_field)
        btn_lora.clicked.connect(_fill_lora)
        btn_scan.clicked.connect(self._auto_scan_network)

        # Camera
        cc, cl = card("Camera")
        cr = QHBoxLayout(); cr.setSpacing(12)
        cam_label = QLabel("Snapshot interval")
        cam_label.setStyleSheet(f"color:{DIM};font-size:11px;")
        cam_label.setFixedWidth(130)
        self.cam_interval = QDoubleSpinBox(); self.cam_interval.setRange(0.5,10.0); self.cam_interval.setValue(float(self.cfg["camera_interval_s"])); self.cam_interval.setSuffix(" s"); self.cam_interval.setSingleStep(0.5)
        self.cam_interval.setMinimumWidth(90)
        cr.addWidget(cam_label); cr.addWidget(self.cam_interval); cr.addStretch(); cl.addLayout(cr)
        lo.addWidget(cc)

        # Keyboard
        kc, kl = card("Keyboard RC")
        self.kb_enabled = QCheckBox("Enable keyboard drive (WASD / Arrow keys)")
        self.kb_enabled.setChecked(bool(self.cfg.get("keyboard_enabled", True))); kl.addWidget(self.kb_enabled)

        def _motor_speed_row(label, hidden_slider, color):
            row = QHBoxLayout(); row.setSpacing(12)
            row_label = QLabel(label)
            row_label.setStyleSheet(f"color:{DIM};font-size:11px;")
            row_label.setFixedWidth(130)
            slider = QSlider(Qt.Horizontal)
            slider.setRange(10, 90)
            slider.setValue(hidden_slider.value())
            value = QLabel(f"{slider.value()}%")
            value.setStyleSheet(f"color:{color};font-weight:700;min-width:42px;")
            slider.valueChanged.connect(lambda v, s=hidden_slider, out=value: (out.setText(f"{v}%"), s.setValue(v)))
            row.addWidget(row_label)
            row.addWidget(slider, 1)
            row.addWidget(value)
            return row, slider

        left_speed_row, self.manual_speed_left_slider = _motor_speed_row(
            "Left motor speed", self.speed_slider_left, ACCENT)
        right_speed_row, self.manual_speed_right_slider = _motor_speed_row(
            "Right motor speed", self.speed_slider_right, ACCENT2)
        kl.addLayout(left_speed_row)
        kl.addLayout(right_speed_row)

        kl.addWidget(small_label(
            "W/↑=Forward  S/↓=Backward  A/←=Left  D/→=Right\n"
            "Diagonal combos work (e.g. W+A = forward-left)\n"
            "Disabled automatically during REPLAY mode."
        )); lo.addWidget(kc)

        # Install notes
        nc, nl = card("Install Notes")
        nl.addWidget(small_label("Required Python packages:", TEXT))
        nl.addWidget(small_label("  pip install PyQt5 folium PyQtWebEngine requests"))
        nl.addWidget(small_label(""))
        nl.addWidget(small_label("Arduino IDE libraries:", TEXT))
        nl.addWidget(small_label("  ESP32 board pack, ESP8266 board pack, TinyGPSPlus, ESP32Servo"))
        nl.addWidget(small_label(""))
        nl.addWidget(small_label("Each .ino → update WIFI_SSID / WIFI_PASSWORD → upload → copy IP to Settings here"))
        # ── Wrap all cards in a scroll area ──────────────────────────────────
        scroll_body = QWidget()
        body_lo = QVBoxLayout(scroll_body)
        body_lo.setContentsMargins(0, 0, 8, 0)
        body_lo.setSpacing(14)

        # Move all the cards into body_lo (remove from lo, add to body_lo)
        for w in [npc, ic, cc, kc, nc]:
            lo.removeWidget(w)
            body_lo.addWidget(w)
        body_lo.addStretch()

        scroll = QScrollArea()
        scroll.setWidget(scroll_body)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setStyleSheet(
            f"QScrollArea {{ background: transparent; border: none; }}"
            f"QScrollBar:vertical {{ background:{CARD}; width:5px; border-radius:3px; }}"
            f"QScrollBar::handle:vertical {{ background:{BORDER}; border-radius:3px; min-height:20px; }}"
            f"QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}"
        )
        lo.addWidget(scroll, 1)
        return page

    # ── Live Command AI page ──────────────────────────────────────────────────
    def _page_live_ai(self):
        page = QWidget(); lo = QVBoxLayout(page)
        lo.setContentsMargins(22, 18, 22, 14); lo.setSpacing(12)

        # ── Title bar ────────────────────────────────────────────────────────
        top = QHBoxLayout()
        tb  = QVBoxLayout()
        tb.addWidget(section_label("Live Command AI"))
        tb.addWidget(small_label(
            "Compass-stabilised manual drive — locks your heading and fights wind drift automatically."
        ))
        top.addLayout(tb); top.addStretch()
        lo.addLayout(top)

        # ── Status metrics row ───────────────────────────────────────────────
        mrow = QHBoxLayout(); mrow.setSpacing(10)

        self._ai_status_card   = MetricCard("AI STATUS",  "INACTIVE", "heading-lock off")
        self._ai_status_card._accent_color = DIM

        self._ai_locked_card   = MetricCard("LOCKED HDG", "---°",     "target heading")
        self._ai_locked_card._accent_color = ACCENT

        self._ai_live_card     = MetricCard("LIVE HDG",   "---°",     "compass now")
        self._ai_live_card._accent_color = SUCCESS

        self._ai_error_card    = MetricCard("DRIFT ERR",  "---°",     "angle off course")
        self._ai_error_card._accent_color = WARN

        self._ai_corr_card     = MetricCard("CORRECTION", "L=-- R=--", "motor adjustment")
        self._ai_corr_card._accent_color = ACCENT2

        for m in [self._ai_status_card, self._ai_locked_card, self._ai_live_card,
                  self._ai_error_card, self._ai_corr_card]:
            mrow.addWidget(m)
        lo.addLayout(mrow)

        # ── Main content ─────────────────────────────────────────────────────
        cols = QHBoxLayout(); cols.setSpacing(14)

        # Left column — controls
        left = QVBoxLayout(); left.setSpacing(10)

        # Enable / disable card
        ec, el = card("Heading-Lock Control")
        self._ai_enable_cb = QCheckBox("Enable compass heading-lock (AI wind correction)")
        self._ai_enable_cb.setChecked(False)
        self._ai_enable_cb.stateChanged.connect(self._on_ai_toggle)
        el.addWidget(self._ai_enable_cb)

        el.addWidget(small_label(
            "When enabled, pressing W/↑ (forward) automatically captures your current compass\n"
            "heading as the target. The AI then continuously adjusts left/right motor power\n"
            "to hold that heading against wind. Releasing W/↑ releases the lock.\n\n"
            "A/D (turn) temporarily overrides the lock and re-captures heading on release.", DIM
        ))
        left.addWidget(ec)

        # Gain tuning card
        gc, gl = card("PI Gain Tuning")
        gl.addWidget(small_label("Kp — Proportional gain  (how aggressively to correct per degree of drift)", DIM))
        kp_row = QHBoxLayout(); kp_row.setSpacing(10)
        self._ai_kp_slider = QSlider(Qt.Horizontal)
        self._ai_kp_slider.setRange(1, 50)           # 0.1 – 5.0 mapped ÷10
        self._ai_kp_slider.setValue(int(self._ai_Kp * 10))
        self._ai_kp_lbl = QLabel(f"Kp = {self._ai_Kp:.1f}")
        self._ai_kp_lbl.setStyleSheet(f"color:{ACCENT};font-weight:700;min-width:60px;")
        self._ai_kp_slider.valueChanged.connect(lambda v: (
            setattr(self, '_ai_Kp', v / 10.0),
            self._ai_kp_lbl.setText(f"Kp = {v/10.0:.1f}")
        ))
        kp_row.addWidget(self._ai_kp_slider, 1); kp_row.addWidget(self._ai_kp_lbl)
        gl.addLayout(kp_row)

        gl.addWidget(small_label("Ki — Integral gain  (builds up to cancel persistent drift — keep small)", DIM))
        ki_row = QHBoxLayout(); ki_row.setSpacing(10)
        self._ai_ki_slider = QSlider(Qt.Horizontal)
        self._ai_ki_slider.setRange(0, 30)            # 0.000 – 0.030 mapped ÷1000
        self._ai_ki_slider.setValue(int(self._ai_Ki * 1000))
        self._ai_ki_lbl = QLabel(f"Ki = {self._ai_Ki:.3f}")
        self._ai_ki_lbl.setStyleSheet(f"color:{ACCENT2};font-weight:700;min-width:60px;")
        self._ai_ki_slider.valueChanged.connect(lambda v: (
            setattr(self, '_ai_Ki', v / 1000.0),
            self._ai_ki_lbl.setText(f"Ki = {v/1000.0:.3f}")
        ))
        ki_row.addWidget(self._ai_ki_slider, 1); ki_row.addWidget(self._ai_ki_lbl)
        gl.addLayout(ki_row)

        gl.addWidget(small_label(
            "Tip: Start with Kp=1.2 Ki=0.008.  Increase Kp if drift correction is too slow.\n"
            "Increase Ki only if there is a steady constant push in one direction.", DIM
        ))
        left.addWidget(gc)

        # Compass health & calibration card
        hc, hl = card("Compass / Sensor Calibration")
        self._ai_compass_health = small_label("⏳  Waiting for GPS/compass data…", DIM)
        self._ai_compass_health.setStyleSheet(f"color:{DIM};font-size:12px;font-weight:600;")
        hl.addWidget(self._ai_compass_health)
        hl.addWidget(small_label(
            "QMC5883L magnetometer (I2C 0x0D on HGLRC M100 PRO). Steps to calibrate:\n"
            "1) Start 360° Spin Cal → spin boat flat 2 turns → Finish 360° Cal.\n"
            "2) Turn boat right 90°: if heading decreases instead of increasing, click Flip CW/CCW.\n"
            "3) Point boat front North (0°) or phone-compass bearing and click Set Boat Front.", DIM
        ))

        self._cal_spinning = False
        self._cal_status_lbl = small_label("Calibration status: ready", DIM)
        hl.addWidget(self._cal_status_lbl)

        cal_row1 = QHBoxLayout(); cal_row1.setSpacing(6)
        self._btn_cal_spin = QPushButton("🧭  Start 360° Spin Cal")
        self._btn_cal_spin.setObjectName("primary")
        btn_flip_cw = QPushButton("🔄  Flip CW/CCW")
        btn_reset_cal = QPushButton("↺  Reset")
        btn_reset_cal.setObjectName("warn")
        cal_row1.addWidget(self._btn_cal_spin, 2)
        cal_row1.addWidget(btn_flip_cw, 1)
        cal_row1.addWidget(btn_reset_cal)
        hl.addLayout(cal_row1)

        cal_row2 = QHBoxLayout(); cal_row2.setSpacing(6)
        cal_row2.addWidget(small_label("Front points at:", DIM))
        self._cal_target_spin = QDoubleSpinBox()
        self._cal_target_spin.setRange(0.0, 359.9)
        self._cal_target_spin.setValue(0.0)
        self._cal_target_spin.setDecimals(1)
        self._cal_target_spin.setSuffix(" °")
        self._cal_target_spin.setFixedWidth(90)
        btn_align_bow = QPushButton("🎯  Set Boat Front")
        btn_align_bow.setObjectName("success")
        cal_row2.addWidget(self._cal_target_spin)
        cal_row2.addWidget(btn_align_bow, 1)
        hl.addLayout(cal_row2)

        def _run_cal_request(params, on_done):
            base = self._url("gps_url")
            def _bg():
                try:
                    data = http_json(base, "/compass/calibrate", params, timeout=3.0)
                    self.signals.ui_task.emit(lambda d=data: on_done(True, d))
                except Exception as exc:
                    self.signals.ui_task.emit(lambda e=str(exc): on_done(False, e))
            threading.Thread(target=_bg, daemon=True).start()

        def _set_spin_btn(spinning: bool):
            self._cal_spinning = spinning
            self._btn_cal_spin.setText("✓  Finish 360° Spin Cal" if spinning else "🧭  Start 360° Spin Cal")
            self._btn_cal_spin.setObjectName("success" if spinning else "primary")
            self._btn_cal_spin.style().unpolish(self._btn_cal_spin)
            self._btn_cal_spin.style().polish(self._btn_cal_spin)

        def _is_cal_ok(res):
            return isinstance(res, dict) and (res.get("status") == "ok" or (res.get("ok") is True and res.get("status") != "error"))

        def _toggle_spin_cal():
            if not self._cal_spinning:
                self._btn_cal_spin.setEnabled(False)
                def _started(ok, res):
                    self._btn_cal_spin.setEnabled(True)
                    if ok and _is_cal_ok(res):
                        _set_spin_btn(True)
                        self._cal_status_lbl.setText("Rotate the boat slowly 360° (2 turns), then click Finish.")
                        self._cal_status_lbl.setStyleSheet(f"color:{WARN};font-size:11px;font-weight:600;")
                        self._log("🧭  360° compass calibration started — spin boat slowly.", WARN)
                    else:
                        self._cal_status_lbl.setText(f"Start failed: {res}")
                        self._cal_status_lbl.setStyleSheet(f"color:{DANGER};font-size:11px;")
                _run_cal_request({"cmd": "start"}, _started)
            else:
                self._btn_cal_spin.setEnabled(False)
                def _stopped(ok, res):
                    self._btn_cal_spin.setEnabled(True)
                    _set_spin_btn(False)
                    if ok and _is_cal_ok(res):
                        c = res.get("calibration", {})
                        msg = f"360° cal saved (samples={res.get('samples')}, off={c.get('offset_x')}/{c.get('offset_y')})"
                        self._cal_status_lbl.setText(msg)
                        self._cal_status_lbl.setStyleSheet(f"color:{SUCCESS};font-size:11px;font-weight:600;")
                        self._log(f"✓  {msg}", SUCCESS)
                    else:
                        err = res.get("message", res) if isinstance(res, dict) else res
                        self._cal_status_lbl.setText(f"Cal error: {err}")
                        self._cal_status_lbl.setStyleSheet(f"color:{DANGER};font-size:11px;")
                        self._log(f"Compass cal failed: {err}", DANGER)
                _run_cal_request({"cmd": "stop"}, _stopped)

        def _flip_cw():
            def _done(ok, res):
                if ok and _is_cal_ok(res):
                    inv = res.get("invert")
                    hdg = res.get("new_heading_deg")
                    hdg_str = f" → {hdg}°" if hdg is not None else ""
                    msg = f"Direction flipped (invert={inv}){hdg_str}"
                    self._cal_status_lbl.setText(msg)
                    self._cal_status_lbl.setStyleSheet(f"color:{SUCCESS};font-size:11px;font-weight:600;")
                    self._log(f"🔄  {msg}", SUCCESS)
                else:
                    err = res.get("message", res) if isinstance(res, dict) else res
                    self._cal_status_lbl.setText(f"Flip failed: {err}")
                    self._cal_status_lbl.setStyleSheet(f"color:{DANGER};font-size:11px;")
            _run_cal_request({"cmd": "invert"}, _done)

        def _align_front():
            tgt = self._cal_target_spin.value()
            def _done(ok, res):
                if ok and _is_cal_ok(res):
                    off = res.get("heading_offset")
                    hdg = res.get("new_heading_deg")
                    details = []
                    if off is not None:
                        details.append(f"offset={off}°")
                    if hdg is not None:
                        details.append(f"now {hdg}°")
                    detail_str = f" ({', '.join(details)})" if details else ""
                    msg = f"Front aligned to {tgt:.1f}°{detail_str}"
                    self._cal_status_lbl.setText(msg)
                    self._cal_status_lbl.setStyleSheet(f"color:{SUCCESS};font-size:11px;font-weight:600;")
                    self._log(f"🎯  {msg}", SUCCESS)
                else:
                    err = res.get("message", res) if isinstance(res, dict) else res
                    self._cal_status_lbl.setText(f"Align failed: {err}")
                    self._cal_status_lbl.setStyleSheet(f"color:{DANGER};font-size:11px;")
                    self._log(f"Align front failed: {err}", DANGER)
            _run_cal_request({"cmd": "align", "target": tgt}, _done)

        def _reset_cal():
            def _done(ok, res):
                _set_spin_btn(False)
                if ok and _is_cal_ok(res):
                    self._cal_status_lbl.setText("Calibration reset to defaults.")
                    self._cal_status_lbl.setStyleSheet(f"color:{WARN};font-size:11px;")
                    self._log("↺  Compass calibration reset.", WARN)
                else:
                    err = res.get("message", res) if isinstance(res, dict) else res
                    self._cal_status_lbl.setText(f"Reset failed: {err}")
            _run_cal_request({"cmd": "reset"}, _done)

        self._btn_cal_spin.clicked.connect(_toggle_spin_cal)
        btn_flip_cw.clicked.connect(_flip_cw)
        btn_align_bow.clicked.connect(_align_front)
        btn_reset_cal.clicked.connect(_reset_cal)

        left.addWidget(hc)
        left.addStretch()
        cols.addLayout(left, 3)

        # Right column — drive pad + quick reference
        right = QVBoxLayout(); right.setSpacing(10)

        dc, dl = card("Manual Drive (WASD / Arrow keys)")
        dl.addWidget(small_label(
            "Same keyboard bindings as Live Command — but output is AI-corrected when enabled.\n"
            "Keep this tab focused while driving.", DIM
        ))

        # D-pad button grid
        grid = QGridLayout(); grid.setSpacing(6)
        b_fwd  = QPushButton("▲  Forward (W)");  b_fwd.setObjectName("primary")
        b_back = QPushButton("▼  Reverse (S)");  b_back.setObjectName("warn")
        b_left = QPushButton("◄  Left (A)");     b_left.setObjectName("success")
        b_rgt  = QPushButton("►  Right (D)");    b_rgt.setObjectName("success")
        b_stop = QPushButton("■  STOP");         b_stop.setObjectName("danger")
        for b in [b_fwd, b_back, b_left, b_rgt, b_stop]:
            b.setMinimumHeight(38)

        sl = self.speed_slider_left
        sr = self.speed_slider_right

        def _ai_fwd_press():
            self._ai_drive_direction("fwd")
            self._begin_drive(1, 1)
        def _ai_back_press():
            self._ai_drive_direction("back")
            self._begin_drive(-1, -1)
        def _ai_left_press():
            self._ai_drive_direction("left")
            self._begin_drive(0, 1)
        def _ai_rgt_press():
            self._ai_drive_direction("right")
            self._begin_drive(1, 0)
        def _ai_turn_release():
            self.stop_drive()
            if self._ai_enabled:
                self._ai_locked_heading = self.last_heading
                self._ai_integral = 0.0
        def _ai_stop():
            self._ai_locked_heading = None
            self._ai_integral = 0.0
            self.stop_drive()

        b_fwd.pressed.connect(_ai_fwd_press);  b_fwd.released.connect(_ai_stop)
        b_back.pressed.connect(_ai_back_press); b_back.released.connect(_ai_stop)
        b_left.pressed.connect(_ai_left_press); b_left.released.connect(_ai_turn_release)
        b_rgt.pressed.connect(_ai_rgt_press); b_rgt.released.connect(_ai_turn_release)
        b_stop.clicked.connect(_ai_stop)

        grid.addWidget(b_fwd,  0, 1)
        grid.addWidget(b_left, 1, 0)
        grid.addWidget(b_stop, 1, 1)
        grid.addWidget(b_rgt,  1, 2)
        grid.addWidget(b_back, 2, 1)
        dl.addLayout(grid)

        # Speed readout
        self._ai_speed_lbl = small_label(
            f"Left speed: {sl.value()}%   Right speed: {sr.value()}%   "
            f"(adjust with Q/Z and E/C)", DIM
        )
        dl.addWidget(self._ai_speed_lbl)
        right.addWidget(dc)

        # Quick reference card
        qc, ql = card("Quick Reference")
        ql.addWidget(small_label(
            "W / ↑       Forward  —  locks heading on press, holds it while held\n"
            "S / ↓       Reverse  —  same heading-lock applies in reverse\n"
            "A / ←       Turn left  (unlocks heading)\n"
            "D / →       Turn right (unlocks heading)\n"
            "Q / Z       Left motor speed  ▲ / ▼  (+5%)\n"
            "E / C       Right motor speed ▲ / ▼  (+5%)\n\n"
            "When drift error grows, correction is added to the upwind motor\n"
            "and subtracted from the downwind motor automatically.", DIM
        ))
        right.addWidget(qc)

        # ── Autonomous Modes card ─────────────────────────────────────────
        ac, al = card("⚓  Autonomous Modes")

        # ── Virtual Anchor section ─────────────────────────────────────────
        al.addWidget(small_label("VIRTUAL ANCHOR  (Station Keeping)", ACCENT))
        al.addWidget(small_label(
            "Captures your current GPS position and holds the boat there\n"
            "automatically — no coordinates needed. Just press Drop Anchor.", DIM
        ))

        # Radius row
        rad_row = QHBoxLayout(); rad_row.setSpacing(8)
        rad_row.addWidget(small_label("Dead-zone radius:", DIM))
        self._loiter_radius_spin = QDoubleSpinBox()
        self._loiter_radius_spin.setRange(1.0, 20.0)
        self._loiter_radius_spin.setValue(2.0)
        self._loiter_radius_spin.setSingleStep(0.5)
        self._loiter_radius_spin.setDecimals(1)
        self._loiter_radius_spin.setSuffix(" m")
        self._loiter_radius_spin.setFixedWidth(90)
        self._loiter_radius_spin.setStyleSheet(
            f"background:{CARD};color:{TEXT};border:1px solid {BORDER};"
            f"border-radius:4px;padding:2px 6px;"
        )
        rad_row.addWidget(self._loiter_radius_spin)
        rad_row.addStretch()
        al.addLayout(rad_row)

        # Anchor coordinate readout (shown after anchor is dropped)
        self._loiter_coord_lbl = QLabel("📍  Anchor point: not set")
        self._loiter_coord_lbl.setStyleSheet(
            f"color:{DIM};font-size:11px;font-family:monospace;padding:2px 0;"
        )
        al.addWidget(self._loiter_coord_lbl)

        # Live drift readout
        self._loiter_drift_lbl = small_label("⚓  Anchor: INACTIVE", DIM)
        self._loiter_drift_lbl.setStyleSheet(
            f"color:{DIM};font-size:12px;font-weight:700;padding:2px 0;"
        )
        al.addWidget(self._loiter_drift_lbl)

        # Big Drop Anchor button + Release side by side
        anch_row = QHBoxLayout(); anch_row.setSpacing(8)
        self._btn_anchor = QPushButton("⚓  Drop Anchor Here")
        self._btn_anchor.setObjectName("primary")
        self._btn_anchor.setMinimumHeight(42)
        self._btn_anchor.setToolTip(
            "Automatically captures the current GPS position (averages 5 readings)\n"
            "and holds the boat there. No coordinates needed."
        )
        self._btn_release = QPushButton("🔓  Release")
        self._btn_release.setObjectName("warn")
        self._btn_release.setMinimumHeight(42)
        self._btn_release.setFixedWidth(110)

        def _drop_anchor():
            radius    = self._loiter_radius_spin.value()
            motor_url = self._url("motor_url")
            # Disable button and show sampling message while Pi averages 5 readings
            self._btn_anchor.setEnabled(False)
            self._btn_anchor.setText("⏳  Sampling GPS (3 s)…")
            self._loiter_drift_lbl.setText("⏳  Capturing GPS position — hold still…")
            self._loiter_drift_lbl.setStyleSheet(
                f"color:{WARN};font-size:12px;font-weight:700;padding:2px 0;"
            )

            def _do():
                try:
                    import requests as _req
                    url  = motor_url.rstrip("/") + f"/loiter?radius={radius}"
                    resp = _req.get(url, timeout=10)   # 10s to allow 5×0.6s sampling
                    d    = resp.json()
                    if d.get("status") == "ok" or d.get("ok") is True:
                        lat     = d.get("anchor_lat", d.get("lat", 0))
                        lon     = d.get("anchor_lon", d.get("lon", 0))
                        samples = d.get("samples", "?")
                        def _ok_ui():
                            self._loiter_coord_lbl.setText(
                                f"📍  {lat:.7f}°,  {lon:.7f}°  (avg {samples} readings)"
                            )
                            self._loiter_coord_lbl.setStyleSheet(
                                f"color:{SUCCESS};font-size:11px;font-family:monospace;padding:2px 0;"
                            )
                        self.signals.ui_task.emit(_ok_ui)
                        self._log(
                            f"⚓  Anchor dropped at {lat:.7f}, {lon:.7f}  "
                            f"radius={radius} m  ({samples} GPS samples averaged)", SUCCESS
                        )
                    else:
                        err = d.get("error", str(d))
                        self._log(f"⚓  Anchor failed: {err}", DANGER)
                        def _err_ui():
                            self._loiter_drift_lbl.setText(f"✗  {err}")
                            self._loiter_drift_lbl.setStyleSheet(
                                f"color:{DANGER};font-size:12px;font-weight:700;padding:2px 0;"
                            )
                        self.signals.ui_task.emit(_err_ui)
                except Exception as exc:
                    self._log(f"Anchor error: {exc}", DANGER)
                finally:
                    # Re-enable button safely on GUI thread
                    def _done_ui():
                        self._btn_anchor.setEnabled(True)
                        self._btn_anchor.setText("⚓  Drop Anchor Here")
                    self.signals.ui_task.emit(_done_ui)

            threading.Thread(target=_do, daemon=True).start()

        def _release_anchor():
            def _do():
                try:
                    import requests as _req
                    _req.get(self._url("motor_url").rstrip("/") + "/loiter/cancel", timeout=3)
                    self._log("🔓  Virtual Anchor released.", WARN)
                    def _rel_ui():
                        self._loiter_coord_lbl.setText("📍  Anchor point: released")
                        self._loiter_coord_lbl.setStyleSheet(
                            f"color:{DIM};font-size:11px;font-family:monospace;padding:2px 0;"
                        )
                    self.signals.ui_task.emit(_rel_ui)
                except Exception as exc:
                    self._log(f"Release error: {exc}", DANGER)
            threading.Thread(target=_do, daemon=True).start()

        self._btn_anchor.clicked.connect(_drop_anchor)
        self._btn_release.clicked.connect(_release_anchor)
        anch_row.addWidget(self._btn_anchor, 1)
        anch_row.addWidget(self._btn_release)
        al.addLayout(anch_row)

        # Divider
        div = QFrame(); div.setFrameShape(QFrame.HLine)
        div.setStyleSheet(f"color:{BORDER};margin:6px 0;")
        al.addWidget(div)

        # ── Grid Patrol section ────────────────────────────────────────────
        al.addWidget(small_label("GRID PATROL  (Lawnmower Pattern)", ACCENT))
        al.addWidget(small_label(
            "Automatically sweeps a boustrophedon grid. Paste 4 GPS corner\n"
            "coordinates, choose row spacing, then press Start Patrol.", DIM
        ))

        # Row spacing spinner
        sp_row = QHBoxLayout(); sp_row.setSpacing(8)
        sp_row.addWidget(small_label("Row spacing (m):", DIM))
        self._patrol_spacing_spin = QDoubleSpinBox()
        self._patrol_spacing_spin.setRange(3.0, 50.0)
        self._patrol_spacing_spin.setValue(8.0)
        self._patrol_spacing_spin.setSingleStep(1.0)
        self._patrol_spacing_spin.setDecimals(1)
        self._patrol_spacing_spin.setFixedWidth(80)
        self._patrol_spacing_spin.setStyleSheet(
            f"background:{CARD};color:{TEXT};border:1px solid {BORDER};border-radius:4px;padding:2px 6px;"
        )
        sp_row.addWidget(self._patrol_spacing_spin)
        self._patrol_loop_ai_cb = QCheckBox("Loop")
        self._patrol_rth_ai_cb = QCheckBox("Auto-RTH")
        self._patrol_rth_ai_cb.setChecked(True)
        sp_row.addWidget(self._patrol_loop_ai_cb)
        sp_row.addWidget(self._patrol_rth_ai_cb)
        sp_row.addStretch()
        al.addLayout(sp_row)

        # Corner input text box
        al.addWidget(small_label("Paste 4 corners as JSON (or click map corners):", DIM))
        self._patrol_corners_edit = QTextEdit()
        self._patrol_corners_edit.setFixedHeight(70)
        self._patrol_corners_edit.setPlaceholderText(
            '[{"lat":12.345,"lon":77.123},{"lat":12.346,"lon":77.123},'
            '\n {"lat":12.346,"lon":77.124},{"lat":12.345,"lon":77.124}]'
        )
        self._patrol_corners_edit.setStyleSheet(
            f"background:{CARD};color:{TEXT};border:1px solid {BORDER};"
            f"border-radius:4px;font-size:11px;font-family:monospace;padding:4px;"
        )
        al.addWidget(self._patrol_corners_edit)

        # Patrol progress readout
        self._patrol_progress_lbl = small_label("🗺  Patrol: INACTIVE", DIM)
        self._patrol_progress_lbl.setStyleSheet(
            f"color:{DIM};font-size:12px;font-weight:700;padding:2px 0;"
        )
        al.addWidget(self._patrol_progress_lbl)

        self._patrol_bar = QProgressBar()
        self._patrol_bar.setRange(0, 100)
        self._patrol_bar.setValue(0)
        self._patrol_bar.setFixedHeight(12)
        self._patrol_bar.setTextVisible(False)
        self._patrol_bar.setStyleSheet(
            f"QProgressBar{{background:{CARD};border:1px solid {BORDER};"
            f"border-radius:4px;}}"
            f"QProgressBar::chunk{{background:{ACCENT};border-radius:3px;}}"
        )
        al.addWidget(self._patrol_bar)

        # Start / Cancel patrol buttons
        pat_row = QHBoxLayout(); pat_row.setSpacing(8)
        self._btn_patrol_start  = QPushButton("🗺  Start Patrol")
        self._btn_patrol_start.setObjectName("success")
        self._btn_patrol_start.setMinimumHeight(36)
        self._btn_patrol_cancel = QPushButton("✕  Cancel")
        self._btn_patrol_cancel.setObjectName("danger")
        self._btn_patrol_cancel.setMinimumHeight(36)

        def _start_patrol():
            import json as _json
            spacing = self._patrol_spacing_spin.value()
            raw = self._patrol_corners_edit.toPlainText().strip()
            motor_url = self._url("motor_url")

            if not raw:
                self._log("Patrol: Paste at least 2 GPS corners first.", WARN)
                return

            try:
                corners = _json.loads(raw)
            except Exception:
                self._log("Patrol: Invalid JSON in corners box.", DANGER)
                return

            payload = {
                "corners": corners,
                "spacing_m": spacing,
                "loop": bool(self._patrol_loop_ai_cb.isChecked()),
                "rth_after": bool(self._patrol_rth_ai_cb.isChecked()),
                "speed": float(self.auto_speed.value()) if hasattr(self, "auto_speed") else 35.0,
            }

            def _do():
                try:
                    resp = requests.post(
                        motor_url.rstrip("/") + "/patrol",
                        json=payload,
                        timeout=5
                    )
                    d = resp.json()
                    if d.get("status") == "ok":
                        n = d.get("waypoints", "?")
                        self._log(
                            f"🗺  Grid Patrol started — {n} waypoints computed (loop={payload['loop']}, rth={payload['rth_after']}).", SUCCESS
                        )
                    else:
                        self._log(f"Patrol start failed: {d.get('error', d)}", DANGER)
                except Exception as exc:
                    self._log(f"Patrol error: {exc}", DANGER)

            threading.Thread(target=_do, daemon=True).start()

        def _cancel_patrol():
            def _do():
                try:
                    http_get_or_post(self._url("motor_url"), "/patrol/cancel", timeout=3.0)
                    self._log("✕  Grid Patrol cancelled.", WARN)
                    def _ui():
                        self._patrol_progress_lbl.setText("🗺  Patrol: CANCELLED")
                        self._patrol_bar.setValue(0)
                    self.signals.ui_task.emit(_ui)
                except Exception as exc:
                    self._log(f"Cancel patrol error: {exc}", DANGER)
            threading.Thread(target=_do, daemon=True).start()

        self._btn_patrol_start.clicked.connect(_start_patrol)
        self._btn_patrol_cancel.clicked.connect(_cancel_patrol)
        pat_row.addWidget(self._btn_patrol_start, 1)
        pat_row.addWidget(self._btn_patrol_cancel, 1)
        al.addLayout(pat_row)

        right.addWidget(ac)
        right.addStretch()

        # ── Wrap right column in a scroll area so it never overflows ──────
        right_widget = QWidget()
        right_widget.setLayout(right)
        right_widget.setSizePolicy(
            QSizePolicy.Preferred, QSizePolicy.Preferred
        )

        right_scroll = QScrollArea()
        right_scroll.setWidget(right_widget)
        right_scroll.setWidgetResizable(True)
        right_scroll.setFrameShape(QFrame.NoFrame)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        right_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        right_scroll.setStyleSheet(
            f"QScrollArea {{ background: transparent; border: none; }}"
            f"QScrollBar:vertical {{ background:{CARD}; width:5px; border-radius:3px; }}"
            f"QScrollBar::handle:vertical {{ background:{BORDER}; border-radius:3px; min-height:20px; }}"
            f"QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}"
        )

        cols.addWidget(right_scroll, 2)

        lo.addLayout(cols, 1)

        # Log (shared)
        lo.addWidget(small_label(
            "Log output appears in the Live Command tab log box.", DIM
        ))
        return page

    # ─────────────────────────────────────────────────────────────────────────
    #  Signal binding

    # ─────────────────────────────────────────────────────────────────────────
    def _bind_signals(self):
        self.signals.log.connect(self._add_log)
        self.signals.board_status.connect(self._update_board_status)
        self.signals.gps_update.connect(self._on_gps_update)
        self.signals.path_status.connect(self._on_path_status)
        self.signals.path_loaded.connect(self._on_path_loaded)
        self.signals.mode_changed.connect(self._on_mode_changed)
        self.signals.scan_found.connect(self._on_scan_found)
        self.signals.scan_done.connect(self._on_scan_done)
        self.signals.request_set_mode.connect(self._set_mode)
        self.signals.home_updated.connect(self._on_home_updated)
        self.signals.ui_task.connect(lambda fn: fn())

    # ─────────────────────────────────────────────────────────────────────────
    #  Keyboard
    # ─────────────────────────────────────────────────────────────────────────
    def eventFilter(self, obj, event):
        from PyQt5.QtCore import QEvent
        if event.type() == QEvent.KeyPress and not event.isAutoRepeat():
            k = event.key()
            if k == Qt.Key_F11:
                self._toggle_fullscreen()
                return True
            if k == Qt.Key_Escape and self.isFullScreen():
                self._toggle_fullscreen()
                return True

            focus_w = QApplication.focusWidget()
            for w_chk in (focus_w, obj):
                if isinstance(w_chk, (QLineEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox)):
                    if not getattr(w_chk, "isReadOnly", lambda: False)():
                        return super().eventFilter(obj, event)
            
            # Prevent triggering multiple times as the event bubbles up the UI tree
            if k not in self._keys_held:
                # Q / Z  →  left motor speed  up / down  (step 5, clamped 10–90)
                if k == Qt.Key_Q:
                    new_l = min(90, self.speed_slider_left.value() + 5)
                    self.speed_slider_left.setValue(new_l)
                    self.manual_speed_left_slider.setValue(new_l)
                    self.cfg["manual_speed_left"] = new_l
                    self.sidebar.kb_hint.setText(
                        f"L:{new_l}  R:{self.speed_slider_right.value()}  |  WASD/↑↓←→ drive  |  Q↑Z↓ E↑C↓"
                    )
                elif k == Qt.Key_Z:
                    new_l = max(10, self.speed_slider_left.value() - 5)
                    self.speed_slider_left.setValue(new_l)
                    self.manual_speed_left_slider.setValue(new_l)
                    self.cfg["manual_speed_left"] = new_l
                    self.sidebar.kb_hint.setText(
                        f"L:{new_l}  R:{self.speed_slider_right.value()}  |  WASD/↑↓←→ drive  |  Q↑Z↓ E↑C↓"
                    )
                # E / C  →  right motor speed  up / down  (step 5, clamped 10–90)
                elif k == Qt.Key_E:
                    new_r = min(90, self.speed_slider_right.value() + 5)
                    self.speed_slider_right.setValue(new_r)
                    self.manual_speed_right_slider.setValue(new_r)
                    self.cfg["manual_speed_right"] = new_r
                    self.sidebar.kb_hint.setText(
                        f"L:{self.speed_slider_left.value()}  R:{new_r}  |  WASD/↑↓←→ drive  |  Q↑Z↓ E↑C↓"
                    )
                elif k == Qt.Key_C:
                    new_r = max(10, self.speed_slider_right.value() - 5)
                    self.speed_slider_right.setValue(new_r)
                    self.manual_speed_right_slider.setValue(new_r)
                    self.cfg["manual_speed_right"] = new_r
                    self.sidebar.kb_hint.setText(
                        f"L:{self.speed_slider_left.value()}  R:{new_r}  |  WASD/↑↓←→ drive  |  Q↑Z↓ E↑C↓"
                    )
                if k in (Qt.Key_Q, Qt.Key_Z, Qt.Key_E, Qt.Key_C) and hasattr(self, "_ai_speed_lbl"):
                    self._ai_speed_lbl.setText(
                        f"Left speed: {self.speed_slider_left.value()}%   "
                        f"Right speed: {self.speed_slider_right.value()}%   "
                        f"(adjust with Q/Z and E/C)"
                    )
            
            self._keys_held.add(k)
            
        if event.type() == QEvent.KeyRelease and not event.isAutoRepeat():
            self._keys_held.discard(event.key())
        return super().eventFilter(obj, event)

    def _kb_tick(self):
        if not self.kb_enabled.isChecked() or self.mode in (MODE_REPLAY, MODE_RTH):
            return
        # Route to AI controller when on the Live Command AI page (index 5) and enabled
        if self.stack.currentIndex() == 5 and self._ai_enabled:
            self._kb_tick_ai()
            return

        fwd  = Qt.Key_Up    in self._keys_held or Qt.Key_W in self._keys_held
        back = Qt.Key_Down  in self._keys_held or Qt.Key_S in self._keys_held
        lft  = Qt.Key_Left  in self._keys_held or Qt.Key_A in self._keys_held
        rgt  = Qt.Key_Right in self._keys_held or Qt.Key_D in self._keys_held

        sl = int(self.speed_slider_left.value())
        sr = int(self.speed_slider_right.value())

        if not any([fwd, back, lft, rgt]):
            if self.drive_cmd != (0, 0):
                self.drive_cmd = (0, 0)
                self._last_drive_sent = 0.0
                self._enqueue_cmd(self._http_stop_drive)
            return

        # ── Game-style WASD mixing ─────────────────────────────────────────
        # W/S = throttle axis  (+1 forward, -1 back)
        # A/D = turn axis      (-1 left,    +1 right)
        # Inner motor stops completely while turning (pivot turn)
        TURN_FACTOR = 0.0    # 0 = inner motor stops, 1 = no turn effect

        throttle = (1 if fwd else 0) - (1 if back else 0)  # +1, 0, or -1
        turn     = (1 if rgt else 0) - (1 if lft else 0)   # +1, 0, or -1

        if throttle != 0:
            # Moving forward or backward — blend turn into it
            base_l = throttle * sl
            base_r = throttle * sr
            if turn > 0:          # turn right → stop right motor
                l = base_l
                r = int(base_r * TURN_FACTOR)
            elif turn < 0:        # turn left  → stop left motor
                l = int(base_l * TURN_FACTOR)
                r = base_r
            else:
                l, r = base_l, base_r
        else:
            # No throttle — pivot turn (stop inner motor, push outer motor)
            if turn > 0:          # turn right → left pushes, right stops
                l, r = sl, 0
            elif turn < 0:        # turn left  → right pushes, left stops
                l, r = 0, sr
            else:
                l, r = 0, 0

        now = time.time()
        if (l, r) != self.drive_cmd or (now - self._last_drive_sent) >= 0.4:
            self.drive_cmd = (l, r)
            self._last_drive_sent = now
            self._enqueue_cmd(self._http_send_drive, l, r)

    # ── Live Command AI logic ─────────────────────────────────────────────────

    def _on_ai_toggle(self, state):
        """Called when the AI enable checkbox changes."""
        self._ai_enabled = bool(state)
        self._ai_locked_heading = None
        self._ai_integral = 0.0
        if self._ai_enabled:
            self._ai_status_card.set_value("ACTIVE", "heading-lock on", SUCCESS)
            self._ai_status_card._accent_color = SUCCESS
            self._log("Live Command AI enabled — heading-lock will activate on W/↑.", ACCENT)
        else:
            self._ai_status_card.set_value("INACTIVE", "heading-lock off", DIM)
            self._ai_status_card._accent_color = DIM
            self._ai_locked_card.set_value("---°", "target heading", DIM)
            self._ai_error_card.set_value("---°", "angle off course", DIM)
            self._ai_corr_card.set_value("L=-- R=--", "motor adjustment", DIM)
            self._log("Live Command AI disabled.", DIM)
            self.stop_drive()

    def _ai_drive_direction(self, direction):
        """Called by button presses on the AI page D-pad."""
        if self.mode in (MODE_REPLAY, MODE_RTH):
            return
        if direction in ("fwd", "back"):
            # Lock heading the moment forward/backward is pressed
            if self._ai_enabled and self._ai_locked_heading is None:
                if self.last_heading is not None:
                    self._ai_locked_heading = self.last_heading
                    self._ai_integral = 0.0
                    self._ai_locked_card.set_value(
                        f"{self._ai_locked_heading:.1f}°", "target heading", ACCENT
                    )
        elif direction in ("left", "right"):
            # Turn press — unlock heading so user is in full control
            self._ai_locked_heading = None
            self._ai_integral = 0.0
            self._ai_locked_card.set_value("---°", "turning…", WARN)

    def _kb_tick_ai(self):
        """
        AI heading-lock WASD tick.  Called every 80 ms when on the AI page and enabled.

        Algorithm:
          1. Detect keys held.
          2. On first forward/back press with no lock → capture current compass as target.
          3. On each tick, compute heading error and PI correction.
          4. Apply correction to motor outputs symmetrically around the base speed.
          5. On turn key → temporarily unlock, do a normal tank-spin.
          6. On key release → re-lock to current heading.
        """
        fwd  = Qt.Key_Up    in self._keys_held or Qt.Key_W in self._keys_held
        back = Qt.Key_Down  in self._keys_held or Qt.Key_S in self._keys_held
        lft  = Qt.Key_Left  in self._keys_held or Qt.Key_A in self._keys_held
        rgt  = Qt.Key_Right in self._keys_held or Qt.Key_D in self._keys_held

        sl = int(self.speed_slider_left.value())
        sr = int(self.speed_slider_right.value())

        if not any([fwd, back, lft, rgt]):
            # All keys released — unlock heading, stop
            if self._ai_locked_heading is not None:
                self._ai_locked_heading = None
                self._ai_integral = 0.0
                self._ai_locked_card.set_value("---°", "target heading", DIM)
                self._ai_error_card.set_value("---°", "angle off course", DIM)
                self._ai_corr_card.set_value("L=-- R=--", "motor adjustment", DIM)
            if self.drive_cmd != (0, 0):
                self.drive_cmd = (0, 0)
                self._last_drive_sent = 0.0
                self._enqueue_cmd(self._http_stop_drive)
            return

        throttle = (1 if fwd else 0) - (1 if back else 0)  # +1, 0, or -1
        turn     = (1 if rgt else 0) - (1 if lft else 0)   # +1, 0, or -1

        if turn != 0:
            # ── Turning: unlock heading, pivot turn (inner motor stops) ────
            if self._ai_locked_heading is not None:
                self._ai_locked_heading = None
                self._ai_integral = 0.0
                self._ai_locked_card.set_value("---°", "turning…", WARN)
                self._ai_error_card.set_value("---°", "—", DIM)
                self._ai_corr_card.set_value("L=-- R=--", "—", DIM)
            if turn > 0:
                l, r = sl, 0
            else:
                l, r = 0, sr
        elif throttle != 0:
            # ── Forward / backward with heading-lock ───────────────────────
            last_gps_rx = getattr(self, "_last_gps_rx", 0.0)
            hdg_stale = (self.last_heading is None) or (last_gps_rx > 0.0 and (time.time() - last_gps_rx) > 3.5)
            if hdg_stale:
                # No fresh compass/heading data — reset integral and drive straight
                self._ai_integral = 0.0
                if self._ai_locked_heading is not None:
                    self._ai_error_card.set_value("---°", "heading stale", WARN)
                    self._ai_corr_card.set_value("L=+0 R=+0", "straight fallback", WARN)
                l = throttle * sl
                r = throttle * sr
                now = time.time()
                if (l, r) != self.drive_cmd or (now - self._last_drive_sent) >= 0.4:
                    self.drive_cmd = (l, r)
                    self._last_drive_sent = now
                    self._enqueue_cmd(self._http_send_drive, l, r)
                return

            # Lock heading on first press
            if self._ai_locked_heading is None:
                self._ai_locked_heading = self.last_heading
                self._ai_integral = 0.0
                self._ai_locked_card.set_value(
                    f"{self._ai_locked_heading:.1f}°", "target heading", ACCENT
                )

            # Compute heading error: positive = drifted right (need to correct left)
            err = signed_angle_error(self._ai_locked_heading, self.last_heading)

            # Accumulate integral — clamp to prevent windup
            self._ai_integral = max(-50.0, min(50.0, self._ai_integral + err))

            # PI correction term
            corr = self._ai_Kp * err + self._ai_Ki * self._ai_integral

            # Apply: positive corr means drifted right → boost left, reduce right
            base_speed = int((sl + sr) / 2)
            l = clamp(throttle * sl + corr, -100, 100)
            r = clamp(throttle * sr - corr, -100, 100)

            # Update HUD cards
            err_color = WARN if abs(err) > 5 else SUCCESS
            self._ai_error_card.set_value(f"{err:+.1f}°", "angle off course", err_color)
            dl = int(l) - throttle * sl
            dr = int(r) - throttle * sr
            self._ai_corr_card.set_value(
                f"L{dl:+d} R{dr:+d}", "motor adjustment", ACCENT2
            )
        else:
            l, r = 0, 0

        now = time.time()
        if (l, r) != self.drive_cmd or (now - self._last_drive_sent) >= 0.4:
            self.drive_cmd = (l, r)
            self._last_drive_sent = now
            self._enqueue_cmd(self._http_send_drive, l, r)

    def _update_ai_hud(self):
        """Refresh the AI page live heading display and compass health label.
        Called from _on_gps_update every time a GPS/compass packet arrives."""
        hdg = self.last_heading
        src = getattr(self, 'last_heading_src', 'gps')

        # Live heading card
        if hdg is not None:
            self._ai_live_card.set_value(f"{hdg:.1f}°", f"via {src}", SUCCESS)
        else:
            self._ai_live_card.set_value("---°", "no fix", DANGER)

        # Compass health label
        if src in ("mag", "fused") and hdg is not None:
            label = "✅  Fused compass + GPS active — full accuracy" if src == "fused" else "✅  Magnetometer active — full accuracy"
            self._ai_compass_health.setText(label)
            self._ai_compass_health.setStyleSheet(f"color:{SUCCESS};font-size:12px;font-weight:600;")
        elif src == "gps" and hdg is not None:
            self._ai_compass_health.setText("⚠️  GPS course-over-ground only — lower accuracy at low speed")
            self._ai_compass_health.setStyleSheet(f"color:{WARN};font-size:12px;font-weight:600;")
        else:
            self._ai_compass_health.setText("❌  No heading source — AI correction disabled until fix")
            self._ai_compass_health.setStyleSheet(f"color:{DANGER};font-size:12px;font-weight:600;")

        # Speed display
        self._ai_speed_lbl.setText(
            f"Left speed: {self.speed_slider_left.value()}%   "
            f"Right speed: {self.speed_slider_right.value()}%   "
            f"(adjust with Q/Z and E/C)"
        )



    # ─────────────────────────────────────────────────────────────────────────
    #  Mode transitions
    # ─────────────────────────────────────────────────────────────────────────
    def _set_mode(self, new_mode):
        old = self.mode
        replay_was_running = getattr(self, "autopilot_running", False)
        if old == MODE_RECORD and new_mode != MODE_RECORD:
            threading.Thread(target=self._gps_stop_record, daemon=True).start()
        if old == MODE_REPLAY and new_mode != MODE_REPLAY:
            self.autopilot_running = False
            self._autopilot_gen += 1
            if new_mode != MODE_RTH:
                self.stop_drive()
        if (old == MODE_RTH or self.rth_active) and new_mode != MODE_RTH:
            self._cancel_rth()
        if new_mode == MODE_MANUAL:
            self.autopilot_running = False
            self._autopilot_gen += 1
            self.stop_drive()
        
        self.mode = new_mode
        
        if new_mode == MODE_RECORD:
            threading.Thread(target=self._gps_start_record, daemon=True).start()
        if new_mode == MODE_REPLAY:
            # Cache UI values safely in main thread
            self._rt_speed  = int(self.auto_speed.value())
            self._rt_radius = float(self.wp_radius.value())
            self._rt_avoid  = int(self.avoid_speed.value())
            self._rt_loop   = bool(getattr(self, "patrol_loop_cb", None) and self.patrol_loop_cb.isChecked())
            self._rt_rth    = bool(getattr(self, "patrol_rth_cb", None) and self.patrol_rth_cb.isChecked())
            self._start_autopilot()
        if new_mode == MODE_RTH:
            self._log("Requesting Return to Home...", DIM)
            def _trigger_rth(stop_first=replay_was_running):
                try:
                    if stop_first:
                        self._http_stop_drive()
                    res = http_json(self._url("motor_url"), "/rth", timeout=2.0)
                    if isinstance(res, dict) and (res.get("status") == "error" or res.get("ok") is False):
                        raise RuntimeError(res.get("error", "RTH rejected by motor controller"))
                    self._log("Return to Home launched on Motor Controller.", SUCCESS)
                    self.signals.ui_task.emit(lambda: setattr(self, "rth_active", True))
                except Exception as e:
                    self._log(f"Failed to launch RTH: {e}", DANGER)
                    self.signals.request_set_mode.emit(MODE_MANUAL)
            threading.Thread(target=_trigger_rth, daemon=True).start()
            
        self.signals.mode_changed.emit(self.mode)

    def _on_mode_changed(self, mode):
        self.sidebar.mode_indicator.set(mode)
        c = {MODE_MANUAL: DIM, MODE_RECORD: WARN, MODE_REPLAY: ACCENT, MODE_RTH: DANGER}.get(mode, DIM)
        self._mode_bar.setText(f"MODE: {mode.upper()}")
        self._mode_bar.setStyleSheet(f"color:{c};font-size:11px;font-weight:700;")
        self.m_mode.set_value(mode, {
            MODE_MANUAL: "keyboard control",
            MODE_RECORD: "recording path",
            MODE_REPLAY: "following path",
            MODE_RTH:    "returning home",
        }.get(mode, ""), c)
        self._log(f"Mode → {mode.upper()}", c)

    # ─────────────────────────────────────────────────────────────────────────
    #  Board pinging — synced to exact ESP endpoints
    # ─────────────────────────────────────────────────────────────────────────
    def ping_all(self):
        if self._closing or self._ping_in_flight:
            return
        self._ping_in_flight = True
        gps_fresh = self.gps_poll_running and (time.time() - self._last_gps_rx) < 2.5
        targets = [
            ("Motor Controller",  "motor_url",  "/status"),
            ("Servo / Net Winch", "net_url",    "/status"),
            ("Camera Control",    "camera_url", "/status"),
            ("WiFi Access Point", "ap_url",     "/status"),
        ]
        if not gps_fresh:
            targets.append(("GPS + Compass", "gps_url", "/gps/smooth"))

        def _run_batch():
            try:
                workers = []
                for name, key, path in targets:
                    if self._closing:
                        return
                    t = threading.Thread(
                        target=self._ping_one, args=(name, self._url(key), path), daemon=True
                    )
                    t.start()
                    workers.append(t)
                deadline = time.monotonic() + 2.5
                for t in workers:
                    rem = deadline - time.monotonic()
                    if rem <= 0 or self._closing:
                        break
                    t.join(timeout=rem)
            finally:
                self._ping_in_flight = False

        threading.Thread(target=_run_batch, daemon=True, name="swamn-ping-batch").start()

    def _auto_scan_network(self):
        """Scan the current Wi-Fi subnet for all SWAMN boards.
        Detects subnet automatically, fires scan_found signal per board found
        (safe cross-thread UI update), then fires scan_done.
        """
        import socket

        # Detect which subnet the laptop is currently on
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.5)
            s.connect(("8.8.8.8", 80))
            local_ip = s.getsockname()[0]
            s.close()
        except Exception:
            local_ip = "192.168.4.50"  # fallback: assume field network

        subnet = local_ip.rsplit(".", 1)[0]  # e.g.  "192.168.4"
        self._log(f"\U0001f50d Scanning {subnet}.1 – {subnet}.50  (you are {local_ip}) ...", WARN)

        # Disable button while scan is running
        if hasattr(self, "_scan_btn"):
            self._scan_btn.setEnabled(False)
            self._scan_btn.setText("\u23f3  Scanning...")

        # device tag in ESP / RPi JSON  →  config key
        DEVICE_MAP = {
            "motor_esp32":                   "motor_url",
            "net_esp32":                     "net_url",
            "gps_esp8266":                   "gps_url",
            "esp32_cam":                     "camera_url",
            "swamn_ap":                      "ap_url",
            # Raspberry Pi device tags (live servers & aliases)
            "motor_server":                  "motor_url",
            "motor_rpi":                     "motor_url",
            "SWAMN_Net_Pi":                  "net_url",
            "net_rpi":                       "net_url",
            "gps_server":                    "gps_url",
            "gps_rpi":                       "gps_url",
            "Raspberry Pi USB Webcam Server": "camera_url",
            "camera_rpi":                    "camera_url",
            "tile_server":                   "remote_url",
        }

        MULTI_DEVICE_MAP = {
            "SWAMN_Remote_ESP32": ("motor_url", "gps_url", "ap_url"),
        }

        def _is_port_open(ip: str, port: int) -> bool:
            try:
                with socket.create_connection((ip, port), timeout=0.25):
                    return True
            except Exception:
                return False

        def _check_one_ip(ip: str):
            """Probe ESP (port 80) and RPi (ports 5001-5005) on one IP; returns list of (device, url)."""
            hits = []
            for port in (80, 5001, 5002, 5003, 5004, 5005):
                if not _is_port_open(ip, port):
                    continue
                base = f"http://{ip}" if port == 80 else f"http://{ip}:{port}"
                for path, timeout in [("/status", 1.5), ("/gps", 1.8)]:
                    try:
                        data = http_json(base, path, timeout=timeout)
                        dev  = str(data.get("device", "")).strip()
                        if dev in MULTI_DEVICE_MAP or dev in DEVICE_MAP:
                            hits.append((dev, base))
                            break
                    except Exception:
                        pass
            return hits

        def _scan_worker():
            found = 0
            with concurrent.futures.ThreadPoolExecutor(max_workers=50) as exe:
                # Scan .1-.50 (PC/laptop range) AND .100-.110 (RPi/ESP static IP range),
                # plus 192.168.4.1 (SWAMN_Remote_ESP32 Shore AP) even if on another subnet.
                scan_range = list(range(1, 51)) + list(range(100, 111))
                ips = [f"{subnet}.{i}" for i in scan_range]
                if "192.168.4.1" not in ips:
                    ips.insert(0, "192.168.4.1")
                futures = {exe.submit(_check_one_ip, ip): ip for ip in ips}
                done, _ = concurrent.futures.wait(futures, timeout=45)
                for fut in done:
                    try:
                        for dev, url in fut.result() or ():
                            if dev in MULTI_DEVICE_MAP:
                                for key in MULTI_DEVICE_MAP[dev]:
                                    self.signals.scan_found.emit(key, url, dev)
                                    found += 1
                            else:
                                key = DEVICE_MAP[dev]
                                self.signals.scan_found.emit(key, url, dev)
                                found += 1
                    except Exception:
                        pass
            self.signals.scan_done.emit(found)

        threading.Thread(target=_scan_worker, daemon=True).start()

    def _on_scan_found(self, key, url, dev_name):
        """Main-thread slot: fill the correct IP field when a board is found."""
        if hasattr(self, "_ip_fields") and key in self._ip_fields:
            self._ip_fields[key].setText(url)
        label = {
            "motor_url":  "Motor Controller",
            "net_url":    "Servo / Net Winch",
            "gps_url":    "GPS + Compass",
            "camera_url": "Camera Control",
            "remote_url": "Remote Controller",
            "ap_url":     "WiFi Access Point",
        }.get(key, key)
        self._log(f"  \u2713  {label} found at {url}", SUCCESS)

    def _on_scan_done(self, found):
        """Main-thread slot: re-enable button and show summary."""
        if hasattr(self, "_scan_btn"):
            self._scan_btn.setEnabled(True)
            self._scan_btn.setText("\U0001f50d  Auto-Scan Network")
        if found == 0:
            self._log("Scan done — NO boards found. Check Wi-Fi connection.", DANGER)
        elif found < 4:
            self._log(
                f"Scan done — {found} board(s) found. "
                "Missing boards may still be booting. Re-scan in 10 s. "
                "Then click \U0001f4be Save & Apply.", WARN)
        else:
            self._log(
                f"Scan done — {found} board(s) found! "
                "Click \U0001f4be Save & Apply to lock them in.", SUCCESS)

    def _ping_one(self, name, base, path):
        if self._closing:
            return
        if not is_valid_ip_url(base):
            try:
                self.signals.board_status.emit(name, False, "not configured", "")
            except RuntimeError:
                pass
            return
        try:
            data = http_json(base, path, timeout=1.5)
            if self._closing:
                return
            ip   = data.get("ip", base.replace("http://", ""))
            if name.startswith("Motor"):
                state = f"L={data.get('left',0)} R={data.get('right',0)}"
                self.signals.motor_telemetry.emit(data)
            elif name.startswith("Servo"):    state = str(data.get("state", "online"))
            elif name.startswith("GPS"):
                state = ("fix" if data.get("fix") else "searching")
                pts   = data.get("path_points", 0)
                if pts: state += f"  {pts} pts stored"
                hdg = data.get("heading_deg")
                if hdg is not None: state += f"  hdg {float(hdg):.0f}\u00b0{data.get('heading_cardinal','')}"
            elif name.startswith("Remote"):
                hdg = data.get("heading")
                hdg_str = f"  hdg {float(hdg):.0f}\u00b0" if hdg else ""
                state = (f"{data.get('dir','?')}  L={data.get('left',0)} R={data.get('right',0)}"
                         f"  net={data.get('net','?')}  RSSI={data.get('rssi','?')}dBm{hdg_str}")
            elif name.startswith("WiFi"):
                clients = data.get("clients", "?")
                uptime  = data.get("uptime", "?")
                ssid    = data.get("ssid", "SWAMN_NET")
                state   = f"{clients} clients connected  |  up {uptime}  |  SSID: {ssid}"
            else:                             state = f"camera_ok={data.get('camera_ok', data.get('frames_served', '?'))}"
            if not self._closing:
                self.signals.board_status.emit(name, True, state, str(ip))
        except RuntimeError:
            pass
        except Exception:
            if not self._closing:
                try:
                    self.signals.board_status.emit(name, False, "offline", "")
                except RuntimeError:
                    pass

    def _update_board_status(self, name, online, state, ip):
        prev = self._last_board_ui.get(name)
        cur = (bool(online), state, ip)
        if prev == cur:
            return
        prev_online = prev[0] if prev else None
        self._last_board_ui[name] = cur

        if hasattr(self, '_status_bar_widgets') and name in self._status_bar_widgets:
            dot, sl, il = self._status_bar_widgets[name]
            if prev_online != online:
                dot.set_color(SUCCESS if online else DIM)
                sl.setStyleSheet(f"color:{SUCCESS if online else DIM};font-size:11px;font-weight:700;")
            sl.setText(state if online else "offline")
            il.setText(ip)

        if hasattr(self, '_board_cards') and name in self._board_cards:
            dot, sl = self._board_cards[name]
            if prev_online != online:
                dot.set_color(SUCCESS if online else DIM)
                sl.setStyleSheet(f"color:{SUCCESS if online else DIM};font-size:13px;font-weight:700;")
            sl.setText((f"{state}  ({ip})" if online else "offline"))

        if name.startswith("Motor") and not online:
            self._motor_online = False
            self._refresh_failsafe_ui()

        # Update the live state label inside the Net Winch card
        if name.startswith("Servo") and hasattr(self, '_net_state_lbl'):
            if online:
                colour = SUCCESS if "expand" in state else (DANGER if "contract" in state else DIM)
                self._net_state_lbl.setText(f"•  {state}  |  {ip}")
                self._net_state_lbl.setStyleSheet(f"color:{colour};font-size:12px;font-weight:700;padding:4px 0;")
            else:
                self._net_state_lbl.setText("•  Servo / Net Winch offline")
                self._net_state_lbl.setStyleSheet(f"color:{DANGER};font-size:12px;font-weight:700;padding:4px 0;")

    # ─────────────────────────────────────────────────────────────────────────
    #  Motor drive — Motor ESP32 /drive?left=N&right=N  /stop
    # ─────────────────────────────────────────────────────────────────────────
    def _http_send_drive(self, left, right):
        try:
            http_json(self._url("motor_url"), "/drive", {"left": left, "right": right}, timeout=1.0)
        except Exception as exc:
            self._log(f"Drive failed: {exc}", DANGER)

    def _http_stop_drive(self):
        try:
            http_json(self._url("motor_url"), "/stop", timeout=1.0)
        except Exception as exc:
            self._log(f"Stop failed: {exc}", DANGER)

    def _bind_drive_btn(self, btn, ls, rs):
        btn.pressed.connect(lambda: self._begin_drive(ls, rs))
        btn.released.connect(self.stop_drive)

    def _begin_drive(self, ls, rs):
        if self.mode == MODE_REPLAY: return
        sl = int(self.speed_slider_left.value())
        sr = int(self.speed_slider_right.value())
        self.drive_cmd = (ls * sl, rs * sr)
        self._repeat_drive(); self._drive_timer.start(260)

    def _cmd_worker_loop(self):
        while not self._closing:
            try:
                fn, args = self._cmd_queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if self._closing:
                break
            try:
                fn(*args)
            except Exception:
                pass

    def _enqueue_cmd(self, fn, *args):
        if self._closing:
            return
        try:
            self._cmd_queue.put_nowait((fn, args))
        except queue.Full:
            try:
                self._cmd_queue.get_nowait()
            except queue.Empty:
                pass
            try:
                self._cmd_queue.put_nowait((fn, args))
            except queue.Full:
                pass

    def _repeat_drive(self):
        l, r = self.drive_cmd
        self._enqueue_cmd(self._http_send_drive, l, r)

    def stop_drive(self):
        self._drive_timer.stop(); self.drive_cmd = (0, 0)
        self._enqueue_cmd(self._http_stop_drive)

    # ─────────────────────────────────────────────────────────────────────────
    #  Net winch — Net ESP32 /net?cmd=…
    #  All commands are fire-and-forget: the ESP manages its own 5 s timer.
    # ─────────────────────────────────────────────────────────────────────────
    def _send_net_cmd(self, cmd):
        """Send a single net command in a background thread (fire and forget)."""
        # Optimistic UI update — show state immediately before HTTP reply arrives
        _LABELS = {
            "expand":    "expanding both servos...",
            "contract":  "contracting both servos...",
            "expand1":   "expanding S1 only...",
            "contract1": "contracting S1 only...",
            "expand2":   "expanding S2 only...",
            "contract2": "contracting S2 only...",
            "stop":      "stopped",
        }
        if hasattr(self, '_net_state_lbl'):
            label = _LABELS.get(cmd, cmd)
            colour = SUCCESS if "expand" in cmd else (DANGER if "stop" in cmd else WARN)
            self._net_state_lbl.setText(f"⏳  {label}")
            self._net_state_lbl.setStyleSheet(
                f"color:{colour};font-size:12px;font-weight:700;padding:4px 0;")

        def _do():
            try:
                data = http_json(self._url("net_url"), "/net", {"cmd": cmd}, timeout=2.0)
                # Confirm with actual state from ESP
                live_state = data.get("state", cmd)
                if hasattr(self, '_net_state_lbl'):
                    colour = SUCCESS if "expand" in live_state else (DANGER if "stop" in live_state else WARN)
                    self.signals.ui_task.emit(lambda s=live_state, c=colour: (
                        self._net_state_lbl.setText(f"•  {s}"),
                        self._net_state_lbl.setStyleSheet(
                            f"color:{c};font-size:12px;font-weight:700;padding:4px 0;")
                    ))
                self._log(f"Net → {cmd}  (ESP state: {live_state})", SUCCESS)
            except Exception as exc:
                if hasattr(self, '_net_state_lbl'):
                    self.signals.ui_task.emit(lambda: (
                        self._net_state_lbl.setText("⚠  Servo / Net Winch offline"),
                        self._net_state_lbl.setStyleSheet(
                            f"color:{DANGER};font-size:12px;font-weight:700;padding:4px 0;")
                    ))
                self._log(f"Net cmd '{cmd}' failed: {exc}", DANGER)
        threading.Thread(target=_do, daemon=True).start()

    def stop_net(self):
        """Stop both servos immediately. Also called on app close."""
        self._net_timer.stop()
        self._send_net_cmd("stop")

    # ─────────────────────────────────────────────────────────────────────────
    #  Home & RTH (Motor ESP32)
    # ─────────────────────────────────────────────────────────────────────────
    def _set_home_here(self):
        if not self.last_gps_pos:
            self._log("No GPS fix — cannot set Home here.", DANGER)
            return
        
        lat, lon = self.last_gps_pos
        hdg = getattr(self, "last_heading", None)
        hdg_val = round(float(hdg) % 360.0, 1) if (hdg is not None and math.isfinite(hdg)) else None
        self.home_point = (lat, lon)
        self.home_heading = hdg_val
        hdg_txt = f"  hdg {hdg_val:.1f}°" if hdg_val is not None else ""
        self.home_lbl.setText(f"Current Home: {lat:.6f}, {lon:.6f}{hdg_txt}")
        
        # Save to local config
        self.cfg["home_lat"] = lat
        self.cfg["home_lon"] = lon
        if hdg_val is not None:
            self.cfg["home_heading"] = hdg_val
        save_config(self.cfg)
        
        # Push to Motor ESP32 / Pi
        def _push():
            try:
                params = {"lat": lat, "lon": lon}
                if hdg_val is not None:
                    params["heading"] = hdg_val
                http_json(self._url("motor_url"), "/home/set", params, timeout=2.0)
                self._log(f"Home pushed to Motor Controller: {lat:.6f}, {lon:.6f}{hdg_txt}", SUCCESS)
            except Exception as e:
                self._log(f"Failed to push Home to Motor Controller: {e}", DANGER)
        threading.Thread(target=_push, daemon=True).start()

    def _gps_start_record(self):
        try:
            data = http_json(self._url("gps_url"), "/record/start", {"clear": 1}, timeout=2.0)
            self._log(f"GPS recording started. Fix: {data.get('fix')}", SUCCESS)
            # Live waypoint counter — update every 2 s while still in RECORD mode
            import time as _time
            while self.mode == MODE_RECORD:
                try:
                    st = http_json(self._url("gps_url"), "/gps", timeout=1.5)
                    pts = st.get("path_points", 0)
                    self.signals.path_status.emit(f"Recording…  {pts} waypoints captured")
                except Exception:
                    pass
                _time.sleep(2.0)
        except Exception as exc:
            self._log(f"GPS record/start failed: {exc}", DANGER)

    def _cancel_rth(self):
        self.rth_active = False
        def _do():
            try:
                http_json(self._url("motor_url"), "/rth/cancel", timeout=2.0)
                self._log("RTH cancelled on Motor Controller.", SUCCESS)
            except Exception as e:
                self._log(f"Failed to cancel RTH: {e}", DANGER)
        threading.Thread(target=_do, daemon=True).start()

    # ─────────────────────────────────────────────────────────────────────────
    #  Waypoint Editor Methods
    # ─────────────────────────────────────────────────────────────────────────
    def _gps_stop_record(self):
        try:
            data = http_json(self._url("gps_url"), "/record/stop", timeout=2.0)
            pts  = data.get("path_points", 0)
            self._log(f"GPS recording stopped. {pts} points on bot.", SUCCESS)
            self.signals.path_status.emit(f"Recording stopped — {pts} waypoints saved on bot.")
        except Exception as exc:
            self._log(f"GPS record/stop failed: {exc}", DANGER)

    def _refresh_wp_table(self):
        # Alias for backwards compatibility if called elsewhere
        self._update_map_path()

    def _update_map_path(self):
        pts_js = json.dumps(self.path_points)
        self._map_js(f"updatePath({pts_js});")
        n = len(self.path_points)
        dist_tot = 0.0
        for i in range(n - 1):
            dist_tot += distance_m(self.path_points[i], self.path_points[i + 1])
        info = f"{n} waypoints ({dist_tot:.1f} m total)." if n else "No waypoints."
        self.path_info.setText(info)
        if hasattr(self, "_path_quick_info"):
            self._path_quick_info.setText(info)
        self.m_path.set_value(str(n), f"{dist_tot:.0f} m" if n else "waypoints", SUCCESS if n else WARN)

    def _wp_add_gps(self):
        if not self.last_gps_pos:
            self._log("No GPS fix available.", DANGER)
            return
        self.path_points.append(self.last_gps_pos)
        self._update_map_path()
        threading.Thread(target=self._push_waypoints, daemon=True).start()
        self._log(f"Waypoint added at {self.last_gps_pos}", SUCCESS)

    def _wp_delete_last(self):
        if self.path_points:
            self.path_points.pop()
            self._update_map_path()
            threading.Thread(target=self._push_waypoints, daemon=True).start()

    # ── Map-initiated waypoint operations (called via JS alert bridge) ────
    def _wp_delete_by_index(self, index: int):
        """Delete a waypoint by its 0-based index (triggered by map popup button)."""
        if 0 <= index < len(self.path_points):
            removed = self.path_points.pop(index)
            self._log(f"WP #{index+1} removed ({removed[0]:.6f}, {removed[1]:.6f})", WARN)
            self._update_map_path()
            threading.Thread(target=self._push_waypoints, daemon=True).start()

    def _wp_move_by_index(self, index: int, lat: float, lon: float):
        """Update waypoint position after a drag-drop on the map."""
        if 0 <= index < len(self.path_points):
            self.path_points[index] = (lat, lon)
            self._log(f"WP #{index+1} moved to ({lat:.6f}, {lon:.6f})", SUCCESS)
            self._update_map_path()
            threading.Thread(target=self._push_waypoints, daemon=True).start()

    def _set_home_from_map(self, lat: float, lon: float):
        """Set home point from right-click context menu on the map."""
        self.home_point = (lat, lon)
        self.cfg["home_lat"] = lat
        self.cfg["home_lon"] = lon
        save_config(self.cfg)
        self._log(f"Home set to ({lat:.6f}, {lon:.6f}) via map.", SUCCESS)
        if hasattr(self, "home_lbl"):
            self.home_lbl.setText(f"Current Home: {lat:.6f}, {lon:.6f}")
        self._map_js(f"updateHome({lat}, {lon});")
        motor_base = self._url("motor_url")
        if is_valid_ip_url(motor_base):
            def _push():
                try:
                    http_json(motor_base, "/home/set", {"lat": lat, "lon": lon}, timeout=2.0)
                    self._log(f"Home pushed to Motor Controller: {lat:.6f}, {lon:.6f}", SUCCESS)
                except Exception as e:
                    self._log(f"Failed to push Home to Motor Controller: {e}", DANGER)
            threading.Thread(target=_push, daemon=True).start()

    # ─────────────────────────────────────────────────────────────────────────
    #  GPS / Compass continuous background poller
    #  Polls the GPS ESP8266 /gps endpoint every 500ms regardless of mode.
    #  This ensures self.last_heading and self.last_gps_pos are always fresh
    #  for autopilot, RTH and even manual driving display.
    # ─────────────────────────────────────────────────────────────────────────
    def _start_gps_poller(self):
        if self.gps_poll_running:
            return
        self.gps_poll_running = True
        threading.Thread(target=self._gps_poll_loop, daemon=True).start()
        self._log("GPS/Compass poller started (500ms).", DIM)

    def _gps_poll_loop(self):
        """Background GPS/compass poller — backs off when offline or minimized."""
        consecutive_fails = 0
        while self.gps_poll_running and not self._closing and not self._gps_stop_event.is_set():
            try:
                gps_data = http_json(self._url("gps_url"), "/gps/smooth", timeout=2.0)
                consecutive_fails = 0
                if not self._closing and self.gps_poll_running:
                    self.signals.gps_update.emit(gps_data)
            except RuntimeError:
                break
            except Exception:
                consecutive_fails += 1
                if consecutive_fails >= 3 and not self._closing:
                    self.last_gps_pos = None
                # Back off after 5 consecutive failures so we don't spam the log
                if consecutive_fails == 5 and not self._closing:
                    try:
                        self.signals.path_status.emit("GPS offline — waiting...")
                    except RuntimeError:
                        break

            if self._closing or self._gps_stop_event.is_set():
                break
            if self._is_minimized and self.mode == MODE_MANUAL and not self.rth_active:
                wait_s = 3.0
            elif consecutive_fails >= 3:
                wait_s = min(5.0, 0.5 * (2 ** min(consecutive_fails - 2, 4)))
            else:
                wait_s = 0.5
            self._gps_stop_event.wait(timeout=wait_s)

    def _on_home_updated(self, lat, lon):
        """Called when home is updated via signal."""
        self.home_point = (lat, lon)
        if hasattr(self, "home_lbl"):
            self.home_lbl.setText(f"Current Home: {lat:.6f}, {lon:.6f}")
        self._map_js(f"updateHome({lat}, {lon});")

    # ─────────────────────────────────────────────────────────────────────────
    #  Camera — ESP32-CAM /capture polling (every 2s)
    # ─────────────────────────────────────────────────────────────────────────
    # ─────────────────────────────────────────────────────────────────────────
    #  Path loading — from bot (GPS ESP8266) and from local files
    # ─────────────────────────────────────────────────────────────────────────
    def load_path_from_bot(self):
        """Load path from the GPS ESP8266 via HTTP."""
        threading.Thread(target=self._load_path_from_bot_worker, daemon=True).start()

    def _fetch_path_from_bot(self):
        """Synchronous fetch — returns list of (lat, lon). Raises on failure."""
        data = http_json(self._url("gps_url"), "/path", timeout=6.0)
        points = []
        for item in data.get("points", []):
            try:
                lat = float(item["lat"])
                lon = float(item["lon"])
                if lat != 0.0 and lon != 0.0:
                    points.append((lat, lon))
            except (KeyError, ValueError, TypeError):
                continue
        return points

    def _load_path_from_bot_worker(self):
        try:
            points = self._fetch_path_from_bot()
            self.signals.path_loaded.emit(points)
            if points:
                self._log(f"Loaded {len(points)} waypoints from bot.", SUCCESS)
            else:
                self._log("Bot returned 0 valid waypoints – record a path first.", WARN)
        except Exception as exc:
            self._log(f"Load path from bot failed: {exc}", DANGER)

    def save_path_to_pc(self):
        """Save currently loaded path to a local JSON file."""
        if not self.path_points:
            self._log("No path loaded to save. Load from bot first.", WARN)
            return
        try:
            fpath = save_path_to_file(self.path_points, self.path_name or "recorded_path")
            self._log(f"Path saved to {fpath.name}  ({len(self.path_points)} pts)", SUCCESS)
            self._refresh_saved_paths()
        except Exception as exc:
            self._log(f"Save path failed: {exc}", DANGER)

    def load_path_from_pc(self):
        """Open file dialog to load a path JSON from disk."""
        fpath, _ = QFileDialog.getOpenFileName(
            self, "Load Path File", str(PATHS_DIR),
            "JSON Path Files (*.json);;All Files (*)"
        )
        if not fpath:
            return
        try:
            points, name = load_path_from_file(fpath)
            if points:
                self.path_name = name
                self.signals.path_loaded.emit(points)
                self._log(f"Loaded '{name}' from file ({len(points)} pts)", SUCCESS)
            else:
                self._log("File contains no valid waypoints.", WARN)
        except Exception as exc:
            self._log(f"Load path file failed: {exc}", DANGER)

    def _load_selected_path(self):
        """Load the path currently selected in the combo box."""
        idx = self._path_combo.currentIndex()
        if idx < 0:
            self._log("No saved path selected.", WARN); return
        data = self._path_combo.itemData(idx)
        if not data or not Path(data).exists():
            self._log("Selected path file not found.", DANGER); return
        try:
            points, name = load_path_from_file(data)
            if points:
                self.path_name = name
                self.signals.path_loaded.emit(points)
                self._log(f"Loaded '{name}' ({len(points)} pts)", SUCCESS)
            else:
                self._log("File contains no valid waypoints.", WARN)
        except Exception as exc:
            self._log(f"Load failed: {exc}", DANGER)

    def _delete_selected_path(self):
        """Delete the currently selected saved path file."""
        idx = self._path_combo.currentIndex()
        if idx < 0:
            self._log("No saved path selected.", WARN); return
        data = self._path_combo.itemData(idx)
        if not data:
            return
        fpath = Path(data)
        if fpath.exists():
            reply = QMessageBox.question(
                self, "Delete Path",
                f"Delete '{fpath.name}'?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No
            )
            if reply == QMessageBox.Yes:
                fpath.unlink()
                self._log(f"Deleted {fpath.name}", WARN)
                self._refresh_saved_paths()

    def _refresh_saved_paths(self):
        """Refresh the saved paths combo box."""
        self._path_combo.clear()
        saved = list_saved_paths()
        if not saved:
            self._path_combo.addItem("(no saved paths)")
            return
        for info in saved:
            label = f"{info['name']}  ({info['count']} pts)  —  {info['saved_at'][:19]}"
            self._path_combo.addItem(label, str(info['file']))

    def _on_path_loaded(self, points):
        self.path_points  = points
        self.target_index = 0
        self._update_map_path()

    def clear_path(self):
        # Always clear local waypoints & map immediately so the UI works offline too
        self.path_points = []
        self.target_index = 0
        self._on_path_loaded([])
        if getattr(self, "autopilot_running", False):
            self.autopilot_running = False
            self._autopilot_gen += 1
            self.signals.request_set_mode.emit(MODE_MANUAL)
        self._log("Waypoints cleared locally.", WARN)

        gps_base = self._url("gps_url")
        motor_base = self._url("motor_url")

        def _do():
            cleared_remote = []
            if is_valid_ip_url(gps_base):
                try:
                    http_json(gps_base, "/path/clear", timeout=2.0)
                    cleared_remote.append("GPS path")
                except Exception as exc:
                    self._log(f"GPS /path/clear skipped/failed: {exc}", DIM)
                try:
                    http_json(gps_base, "/waypoints/clear", timeout=2.0)
                    cleared_remote.append("GPS waypoints")
                except Exception:
                    pass
            if is_valid_ip_url(motor_base):
                try:
                    http_get_or_post(motor_base, "/patrol/cancel", timeout=2.0)
                    cleared_remote.append("Motor patrol")
                except Exception:
                    pass
            if cleared_remote:
                self._log(f"Bot path cleared ({', '.join(cleared_remote)}).", WARN)

        threading.Thread(target=_do, daemon=True).start()

    # ─────────────────────────────────────────────────────────────────────────
    #  Autopilot
    # ─────────────────────────────────────────────────────────────────────────
    def _start_autopilot(self):
        if getattr(self, "autopilot_running", False): return

        if not self.path_points:
            self._log("No path loaded. Loading from bot…", WARN)
            def _fetch_and_start():
                try:
                    points = self._fetch_path_from_bot()
                except Exception as exc:
                    self._log(f"Load path from bot failed: {exc}", DANGER)
                    points = []
                def _after():
                    if self._closing or self.mode != MODE_REPLAY:
                        return
                    if points:
                        self.path_points = points
                        self.signals.path_loaded.emit(points)
                        self._start_autopilot()
                    else:
                        self._log("No path on bot. Record one or load from file first.", DANGER)
                        self.signals.request_set_mode.emit(MODE_MANUAL)
                self.signals.ui_task.emit(_after)
            threading.Thread(target=_fetch_and_start, daemon=True).start()
            return

        self.autopilot_running = True
        self._autopilot_gen   += 1
        gen                    = self._autopilot_gen
        self.target_index      = 0
        # Note: last_gps_pos and last_heading are continuously updated by the
        # GPS poller — we keep whatever value they have as a warm start.
        threading.Thread(target=self._autopilot_loop, args=(gen,), daemon=True).start()
        self._log(f"Replay started – {len(self.path_points)} waypoints.", SUCCESS)


    def _autopilot_loop(self, gen=None):
        rt_speed    = getattr(self, "_rt_speed", 60)
        rt_radius   = getattr(self, "_rt_radius", 4.0)
        rt_avoid    = getattr(self, "_rt_avoid", 50)
        handoff_rth = False

        while self.autopilot_running and not self._closing and (gen is None or gen == self._autopilot_gen):
            try:
                pts = list(self.path_points)
                if not pts:
                    self._log("Path empty — aborting autopilot.", DANGER)
                    self.autopilot_running = False
                    self._http_stop_drive()
                    self.signals.request_set_mode.emit(MODE_MANUAL)
                    break

                if self.target_index >= len(pts):
                    self.target_index = len(pts) - 1

                # GPS/compass state is kept fresh by the 500ms background poller.
                current = getattr(self, "last_gps_pos", None)
                gps_age = time.time() - getattr(self, "_last_gps_rx", 0.0)

                if current is None or gps_age > 3.5:
                    # No fresh GPS fix — stop motors and wait (never drive blind on stale GPS)
                    if not self.autopilot_running or self._closing or (gen is not None and gen != self._autopilot_gen):
                        break
                    self._http_stop_drive()
                    msg = "Waiting for fresh GPS fix…" if current is not None else "Waiting for GPS fix…"
                    self.signals.path_status.emit(msg)
                    time.sleep(0.5); continue

                # Avoidance turn
                if time.time() < self.avoid_until:
                    if not self.autopilot_running or self._closing or (gen is not None and gen != self._autopilot_gen):
                        break
                    self._http_send_drive(rt_avoid, -rt_avoid)
                    time.sleep(0.35); continue

                # ── Waypoint advance ─────────────────────────────────────────────
                # Stop at waypoint, pause briefly, and pivot in place toward the next waypoint.
                if (
                    self.target_index < len(pts) - 1
                    and distance_m(current, pts[self.target_index]) <= rt_radius
                ):
                    arrived_idx = self.target_index
                    self.target_index += 1
                    next_target = pts[self.target_index]
                    self.signals.path_status.emit(
                        f"Reached WP {arrived_idx+1} — stopping & turning to WP {self.target_index+1}…"
                    )
                    self._http_stop_drive()
                    time.sleep(1.0)
                    if not self.autopilot_running or self._closing or (gen is not None and gen != self._autopilot_gen):
                        break
                    self._pivot_to_bearing(
                        bearing_deg(current, next_target),
                        gen=gen,
                        tol_deg=15.0,
                        timeout_s=10.0,
                        spin_pct=50,
                        label=f"WP {self.target_index+1}",
                    )
                    self._http_stop_drive()
                    time.sleep(0.3)
                    continue

                target = pts[self.target_index]
                dist   = distance_m(current, target)

                if self.target_index >= len(pts) - 1 and dist <= rt_radius:
                    loop_on = bool(getattr(self, "_rt_loop", False))
                    rth_on  = bool(getattr(self, "_rt_rth", True))
                    if loop_on and len(pts) >= 2:
                        self.target_index = 0
                        self.signals.path_status.emit("Reached final WP — stopping & turning to WP 1…")
                        self._http_stop_drive()
                        time.sleep(1.0)
                        if not self.autopilot_running or self._closing or (gen is not None and gen != self._autopilot_gen):
                            break
                        self._pivot_to_bearing(
                            bearing_deg(current, pts[0]),
                            gen=gen,
                            tol_deg=15.0,
                            timeout_s=10.0,
                            spin_pct=50,
                            label="WP 1",
                        )
                        self._http_stop_drive()
                        time.sleep(0.3)
                        continue
                    self.signals.path_status.emit("Replay complete ✓  All waypoints reached!")
                    self.autopilot_running = False
                    self._http_stop_drive()
                    if rth_on and self.home_point is not None:
                        handoff_rth = True
                        self._log("Mission complete — triggering Auto-RTH!", SUCCESS)
                        self.signals.request_set_mode.emit(MODE_RTH)
                    else:
                        self.signals.request_set_mode.emit(MODE_MANUAL)
                    break

                if not self.autopilot_running or self._closing or (gen is not None and gen != self._autopilot_gen):
                    break
                l, r = self._compute_drive(
                    current, target, rt_speed, allow_reverse=(dist <= rt_radius * 3.0)
                )
                self._http_send_drive(l, r)

                hdg = self.last_heading
                src = getattr(self, "last_heading_src", "?")
                hdg_txt = f"  hdg {hdg:.0f}°({src})" if hdg is not None else "  no heading"
                self.signals.path_status.emit(
                    f"WP {self.target_index+1}/{len(pts)}  |  {dist:.1f} m to target{hdg_txt}"
                )
                time.sleep(0.35)   # 350ms tick — poller runs at 500ms
            except Exception as exc:
                self._log(f"Autopilot error: {exc}", DANGER)
                if self.autopilot_running and not self._closing and (gen is None or gen == self._autopilot_gen):
                    self._http_stop_drive()
                time.sleep(1.0)
        if not self._closing and not handoff_rth and (gen is None or gen == self._autopilot_gen):
            self._http_stop_drive()
        if not self._closing and (gen is None or gen == self._autopilot_gen):
            self.signals.path_status.emit("Autopilot idle.")



    def _pivot_to_bearing(self, target_bearing, gen=None, tol_deg=15.0, timeout_s=10.0, spin_pct=50, label="next WP"):
        """Counter-rotate in place (+50/-50) until aligned with target_bearing."""
        deadline = time.time() + max(1.0, float(timeout_s))
        while (
            self.autopilot_running
            and not self._closing
            and (gen is None or gen == self._autopilot_gen)
            and time.time() < deadline
        ):
            hdg = self.last_heading
            if hdg is None or not math.isfinite(hdg):
                self._http_stop_drive()
                time.sleep(0.25)
                continue
            err = signed_angle_error(target_bearing, hdg)
            if abs(err) <= tol_deg:
                break
            spin = spin_pct if abs(err) > 20.0 else max(30, min(spin_pct, abs(err) * 2.0))
            if err > 0:
                self._http_send_drive(spin, -spin)
            else:
                self._http_send_drive(-spin, spin)
            self.signals.path_status.emit(
                f"Turning to {label}… hdg {hdg:.0f}° → {target_bearing:.0f}° (err {err:+.0f}°)"
            )
            time.sleep(0.25)
        self._http_stop_drive()

    def _compute_drive(self, current, target, base, allow_reverse=False):
        desired = bearing_deg(current, target)
        if self.last_heading is None or not math.isfinite(self.last_heading):
            return 0, 0
        err = signed_angle_error(desired, self.last_heading)
        if allow_reverse and base > 0.5 and abs(err) > 125.0:
            rev_err = signed_angle_error(desired, (self.last_heading + 180.0) % 360.0)
            rev_base = -min(float(base), 45.0)
            rev_corr = clamp((rev_err / 45.0) * 45.0, -45.0, 45.0)
            return clamp(rev_base + rev_corr, -100, 100), clamp(rev_base - rev_corr, -100, 100)
        if abs(err) > 45:
            return (50, -50) if err > 0 else (-50, 50)
        corr = clamp((err / 45.0) * max(base, 50.0), -100, 100)
        return clamp(base + corr, -100, 100), clamp(base - corr, -100, 100)

    def _on_gps_update(self, gps):
        # Cache raw GPS payload so Autopilot HUD can read speed etc.
        self._last_gps_raw = gps
        self._last_gps_rx = time.time()

        # ── Always update global heading/position state ──────────────────────
        # Priority: 1) magnetometer  2) GPS course  3) derived from position delta
        has_fix    = bool(gps.get("fix"))
        compass_ok = bool(gps.get("compass_ok"))
        hdg_raw    = gps.get("heading_deg")         # magnetometer heading (or null)
        gps_course = gps.get("gps_course_deg")      # GPS module course-over-ground
        raw_spd    = gps.get("speed_kmph")
        if raw_spd is None:
            raw_spd = gps.get("speed_kmh")
        try:
            spd_kmph = float(raw_spd if raw_spd is not None else 0.0)
        except (TypeError, ValueError):
            spd_kmph = 0.0
        cog_valid  = has_fix and (gps_course is not None) and (spd_kmph > 0.5)

        # 1. Fused heading — blended GPS course + compass (highest stability)
        fused_hdg = gps.get("fused_heading_deg")
        if fused_hdg is not None and (compass_ok or cog_valid):
            self.last_heading      = float(fused_hdg)
            self.last_heading_src  = "fused"
        # 2. Magnetometer
        elif compass_ok and hdg_raw is not None:
            self.last_heading      = float(hdg_raw)
            self.last_heading_src  = "mag"
        # 3. GPS course fallback — works whenever moving >0.5 km/h with valid fix
        elif cog_valid:
            self.last_heading      = float(gps_course)
            self.last_heading_src  = "gps"
        elif not compass_ok:
            self.last_heading      = None

        if has_fix:
            # Prefer EKF-smoothed coordinates for sub-meter position stability
            slat = float(gps.get("smooth_lat") or 0.0)
            slon = float(gps.get("smooth_lon") or 0.0)
            if slat != 0.0 or slon != 0.0:
                cur = (slat, slon)
            else:
                rlat = float(gps.get("lat") or 0.0)
                rlon = float(gps.get("lon") or 0.0)
                cur = (rlat, rlon) if (rlat != 0.0 or rlon != 0.0) else None
            if cur is not None:
                # 3. Position-delta fallback: only if moved >0.8m and neither source above is available
                if self.last_heading is None and getattr(self, "last_gps_pos", None) and distance_m(self.last_gps_pos, cur) > 0.8:
                    self.last_heading     = bearing_deg(self.last_gps_pos, cur)
                    self.last_heading_src = "gps"
                self.last_gps_pos = cur
            else:
                self.last_gps_pos = None
        else:
            self.last_gps_pos = None
            if not compass_ok and gps_course is None:
                self.last_heading = None

        # ── GPS metric card ──────────────────────────────────────────────────
        if has_fix:
            raw_spd = gps.get("speed_kmph")
            if raw_spd is None:
                raw_spd = gps.get("speed_kmh")
            spd_val = float(raw_spd if raw_spd is not None else 0.0)
            sats = gps.get("sats") or 0
            hdop = gps.get("hdop") if gps.get("hdop") is not None else 0.0
            if self.last_heading is not None:
                src     = getattr(self, "last_heading_src", "gps")
                hdg_str = f"  {self.last_heading:.0f}\u00b0({src})"
            else:
                hdg_str = ""
            self.m_gps.set_value("fix", f"{sats} sats  {spd_val:.1f} km/h{hdg_str}", SUCCESS)
            if hasattr(self, "m_speed"):
                self.m_speed.set_value(f"{spd_val:.1f} km/h", f"{sats} sats · HDOP {hdop}", ACCENT2 if spd_val > 0.3 else TEXT)
            _acc_d = float(gps.get("accuracy_est_m") if gps.get("accuracy_est_m") is not None else 1.5)
            if hasattr(self, "tel_gps"):
                self.tel_gps.setText(f"GPS Fix: YES\nSats: {sats}\nHDOP: {hdop}\nAcc: ~{_acc_d:.1f}m CEP\nSpeed: {spd_val:.1f} km/h")
            if self.last_gps_pos:
                lat, lon = self.last_gps_pos
                hdg_js = self.last_heading if self.last_heading is not None else "null"

                self._map_js(f"updateBoat({lat}, {lon}, {hdg_js}, {spd_val:.1f});", active_only=True)
                acc_m  = _acc_d
                sats_n = int(sats or 0)
                hdop_n = float(hdop or 0.0)
                if not gps.get('fix'):               _qual = 'no_fix'
                elif hdop_n <= 1.0 and sats_n >= 8:  _qual = 'excellent'
                elif hdop_n <= 1.5 and sats_n >= 6:  _qual = 'good'
                elif hdop_n <= 2.5 and sats_n >= 5:  _qual = 'marginal'
                else:                                 _qual = 'poor'
                self._map_js(f"updateAccuracy({acc_m}, '{_qual}');", active_only=True)

                home_dist_str = "--"
                if self.home_point:
                    home_d = distance_m(self.last_gps_pos, self.home_point)
                    home_dist_str = f"{home_d:.1f} m"
                if hasattr(self, "m_motors"):
                    cur_val = self.m_motors._val.text() if hasattr(self.m_motors, "_val") else "L 0% · R 0%"
                    self.m_motors.set_value(cur_val, f"home: {home_dist_str}", SUCCESS if self.home_point else DIM)
                if hasattr(self, "_live_hud_spd"):
                    self._live_hud_spd.setText(f"SPD: {spd_val:.1f} km/h")
                if hasattr(self, "_live_hud_home"):
                    self._live_hud_home.setText(f"HOME: {home_dist_str}")
                if hasattr(self, "_live_hud_pos"):
                    self._live_hud_pos.setText(f"POS: {lat:.6f}, {lon:.6f}  ({sats} sats, ~{acc_m:.1f}m)")
        else:
            self.m_gps.set_value("srch", "no fix", WARN)
            if hasattr(self, "m_speed"):
                self.m_speed.set_value("0.0 km/h", "no GPS fix", DIM)
            if hasattr(self, "_live_hud_spd"):
                self._live_hud_spd.setText("SPD: -- km/h")
            if hasattr(self, "_live_hud_pos"):
                self._live_hud_pos.setText("POS: waiting for GPS fix...")
            if hasattr(self, "tel_gps"):
                self.tel_gps.setText("GPS Fix: NO\nSearching...")

        # ── Compass metric card ──────────────────────────────────────────────
        # Priority display: magnetometer (green) → GPS course (yellow) → no signal (red)
        if compass_ok and hdg_raw is not None:
            # Best case: real magnetometer reading
            card_dir = gps.get("heading_cardinal", "")
            self.m_compass.set_value(f"{float(hdg_raw):.0f}\u00b0", f"{card_dir}  (mag)", SUCCESS)
            if hasattr(self, "_live_hud_hdg"):
                self._live_hud_hdg.setText(f"HDG: {float(hdg_raw):.0f}° {card_dir}")
        elif gps_course is not None:
            # GPS course-over-ground fallback
            course_f = float(gps_course)
            dirs     = ["N","NE","E","SE","S","SW","W","NW"]
            card     = dirs[int((course_f + 22.5) / 45.0) % 8]
            self.m_compass.set_value(f"{course_f:.0f}\u00b0", f"{card}  (GPS course)", WARN)
            if hasattr(self, "_live_hud_hdg"):
                self._live_hud_hdg.setText(f"HDG: {course_f:.0f}° {card} (COG)")
        elif compass_ok:
            self.m_compass.set_value("ready", "calibrating\u2026", WARN)
            if hasattr(self, "_live_hud_hdg"):
                self._live_hud_hdg.setText("HDG: cal…")
        elif not has_fix:
            self.m_compass.set_value("---", "no GPS fix", DIM)
            if hasattr(self, "_live_hud_hdg"):
                self._live_hud_hdg.setText("HDG: ---°")
        else:
            self.m_compass.set_value("---", "no compass wired", DANGER)
            if hasattr(self, "_live_hud_hdg"):
                self._live_hud_hdg.setText("HDG: ---°")

        # ── Autopilot HUD refresh (only when visible or autopilot active) ────
        if not self.isMinimized() and (self.autopilot_running or self.stack.currentIndex() == 2):
            try:
                self._update_autopilot_page()
            except Exception:
                pass  # HUD update should never crash the GPS poller

        # ── Live Command AI HUD refresh (only when AI page visible) ──────────
        if not self.isMinimized() and (self._ai_enabled or self.stack.currentIndex() == 5):
            try:
                self._update_ai_hud()
            except Exception:
                pass  # AI HUD update should never crash the GPS poller


    def _on_path_status(self, text):
        self.path_info.setText(text)

    # ─────────────────────────────────────────────────────────────────────────
    #  Settings
    # ─────────────────────────────────────────────────────────────────────────
    def save_settings(self):
        for key, field in self._ip_fields.items():
            self.cfg[key] = field.text().strip()
        self.cfg["camera_interval_s"] = self.cam_interval.value()
        self.cfg["manual_speed_left"] = self.manual_speed_left_slider.value()
        self.cfg["manual_speed_right"] = self.manual_speed_right_slider.value()
        self.cfg["manual_speed"]      = int((self.cfg["manual_speed_left"] + self.cfg["manual_speed_right"]) / 2)
        self.cfg["auto_speed"]        = self.auto_speed.value()
        self.cfg["waypoint_radius_m"] = self.wp_radius.value()
        self.cfg["avoidance_speed"]   = self.avoid_speed.value()
        self.cfg["avoidance_turn_s"]  = self.avoid_secs.value()
        self.cfg["keyboard_enabled"]  = self.kb_enabled.isChecked()
        save_config(self.cfg)
        self._log("Settings saved.", SUCCESS)
        self.ping_all()


    # ─────────────────────────────────────────────────────────────────────────
    #  Shared helpers
    # ─────────────────────────────────────────────────────────────────────────
    def _url(self, key):
        return str(self.cfg.get(key, "")).strip()

    def _log(self, msg, color=TEXT):
        self.signals.log.emit(msg, color)

    def _add_log(self, msg, color):
        stamp = datetime.now().strftime("%H:%M:%S")
        self.log_box.append(
            f"<span style='color:{DIM}'>[{stamp}]</span> "
            f"<span style='color:{color}'>{msg}</span>"
        )

    def changeEvent(self, event):
        if event.type() == QEvent.WindowStateChange:
            self._is_minimized = self.isMinimized()
            if self._is_minimized:
                self._clock_timer.stop()
                self._idle_ui_timer.stop()
                self._kb_timer.stop()
                self._ping_timer.setInterval(10000)
            else:
                self._clock.setText(datetime.now().strftime("%H:%M:%S"))
                self._clock_timer.start(1000)
                self._idle_ui_timer.start(1000)
                self._kb_timer.start(80)
                self._ping_timer.setInterval(2000)
                self._tick_idle_countdown()
                if self._pending_map_js:
                    pending = list(self._pending_map_js)
                    self._pending_map_js.clear()
                    for js in pending:
                        self._map_js(js, active_only=True)
        super().changeEvent(event)

    def closeEvent(self, event):
        self._closing = True
        self.autopilot_running = False
        self._autopilot_gen += 1
        self.gps_poll_running = False
        self._gps_stop_event.set()
        try:
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)
        except Exception:
            pass
        for t in (self._drive_timer, self._ping_timer, self._idle_ui_timer, self._kb_timer, self._clock_timer):
            try: t.stop()
            except Exception: pass
        if self.drive_cmd != (0, 0):
            self.drive_cmd = (0, 0)
            threading.Thread(target=self._http_stop_drive, daemon=True).start()
        event.accept()


# ─────────────────────────────────────────────────────────────────────────────
class SwamnSplashScreen(QWidget):
    """Animated Ocean Vortex startup splash featuring the SWAMN banner logo."""

    finished = pyqtSignal()

    def __init__(self, duration_ms: int = 2400):
        super().__init__()
        self._duration_ms = max(1200, duration_ms)
        self._elapsed_ms = 0
        self._done = False
        self._logo_pix = _load_banner_logo_dark()
        self._scaled_logo = QPixmap()

        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.SplashScreen | Qt.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedSize(560, 320)
        self._center_on_screen()

        # Subtle rising ocean particles (x_norm, y_norm, radius, speed, alpha)
        rng = random.Random(42)
        self._particles = [
            [rng.uniform(0.08, 0.92), rng.uniform(0.15, 0.95),
             rng.uniform(1.2, 3.0), rng.uniform(0.0020, 0.0048), rng.randint(35, 110)]
            for _ in range(22)
        ]

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(33)  # ~30 FPS — smooth & battery-friendly

    def _center_on_screen(self):
        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            self.move(
                geo.x() + (geo.width() - self.width()) // 2,
                geo.y() + (geo.height() - self.height()) // 2,
            )

    @staticmethod
    def _load_trimmed_banner_logo() -> QPixmap:
        return _load_banner_logo_dark()

    def _tick(self):
        self._elapsed_ms += 33
        for pt in self._particles:
            pt[1] -= pt[3]
            if pt[1] < 0.06:
                pt[1] = 0.96
        if self._elapsed_ms >= self._duration_ms and not self._done:
            self._finish()
            return
        self.update()

    def _finish(self):
        if self._done:
            return
        self._done = True
        self._timer.stop()
        self.finished.emit()
        self.close()

    def mousePressEvent(self, event):
        self._finish()

    def keyPressEvent(self, event):
        self._finish()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)

        w, h = self.width(), self.height()
        t = min(1.0, self._elapsed_ms / float(self._duration_ms))

        # Global fade-in (0..0.18) and fade-out (0.86..1.0)
        if t < 0.18:
            alpha = t / 0.18
        elif t > 0.86:
            alpha = max(0.0, (1.0 - t) / 0.14)
        else:
            alpha = 1.0

        # Smooth ease-out cubic scale-up on entry
        enter_t = min(1.0, t / 0.28)
        ease = 1.0 - (1.0 - enter_t) ** 3
        scale = 0.90 + 0.10 * ease

        p.setOpacity(alpha)
        p.translate(w / 2.0, h / 2.0)
        p.scale(scale, scale)
        p.translate(-w / 2.0, -h / 2.0)

        card_rect = QRectF(12, 12, w - 24, h - 24)
        card_path = QPainterPath()
        card_path.addRoundedRect(card_rect, 22, 22)

        # Recessed hardware OLED splash backdrop
        bg_grad = QLinearGradient(card_rect.topLeft(), card_rect.bottomRight())
        bg_grad.setColorAt(0.0, QColor("#141412"))
        bg_grad.setColorAt(0.55, QColor("#1B1E1A"))
        bg_grad.setColorAt(1.0, QColor("#242421"))
        p.fillPath(card_path, bg_grad)

        p.save()
        p.setClipPath(card_path)

        # Ambient radial signal-orange & phosphor glow behind logo
        glow = QRadialGradient(QPointF(w / 2.0, h * 0.40), 230)
        glow.setColorAt(0.0, QColor(242, 84, 27, 46))
        glow.setColorAt(0.5, QColor(183, 211, 168, 22))
        glow.setColorAt(1.0, QColor(20, 20, 18, 0))
        p.fillRect(card_rect, glow)

        # Expanding sonar / water ripples
        cx, cy = w / 2.0, h * 0.40
        for i in range(3):
            phase = (t * 2.2 + i * 0.33) % 1.0
            r = 55.0 + phase * 200.0
            ring_alpha = int((1.0 - phase) * 72)
            p.setPen(QPen(QColor(56, 189, 248, ring_alpha), 1.4))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(cx, cy), r, r * 0.58)

        # Rising ocean particles
        p.setPen(Qt.NoPen)
        for xn, yn, pr, _spd, pa in self._particles:
            p.setBrush(QColor(56, 189, 248, pa))
            p.drawEllipse(QPointF(xn * w, yn * h), pr, pr)

        # Transparent dark-mode SWAMN banner logo directly on dark slate
        logo_box = QRectF(72, h * 0.40 - 52, w - 144, 104)
        if not self._logo_pix.isNull():
            target_sz = (int(logo_box.width()), int(logo_box.height()))
            if self._scaled_logo.isNull() or getattr(self, "_scaled_logo_sz", None) != target_sz:
                self._scaled_logo = self._logo_pix.scaled(
                    target_sz[0], target_sz[1],
                    Qt.KeepAspectRatio, Qt.SmoothTransformation
                )
                self._scaled_logo_sz = target_sz
            scaled = self._scaled_logo
            lx = logo_box.x() + (logo_box.width() - scaled.width()) / 2.0
            ly = logo_box.y() + (logo_box.height() - scaled.height()) / 2.0
            p.drawPixmap(QPointF(lx, ly), scaled)

            # Diagonal shimmer sweep across logo area (0.25..0.72)
            if 0.25 <= t <= 0.72:
                sh_t = (t - 0.25) / 0.47
                sh_x = lx - 70 + sh_t * (scaled.width() + 140)
                sheen = QLinearGradient(QPointF(sh_x - 36, ly), QPointF(sh_x + 36, ly + scaled.height()))
                sheen.setColorAt(0.0, QColor(255, 255, 255, 0))
                sheen.setColorAt(0.5, QColor(56, 189, 248, 55))
                sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
                p.fillRect(QRectF(lx, ly, scaled.width(), scaled.height()), sheen)

        # Subtitle + dynamic status message
        p.setPen(QColor("#F1F5F9"))
        p.setFont(QFont("Segoe UI", 9, QFont.DemiBold))
        p.drawText(QRectF(24, h - 98, w - 48, 20), Qt.AlignCenter,
                   "AUTONOMOUS VESSEL  ·  GROUND CONTROL v4.1")

        if t < 0.30:
            status = "Initializing SWAMN Control Center..."
        elif t < 0.60:
            status = "Loading telemetry, GPS & geofence modules..."
        elif t < 0.85:
            status = "Preparing navigation & command subsystems..."
        else:
            status = "Systems Ready."

        p.setPen(QColor("#8BA3C2"))
        p.setFont(QFont("Segoe UI", 9))
        p.drawText(QRectF(24, h - 74, w - 48, 18), Qt.AlignCenter, status)

        # Sleek animated progress bar
        bar_rect = QRectF(88, h - 44, w - 176, 5)
        bar_bg = QPainterPath()
        bar_bg.addRoundedRect(bar_rect, 2.5, 2.5)
        p.fillPath(bar_bg, QColor("#13233B"))

        prog = min(1.0, t / 0.88)
        if prog > 0.01:
            fill_rect = QRectF(bar_rect.x(), bar_rect.y(),
                               bar_rect.width() * prog, bar_rect.height())
            fill_path = QPainterPath()
            fill_path.addRoundedRect(fill_rect, 2.5, 2.5)
            bar_grad = QLinearGradient(fill_rect.topLeft(), fill_rect.topRight())
            bar_grad.setColorAt(0.0, QColor("#B53609"))
            bar_grad.setColorAt(0.55, QColor("#F2541B"))
            bar_grad.setColorAt(1.0, QColor("#FF652C"))
            p.fillPath(fill_path, bar_grad)

        p.restore()

        # Subtle rotating signal-orange machined rim accent
        conic = QConicalGradient(QPointF(w / 2.0, h / 2.0), -t * 540.0)
        conic.setColorAt(0.0, QColor(242, 84, 27, 210))
        conic.setColorAt(0.18, QColor(183, 211, 168, 120))
        conic.setColorAt(0.45, QColor(51, 55, 49, 130))
        conic.setColorAt(1.0, QColor(242, 84, 27, 210))
        p.setPen(QPen(QBrush(conic), 1.8))
        p.setBrush(Qt.NoBrush)
        p.drawPath(card_path)


# ─────────────────────────────────────────────────────────────────────────────
def main():
    if hasattr(Qt, "AA_ShareOpenGLContexts"):
        QApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)
    if hasattr(Qt, "AA_EnableHighDpiScaling"):
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    if hasattr(Qt, "AA_UseHighDpiPixmaps"):
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    app = QApplication(sys.argv)
    app.setApplicationName("SWAMN Control Center")
    _boot_cfg = load_config()
    apply_theme(_boot_cfg.get("ui_theme", "light"))
    app.setStyleSheet(STYLE)
    icon_pix = _load_logo_pixmap(64, 0)
    if not icon_pix.isNull():
        app.setWindowIcon(QIcon(icon_pix))

    w = SwamnControlCenter()
    splash = SwamnSplashScreen(duration_ms=2200)
    splash.finished.connect(w.show)
    splash.show()

    sys.exit(app.exec_())

    
if __name__ == "__main__":
    main()