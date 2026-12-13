#!/usr/bin/env python3
"""
calibrate_compass.py — Interactive SWAMN Compass & Bow Alignment Wizard
======================================================================
Runs against the live gps_server (http://127.0.0.1:5003) over SSH so there
is zero I2C conflict and all settings persist in compass_calib.json.

Steps:
  1. 360-degree hard-iron / soft-iron spin calibration (removes motor/wire interference)
  2. Clockwise rotation direction check (fixes upside-down sensor axis)
  3. Front-of-bot ("bow") alignment (aligns boat nose to North or phone compass)
"""

import argparse
import json
import os
import sys
import threading
import time
import urllib.parse
import urllib.request


def api_get(base_url: str, path: str, timeout: float = 3.0) -> dict:
    url = base_url.rstrip("/") + path
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def signed_delta(new_deg: float, old_deg: float) -> float:
    return ((new_deg - old_deg + 180.0) % 360.0) - 180.0


def main():
    parser = argparse.ArgumentParser(description="SWAMN Interactive Compass Calibration Wizard")
    parser.add_argument("--url", default="http://127.0.0.1:5003", help="gps_server base URL")
    args = parser.parse_args()
    base_url = args.url

    print("\n============================================================")
    print("   SWAMN Compass Calibration & Front-of-Bot Alignment")
    print("============================================================")

    try:
        comp = api_get(base_url, "/compass")
    except Exception as e:
        print(f"\n[ERROR] Could not reach gps_server at {base_url}: {e}")
        print("Make sure swamn-gps is running:  sudo systemctl status swamn-gps")
        sys.exit(1)

    if not comp.get("compass_ok"):
        print("\n[ERROR] Compass not detected (compass_ok=false).")
        print("Check I2C wiring (Pin 3 SDA / Pin 5 SCL) and run: sudo i2cdetect -y 1")
        sys.exit(1)

    cal = comp.get("calibration", {})
    print(f"Live heading : {comp.get('heading_deg')} deg ({comp.get('heading_cardinal')})")
    print(f"Current cal  : offset=({cal.get('offset_x')}, {cal.get('offset_y')}) "
          f"bow_offset={cal.get('heading_offset', 0.0)} deg  invert={cal.get('invert', False)}")

    # ── STEP 1: 360° Magnetic Spin Calibration ─────────────────────────
    print("\n--- STEP 1: 360-Degree Magnetic Interference Calibration ---")
    print("Removes magnetic bias from motors, batteries, and metal frames.")
    ans = input("Run 360-degree spin calibration? [Y/n]: ").strip().lower()
    if ans in ("", "y", "yes"):
        api_get(base_url, "/compass/calibrate?cmd=start")
        print("\nSLOWLY rotate the entire boat flat 360 degrees (2 full turns, ~15 sec).")
        print("Keep it level and away from large iron tables/walls.")
        print("Press ENTER when finished spinning...", flush=True)

        def _print_spin_status():
            try:
                st = api_get(base_url, "/compass/calibrate?cmd=status")
                mn = st.get("min", {})
                mx = st.get("max", {})
                line = (
                    f"  Samples: {st.get('samples', 0):4d} | "
                    f"X:[{mn.get('x')}..{mx.get('x')}]  "
                    f"Y:[{mn.get('y')}..{mx.get('y')}]"
                )
                sys.stdout.write(f"\r{line:<64}")
                sys.stdout.flush()
            except Exception:
                pass

        if os.name != "nt":
            import select
            while True:
                _print_spin_status()
                rlist, _, _ = select.select([sys.stdin], [], [], 0.3)
                if rlist:
                    sys.stdin.readline()
                    break
        else:
            stop_evt = threading.Event()

            def _poll_spin():
                while not stop_evt.is_set():
                    _print_spin_status()
                    stop_evt.wait(0.35)

            t = threading.Thread(target=_poll_spin, daemon=True)
            t.start()
            input()
            stop_evt.set()
            t.join(timeout=1.0)

        print("\nStopping calibration and saving...", flush=True)
        try:
            res = api_get(base_url, "/compass/calibrate?cmd=stop", timeout=5.0)
            if res.get("status") == "ok":
                c = res.get("calibration", {})
                print(f"[OK] Saved hard/soft-iron cal: offset_x={c.get('offset_x')}, "
                      f"offset_y={c.get('offset_y')}, scale_x={c.get('scale_x')}, scale_y={c.get('scale_y')}")
            else:
                print(f"[WARN] Calibration incomplete: {res.get('message')}")
        except Exception as e:
            print(f"[ERROR] Failed to stop/save calibration: {e}")
            print("Check service logs:  tail -n 30 ~/SWAMNcodes/raspberry_pi_code/logs/gps.log")

    # ── STEP 2: Clockwise Direction Check ──────────────────────────────
    print("\n--- STEP 2: Clockwise Rotation Direction Check ---")
    print("Ensures turning the boat RIGHT makes heading INCREASE (N->E->S->W).")
    ans = input("Check rotation direction? [Y/n]: ").strip().lower()
    if ans in ("", "y", "yes"):
        time.sleep(0.5)
        c0 = api_get(base_url, "/compass")
        h0 = float(c0.get("heading_deg", 0.0))
        print(f"Starting heading: {h0:.1f} deg ({c0.get('heading_cardinal')})")
        input("Hold the boat steady, then turn its front ~90 degrees to the RIGHT (clockwise) and press ENTER...")
        time.sleep(0.6)
        c1 = api_get(base_url, "/compass")
        h1 = float(c1.get("heading_deg", 0.0))
        delta = signed_delta(h1, h0)
        print(f"New heading: {h1:.1f} deg ({c1.get('heading_cardinal')})  |  Change: {delta:+.1f} deg")

        if delta < -25.0:
            print("\n[DETECTED] Heading DECREASED when turning right! Sensor axes are flipped (upside down).")
            flip = input("Flip CW/CCW direction now? [Y/n]: ").strip().lower()
            if flip in ("", "y", "yes"):
                res = api_get(base_url, "/compass/calibrate?cmd=invert")
                print(f"[OK] Direction inverted (invert={res.get('calibration', {}).get('invert')}).")
        elif delta > 25.0:
            print("[OK] Heading increased when turning clockwise — direction is correct!")
        else:
            print("[INFO] Small angle change detected (<25 deg). Skipping auto-invert.")
            manual_flip = input("Do you want to flip CW/CCW anyway? [y/N]: ").strip().lower()
            if manual_flip in ("y", "yes"):
                res = api_get(base_url, "/compass/calibrate?cmd=invert")
                print(f"[OK] Direction inverted (invert={res.get('calibration', {}).get('invert')}).")

    # ── STEP 3: Front-of-Bot (Bow) Alignment ───────────────────────────
    print("\n--- STEP 3: Front-of-Bot (Bow) Alignment ---")
    print("This tells the Pi where the FRONT nose of the boat is pointing.")
    print("  Option A: Point the front of the boat directly at TRUE NORTH (0 deg) and press ENTER.")
    print("  Option B: Lay your phone (Compass app) flat on the boat facing the front,")
    print("            then type the degree number your phone shows (e.g. 142).")

    comp_now = api_get(base_url, "/compass")
    print(f"\nCurrent bot reading: {comp_now.get('heading_deg')} deg ({comp_now.get('heading_cardinal')})")
    target_str = input("Enter true compass angle the front is pointing at [default 0 = North, 's' to skip]: ").strip()

    if target_str.lower() not in ("s", "skip"):
        try:
            target_deg = float(target_str) if target_str else 0.0
            qs = urllib.parse.urlencode({"cmd": "align", "target": target_deg})
            res = api_get(base_url, f"/compass/calibrate?{qs}")
            if res.get("status") == "ok":
                print(f"[OK] Front aligned to {target_deg:.1f} deg!")
                print(f"     Saved heading_offset = {res.get('heading_offset')} deg")
                print(f"     Verified live heading = {res.get('new_heading_deg')} deg")
            else:
                print(f"[ERROR] Align failed: {res}")
        except ValueError:
            print("[WARN] Invalid number entered; skipping alignment.")

    # ── STEP 4: Live Verification Monitor ──────────────────────────────
    print("\n--- Verification: Rotate boat around to confirm N(0) E(90) S(180) W(270) ---")
    print("Press Ctrl+C to exit.\n")
    try:
        while True:
            c = api_get(base_url, "/compass")
            g = api_get(base_url, "/gps")
            hdg = float(c.get('heading_deg') or 0.0)
            card = str(c.get('heading_cardinal') or '--')
            fused = float(g.get('fused_heading_deg') or 0.0)
            course = float(g.get('gps_course_deg') or 0.0)
            sys.stdout.write(
                f"\r  Front Heading: {hdg:6.1f} deg ({card:2s}) | "
                f"Fused: {fused:6.1f} deg | "
                f"GPS Course: {course:6.1f} deg   "
            )
            sys.stdout.flush()
            time.sleep(0.2)
    except KeyboardInterrupt:
        print("\n\nDone! Settings are permanently saved to compass_calib.json.")


if __name__ == "__main__":
    main()
