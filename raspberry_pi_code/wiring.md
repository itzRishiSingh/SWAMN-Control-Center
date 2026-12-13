# SWAMN Raspberry Pi — GPIO Wiring Reference

## Single RPi Scenario (all services on one Pi)
One Raspberry Pi replaces ALL ESP32/ESP8266 boards.
Each service runs on a different port.

| Service | Port | Old Device |
|---|---|---|
| Motor tank drive | 5001 | Motor ESP32 (192.168.4.101) |
| Net winch servos | 5002 | Net ESP32 (192.168.4.102) |
| GPS + Compass | 5003 | GPS ESP8266 (192.168.4.103) |
| Camera | 5004 | ESP32-CAM (192.168.4.104) |

The RPi connects to the SWAMN_NET AP (SSID: SWAMN_NET, pw: swamn1234) just like the old boards did.

---

## Motor Controller — BTS7960 Dual H-Bridge

> **Note:** The BTS7960 is the same driver used in the ESP32 sketch.
> It requires PWM (RPWM/LPWM) + enable lines per motor side.

| BTS7960 Pin | RPi GPIO (BCM) | RPi Physical Pin |
|---|---|---|
| L_EN (left enable) | GPIO 25 | Pin 22 |
| R_EN (left enable) | GPIO 24 | Pin 18 |
| LPWM (left reverse PWM) | GPIO 13 | Pin 33 |
| RPWM (left forward PWM) | GPIO 12 | Pin 32 |
| L_EN (right enable) | GPIO 23 | Pin 16 |
| R_EN (right enable) | GPIO 5 | Pin 29 |
| LPWM (right reverse PWM) | GPIO 26 | Pin 37 |
| RPWM (right forward PWM) | GPIO 6 | Pin 31 |
| VCC | 5V | Pin 2 |
| GND | GND | Pin 6 |

```
RPi 40-pin Header (relevant pins):
    [2] 5V ────────→ BTS7960 VCC
    [6] GND ───────→ BTS7960 GND
   [18] GPIO24 ───→ Left  REN
   [22] GPIO25 ───→ Left  LEN
   [32] GPIO12 ───→ Left  RPWM (PWM0)
   [33] GPIO13 ───→ Left  LPWM (PWM1)
   [16] GPIO23 ───→ Right LEN
   [29] GPIO5  ───→ Right REN
   [31] GPIO6  ───→ Right RPWM
   [37] GPIO26 ───→ Right LPWM
```

---

## Net Winch — 2× Continuous Rotation Servos

| Servo | Signal GPIO (BCM) | Physical Pin | VCC | GND |
|---|---|---|---|---|
| S1 (left winch) | GPIO 18 | Pin 12 | 5V Pin 4 | GND Pin 9 |
| S2 (right winch) | GPIO 19 | Pin 35 | 5V Pin 4 | GND Pin 14 |

> **Pulse widths:**
> - 1500 µs = Stop
> - 2000 µs = CW (fast)
> - 1000 µs = CCW (fast)
>
> **Mirrored mount:** To expand the net outward, S1 spins CW (2000µs)
> and S2 spins CCW (1000µs) simultaneously. This is configured in net_server.py.

---

## GPS & Compass — HGLRC M100 PRO (u-blox 10th Gen M10 + QMC5883L)

The HGLRC M100 PRO integrates both the multi-constellation GNSS receiver and the QMC5883L digital compass into a single 6-pin connector.

| HGLRC M100 PRO Pin | Wire Color (Typical) | RPi Physical Pin | RPi GPIO (BCM) / Function | Notes |
|---|---|---|---|---|
| **VCC** | Red | **Pin 2** (or 4) | 5V Power | Input: 3.6V–5.5V |
| **GND** | Black | **Pin 6** (or 9, 14, 20) | Ground | Common Ground |
| **TX** | White / Yellow | **Pin 10** | **GPIO 15** (UART RXD0) | GPS Transmit → Pi Receive |
| **RX** | Green | **Pin 8** | **GPIO 14** (UART TXD0) | Pi Transmit → GPS Receive |
| **SCL** | Blue | **Pin 5** | **GPIO 3** (I2C1 SCL) | Compass I2C Clock |
| **SDA** | Orange | **Pin 3** | **GPIO 2** (I2C1 SDA) | Compass I2C Data |

> **Serial Configuration:**
> - Port: `/dev/serial0` (or `/dev/ttyAMA0`)
> - Baud rate: **115200** (auto-detected fallback: 38400, 9600)
> - Rate: 5 Hz high-rate navigation via UBX-CFG-RATE
> - Compass I2C address: `0x0D` on bus 1

Verify compass detection with: `sudo i2cdetect -y 1`  (shows `0d` in grid).

---

## OLED Display — 0.96" 7-Pin SPI OLED (SSD1306 128x64)

The 7-pin SPI OLED uses Hardware SPI0 (8 MHz) with automatic lgpio bit-bang fallback.

| OLED Pin | RPi Physical Pin | RPi GPIO (BCM) | Function |
|---|---|---|---|
| **GND** | **Pin 25** (or 6, 9) | Ground | Common Ground |
| **VCC** | **Pin 1** (or 17) | 3.3V Power | Display Power |
| **D0 (SCLK)** | **Pin 23** | **GPIO 11** | SPI0 SCLK Clock |
| **D1 (MOSI)** | **Pin 19** | **GPIO 10** | SPI0 MOSI Data |
| **RES (RST)** | **Pin 13** | **GPIO 27** | Display Reset |
| **DC** | **Pin 11** | **GPIO 17** | Data / Command Select |
| **CS** | **Pin 24** | **GPIO 8** | SPI0 CE0 (Chip Select) |

---

## Camera — RPi Camera Module V2/V3 or USB Webcam

- **CSI Camera:** Connect via the ribbon cable to the Pi 5 **CAMERA** port.
- **USB Webcam:** Plug into any USB 3.0 port (default: `/dev/video0`).

---

## Complete 40-Pin GPIO Collision-Free Allocation Map

```
Raspberry Pi 5 Header (40 Pins):
  Pin  1: 3.3V Power          ──────→ OLED VCC
  Pin  2: 5.0V Power          ──────→ HGLRC M100 PRO VCC
  Pin  3: GPIO  2 (I2C1 SDA)  ──────→ HGLRC M100 PRO SDA
  Pin  4: 5.0V Power          ──────→ Servos VCC (S1 & S2)
  Pin  5: GPIO  3 (I2C1 SCL)  ──────→ HGLRC M100 PRO SCL
  Pin  6: Ground              ──────→ BTS7960 GND
  Pin  8: GPIO 14 (UART TXD)  ──────→ HGLRC M100 PRO RX
  Pin  9: Ground              ──────→ Servo S1 GND
  Pin 10: GPIO 15 (UART RXD)  ──────→ HGLRC M100 PRO TX
  Pin 11: GPIO 17             ──────→ OLED DC
  Pin 12: GPIO 18 (PWM0)      ──────→ Net Servo S1 Signal
  Pin 13: GPIO 27             ──────→ OLED RES
  Pin 14: Ground              ──────→ Servo S2 GND
  Pin 16: GPIO 23             ──────→ BTS7960 Right LEN
  Pin 18: GPIO 24             ──────→ BTS7960 Left REN
  Pin 19: GPIO 10 (SPI0 MOSI) ──────→ OLED D1 (MOSI)
  Pin 20: Ground              ──────→ HGLRC M100 PRO GND
  Pin 22: GPIO 25             ──────→ BTS7960 Left LEN
  Pin 23: GPIO 11 (SPI0 SCLK) ──────→ OLED D0 (SCLK)
  Pin 24: GPIO  8 (SPI0 CE0)  ──────→ OLED CS
  Pin 25: Ground              ──────→ OLED GND
  Pin 29: GPIO  5             ──────→ BTS7960 Right REN
  Pin 31: GPIO  6 (PWM)       ──────→ BTS7960 Right RPWM
  Pin 32: GPIO 12 (PWM0)      ──────→ BTS7960 Left RPWM
  Pin 33: GPIO 13 (PWM1)      ──────→ BTS7960 Left LPWM
  Pin 35: GPIO 19 (PWM1)      ──────→ Net Servo S2 Signal
  Pin 37: GPIO 26             ──────→ BTS7960 Right LPWM
```

> [!NOTE]
> All 40 pins are verified 100% collision-free. None of the motor, servo, GPS, compass, or OLED lines overlap.

---

## WiFi Connection

The RPi connects to the existing SWAMN_NET access point as a **station** (client).
Configure using:
```bash
sudo nmcli dev wifi connect "SWAMN_NET" password "swamn1234"
```
Or edit `/etc/wpa_supplicant/wpa_supplicant.conf` for older Pi OS versions.

Set a **static IP** (e.g. 192.168.4.100) in the router/AP DHCP reservations,
or configure it in `/etc/dhcpcd.conf`:
```
interface wlan0
static ip_address=192.168.4.100/24
static routers=192.168.4.1
static domain_name_servers=8.8.8.8
```
