# SWAMN Boat — Arduino Nano 33 BLE Sense Rev2 Wiring & Setup

## Required Arduino IDE Setup
1. **Board:** Install **Arduino Mbed OS Nano Boards** in Boards Manager, then select **Arduino Nano 33 BLE**.
2. **Libraries (Library Manager):**
   - `Arduino_BMI270_BMM150`
   - `Arduino_HS300x`
   - `Arduino_LPS22HB`

## Power Supply (External 5V 5A)
- Power **E220 LoRa `VCC`**, **M100 PRO GPS `VCC`**, and **BTS7960 `VCC`** from your **5V 5A** supply.
- Connect **all `GND` pins together** (5V supply GND, Nano `GND`, E220 `GND`, M100 PRO `GND`, BTS7960 logic `GND`).
- You can also power the Nano via `VIN` (if >4.5V) or USB during bench testing. **All signal pins on Nano 33 BLE Sense Rev2 are 3.3V only.**

## Pinout

### 1. EBYTE E220-900T22D LoRa (`Serial1`)
| E220 Pin | Nano 33 BLE Pin | Notes |
|---|---|---|
| `VCC` | External `5V` | 5V rail (3.0–5.5V) |
| `GND` | `GND` | Common ground |
| `TXD` | `D0` (`RX`) | `Serial1` RX @ 9600 |
| `RXD` | `D1` (`TX`) | `Serial1` TX @ 9600 |
| `M0` | `D2` | Mode 0 (`LOW`) |
| `M1` | `D3` | Mode 0 (`LOW`) |
| `AUX` | `D4` | Ready indicator |

### 2. HGLRC M100 PRO GPS (2nd Hardware UART) & QMC5883L Compass (`Wire`)
*(Uses the M100 PRO's external **QMC5883L** compass on `Wire` `A4/A5` instead of the onboard BMM150, combined with the Nano's onboard **BMI270** accel/gyro for tilt-compensation, capsize safety, and yaw damping.)*
| M100 PRO Pin | Nano 33 BLE Pin | Notes |
|---|---|---|
| `VCC` | External `5V` | 5V rail |
| `GND` | `GND` | Common ground |
| `TX` | `A0` | Nano GPS RX @ 115200 |
| `RX` | `A1` | Nano GPS TX @ 115200 |
| `SDA` | `A4` | External `Wire` I2C SDA (QMC5883L @ `0x0D`) |
| `SCL` | `A5` | External `Wire` I2C SCL (QMC5883L @ `0x0D`) |

### 3. Dual BTS7960 Motor Drivers (20 kHz PWM)
| Side | BTS7960 Pin | Nano 33 BLE Pin |
|---|---|---|
| **Left** | `RPWM` | `D5` |
| **Left** | `LPWM` | `D6` |
| **Left** | `R_EN` | `D7` |
| **Left** | `L_EN` | `D8` |
| **Right** | `RPWM` | `D9` |
| **Right** | `LPWM` | `D10` |
| **Right** | `R_EN` | `D11` |
| **Right** | `L_EN` | `D12` |
| **Both** | `VCC` / `GND` | External `5V` / `GND` |

---

## Onboard Status & Error LEDs

> See the master cross-board specification in [`../LED_ERROR_CODES.md`](../LED_ERROR_CODES.md) for both the Boat and Shore Remote.

### LED Hardware & Polarity
| Indicator | Nano 33 BLE Pin | Polarity | Function |
|---|---|---|---|
| **RGB LED (`LEDR`, `LEDG`, `LEDB`)** | `22` (`LEDR`), `23` (`LEDG`), `24` (`LEDB`) | **Active LOW** (`LOW` = ON, `HIGH` = OFF) | Primary normal status & color-coded error display (`RED`, `YELLOW`, `MAGENTA`, `CYAN`, `WHITE`). |
| **Orange Fault Mirror (`LED_BUILTIN` / `PIN_LED`)** | `13` (`D13`) | **Active HIGH** (`HIGH` = ON, `LOW` = OFF) | Secondary monochrome fault mirror during active errors. **`D13` is completely free** (SPI is unused). Driven `LOW` when no errors are active. |
| **Power LED (`LED_PWR`)** | `25` | — | Reserved by Mbed OS power/hard-fault handler (never repurposed). |

### Normal Status LED Indications (No Active Errors)
When `activeCount == 0`, the onboard RGB LED displays normal operating status (and `LED_BUILTIN` `D13` remains `LOW`):
- **Solid White (`LEDR+LEDG+LEDB`):** Actively driving (non-zero motor target or within 1000 ms drive latch while `< COMMAND_STOP_MS`).
- **Blinking Cyan (`LEDG+LEDB`):** Autonomous mode active (`RTH`, `Loiter`, `Mission`, `Heading Hold`, `Cruise`, `Orbit`).
- **Blinking Green (`LEDG`):** Manual mode with valid GNSS fix (`250 ms` ON / `250 ms` OFF).
- **Blinking Blue (`LEDB`):** Manual mode while searching for GNSS fix (`800 ms` ON / `800 ms` OFF).
- **Blinking Red (`LEDR`):** E-STOP or tilt safety state (overridden by error codes `1 - 1` or `1 - 2` whenever those faults are active).

### Error Override, Blink Timing & Cycling Rules
- **Override & Immediate Restore:** Whenever one or more errors are active (`activeCount > 0`), the non-blocking `SwamnErrorLedScheduler` overrides normal status on `LEDR`/`LEDG`/`LEDB` and mirrors the pulse onto `LED_BUILTIN` (`D13`). The instant all errors clear (`overrideActive` transitions `true -> false`), `LED_BUILTIN` is driven `LOW` and the normal RGB status LED refreshes immediately.
- **`(Group - Subcode)` Cadence:**
  - **Group (`1..5` Long flashes):** `350 ms ON` / `180 ms OFF` per flash, then `400 ms` dark pause.
  - **Subcode (`1..7` Short flashes):** `120 ms ON` / `160 ms OFF` per flash, then `900 ms` inter-error dark gap.
- **RGB Group Colors:** Group `1` = **Red**, Group `2` = **Yellow**, Group `3` = **Magenta**, Group `4` = **Cyan**, Group `5` = **White**.
- **Priority & Cycling:** Errors are ordered by priority (`0` Critical → `1` Hardware → `2` Link/Nav → `3` Protocol) and ID, cycling round-robin with one full `(Group - Subcode)` cycle per active error.
- **Persistent vs. Transient:** Persistent errors remain active until cleared (aborting immediately if cleared mid-cycle). Transient errors hold for `5500 ms` or `6000 ms`, never truncate mid-pattern, and are guaranteed at least one full display cycle even when queued behind higher-priority faults.

### Boat LED Error Code Table (25 Codes)

| ID | Enum Name | Pattern (Long-Short) | Nano RGB Color | Priority | Type & Default Hold | Trigger Condition | Clear / Recovery Condition |
|---|---|---|---|---|---|---|---|
| 1 | `ERR_ESTOP_LATCHED` | `1 - 1` | Red | `0` (Critical) | Persistent | `boat.estopLatched` (`PKT_DRIVE estop=1`, `MODE_CMD_STOP_ALL`, CLI `STOP`). | Cleared via `MODE_CMD_MANUAL`, non-zero drive, or starting autonomous mode. |
| 2 | `ERR_TILT_SAFETY` | `1 - 2` | Red | `0` (Critical) | Persistent | `sensors.tiltAlert` (`\|rollDeg\|` or `\|pitchDeg\| > TILT_SAFETY_DEG`). | Clears automatically when `tiltAlert` becomes `false`. |
| 3 | `ERR_GEOFENCE_BREACH` | `1 - 3` | Red | `0` (Critical) | Persistent | `boat.fenceBreach`. | Clears when back inside fence hysteresis or fence disabled. |
| 4 | `ERR_LOW_BATTERY` | `1 - 4` | Red | `0` (Critical) | Persistent | `boat.lastFsReason == FS_REASON_LOW_VBAT` or active low-voltage debounce (`vbat >= 3000 && vbat <= vbat_rth_mv` > 3s). | Clears when voltage rises above threshold and `lastFsReason` clears. |
| 5 | `ERR_IDLE_FAILSAFE` | `1 - 5` | Red | `0` (Critical) | Persistent | `boat.lastFsReason == FS_REASON_IDLE_5MIN`. | Clears on user command (`markUserCmd(true)`). |
| 6 | `ERR_DRIVE_WATCHDOG` | `1 - 6` | Red | `0` (Critical) | Transient (`5500 ms`) | Manual drive silence `> COMMAND_STOP_MS` stops active motors (`forceStopMotors()`). | Expires after hold window (after at least 1 full cycle). |
| 7 | `ERR_IMU_INIT` | `2 - 1` | Yellow | `1` (Hardware) | Persistent | `!sensors.imuOk` (`IMU.begin()` failed at boot). | Reboot / successful IMU init. |
| 9 | `ERR_COMPASS_FAIL` | `2 - 2` | Yellow | `1` (Hardware) | Persistent | `!sensors.compassOk` (QMC5883L `0x0D` missing/I2C error). | Clears when QMC5883L recovers on 2s retry. |
| 10 | `ERR_ENV_SENSOR` | `2 - 3` | Yellow | `1` (Hardware) | Persistent | `!sensors.envOk` (`HS300x.begin()` failed at boot). | Reboot / successful HS300x init. |
| 12 | `ERR_BARO_SENSOR` | `2 - 4` | Yellow | `1` (Hardware) | Persistent | `!sensors.baroOk` (`BARO.begin()` failed at boot). | Reboot / successful LPS22HB init. |
| 14 | `ERR_LORA_HW_FAIL` | `2 - 5` | Yellow | `1` (Hardware) | Persistent | Active link is LoRa and E220 self-test (`!auxHigh \|\| !uartOk`), Mode 3 config write, or Mode 0 AUX ready check failed (at boot or `LORA TEST`). | Clears if subsequent `LORA TEST` passes. |
| 16 | `ERR_LINK_LOST` | `3 - 1` | Magenta | `2` (Link/Nav) | Persistent | `boat.lastFsReason == FS_REASON_LINK_LOST` (immediate if `link_rth_s < 8s` trips failsafe) OR `(hasRemoteSeq && (now - lastRxAnyMs) >= LINK_TIMEOUT_MS)` (`8000UL` in `SWAMN_Config.h`, catches silent loss even if `link_rth_s == 0` or `> 8s`). | Clears immediately when a valid radio packet is received (and `FS_REASON_LINK_LOST` clears). |
| 17 | `ERR_RADIO_TX_FAIL` | `3 - 2` | Magenta | `2` (Link/Nav) | Transient (`5500 ms`) | `swamnLoraSendRaw()` returns `false` (AUX busy > 60ms / incomplete write) or `swamnBuildFrame` overflow. | Expires after hold window (after at least 1 full cycle). |
| 18 | `ERR_RADIO_CRC_FRAME` | `3 - 3` | Magenta | `2` (Link/Nav) | Transient (`5500 ms`) | `SwamnFrameParser::feed()` rejects frame due to CRC-16 mismatch (`state==5` failure) or `payloadLen > SWAMN_MAX_PAYLOAD`. | Expires after hold window (after at least 1 full cycle). |
| 19 | `ERR_RADIO_SEQ_DROP` | `3 - 4` | Magenta | `2` (Link/Nav) | Transient (`5500 ms`) | `sq == SEQ_STALE`. | Expires after hold window (after at least 1 full cycle). |
| 22 | `ERR_GPS_NO_DATA` | `4 - 1` | Cyan | `2` (Link/Nav) | Persistent | No bytes received from M100 PRO GNSS UART (`gpsSerial`) for `> GPS_FIX_MAX_AGE_MS` (`4000 ms`) after boot. | Clears immediately when GNSS bytes arrive. |
| 23 | `ERR_GPS_FIX_LOST` | `4 - 2` | Cyan | `2` (Link/Nav) | Persistent | `boat.lastFsReason == FS_REASON_GPS_LOSS` OR (`sensors.fixesAccepted > 0 && !sensors.isFixValid()`). | Clears when `sensors.isFixValid()` returns `true` (and `FS_REASON_GPS_LOSS` clears). |
| 24 | `ERR_GPS_QUALITY_REJ` | `4 - 3` | Cyan | `2` (Link/Nav) | Transient (`5500 ms`) | `acceptOrRejectFix()` rejected fix due to `hdop > GPS_HDOP_MAX` or `sats < GPS_SATS_MIN`, OR `handleUbxPacket()` rejected fix due to `pdopVal > 2 * GPS_HDOP_MAX`. | Expires after hold window (after at least 1 full cycle). |
| 25 | `ERR_GPS_OUTLIER` | `4 - 4` | Cyan | `2` (Link/Nav) | Transient (`5500 ms`) | `acceptOrRejectFix()` rejected fix due to jump `> GPS_OUTLIER_MAX_M`. | Expires after hold window (after at least 1 full cycle). |
| 26 | `ERR_GPS_PARSE_ERR` | `4 - 5` | Cyan | `2` (Link/Nav) | Transient (`5500 ms`) | GNSS UBX checksum failure (`ubxState==8`), oversized UBX length (`>384`), or NMEA checksum/line-buffer overflow (`nmeaIdx >= sizeof(nmeaBuf) - 1`). | Expires after hold window (after at least 1 full cycle). |
| 27 | `ERR_NAV_NO_HEADING` | `4 - 6` | Cyan | `2` (Link/Nav) | Persistent | Autonomous mode (`navMode != NAV_MANUAL && !estopLatched`) blocked because `!headingUsable`. | Clears when heading becomes usable or mode returns to `NAV_MANUAL`. |
| 28 | `ERR_COMPASS_CAL_FAIL` | `4 - 7` | Cyan | `2` (Link/Nav) | Transient (`6000 ms`) | `stopSpinCal()` failed (`!calSpinActive` or `<25` samples / degenerate span) or `alignBowToTarget()` failed (`!compassOk`). | Expires after hold window (after at least 1 full cycle). |
| 29 | `ERR_CMD_REJECTED` | `5 - 1` | White | `3` (Protocol) | Transient (`6000 ms`) | `sendAck(..., status != 0, ...)` (rejected RTH/Loiter/Mission/SetHome/Fence/HdgHold/Cruise/Orbit/Waypoint/Cal/unknown mode). | Expires after hold window (after at least 1 full cycle). |
| 30 | `ERR_PKT_MALFORMED` | `5 - 2` | White | `3` (Protocol) | Transient (`6000 ms`) | Valid CRC frame has truncated payload (`pktLen < sizeof(Payload)`) or unknown `pktType`. | Expires after hold window (after at least 1 full cycle). |
| 34 | `ERR_CLI_CMD_UNKNOWN` | `5 - 6` | White | `3` (Protocol) | Transient (`6000 ms`) | Unrecognized command received on USB Serial CLI (`pollUsbSerialCli()`). | Expires after hold window (after at least 1 full cycle). |
