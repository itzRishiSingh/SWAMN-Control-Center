# SWAMN Two-ESP32 + LoRa Setup & Wiring Guide

This architecture replaces the school-issued Raspberry Pi 5 completely with **2× ESP32 DevKit V1** boards + **2× EBYTE E220-900T22D LoRa modules** (OLED and Net Winch servos removed to keep GPIO headers clean with plenty of spare pins):

1. **[SWAMN_Boat_ESP32](SWAMN_Boat_ESP32/SWAMN_Boat_ESP32.ino)** — Onboard the boat: reads M100 PRO GPS (UBX + NMEA) & QMC5883L compass, drives dual BTS7960 motors (with slew limiter & deadman failsafe), executes RTH / Virtual Anchor / 32-waypoint missions / Geofence locally, and communicates over LoRa (or ESP-NOW for desk testing).
2. **[SWAMN_Remote_ESP32](SWAMN_Remote_ESP32/SWAMN_Remote_ESP32.ino)** — On shore: bridges LoRa ↔ Wi-Fi SoftAP (`SWAMN_NET`, `http://192.168.4.1`), serves the mobile touch ground-station dashboard over HTTP + WebSocket (port 81) with zero external Arduino libraries, and supports an optional physical E-STOP push-button.

---

## 1. Boat ESP32 Pinout (`SWAMN_Boat_ESP32`)

> **Important:** `GPIO 12` (boot strapping pin) and `GPIO 6–11` (internal flash) are deliberately unused. Input-only pins (`34`, `35`, `36`) are used strictly as inputs. Spare bidirectional pins like **`GPIO 18`**, **`GPIO 19`**, **`GPIO 39`**, **`GPIO 2`** remain completely free!

| Module | Signal | Boat ESP32 Pin | Notes |
|---|---|---|---|
| **HGLRC M100 PRO** | `VCC` | `5V / VIN` | 5V supply (3.6V–5.5V) |
| **HGLRC M100 PRO** | `GND` | `GND` | Common ground |
| **HGLRC M100 PRO** | `TX` | `GPIO 35` | `Serial1` RX @ 115200 (input-only pin) |
| **HGLRC M100 PRO** | `RX` | `GPIO 4` | `Serial1` TX @ 115200 |
| **HGLRC M100 PRO** | `SDA` | `GPIO 21` | Hardware I2C SDA (QMC5883L `0x0D`) |
| **HGLRC M100 PRO** | `SCL` | `GPIO 22` | Hardware I2C SCL |
| **BTS7960 Left** | `RPWM` | `GPIO 25` | 20 kHz Forward PWM |
| **BTS7960 Left** | `LPWM` | `GPIO 26` | 20 kHz Reverse PWM |
| **BTS7960 Left** | `R_EN` | `GPIO 27` | Enable |
| **BTS7960 Left** | `L_EN` | `GPIO 14` | Enable |
| **BTS7960 Right** | `RPWM` | `GPIO 32` | 20 kHz Forward PWM |
| **BTS7960 Right** | `LPWM` | `GPIO 33` | 20 kHz Reverse PWM |
| **BTS7960 Right** | `R_EN` | `GPIO 23` | Enable |
| **BTS7960 Right** | `L_EN` | `GPIO 13` | Enable |
| **BTS7960 Logic** | `VCC` / `GND` | `5V` / `GND` | Logic power & shared ground |
| **E220-900T22D LoRa** | `TXD` | `GPIO 16` | `Serial2` RX @ 9600 (3.3V TTL) |
| **E220-900T22D LoRa** | `RXD` | `GPIO 17` | `Serial2` TX @ 9600 (**3.3V TTL only — do NOT drive with 5V!**) |
| **E220-900T22D LoRa** | `AUX` | `GPIO 34` | Input-only (module ready/self-check indicator) |
| **E220-900T22D LoRa** | `M0` | `GPIO 5` | Driven `LOW` at boot (Normal Mode 0; `HIGH+HIGH` = Mode 3 config) |
| **E220-900T22D LoRa** | `M1` | `GPIO 15` | Driven `LOW` at boot (Normal Mode 0; `HIGH+HIGH` = Mode 3 config) |
| **E220-900T22D LoRa** | `VCC` / `GND` | **`5V / VIN`** & `GND` | 3.0V–5.5V supply (use clean 5V rail + 100 µF cap; avoids browning out ESP32's 3.3V regulator on 22 dBm TX peaks) |
| **Battery Monitor** *(opt.)* | `VBAT Divider` | `GPIO 36 (VP)` | Set `#define VBAT_ENABLED 1` in `SWAMN_Config.h` with 100k/22k resistor divider |

---

## 2. Shore / Remote ESP32 Pinout (`SWAMN_Remote_ESP32`)

| Module | Signal | Remote ESP32 Pin | Notes |
|---|---|---|---|
| **E220-900T22D LoRa** | `TXD` | `GPIO 16` | `Serial2` RX @ 9600 |
| **E220-900T22D LoRa** | `RXD` | `GPIO 17` | `Serial2` TX @ 9600 |
| **E220-900T22D LoRa** | `AUX` | `GPIO 34` | Input-only |
| **E220-900T22D LoRa** | `M0` | `GPIO 5` | Driven `LOW` (Normal Mode 0) |
| **E220-900T22D LoRa** | `M1` | `GPIO 15` | Driven `LOW` (Normal Mode 0) |
| **E-STOP Button** *(opt.)* | Switch to `GND` | `GPIO 33` | Press connects `GPIO 33` → `GND` for instant physical ALL-STOP |

---

## 3. Bench-Testing BEFORE vs AFTER Wiring E220 LoRa

Both sketches share `SWAMN_ACTIVE_LINK` inside `SWAMN_Config.h`:
- **Desk test right away with ONLY the 2 ESP32s (no LoRa modules needed):**
  Set `#define SWAMN_ACTIVE_LINK SWAMN_LINK_ESPNOW` in **both** `SWAMN_Config.h` files. Both ESP32s communicate directly over 2.4 GHz ESP-NOW on Channel 1 while your phone stays connected to `SWAMN_NET`.
- **Long-range LoRa link (500 m – 1 km+):**
  Set `#define SWAMN_ACTIVE_LINK SWAMN_LINK_LORA` in **both** `SWAMN_Config.h` files once E220 modules and antennas are attached.

---

## 4. Uploading in Arduino IDE (Zero Extra Libraries!)

1. Install **esp32** board support in Arduino IDE Boards Manager (works with both v2.x and v3.x).
2. Select Board: **DOIT ESP32 DEVKIT V1** (or **ESP32 Dev Module**).
3. Open `arduino_sketches/SWAMN_Boat_ESP32/SWAMN_Boat_ESP32.ino` and click **Upload** to the Boat ESP32.
4. Open `arduino_sketches/SWAMN_Remote_ESP32/SWAMN_Remote_ESP32.ino` and click **Upload** to the Remote ESP32.
5. On your phone, connect Wi-Fi to **`SWAMN_NET`** (password: **`swamn1234`**) and open **`http://192.168.4.1`**.
6. **PC Control Center (`pc_controller/swamn_control_center.py` or `swamn_webserver.py`):** Connect your PC's Wi-Fi to **`SWAMN_NET`** (password: **`swamn1234`**) and point both the Motor Controller URL and GPS/Compass URL to **`http://192.168.4.1`** (auto-scan or manual entry). All PC Control Center HTTP routes (`/ping`, `/status`, `/gps`, `/gps/smooth`, `/compass`, `/drive`, `/stop`, `/estop`, `/rth`, `/home/*`, `/loiter`, `/waypoints`, `/patrol`, `/geofence/*`, `/heading_hold`, `/cruise`, `/orbit`, `/trim`) are bridged transparently to `SWAMN_Boat_ESP32` over LoRa or ESP-NOW.

---

## 5. Safety & Regulatory Notes (E220-900T22D Datasheet)

- **Never power on an E220 LoRa module without a 50 Ω SMA antenna firmly screwed on** — transmitting without an antenna can permanently damage the RF amplifier.
- **3.3 V signal level, 5 V power supply:** Per E220-900T22D Table 2-2 & Table 3-1, `VCC` accepts `3.0–5.5 V DC` (prefer clean `5 V` with a `100 µF` decoupling cap across `VCC–GND`, because 22 dBm TX draws ~110 mA typical peaks), whereas **UART & `M0`/`M1`/`AUX` are `3.3 V` TTL** ("For 5V TTL, it may be burning down"). ESP32 GPIOs are 3.3 V, so connect them directly without 5 V logic.
- **Indian WPC / ETA compliance & channel formula (`850.125 + CH` MHz):** Factory default (`C0 00 00 62 00 17`) ships on `CH = 23` (**`873.125 MHz`**, `2.4 kbps`, `22 dBm`, transparent mode). For India's `865–867 MHz` license-free SRD band, set `#define E220_AUTO_CONFIG 1` and `#define E220_CHANNEL 16` (**`866.125 MHz`**) in **both** `SWAMN_Config.h` files (or configure identically with EBYTE's PC tool) and check permitted local power limits (`E220_POWER_BITS`: `22 / 17 / 13 / 10 dBm`). Leave **LBT disabled** (factory default) unless tested carefully, as LBT can stall TX up to 2 seconds.
- **Keep FlySky RC as an independent emergency manual override** during river/pond range tests.
- On the boat, **4 seconds of radio silence stops manual drive motors**, and **60 seconds of radio silence auto-triggers onboard Return-to-Home (RTH)** if Home is saved.
