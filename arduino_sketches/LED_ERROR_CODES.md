# SWAMN Firmware LED Error Code Reference

Master LED diagnostic specification for:
- **Boat Firmware:** `arduino_sketches/SWAMN_Boat_Nano33BLE/` (Arduino Nano 33 BLE Sense Rev2)
- **Shore Remote Firmware:** `arduino_sketches/SWAMN_Remote_ESP32/` (DOIT ESP32 DevKit V1)

Both sketches share an identical non-blocking `millis()`-based error scheduler (`SWAMN_ErrorLed.h`, `SwamnErrorLedScheduler`) with `ERR_NONE = 0` and 34 distinct error IDs (`1..34`). Every active error overrides normal status LED indications and encodes a unique **`(Group - Subcode)`** blink pattern on its board so every fault can be diagnosed directly from the onboard LEDs.

Related setup guides:
- Boat wiring & pinout: [SWAMN_Boat_Nano33BLE/WIRING.md](SWAMN_Boat_Nano33BLE/WIRING.md)
- Shore Remote wiring & LoRa setup: [ESP32_LORA_SETUP.md](ESP32_LORA_SETUP.md)

---

## 1. Onboard LED Hardware & Normal Status Indications

### 1.1 Boat — Arduino Nano 33 BLE Sense Rev2 (`SWAMN_Boat_Nano33BLE`)
| LED | Pin | Polarity | Role | Notes |
|---|---|---|---|---|
| **Onboard RGB (`LEDR` / `LEDG` / `LEDB`)** | `22` / `23` / `24` | **Active LOW** (`LOW` = ON, `HIGH` = OFF) | Primary status & error indicator | Color indicates Error Group (or normal vehicle state when no errors are active). |
| **Built-in Orange (`LED_BUILTIN` / `PIN_LED`)** | `13` (`D13`) | **Active HIGH** (`HIGH` = ON, `LOW` = OFF) | Secondary monochrome fault mirror | Mirrors active error blink pulses (`monoOn`). `D13` is unused by SPI/motors/LoRa/GPS/I2C. Forced `LOW` when no errors are active. |
| **Power LED (`LED_PWR`)** | `25` | — | Reserved by Mbed OS | Reserved for power & Mbed hard-fault indicator; never driven by SWAMN firmware. |

**Normal Boat RGB Status (when `activeCount == 0`):**
- **Solid White (`LEDR+LEDG+LEDB`):** Actively driving (non-zero motor target or within 1000 ms drive latch while `< COMMAND_STOP_MS`).
- **Blinking Cyan (`LEDG+LEDB`):** Autonomous navigation mode (`RTH`, `Loiter`, `Mission`, `Heading Hold`, `Cruise`, `Orbit`).
- **Blinking Green (`LEDG`):** Manual mode with valid GNSS fix (`250 ms` ON / `250 ms` OFF).
- **Blinking Blue (`LEDB`):** Manual mode while searching for GNSS fix (`800 ms` ON / `800 ms` OFF).
- **Blinking Red (`LEDR`):** E-STOP or tilt safety state (note: when `ERR_ESTOP_LATCHED` or `ERR_TILT_SAFETY` is active, the error scheduler overrides normal status with `1 - 1` or `1 - 2` Red blink codes).

### 1.2 Shore Remote — DOIT ESP32 DevKit V1 (`SWAMN_Remote_ESP32`)
| LED | Pin | Polarity | Role | Notes |
|---|---|---|---|---|
| **Onboard Blue (`STATUS_LED_PIN`)** | `GPIO 2` (`LED_BUILTIN`) | **Active HIGH** (`HIGH` = ON, `LOW` = OFF) | Primary status & error indicator | Single monochrome LED; errors are distinguished purely by the `(Group - Subcode)` long/short blink cadence. |

**Normal Remote Status (when `activeCount == 0`):**
- **Fast Blink (`250 ms` ON / `250 ms` OFF):** Boat radio link active (`boatRxEver && (now - lastBoatRxMs) < LINK_TIMEOUT_MS`, where `LINK_TIMEOUT_MS = 8000 ms`).
- **Slow Blink (`800 ms` ON / `800 ms` OFF):** Waiting for initial boat telemetry or link idle prior to first boat packet.

---

## 2. How to Read LED Error Codes

### 2.1 Asymmetric `(Group - Subcode)` Blink Timing
Every error code plays a two-part sequence that is intentionally asymmetric so it is immediately distinguishable from normal symmetric 50/50 status blinks:

1. **Group (`1..5` Long flashes):** `350 ms ON` / `180 ms OFF` per flash.
2. **Group Gap:** `400 ms` dark pause between the last Long flash and the first Short flash.
3. **Subcode (`1..7` Short flashes):** `120 ms ON` / `160 ms OFF` per flash.
4. **Inter-Error Gap:** `900 ms` dark pause before repeating the error or advancing to the next active error.

> **Example (`3 - 2`, `ERR_RADIO_TX_FAIL`):**
> **3 Long** flashes (`350 ms` each, Magenta on Nano) → `400 ms` pause → **2 Short** flashes (`120 ms` each, Magenta on Nano) → `900 ms` pause.

### 2.2 Nano 33 BLE RGB Group Color Key
On `SWAMN_Boat_Nano33BLE`, the RGB LED color identifies the Error Group (`1..5`) in parallel with the Long flash count:

| Group | Long Flashes | Category | Nano RGB Color | Enum Constant |
|---|---|---|---|---|
| **1** | 1 Long | Safety & Failsafe | **Red** | `SWAMN_RGB_RED` (`LEDR`) |
| **2** | 2 Long | Hardware & Init | **Yellow** | `SWAMN_RGB_YELLOW` (`LEDR + LEDG`) |
| **3** | 3 Long | Radio & Link | **Magenta** | `SWAMN_RGB_MAGENTA` (`LEDR + LEDB`) |
| **4** | 4 Long | Navigation, GNSS & Compass | **Cyan** | `SWAMN_RGB_CYAN` (`LEDG + LEDB`) |
| **5** | 5 Long | Protocol, Command & Server | **White** | `SWAMN_RGB_WHITE` (`LEDR + LEDG + LEDB`) |

---

## 3. Priority, Multi-Error Cycling & Transient/Persistent Rules

1. **Non-Blocking Execution:** `SwamnErrorLedScheduler::update(millis())` runs strictly via `millis()` timestamps without `delay()`, preserving real-time LoRa, ESP-NOW, GNSS, IMU, and 20 kHz motor slew loops.
2. **Immediate Override & Immediate Restore:**
   - Whenever `activeCount > 0`, `overrideActive` is `true` and the error pattern takes full control of the status LED (plus `LED_BUILTIN` `D13` on the Boat).
   - The moment all active errors clear (`overrideActive` transitions `true -> false`), the firmware forces `LED_BUILTIN` `LOW` (Boat) and immediately refreshes the normal status LED indication without waiting for the `250/800 ms` blink timer.
3. **Priority Levels (`0` Highest → `3` Lowest):**
   - `0 (Critical)` — Safety & failsafe faults (`Group 1`)
   - `1 (Hardware)` — Hardware & initialization faults (`Group 2`)
   - `2 (Link/Nav)` — Radio link & navigation/GNSS faults (`Group 3` & `Group 4`)
   - `3 (Protocol)` — Command, parser, WebSocket, HTTP & CLI errors (`Group 5`)
4. **Multi-Error Round-Robin Cycling:**
   - When multiple errors are active simultaneously, the scheduler cycles through all active errors in `(priority, id)` order, playing one complete `(Group - Subcode)` pattern plus its `900 ms` inter-error gap for each active error before advancing to the next.
5. **Persistent vs. Transient Behavior:**
   - **Persistent faults** remain active until their underlying condition clears (or explicit `clear()`). If the currently playing persistent fault clears mid-cycle, playback stops immediately and advances to the next active error or returns to normal status.
   - **Transient faults** hold for `5500 ms` (Groups 1–4) or `6000 ms` (Group 5) — both exceeding the longest single pattern duration (`5290 ms` for `5 - 6`).
   - **Non-Truncation:** If a transient fault's hold timer expires while its pattern is currently playing, the scheduler finishes the current cycle (`PHASE_INTER_GAP`) before expiring it.
   - **Guaranteed 1-Cycle Display:** A triggered transient fault sets `transientPendingDisplayMask` so it is guaranteed at least **one full pattern display cycle** even if initially queued behind higher-priority faults.
6. **Remote Boat-Mirrored Fault Gating:**
   - Boat-side faults mirrored on the Shore Remote (`ERR_GEOFENCE_BREACH`, `ERR_LOW_BATTERY`, `ERR_IDLE_FAILSAFE`, `ERR_COMPASS_FAIL`, `ERR_GPS_FIX_LOST`) are gated on `boatRxEver && linkOk` (`(now - lastBoatRxMs) < LINK_TIMEOUT_MS`). When radio link is lost (`!linkOk`), cached boat faults clear on the Remote so `ERR_LINK_LOST` (`3 - 1`) is displayed cleanly instead of stale boat alarms.

---

## 4. Complete Error Code Table (IDs 1–34)

Every error ID (`SwamnErrorId`) maps 1:1 to a unique `(group, subcode)` pattern on its target board (`Board`: `Boat`, `Remote`, or `Both`).

| ID | Enum Name | Board | Pattern (Long-Short) | Nano RGB Color | Priority | Type & Default Hold | Trigger Condition | Clear / Recovery Condition |
|---|---|---|---|---|---|---|---|---|
| 1 | `ERR_ESTOP_LATCHED` | Both | `1 - 1` | Red | `0` (Critical) | Persistent | Boat: `boat.estopLatched` (`PKT_DRIVE estop=1`, `MODE_CMD_STOP_ALL`, CLI `STOP`). Remote: `estopLatched` (GPIO33 button, WS/HTTP `stop`/`estop`). | Boat: cleared via `MODE_CMD_MANUAL`, non-zero drive, or starting autonomous mode. Remote: cleared via `/estop/clear`, valid non-zero drive, `MODE_CMD_MANUAL`, or autonomous mode commands (`MODE_CMD_RTH`, `LOITER`, `MISSION`, `HEADING_HOLD`, `CRUISE_FWD`, `ORBIT`) in `enqueueModeCmd()`. |
| 2 | `ERR_TILT_SAFETY` | Boat | `1 - 2` | Red | `0` (Critical) | Persistent | `sensors.tiltAlert` (`\|rollDeg\|` or `\|pitchDeg\| > TILT_SAFETY_DEG`). | Clears automatically when `tiltAlert` becomes `false`. |
| 3 | `ERR_GEOFENCE_BREACH` | Both | `1 - 3` | Red | `0` (Critical) | Persistent | Boat: `boat.fenceBreach`. Remote: `boatRxEver && linkOk && ((lastTlm.flags & TLM_FLAG_FENCE_BREACH) \|\| lastHome.fence_breach)`. | Boat: clears when back inside fence hysteresis or fence disabled. Remote: clears when flag clears or when `!linkOk` (so `ERR_LINK_LOST` is shown instead of stale cached faults). |
| 4 | `ERR_LOW_BATTERY` | Both | `1 - 4` | Red | `0` (Critical) | Persistent | Boat: `boat.lastFsReason == FS_REASON_LOW_VBAT` or active low-voltage debounce (`vbat >= 3000 && vbat <= vbat_rth_mv` > 3s). Remote: `boatRxEver && linkOk && (lastFs.last_fs_reason == FS_REASON_LOW_VBAT)`. | Boat: clears when voltage rises above threshold and `lastFsReason` clears. Remote: clears when reason clears or `!linkOk`. |
| 5 | `ERR_IDLE_FAILSAFE` | Both | `1 - 5` | Red | `0` (Critical) | Persistent | Boat: `boat.lastFsReason == FS_REASON_IDLE_5MIN`. Remote: `boatRxEver && linkOk && (lastFs.last_fs_reason == FS_REASON_IDLE_5MIN)`. | Clears on user command (`markUserCmd(true)`), or on Remote when `!linkOk`. |
| 6 | `ERR_DRIVE_WATCHDOG` | Boat | `1 - 6` | Red | `0` (Critical) | Transient (`5500 ms`) | Manual drive silence `> COMMAND_STOP_MS` stops active motors (`forceStopMotors()`). | Expires after hold window (after at least 1 full cycle). |
| 7 | `ERR_IMU_INIT` | Boat | `2 - 1` | Yellow | `1` (Hardware) | Persistent | `!sensors.imuOk` (`IMU.begin()` failed at boot). | Reboot / successful IMU init. |
| 8 | `ERR_WIFI_AP_FAIL` | Remote | `2 - 1` | — | `1` (Hardware) | Persistent | `WiFi.softAP(...)` returned `false` at boot. | Reboot / successful SoftAP start. |
| 9 | `ERR_COMPASS_FAIL` | Both | `2 - 2` | Yellow | `1` (Hardware) | Persistent | Boat: `!sensors.compassOk` (QMC5883L `0x0D` missing/I2C error). Remote: `boatRxEver && linkOk && !(lastTlm.flags & TLM_FLAG_COMPASS_OK)`. | Boat: clears when QMC5883L recovers on 2s retry. Remote: clears when telemetry reports `COMPASS_OK` or `!linkOk`. |
| 10 | `ERR_ENV_SENSOR` | Boat | `2 - 3` | Yellow | `1` (Hardware) | Persistent | `!sensors.envOk` (`HS300x.begin()` failed at boot). | Reboot / successful HS300x init. |
| 11 | `ERR_WIFI_STA_FAIL` | Remote | `2 - 3` | — | `1` (Hardware) | Persistent | `staSsid.length() > 0` and `WiFi.status()` is `WL_CONNECT_FAILED` or `WL_NO_SSID_AVAIL` (or connect attempt fails). | Clears when `WiFi.status() == WL_CONNECTED` or STA credentials cleared. |
| 12 | `ERR_BARO_SENSOR` | Boat | `2 - 4` | Yellow | `1` (Hardware) | Persistent | `!sensors.baroOk` (`BARO.begin()` failed at boot). | Reboot / successful LPS22HB init. |
| 13 | `ERR_NVS_FAIL` | Remote | `2 - 4` | — | `1` (Hardware) | Transient (`5500 ms`) | Read-write `Preferences::begin(..., false)` or `putUChar()`/`putString()` write returns failure in `saveActiveLink()` / `saveStaConfig()` (NOT on read-only `begin(..., true)` missing namespace on fresh ESP32). | Expires after hold window (after at least 1 full cycle). |
| 14 | `ERR_LORA_HW_FAIL` | Both | `2 - 5` | Yellow | `1` (Hardware) | Persistent | Active link is LoRa and E220 self-test (`!auxHigh \|\| !uartOk`), Mode 3 config write, or Mode 0 AUX ready check failed (at boot or `LORA TEST` / `/api/lora/test`). | Clears if subsequent `LORA TEST` passes or Remote switches to ESP-NOW. |
| 15 | `ERR_ESPNOW_INIT` | Remote | `2 - 6` | — | `1` (Hardware) | Persistent | Active link is ESP-NOW and `esp_now_init()` / `esp_now_add_peer()` / `esp_now_register_recv_cb()` failed (`!espNowRadioReady`). | Clears if link switched/re-initialized successfully. |
| 16 | `ERR_LINK_LOST` | Both | `3 - 1` | Magenta | `2` (Link/Nav) | Persistent | Boat: `boat.lastFsReason == FS_REASON_LINK_LOST` (immediate if `link_rth_s < 8s` trips failsafe) OR `(hasRemoteSeq && (now - lastRxAnyMs) >= LINK_TIMEOUT_MS)` (`8000UL` in Boat `SWAMN_Config.h`, catches silent loss even if `link_rth_s == 0` or `> 8s`). Remote: `boatRxEver && (now - lastBoatRxMs) >= LINK_TIMEOUT_MS`. | Clears immediately when a valid radio packet is received (and `FS_REASON_LINK_LOST` clears). |
| 17 | `ERR_RADIO_TX_FAIL` | Both | `3 - 2` | Magenta | `2` (Link/Nav) | Transient (`5500 ms`) | `swamnLoraSendRaw()` returns `false` (AUX busy > 60ms / incomplete write), `esp_now_send != ESP_OK`, or `swamnBuildFrame` overflow. | Expires after hold window (after at least 1 full cycle). |
| 18 | `ERR_RADIO_CRC_FRAME` | Both | `3 - 3` | Magenta | `2` (Link/Nav) | Transient (`5500 ms`) | `SwamnFrameParser::feed()` rejects frame due to CRC-16 mismatch (`state==5` failure) or `payloadLen > SWAMN_MAX_PAYLOAD`. | Expires after hold window (after at least 1 full cycle). |
| 19 | `ERR_RADIO_SEQ_DROP` | Both | `3 - 4` | Magenta | `2` (Link/Nav) | Transient (`5500 ms`) | Boat: `sq == SEQ_STALE`. Remote: `sq != SEQ_NEW` (`SEQ_DUP`/`SEQ_STALE` in `handleBoatPacket`). | Expires after hold window (after at least 1 full cycle). |
| 20 | `ERR_REL_CMD_TIMEOUT` | Remote | `3 - 5` | — | `2` (Link/Nav) | Transient (`5500 ms`) | Reliable queue exhausted `RELIABLE_MAX_RETRIES` without boat ACK, or `pendingLinkTarget` timed out (`> 3000 ms`). | Expires after hold window (after at least 1 full cycle). |
| 21 | `ERR_RADIO_BUF_OVERFLOW` | Remote | `3 - 6` | — | `2` (Link/Nav) | Transient (`5500 ms`) | `enqueueReliable` dropped oldest item (`next == relTail`) OR `onEspNowRecv` ISR ring buffer overflowed (`espNowOverflow`). | Expires after hold window (after at least 1 full cycle). |
| 22 | `ERR_GPS_NO_DATA` | Boat | `4 - 1` | Cyan | `2` (Link/Nav) | Persistent | No bytes received from M100 PRO GNSS UART (`gpsSerial`) for `> GPS_FIX_MAX_AGE_MS` (`4000 ms`) after boot. | Clears immediately when GNSS bytes arrive. |
| 23 | `ERR_GPS_FIX_LOST` | Both | `4 - 2` | Cyan | `2` (Link/Nav) | Persistent | Boat: `boat.lastFsReason == FS_REASON_GPS_LOSS` OR (`sensors.fixesAccepted > 0 && !sensors.isFixValid()`). Remote: `boatRxEver && linkOk && (lastFs.last_fs_reason == FS_REASON_GPS_LOSS)`. | Boat: clears when `sensors.isFixValid()` returns `true` (and `FS_REASON_GPS_LOSS` clears). Remote: clears when reason clears or `!linkOk`. |
| 24 | `ERR_GPS_QUALITY_REJ` | Boat | `4 - 3` | Cyan | `2` (Link/Nav) | Transient (`5500 ms`) | `acceptOrRejectFix()` rejected fix due to `hdop > GPS_HDOP_MAX` or `sats < GPS_SATS_MIN`, OR `handleUbxPacket()` rejected fix due to `pdopVal > 2 * GPS_HDOP_MAX`. | Expires after hold window (after at least 1 full cycle). |
| 25 | `ERR_GPS_OUTLIER` | Boat | `4 - 4` | Cyan | `2` (Link/Nav) | Transient (`5500 ms`) | `acceptOrRejectFix()` rejected fix due to jump `> GPS_OUTLIER_MAX_M`. | Expires after hold window (after at least 1 full cycle). |
| 26 | `ERR_GPS_PARSE_ERR` | Boat | `4 - 5` | Cyan | `2` (Link/Nav) | Transient (`5500 ms`) | GNSS UBX checksum failure (`ubxState==8`), oversized UBX length (`>384`), or NMEA checksum/line-buffer overflow (`nmeaIdx >= sizeof(nmeaBuf) - 1`). | Expires after hold window (after at least 1 full cycle). |
| 27 | `ERR_NAV_NO_HEADING` | Boat | `4 - 6` | Cyan | `2` (Link/Nav) | Persistent | Autonomous mode (`navMode != NAV_MANUAL && !estopLatched`) blocked because `!headingUsable`. | Clears when heading becomes usable or mode returns to `NAV_MANUAL`. |
| 28 | `ERR_COMPASS_CAL_FAIL` | Boat | `4 - 7` | Cyan | `2` (Link/Nav) | Transient (`6000 ms`) | `stopSpinCal()` failed (`!calSpinActive` or `<25` samples / degenerate span) or `alignBowToTarget()` failed (`!compassOk`). | Expires after hold window (after at least 1 full cycle). |
| 29 | `ERR_CMD_REJECTED` | Both | `5 - 1` | White | `3` (Protocol) | Transient (`6000 ms`) | Boat: `sendAck(..., status != 0, ...)` (rejected RTH/Loiter/Mission/SetHome/Fence/HdgHold/Cruise/Orbit/Waypoint/Cal/LinkCfg/unknown mode). Remote: received `PKT_ACK` with `ack.status != 0`. | Expires after hold window (after at least 1 full cycle). |
| 30 | `ERR_PKT_MALFORMED` | Both | `5 - 2` | White | `3` (Protocol) | Transient (`6000 ms`) | Valid CRC frame has truncated payload (`pktLen < sizeof(Payload)`) or unknown `pktType`. | Expires after hold window (after at least 1 full cycle). |
| 31 | `ERR_WS_JSON_INVALID` | Remote | `5 - 3` | — | `3` (Protocol) | Transient (`6000 ms`) | WebSocket text message missing `"op"`, unknown `"op"`, missing/unknown `"mode"`, invalid `"link"`, or empty/invalid `"mission"` array. | Expires after hold window (after at least 1 full cycle). |
| 32 | `ERR_HTTP_BAD_REQ` | Remote | `5 - 4` | — | `3` (Protocol) | Transient (`6000 ms`) | HTTP handler returned HTTP `400` (missing args, waypoint out of range, invalid JSON/waypoints, invalid link mode, empty SSID, cal error). *Excludes HTTP 404 (e.g., browser `/favicon.ico`)*. | Expires after hold window (after at least 1 full cycle). |
| 33 | `ERR_WS_CONN_FAIL` | Remote | `5 - 5` | — | `3` (Protocol) | Transient (`6000 ms`) | `SwamnWsServer` dropped client (all 4 slots full), failed WS handshake (`Sec-WebSocket-Key` missing), invalid WS frame (`plen == 127` / `> 4096` / control `> 125` / read timeout), or `broadcastText` length `== 0` or `> 2048`. | Expires after hold window (after at least 1 full cycle). |
| 34 | `ERR_CLI_CMD_UNKNOWN` | Boat | `5 - 6` | White | `3` (Protocol) | Transient (`6000 ms`) | Unrecognized command received on USB Serial CLI (`pollUsbSerialCli()`). | Expires after hold window (after at least 1 full cycle). |

---

## 5. Per-Board Coverage Summary

- **Boat (`SWAMN_Boat_Nano33BLE`) — 25 unique patterns:**
  - Group 1 (Red): `1-1`, `1-2`, `1-3`, `1-4`, `1-5`, `1-6`
  - Group 2 (Yellow): `2-1`, `2-2`, `2-3`, `2-4`, `2-5`
  - Group 3 (Magenta): `3-1`, `3-2`, `3-3`, `3-4`
  - Group 4 (Cyan): `4-1`, `4-2`, `4-3`, `4-4`, `4-5`, `4-6`, `4-7`
  - Group 5 (White): `5-1`, `5-2`, `5-6`
- **Shore Remote (`SWAMN_Remote_ESP32`) — 22 unique patterns:**
  - Group 1: `1-1`, `1-3`, `1-4`, `1-5`
  - Group 2: `2-1`, `2-2`, `2-3`, `2-4`, `2-5`, `2-6`
  - Group 3: `3-1`, `3-2`, `3-3`, `3-4`, `3-5`, `3-6`
  - Group 4: `4-2`
  - Group 5: `5-1`, `5-2`, `5-3`, `5-4`, `5-5`

*(Note: `2-1`, `2-3`, and `2-4` are intentionally shared across different boards because Boat-only hardware faults (`ERR_IMU_INIT`, `ERR_ENV_SENSOR`, `ERR_BARO_SENSOR`) and Remote-only hardware faults (`ERR_WIFI_AP_FAIL`, `ERR_WIFI_STA_FAIL`, `ERR_NVS_FAIL`) never run on the same MCU. No two error conditions on the same board ever share a pattern.)*
