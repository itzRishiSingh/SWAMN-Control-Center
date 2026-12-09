"""
swamn_pi_launcher.py — SWAMN Control Center adapted for Raspberry Pi
====================================================================

This launcher reuses the existing swamn_control_center.py without touching
it.  It patches the DEFAULT_CONFIG with Raspberry Pi port-based URLs before
the main window is created, so the app connects to the RPi services on their
respective ports (:5001–:5004) instead of separate ESP32 board IPs.

Usage:
    python swamn_pi_launcher.py

    # Override the RPi IP at runtime:
    python swamn_pi_launcher.py --rpi-ip 192.168.4.100

    # Single-RPi mode is the default.
    # For multi-RPi mode (each service on its own Pi), edit RPI_URLS below.

Configuration:
    Edit the RPI_URLS dict at the top of this file to match your network.
    The launcher merges these into DEFAULT_CONFIG before the window opens.

Requirements:
    - Python 3.9+
    - Same PyQt5 + other dependencies as the original pc_controller
    - Run from inside the pi_control_center/ folder, or provide --controller-path

Author: SWAMN Project
"""

import sys
import os
import argparse
from pathlib import Path

# ─────────────────────────────────────────────────────────────────────────────
#  Configuration — edit these to match your RPi network addresses
# ─────────────────────────────────────────────────────────────────────────────

# Single-RPi scenario: all services on one Pi at different ports
# Change the IP to your Raspberry Pi's address on SWAMN_NET
DEFAULT_RPI_IP = "192.168.4.100"

RPI_URLS = {
    "motor_url":  f"http://{DEFAULT_RPI_IP}:5001",   # motor_server.py
    "net_url":    f"http://{DEFAULT_RPI_IP}:5002",   # net_server.py
    "gps_url":    f"http://{DEFAULT_RPI_IP}:5003",   # gps_server.py
    "camera_url": f"http://{DEFAULT_RPI_IP}:5004",   # camera_server.py
    "ap_url":     "",                                  # No separate AP board
                                                       # (RPi connects to AP itself)
}

# ─────────────────────────────────────────────────────────────────────────────
#  Multi-RPi scenario (uncomment and set IPs if using separate Pis per service)
# ─────────────────────────────────────────────────────────────────────────────
# RPI_URLS = {
#     "motor_url":  "http://192.168.4.101:5001",
#     "net_url":    "http://192.168.4.102:5002",
#     "gps_url":    "http://192.168.4.103:5003",
#     "camera_url": "http://192.168.4.104:5004",
#     "ap_url":     "",
# }

# ─────────────────────────────────────────────────────────────────────────────
#  Argument parsing
# ─────────────────────────────────────────────────────────────────────────────

def parse_args():
    p = argparse.ArgumentParser(
        description="SWAMN Control Center — Raspberry Pi Launcher"
    )
    p.add_argument(
        "--rpi-ip",
        default=None,
        metavar="IP",
        help=f"Override the Raspberry Pi IP address (default: {DEFAULT_RPI_IP})",
    )
    p.add_argument(
        "--controller-path",
        default=None,
        metavar="PATH",
        help="Path to the pc_controller directory (auto-detected if not given)",
    )
    p.add_argument(
        "--motor-url",    default=None, help="Override motor server URL"
    )
    p.add_argument(
        "--net-url",      default=None, help="Override net winch server URL"
    )
    p.add_argument(
        "--gps-url",      default=None, help="Override GPS server URL"
    )
    p.add_argument(
        "--camera-url",   default=None, help="Override camera server URL"
    )
    return p.parse_args()


# ─────────────────────────────────────────────────────────────────────────────
#  Locate the existing pc_controller directory
# ─────────────────────────────────────────────────────────────────────────────

def find_controller_path(override: str | None) -> Path:
    if override:
        p = Path(override).resolve()
        if not p.exists():
            sys.exit(f"[ERROR] Controller path does not exist: {p}")
        return p

    # Try relative paths from this file
    candidates = [
        Path(__file__).resolve().parent.parent / "pc_controller",
        Path(__file__).resolve().parent / "pc_controller",
        Path("../pc_controller").resolve(),
    ]
    for c in candidates:
        if (c / "swamn_control_center.py").exists():
            return c

    sys.exit(
        "[ERROR] Could not find pc_controller/swamn_control_center.py.\n"
        "Run this script from the SWAMNcodes/ directory, or pass --controller-path."
    )


# ─────────────────────────────────────────────────────────────────────────────
#  Main — patch defaults and launch
# ─────────────────────────────────────────────────────────────────────────────

def main():
    args = parse_args()

    # Build effective URL map
    urls = dict(RPI_URLS)

    # Apply --rpi-ip override (rebuilds all port-based URLs)
    if args.rpi_ip:
        base = args.rpi_ip.rstrip("/")
        urls["motor_url"]  = f"http://{base}:5001"
        urls["net_url"]    = f"http://{base}:5002"
        urls["gps_url"]    = f"http://{base}:5003"
        urls["camera_url"] = f"http://{base}:5004"

    # Apply individual URL overrides
    for key, flag_val in [
        ("motor_url",  args.motor_url),
        ("net_url",    args.net_url),
        ("gps_url",    args.gps_url),
        ("camera_url", args.camera_url),
    ]:
        if flag_val:
            urls[key] = flag_val

    # Resolve controller path and add to sys.path
    ctrl_path = find_controller_path(args.controller_path)
    sys.path.insert(0, str(ctrl_path))

    print("=" * 58)
    print("  SWAMN Control Center — Raspberry Pi Mode")
    print("=" * 58)
    print(f"  Motor   → {urls['motor_url']}")
    print(f"  Net     → {urls['net_url']}")
    print(f"  GPS     → {urls['gps_url']}")
    print(f"  Camera  → {urls['camera_url']}")
    if urls.get("ap_url"):
        print(f"  AP      → {urls['ap_url']}")
    else:
        print("  AP ESP32 → (none — RPi connects to AP directly)")
    print("=" * 58)

    # ── Monkey-patch DEFAULT_CONFIG before the module initialises the UI ──
    import swamn_control_center as scc  # type: ignore  (path added dynamically above)

    # Update the module-level DEFAULT_CONFIG dict with RPi URLs
    for key, val in urls.items():
        scc.DEFAULT_CONFIG[key] = val

    # Also patch the window title so it's clear this is Pi mode
    _orig_title = "SWAMN Control Center"
    scc._PI_MODE = True  # optional flag scripts can check

    # ── Launch the existing app unchanged ──────────────────────────────
    scc.main()


if __name__ == "__main__":
    main()
