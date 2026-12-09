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
Your PC  ──WiFi──→  SWAMN_NET AP  ──WiFi──→  Raspberry Pi
                                               ├─ motor_server.py   :5001
                                               ├─ net_server.py     :5002
                                               ├─ gps_server.py     :5003
                                               └─ camera_server.py  :5004
```

The RPi connects to the SWAMN_NET access point just like the ESP boards did.
Set a static IP (e.g. `192.168.4.100`) via the AP's DHCP reservation or in `/etc/dhcpcd.conf`.

---

## Files

| File | Description |
|---|---|
| `motor_server.py` | Tank drive via BTS7960 H-bridge, RTH navigation, watchdog |
| `net_server.py` | 2× continuous-rotation servo winch, 5s auto-stop |
| `gps_server.py` | NEO-6M GPS + QMC5883L compass, path recording |
| `camera_server.py` | RPi Camera Module JPEG capture |
| `launch_all.sh` | Start all 4 servers in background |
| `stop_all.sh` | Stop all servers |
| `setup.sh` | Full install: apt packages, pip, interfaces, systemd services |
| `wiring.md` | GPIO pinout diagrams for all hardware |
| `requirements.txt` | pip dependencies |

---

## API Reference

### Motor Server `:5001`
```
GET /drive?left=-100..100&right=-100..100
GET /stop
GET /status          → JSON
GET /ping            → same as /status
GET /home/set?lat=X&lon=Y
GET /home/get
GET /rth             → trigger Return-To-Home
GET /rth/cancel
```

### Net Winch Server `:5002`
```
GET /net?cmd=expand
GET /net?cmd=contract
GET /net?cmd=expand1 / contract1  (S1 only)
GET /net?cmd=expand2 / contract2  (S2 only)
GET /net?cmd=stop
GET /status
```

### GPS Server `:5003`
```
GET /gps             → {fix,lat,lon,sats,hdop,speed_kmph,heading_deg,...}
GET /compass         → {heading_deg,heading_cardinal,compass_ok,...}
GET /record/start?clear=1
GET /record/stop
GET /path            → {points:[{lat,lon,ms},...]}
GET /path/clear
GET /status | /ping
```

### Camera Server `:5004`
```
GET /capture         → JPEG bytes (image/jpeg)
GET /status          → {camera_ok, resolution, ip, ms_uptime}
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
python3 motor_server.py  --mock --port 5001
python3 net_server.py    --mock --port 5002
python3 gps_server.py    --mock --port 5003
python3 camera_server.py --mock --port 5004
```
This lets you test the full PC ↔ Pi communication on any machine.

---

## Wiring

See [`wiring.md`](wiring.md) for full GPIO pinout diagrams and connection instructions.

---

## Auto-Start (systemd)

The `setup.sh` script installs four systemd services:
```bash
sudo systemctl status swamn-motor
sudo systemctl status swamn-net
sudo systemctl status swamn-gps
sudo systemctl status swamn-camera

# View live logs:
journalctl -u swamn-motor -f
```

Services restart automatically on crash and start on boot.
