# SWAMN Pi Control Center

This folder contains the Raspberry Pi adapter for the SWAMN Control Center.

Instead of duplicating the entire ~3600-line controller, `swamn_pi_launcher.py`
**patches the default IP addresses** and then launches the existing app unchanged —
so any future updates to `pc_controller/swamn_control_center.py` automatically apply here too.

---

## How to Run

```bash
# Default (Pi at 192.168.4.100, ports 5001-5004):
python swamn_pi_launcher.py

# Specify a different Pi IP:
python swamn_pi_launcher.py --rpi-ip 192.168.4.50

# Override individual service URLs:
python swamn_pi_launcher.py --motor-url http://192.168.4.101:5001

# Help:
python swamn_pi_launcher.py --help
```

---

## What Changes vs the Original Controller

| Setting | Original (ESP32) | Raspberry Pi |
|---|---|---|
| Motor URL | `http://192.168.4.101` | `http://192.168.4.100:5001` |
| Net URL | `http://192.168.4.102` | `http://192.168.4.100:5002` |
| GPS URL | `http://192.168.4.103` | `http://192.168.4.100:5003` |
| Camera URL | `http://192.168.4.104` | `http://192.168.4.100:5004` |
| AP URL | `http://192.168.4.1` | *(blank — Pi connects to AP itself)* |

Everything else — the UI, the Live Command AI, the path planner, the dataset tools —
is **100% identical**.

---

## Multi-RPi Mode

If you prefer to spread services across multiple Raspberry Pis
(one per service, like the original ESP32 setup), edit the `RPI_URLS` dict
at the top of `swamn_pi_launcher.py`:

```python
RPI_URLS = {
    "motor_url":  "http://192.168.4.101:5001",
    "net_url":    "http://192.168.4.102:5002",
    "gps_url":    "http://192.168.4.103:5003",
    "camera_url": "http://192.168.4.104:5004",
    "ap_url":     "",
}
```

Or just type the URLs directly in **Settings → Board IP Addresses** after launching.

---

## Requirements

Same as `pc_controller/requirements.txt` — no additional dependencies needed.
