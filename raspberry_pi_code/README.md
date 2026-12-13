# SWAMN Raspberry Pi Code

This folder contains Python replacements for all four ESP32/ESP8266 Arduino sketches.
Each script runs as a standalone Flask HTTP server and exposes **the exact same REST API**
as the original board — so the existing PC controller works without any change to its logic,
only the IP addresses need to be updated.

---

## Quick Start

```bash
# 1. Flash Raspberry Pi OS (64-bit, Bookworm)
# 2. Clone / copy this folder onto the Pi
# 3. Run setup (once):
chmod +x setup.sh && ./setup.sh

# 4. Start all servers (or they auto-start after reboot):
./launch_all.sh
```

---

## Architecture

```
Your PC / Phone  ──WiFi──→  SWAMN_NET AP  ──WiFi──→  Raspberry Pi
                                                          ├─ phone_controller.py :5000
                                                          ├─ motor_server.py     :5001
                                                          ├─ net_server.py       :5002
                                                          ├─ gps_server.py       :5003
                                                          ├─ camera_server.py    :5004
                                                          ├─ tile_server.py      :5005
                                                          └─ oled_display.py     (SPI0)
```

The RPi connects to the SWAMN_NET access point just like the ESP boards did.
Set a static IP (e.g. `192.168.4.100`) via the AP's DHCP reservation or in `/etc/dhcpcd.conf`.

---

## Files

| File | Description |
|---|---|
| `phone_controller.py` | Mobile ground station web UI & reverse proxy (`:5000`) |
| `motor_server.py` | Tank drive via BTS7960 H-bridge, RTH, loiter, patrol, geofence, watchdogs (`:5001`) |
| `net_server.py` | 2× continuous-rotation servo winch, extension tracker, 5s auto-stop (`:5002`) |
| `gps_server.py` | u-blox M10 / NEO-6M GPS + QMC5883L compass, EKF smoothing, path recording (`:5003`) |
| `camera_server.py` | RPi CSI / USB Webcam JPEG capture, MJPEG stream, optional YOLO detect (`:5004`) |
| `tile_server.py` | Offline OSM map tile cache/proxy (`:5005`) |
| `oled_display.py` | 0.96" 7-pin SPI SSD1306 status display driver |
| `pi_shared.py` | Shared pure-Python Kalman2D EKF, PID, SlewLimiter, TelemetryLogger, geo math |
| `agps_loader.py` | Assisted GPS UBX time/position & AssistNow injector |
| `calibrate_compass.py` | Interactive QMC5883L 360° & bow-alignment CLI wizard |
| `test_left_motor.py` | Bench test script for left BTS7960 motor channel |
| `launch_all.sh` | Start all 7 services in background |
| `stop_all.sh` | Stop all services |
| `setup.sh` | Full install: apt packages, pip, interfaces, systemd services |
| `setup_wifi.sh` | NetworkManager home Wi-Fi + `SWAMN_NET` fallback AP config |
| `install_autostart.sh` | Install, enable, and start all 7 systemd services |
| `uninstall_autostart.sh` | Stop, disable, and remove all systemd services |
| `wiring.md` | GPIO pinout diagrams for all hardware |
| `requirements.txt` | pip dependencies |

---

## API Reference

### Phone Web Controller `:5000`
```
GET  /                  → Mobile ground station UI (HTML)
GET  /api/health        → {motor, net, gps, camera} boolean status
GET  /api/telemetry/live
GET  /api/drive, /api/stop, /api/estop/clear, /api/status
GET/POST /api/home/set, /api/home/get, /api/rth, /api/rth/cancel
GET/POST /api/failsafe, /api/failsafe/ping, /api/trim, /api/loiter, /api/patrol
GET/POST /api/cruise, /api/heading_hold, /api/orbit, /api/geofence/*
GET  /api/net, /api/gps, /api/compass, /api/compass/calibrate
GET  /api/path, /api/path/clear, /api/export/gpx
GET  /cam/capture, /cam/stream
```

### Motor Server `:5001`
```
GET/POST /drive?left=-100..100&right=-100..100
GET/POST /drive/timed?left=N&right=N&ms=N
GET/POST /stop[?estop=1] | /estop | /estop/clear
GET      /status | /ping → JSON
GET/POST /home/set[?lat=X&lon=Y]
GET      /home/get
GET/POST /rth | /rth/cancel
GET/POST /loiter[?lat=X&lon=Y&radius=R] | /loiter/cancel | /loiter/status
POST     /patrol | GET/POST /patrol/cancel | GET /patrol/status
GET/POST /failsafe | /failsafe/ping | /trim?val=-20..20
GET/POST /heading_hold | /cruise | /orbit
GET/POST /geofence/set | /geofence/off | GET /geofence/status
GET      /telemetry | /telemetry/export
```

### Net Winch Server `:5002`
```
GET /net?cmd=expand|contract|expand1|contract1|expand2|contract2|stop
GET /net/speed?s1=N&s2=N
GET /net/s1?speed=N  |  /net/s2?speed=N
GET /net/position    |  /net/calibrate?mm_per_sec=N  |  /net/reset_position
GET /status | /ping
```

### GPS Server `:5003`
```
GET  /gps | /gps/smooth | /status | /ping → {device,fix,lat,lon,smooth_lat,smooth_lon,...}
GET  /gps/quality | /gps/config
GET  /compass | GET/POST /compass/calibrate?cmd=status|start|stop|align|offset|invert|declination|reset
GET  /record/start?clear=1  |  /record/stop
GET  /path  |  /path/clear  |  /export/gpx
POST /waypoints | GET /waypoints/next | /waypoints/done | /waypoints/clear
GET  /geofence/set?lat=X&lon=Y&radius=R | GET/POST /geofence/off | GET /geofence/status
```

### Camera Server `:5004`
```
GET /capture         → JPEG bytes (image/jpeg)
GET /stream          → MJPEG live stream
GET /detect          → YOLOv8/YOLO detection JSON
GET /save            → save latest JPEG to ~/captures
GET /config          → query/update ?fps=N&quality=N
GET /status | /ping  → {camera_ok, resolution, ip, ms_uptime, ...}
```

### Tile Cache Server `:5005`
```
GET /tiles/<z>/<x>/<y>.png
GET /tiles/preload?lat=X&lon=Y&radius_km=R&zoom=Z
GET /tiles/status | /ping | /status
```

---

## PC Controller Setup

Open **SWAMN Control Center**, go to **Settings → Board IP Addresses** and set:

| Board | URL |
|---|---|
| Motor ESP32 | `http://192.168.4.100:5001` |
| Net ESP32 | `http://192.168.4.100:5002` |
| GPS ESP8266 | `http://192.168.4.100:5003` |
| ESP32-CAM | `http://192.168.4.100:5004` |
| AP ESP32 | *(leave blank — RPi connects to AP itself)* |

Or use the **pi_control_center** folder which has these as defaults.

---

## Testing Without Hardware (Mock Mode)

Every server has a `--mock` flag that simulates hardware without GPIO/camera:
```bash
python3 phone_controller.py --port 5000 --mock
python3 motor_server.py     --mock --port 5001
python3 net_server.py       --mock --port 5002
python3 gps_server.py       --mock --port 5003
python3 camera_server.py    --mock --port 5004
python3 tile_server.py      --mock --port 5005
```
This lets you test the full PC ↔ Pi communication on any machine.

---

## Wiring

See [`wiring.md`](wiring.md) for full GPIO pinout diagrams and connection instructions.

---

## Auto-Start (systemd)

The `setup.sh` (or `install_autostart.sh`) script installs seven systemd services:
```bash
sudo systemctl status swamn-phone
sudo systemctl status swamn-motor
sudo systemctl status swamn-net
sudo systemctl status swamn-gps
sudo systemctl status swamn-camera
sudo systemctl status swamn-tile
sudo systemctl status swamn-oled

# View live logs:
journalctl -u swamn-motor -f
```

Services restart automatically on crash and start on boot.
