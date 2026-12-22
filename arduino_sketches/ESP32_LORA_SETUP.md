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
| **Onboard Blue LED** | `STATUS_LED_PIN` | `GPIO 2` | Active HIGH (`HIGH` = ON, `LOW` = OFF); displays link status & error blink codes |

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

---

## 6. Shore Remote Status & Error LED (`GPIO 2` / `STATUS_LED_PIN`)

> Full cross-board specification (Boat Nano 33 BLE + Shore Remote ESP32): [`LED_ERROR_CODES.md`](LED_ERROR_CODES.md)

`SWAMN_Remote_ESP32` uses the onboard blue LED on **`GPIO 2` (`STATUS_LED_PIN`, active HIGH: `HIGH` = ON, `LOW` = OFF)**. Because the DOIT ESP32 DevKit V1 has only a single monochrome LED, every Remote fault is uniquely encoded via a two-part **`(Group - Subcode)`** blink pattern.

### Normal Status vs. Error Override
- **Normal Status (when `activeCount == 0`):**
  - **Fast blink (`250 ms` ON / `250 ms` OFF):** Boat radio link is active (`boatRxEver && (now - lastBoatRxMs) < LINK_TIMEOUT_MS`, `8000 ms`).
  - **Slow blink (`800 ms` ON / `800 ms` OFF):** Waiting for initial boat packet.
- **Error Override (`activeCount > 0`):**
  - Any active error immediately overrides the normal blink cadence using non-blocking `millis()` updates (`SwamnErrorLedScheduler`).
  - Multiple simultaneous errors cycle round-robin in `(priority, id)` order (`0` Critical → `1` Hardware → `2` Link/Nav → `3` Protocol).
  - Persistent errors remain active until cleared; transient errors hold for `5500 ms` or `6000 ms`, never truncate mid-pattern, and are guaranteed at least one full display cycle.
  - **Immediate Restore:** As soon as all errors clear (`overrideActive` goes `true -> false`), `STATUS_LED_PIN` immediately refreshes to its normal `250 ms` or `800 ms` blink indication.
  - **Boat-Mirrored Fault Gating:** Boat faults mirrored on the Remote (`ERR_GEOFENCE_BREACH`, `ERR_LOW_BATTERY`, `ERR_IDLE_FAILSAFE`, `ERR_COMPASS_FAIL`, `ERR_GPS_FIX_LOST`) are gated on `boatRxEver && linkOk`. If radio link drops (`!linkOk`), cached boat faults clear so `ERR_LINK_LOST` (`3 - 1`) is displayed cleanly.

### Blink Decoding Cadence
- **Group (`1..5` Long flashes):** `350 ms ON` / `180 ms OFF` per flash, followed by a `400 ms` dark pause.
- **Subcode (`1..6` Short flashes on Remote; `1..7` overall):** `120 ms ON` / `160 ms OFF` per flash, followed by a `900 ms` inter-error dark gap.

### Shore Remote Error Codes Summary (22 Codes)

| ID | Enum Name | Pattern (Long-Short) | Priority | Type & Default Hold | Trigger Summary |
|---|---|---|---|---|---|
| 1 | `ERR_ESTOP_LATCHED` | `1 - 1` | `0` (Critical) | Persistent | `estopLatched` (GPIO33 button, WS/HTTP `stop`/`estop`). Clears via `/estop/clear`, valid non-zero drive, `MODE_CMD_MANUAL`, or autonomous mode command. |
| 3 | `ERR_GEOFENCE_BREACH` | `1 - 3` | `0` (Critical) | Persistent | `boatRxEver && linkOk && ((lastTlm.flags & TLM_FLAG_FENCE_BREACH) \|\| lastHome.fence_breach)`. Clears when flag clears or `!linkOk`. |
| 4 | `ERR_LOW_BATTERY` | `1 - 4` | `0` (Critical) | Persistent | `boatRxEver && linkOk && (lastFs.last_fs_reason == FS_REASON_LOW_VBAT)`. Clears when reason clears or `!linkOk`. |
| 5 | `ERR_IDLE_FAILSAFE` | `1 - 5` | `0` (Critical) | Persistent | `boatRxEver && linkOk && (lastFs.last_fs_reason == FS_REASON_IDLE_5MIN)`. Clears on user command or `!linkOk`. |
| 8 | `ERR_WIFI_AP_FAIL` | `2 - 1` | `1` (Hardware) | Persistent | `WiFi.softAP(...)` returned `false` at boot. |
| 9 | `ERR_COMPASS_FAIL` | `2 - 2` | `1` (Hardware) | Persistent | `boatRxEver && linkOk && !(lastTlm.flags & TLM_FLAG_COMPASS_OK)`. Clears when `COMPASS_OK` returns or `!linkOk`. |
| 11 | `ERR_WIFI_STA_FAIL` | `2 - 3` | `1` (Hardware) | Persistent | `staSsid` configured and `WiFi.status()` is `WL_CONNECT_FAILED` / `WL_NO_SSID_AVAIL` (or connect fails). Clears when `WL_CONNECTED` or credentials cleared. |
| 13 | `ERR_NVS_FAIL` | `2 - 4` | `1` (Hardware) | Transient (`5500 ms`) | Read-write `Preferences` `begin(..., false)` / `putUChar()` / `putString()` write failed in `saveActiveLink()` / `saveStaConfig()`. |
| 14 | `ERR_LORA_HW_FAIL` | `2 - 5` | `1` (Hardware) | Persistent | Active link is LoRa and E220 self-test / Mode 3 config / Mode 0 AUX ready check failed (boot or `/api/lora/test`). Clears if test passes or link switched to ESP-NOW. |
| 15 | `ERR_ESPNOW_INIT` | `2 - 6` | `1` (Hardware) | Persistent | Active link is ESP-NOW and `esp_now_init()` / `esp_now_add_peer()` / `esp_now_register_recv_cb()` failed (`!espNowRadioReady`). |
| 16 | `ERR_LINK_LOST` | `3 - 1` | `2` (Link/Nav) | Persistent | `boatRxEver && (now - lastBoatRxMs) >= LINK_TIMEOUT_MS` (`8000 ms`). Clears immediately on valid boat packet. |
| 17 | `ERR_RADIO_TX_FAIL` | `3 - 2` | `2` (Link/Nav) | Transient (`5500 ms`) | `swamnLoraSendRaw()` returned `false`, `esp_now_send != ESP_OK`, or `swamnBuildFrame` overflow. |
| 18 | `ERR_RADIO_CRC_FRAME` | `3 - 3` | `2` (Link/Nav) | Transient (`5500 ms`) | `SwamnFrameParser::feed()` rejected frame (CRC-16 mismatch or `payloadLen > SWAMN_MAX_PAYLOAD`). |
| 19 | `ERR_RADIO_SEQ_DROP` | `3 - 4` | `2` (Link/Nav) | Transient (`5500 ms`) | `sq != SEQ_NEW` (`SEQ_DUP`/`SEQ_STALE` in `handleBoatPacket`). |
| 20 | `ERR_REL_CMD_TIMEOUT` | `3 - 5` | `2` (Link/Nav) | Transient (`5500 ms`) | Reliable queue exhausted `RELIABLE_MAX_RETRIES` without boat ACK, or `pendingLinkTarget` timed out (`> 3000 ms`). |
| 21 | `ERR_RADIO_BUF_OVERFLOW` | `3 - 6` | `2` (Link/Nav) | Transient (`5500 ms`) | `enqueueReliable` dropped oldest item (`next == relTail`) or `onEspNowRecv` ISR ring buffer overflowed (`espNowOverflow`). |
| 23 | `ERR_GPS_FIX_LOST` | `4 - 2` | `2` (Link/Nav) | Persistent | `boatRxEver && linkOk && (lastFs.last_fs_reason == FS_REASON_GPS_LOSS)`. Clears when reason clears or `!linkOk`. |
| 29 | `ERR_CMD_REJECTED` | `5 - 1` | `3` (Protocol) | Transient (`6000 ms`) | Received `PKT_ACK` from boat with `ack.status != 0`. |
| 30 | `ERR_PKT_MALFORMED` | `5 - 2` | `3` (Protocol) | Transient (`6000 ms`) | Valid CRC frame has truncated payload (`pktLen < sizeof(Payload)`) or unknown `pktType`. |
| 31 | `ERR_WS_JSON_INVALID` | `5 - 3` | `3` (Protocol) | Transient (`6000 ms`) | WebSocket text message missing/unknown `"op"`, missing/unknown `"mode"`, invalid `"link"`, or empty/invalid `"mission"`. |
| 32 | `ERR_HTTP_BAD_REQ` | `5 - 4` | `3` (Protocol) | Transient (`6000 ms`) | HTTP handler returned HTTP `400` (excludes HTTP `404` such as `/favicon.ico`). |
| 33 | `ERR_WS_CONN_FAIL` | `5 - 5` | `3` (Protocol) | Transient (`6000 ms`) | `SwamnWsServer` dropped client (4 slots full), failed WS handshake, invalid WS frame, or `broadcastText` length `== 0` / `> 2048`. |
