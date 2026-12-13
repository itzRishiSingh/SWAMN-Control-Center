#!/usr/bin/env python3
"""
oled_display.py — SWAMN 0.96" 7-Pin SPI OLED Status Display (128x64)
====================================================================
Displays real-time Wi-Fi connection, dynamic IP address, controller URL,
CPU temperature, and GPS fix status on an SSD1306 7-pin SPI OLED.

Hardware Wiring (Raspberry Pi 5 to 7-Pin SPI OLED):
  ┌───────────────┬──────────────────────┬────────────────────────┐
  │ OLED Pin      │ Raspberry Pi 5 Pin   │ Function               │
  ├───────────────┼──────────────────────┼────────────────────────┤
  │ 1. GND        │ Pin 6  (or Pin 25)   │ Ground                 │
  │ 2. VCC        │ Pin 1  (or Pin 17)   │ 3.3V Power             │
  │ 3. D0 (SCLK)  │ Pin 23 (GPIO 11)     │ SPI0 SCLK Clock        │
  │ 4. D1 (MOSI)  │ Pin 19 (GPIO 10)     │ SPI0 MOSI Data         │
  │ 5. RES (RST)  │ Pin 13 (GPIO 27)     │ Display Reset          │
  │ 6. DC         │ Pin 11 (GPIO 17)     │ Data / Command Select  │
  │ 7. CS         │ Pin 24 (GPIO 8)      │ SPI0 CE0 (Chip Select) │
  └───────────────┴──────────────────────┴────────────────────────┘

Zero Conflict:
  All chosen pins (GPIO 10, 11, 8, 17, 27) are completely free and
  do not interfere with BTS7960 Motors, Net Servos, GPS, or Compass.
"""

import os
import sys
import time
import socket
import subprocess
import urllib.request
import json
import logging
from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------------------
# Optional Hardware Drivers (spidev + lgpio)
# ---------------------------------------------------------------------------
try:
    import spidev
    _SPIDEV_OK = True
except ImportError:
    spidev = None
    _SPIDEV_OK = False

try:
    import lgpio
    _LGPIO_OK = True
except ImportError:
    lgpio = None
    _LGPIO_OK = False

# Pin Definitions (BCM GPIO numbers)
PIN_DC   = 17   # Pin 11: Data (1) / Command (0)
PIN_RES  = 27   # Pin 13: Hardware Reset
PIN_CS   = 8    # Pin 24: SPI0 CE0 (Chip Select)
PIN_SCLK = 11   # Pin 23: SPI0 SCLK
PIN_MOSI = 10   # Pin 19: SPI0 MOSI

logging.basicConfig(level=logging.INFO, format="[OLED-SPI] %(message)s")


# ─────────────────────────────────────────────────────────────────────────────
#  7-Pin SPI SSD1306 Hardware Driver
# ─────────────────────────────────────────────────────────────────────────────
class SSD1306_SPI:
    def __init__(self, dc=PIN_DC, res=PIN_RES, cs=PIN_CS, width=128, height=64):
        self.dc = dc
        self.res = res
        self.cs = cs
        self.width = width
        self.height = height
        self.gpio = None
        self.spi = None
        self.connected = False

    def connect(self):
        try:
            # 1. Initialize GPIO via lgpio (Pi 5 uses gpiochip4; Pi 4 uses 0)
            if _LGPIO_OK:
                try:
                    self.gpio = lgpio.gpiochip_open(4)
                except Exception:
                    try:
                        self.gpio = lgpio.gpiochip_open(0)
                    except Exception as e:
                        logging.warning(f"Failed to open gpiochip: {e}")
                        self.gpio = None

            # 2. Initialize Hardware SPI via spidev
            if _SPIDEV_OK:
                try:
                    self.spi = spidev.SpiDev()
                    self.spi.open(0, 0)  # SPI0, CE0
                    self.spi.max_speed_hz = 8000000  # 8 MHz
                    self.spi.mode = 0  # Mode 0 (CPOL=0, CPHA=0)
                    logging.info("Hardware SPI (/dev/spidev0.0) active at 8 MHz.")
                except Exception as e:
                    logging.warning(f"spidev init failed: {e}. Will use bit-bang fallback.")
                    self.spi = None

            # Claim GPIO pins
            if self.gpio is not None:
                # DC and RES are always controlled via GPIO
                try:
                    lgpio.gpio_claim_output(self.gpio, self.dc, 0)
                    lgpio.gpio_claim_output(self.gpio, self.res, 1)
                except Exception as e:
                    logging.warning(f"Error claiming DC/RES pins: {e}")

                # CS, SCLK, MOSI are only claimed for GPIO bit-bang if Hardware SPI failed
                if self.spi is None:
                    try:
                        lgpio.gpio_claim_output(self.gpio, self.cs, 1)
                        lgpio.gpio_claim_output(self.gpio, PIN_SCLK, 0)
                        lgpio.gpio_claim_output(self.gpio, PIN_MOSI, 0)
                    except Exception as e:
                        logging.warning(f"Error claiming bit-bang pins: {e}")

            # 3. Perform Hardware Reset sequence
            self.reset()

            # 4. Initialize SSD1306 registers
            self._init_ssd1306()
            self.connected = True
            logging.info("SSD1306 SPI OLED initialized successfully.")
            return True
        except Exception as exc:
            logging.error(f"OLED connect exception: {exc}")
            self.connected = False
            return False

    def reset(self):
        """Pulse RES pin low for 10ms to reset OLED controller"""
        if self.gpio is not None:
            try:
                lgpio.gpio_write(self.gpio, self.res, 1)
                time.sleep(0.005)
                lgpio.gpio_write(self.gpio, self.res, 0)
                time.sleep(0.015)
                lgpio.gpio_write(self.gpio, self.res, 1)
                time.sleep(0.015)
            except Exception:
                pass

    def _write_bytes(self, is_cmd, data):
        # 1. Select DC (Data = 1, Command = 0)
        if self.gpio is not None:
            try:
                lgpio.gpio_write(self.gpio, self.dc, 0 if is_cmd else 1)
            except Exception:
                pass

        if isinstance(data, int):
            packet = [data]
        else:
            packet = list(data)

        # 2. Hardware SPI (Kernel handles CE0/CS automatically)
        if self.spi is not None:
            try:
                for i in range(0, len(packet), 512):
                    self.spi.writebytes(packet[i:i + 512])
            except Exception as e:
                logging.warning(f"Hardware SPI write error: {e}")
        # 3. Software bit-bang fallback (Manually toggle CS, SCLK, MOSI)
        elif self.gpio is not None:
            try:
                lgpio.gpio_write(self.gpio, self.cs, 0)  # CS Low (Active)
                for b in packet:
                    for bit in range(7, -1, -1):
                        lgpio.gpio_write(self.gpio, PIN_MOSI, (b >> bit) & 1)
                        lgpio.gpio_write(self.gpio, PIN_SCLK, 1)
                        lgpio.gpio_write(self.gpio, PIN_SCLK, 0)
                lgpio.gpio_write(self.gpio, self.cs, 1)  # CS High (Inactive)
            except Exception:
                pass

    def command(self, cmd):
        self._write_bytes(is_cmd=True, data=cmd)

    def _init_ssd1306(self):
        init_seq = [
            0xAE,        # Display OFF
            0xD5, 0x80,  # Set display clock divide ratio / osc frequency
            0xA8, 0x3F,  # Set multiplex ratio (64 lines)
            0xD3, 0x00,  # Set display offset (0)
            0x40,        # Set start line (0)
            0x8D, 0x14,  # Enable charge pump (7.5V)
            0x20, 0x00,  # Horizontal memory addressing mode
            0xA1,        # Segment re-map (col 127 = SEG0)
            0xC8,        # COM Output scan direction (remapped)
            0xDA, 0x12,  # Set COM pins config
            0x81, 0xCF,  # Set contrast (0xCF)
            0xD9, 0xF1,  # Set pre-charge period
            0xDB, 0x40,  # Set VCOMH deselect level
            0xA4,        # Resume to RAM content
            0xA6,        # Normal display (not inverted)
            0xAF         # Display ON
        ]
        for c in init_seq:
            self.command(c)

    def display(self, img):
        if not self.connected:
            return
        try:
            pixels = img.load()
            w, h = self.width, self.height
            buf = bytearray(1024)

            for page in range(8):
                for x in range(w):
                    byte = 0
                    for bit in range(8):
                        y = page * 8 + bit
                        if y < h and pixels[x, y]:
                            byte |= (1 << bit)
                    buf[page * w + x] = byte

            # Set column 0..127 and page 0..7
            self.command(0x21)
            self.command(0)
            self.command(w - 1)
            self.command(0x22)
            self.command(0)
            self.command(7)

            # Transmit 1024 image bytes in data mode
            self._write_bytes(is_cmd=False, data=buf)
        except Exception as exc:
            logging.warning(f"Display write error: {exc}")
            self.connected = False


# ─────────────────────────────────────────────────────────────────────────────
#  System Info & Live Telemetry Helpers
# ─────────────────────────────────────────────────────────────────────────────
def get_ip_address():
    """Retrieve active local IP address connected to Wi-Fi/LAN"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        pass

    try:
        out = subprocess.check_output(["hostname", "-I"], timeout=0.8).decode().strip()
        ips = [ip for ip in out.split() if not ip.startswith("127.") and not ip.startswith("169.254.")]
        if ips:
            return ips[0]
    except Exception:
        pass

    return None

def get_wifi_ssid():
    """Get connected Wi-Fi network SSID"""
    try:
        out = subprocess.check_output(
            ["nmcli", "-t", "-f", "active,ssid", "dev", "wifi"],
            stderr=subprocess.DEVNULL, timeout=0.8
        ).decode().strip()
        for line in out.splitlines():
            if line.startswith("yes:"):
                ssid = line.split(":", 1)[1].strip()
                if ssid:
                    return ssid
    except Exception:
        pass

    try:
        out = subprocess.check_output(
            ["iwgetid", "-r"],
            stderr=subprocess.DEVNULL, timeout=0.8
        ).decode().strip()
        if out:
            return out
    except Exception:
        pass

    return "DISCONNECTED"

def get_cpu_temp():
    try:
        with open("/sys/class/thermal/thermal_zone0/temp", "r") as f:
            return f"{float(f.read().strip()) / 1000.0:.0f}°C"
    except Exception:
        return "--°C"

def get_live_telemetry():
    """Fetch live motor/net command received by phone_controller or motor_server"""
    tel = {
        "last_cmd": "STANDBY",
        "left": 0,
        "right": 0,
        "cmd_time": 0,
        "net_cmd": "IDLE"
    }
    # 1. Try phone_controller (:5000/api/telemetry/live)
    try:
        req = urllib.request.Request("http://127.0.0.1:5000/api/telemetry/live", headers={"User-Agent": "SWAMN-OLED"})
        with urllib.request.urlopen(req, timeout=0.3) as resp:
            data = json.loads(resp.read().decode())
            tel["last_cmd"] = data.get("last_cmd", "STANDBY")
            tel["left"] = data.get("left", 0)
            tel["right"] = data.get("right", 0)
            tel["cmd_time"] = data.get("cmd_time", 0)
            tel["net_cmd"] = data.get("net_cmd", "IDLE")
            return tel
    except Exception:
        pass

    # 2. Fallback to motor_server (:5001/status)
    try:
        req = urllib.request.Request("http://127.0.0.1:5001/status", headers={"User-Agent": "SWAMN-OLED"})
        with urllib.request.urlopen(req, timeout=0.3) as resp:
            data = json.loads(resp.read().decode())
            l = data.get("left", data.get("left_speed", 0))
            r = data.get("right", data.get("right_speed", 0))
            tel["left"] = l
            tel["right"] = r
            if l > 0 and r > 0: tel["last_cmd"] = "^ FORWARD"
            elif l < 0 and r < 0: tel["last_cmd"] = "v REVERSE"
            elif l < 0 and r > 0: tel["last_cmd"] = "< SPIN LEFT"
            elif l > 0 and r < 0: tel["last_cmd"] = "> SPIN RIGHT"
            elif l == 0 and r == 0: tel["last_cmd"] = "STOP"
            if "last_command_time" in data:
                tel["cmd_time"] = data["last_command_time"]
            elif "ms_since_command" in data:
                tel["cmd_time"] = time.time() - (float(data["ms_since_command"]) / 1000.0)
    except Exception:
        pass

    return tel

def get_sensor_data():
    """Fetch GPS fix, satellite count, and compass heading"""
    out = {
        "gps": "GPS:OFFLINE",
        "hdg": "HDG:---"
    }
    try:
        req = urllib.request.Request("http://127.0.0.1:5003/gps", headers={"User-Agent": "SWAMN-OLED"})
        with urllib.request.urlopen(req, timeout=0.3) as resp:
            data = json.loads(resp.read().decode())
            if data.get("fix"):
                out["gps"] = f"GPS:{data.get('sats', 0)}sat"
            else:
                out["gps"] = "GPS:SEARCH"
            
            if data.get("heading_deg") is not None:
                card = data.get("heading_cardinal", "")
                out["hdg"] = f"{int(data['heading_deg'])}° {card}".strip()
    except Exception:
        pass
    return out

def get_server_health_summary():
    """Count how many core SWAMN servers are currently healthy"""
    try:
        req = urllib.request.Request("http://127.0.0.1:5000/api/health", headers={"User-Agent": "SWAMN-OLED"})
        with urllib.request.urlopen(req, timeout=0.4) as resp:
            data = json.loads(resp.read().decode())
            up = sum(1 for v in data.values() if v)
            return f"{up}/{len(data)} OK"
    except Exception:
        return "READY"


_OLED_GLYPH_MAP = str.maketrans({
    "★": "*",
    "▲": "^",
    "▼": "v",
    "◀": "<",
    "◂": "<",
    "▶": ">",
    "▸": ">",
    "⬇": "v",
    "⬆": "^",
    "⏹": "#",
})


def _oled_safe_text(text: str) -> str:
    """Convert Unicode UI symbols/emojis into Pillow-bitmap-safe text (Latin-1)."""
    mapped = str(text or "").translate(_OLED_GLYPH_MAP)
    return mapped.encode("latin-1", errors="ignore").decode("latin-1").strip()


# ─────────────────────────────────────────────────────────────────────────────
#  Render Frame: Live Drive Test vs Pre-Deployment Dashboard
# ─────────────────────────────────────────────────────────────────────────────
def render_screen(ip, ssid, temp, tel, sensors, srv_summary, tick):
    img = Image.new("1", (128, 64), 0)
    draw = ImageDraw.Draw(img)

    now = time.time()
    # Active drive condition: command received in last 3.5 seconds
    cmd_age = now - tel.get("cmd_time", 0)
    is_live_driving = (cmd_age < 3.5) and (
        tel.get("left", 0) != 0 or 
        tel.get("right", 0) != 0 or 
        "STOP" in tel.get("last_cmd", "") or
        "RTH" in tel.get("last_cmd", "")
    )

    # ═════════════════════════════════════════════════════════
    #  MODE A: LIVE DRIVE TEST MONITOR (High Visibility)
    # ═════════════════════════════════════════════════════════
    if is_live_driving:
        # 1. Inverted Header
        draw.rectangle([0, 0, 127, 11], fill=1)
        draw.text((3, 1), "* LIVE DRIVE TEST *", fill=0)
        if tick % 2 == 0:
            draw.rectangle([118, 3, 122, 7], fill=0)

        # 2. Large Directional Command
        cmd = _oled_safe_text(tel.get("last_cmd", "STOP")) or "STOP"
        draw.text((2, 14), f"CMD: {cmd}", fill=1)

        # 3. Live Dual Motor PWM Percentages
        l_spd = tel.get("left", 0)
        r_spd = tel.get("right", 0)
        l_sign = "+" if l_spd > 0 else ""
        r_sign = "+" if r_spd > 0 else ""
        draw.text((2, 26), f"MOT: L:{l_sign}{l_spd}%  R:{r_sign}{r_spd}%", fill=1)

        # 4. Net Winch & Compass Heading
        net = _oled_safe_text(tel.get("net_cmd", "IDLE")) or "IDLE"
        hdg = _oled_safe_text(sensors.get("hdg", "---"))
        draw.text((2, 38), f"NET:{net} {hdg}", fill=1)

        # 5. Bottom Status Divider & IP
        draw.line([0, 50, 127, 50], fill=1)
        ip_disp = ip if ip else "NO IP"
        draw.text((2, 52), f"IP:{ip_disp}", fill=1)
        draw.text((94, 52), _oled_safe_text(f"{temp}"), fill=1)

    # ═════════════════════════════════════════════════════════
    #  MODE B: PRE-DEPLOYMENT READINESS DASHBOARD (Standby)
    # ═════════════════════════════════════════════════════════
    else:
        # 1. Header Bar
        draw.rectangle([0, 0, 127, 11], fill=1)
        draw.text((3, 1), "SWAMN PRE-DEPLOY", fill=0)
        if tick % 2 == 0:
            draw.rectangle([118, 3, 122, 7], fill=0)

        # 2. Wi-Fi SSID
        if ssid and ssid != "DISCONNECTED":
            draw.text((2, 13), _oled_safe_text(f"WiFi: {ssid[:13]}"), fill=1)
        else:
            draw.text((2, 13), "WiFi: SEARCHING...", fill=1)

        # 3. IP Address (Clear & Large)
        if ip:
            draw.text((2, 23), f"IP: {ip}", fill=1)
            draw.text((2, 33), f"URL: :5000  SRV:{srv_summary}", fill=1)
        else:
            draw.text((2, 24), "NO IP ASSIGNED", fill=1)
            draw.text((2, 34), "Connect phone hotspot", fill=1)

        # 4. Motor & Net Readiness
        net = _oled_safe_text(tel.get("net_cmd", "IDLE")) or "IDLE"
        draw.text((2, 43), f"MOT:READY  NET:{net}", fill=1)

        # 5. Bottom Line (GPS Satellite Count & Heading)
        draw.line([0, 52, 127, 52], fill=1)
        gps = _oled_safe_text(sensors.get("gps", "GPS:SEARCH"))
        hdg = _oled_safe_text(sensors.get("hdg", "---"))
        draw.text((2, 54), f"{gps}", fill=1)
        draw.text((70, 54), f"{hdg}", fill=1)

    return img


# ─────────────────────────────────────────────────────────────────────────────
#  Main Loop
# ─────────────────────────────────────────────────────────────────────────────
def main():
    logging.info("Starting SWAMN 7-Pin SPI OLED Pre-Deployment Service...")

    oled = SSD1306_SPI(dc=PIN_DC, res=PIN_RES, cs=PIN_CS)
    if not oled.connect():
        logging.warning("Could not initialize SPI OLED hardware. Will auto-retry in background...")

    tick = 0
    last_retry = 0
    last_slow_poll = 0

    # Cache slow-changing values to keep drive response ultra-fast
    ip = None
    ssid = "DISCONNECTED"
    temp = "--°C"
    sensors = {"gps": "GPS:OFFLINE", "hdg": "---"}
    srv_summary = "READY"

    while True:
        try:
            now = time.time()

            # Reconnection check if OLED was disconnected
            if not oled.connected:
                if now - last_retry > 4.0:
                    last_retry = now
                    oled.connect()

            # Slow poll (every 1.5 seconds) for Wi-Fi, IP, and temperatures
            if now - last_slow_poll > 1.5:
                last_slow_poll = now
                ip = get_ip_address()
                ssid = get_wifi_ssid()
                temp = get_cpu_temp()
                sensors = get_sensor_data()
                srv_summary = get_server_health_summary()

            # Fast poll (every ~120ms) for real-time motor commands
            tel = get_live_telemetry()

            if oled.connected:
                img = render_screen(ip, ssid, temp, tel, sensors, srv_summary, tick)
                oled.display(img)

            tick += 1

            # If driving actively, poll at ~8 Hz (120ms) for zero-lag response.
            # If idle on land, poll at ~3 Hz (300ms) to conserve CPU.
            cmd_age = now - tel.get("cmd_time", 0)
            if cmd_age < 3.5:
                time.sleep(0.12)
            else:
                time.sleep(0.30)

        except KeyboardInterrupt:
            logging.info("OLED service stopped by user.")
            if oled and oled.connected:
                blank = Image.new("1", (128, 64), 0)
                oled.display(blank)
            sys.exit(0)
        except Exception as exc:
            logging.warning(f"OLED loop error: {exc}")
            time.sleep(1.0)


if __name__ == "__main__":
    main()
