#pragma once
/*
  SWAMN_Config.h — Hardware Pinout & Radio Link Configuration (Boat ESP32 DevKit V1)
  ===================================================================================
  Note on Strapping Pins:
    - GPIO 12 is intentionally NOT used (MTDI flash-voltage boot strapping hazard).
    - GPIO 1 / 3 are reserved for USB Serial monitor debug @ 115200 baud.
    - Input-only ADC1 pins (34, 35, 36) are used exclusively as inputs.
*/

#include "SWAMN_Protocol.h"

// ── Active Radio Link ──────────────────────────────────────────
// Choose SWAMN_LINK_LORA   when EBYTE E220-900T22D UART modules are wired.
// Choose SWAMN_LINK_ESPNOW for zero-hardware desk testing between 2 ESP32s!
#ifndef SWAMN_ACTIVE_LINK
#define SWAMN_ACTIVE_LINK       SWAMN_LINK_LORA
#endif

// ESP-NOW RF channel (must match Shore ESP32 SoftAP channel)
#define ESPNOW_CHANNEL          1

// ── EBYTE E220-900T22D LoRa Module (Serial2) ───────────────────
#define LORA_RX_PIN             16    // ESP32 RX2 <- E220 TXD
#define LORA_TX_PIN             17    // ESP32 TX2 -> E220 RXD
#define LORA_AUX_PIN            34    // Input-only: HIGH when module is idle/ready
#define LORA_M0_PIN             5     // Output: LOW = Normal Mode 0
#define LORA_M1_PIN             15    // Output: LOW = Normal Mode 0
#define LORA_UART_BAUD          9600  // E220 factory default UART baud

// E220-900T22D Datasheet Register Config (Mode 3 @ 9600 8N1)
// Factory default: CH=23 (0x17 => 873.125 MHz), 2.4 kbps air rate, 22 dBm, Transparent mode.
// Frequency formula: 850.125 + CH * 1 MHz (CH = 0..80). CH=16 -> 866.125 MHz (India 865-867 SRD).
// Set E220_AUTO_CONFIG to 1 on BOTH Boat & Remote to write channel/rate/power at boot.
#define E220_AUTO_CONFIG        1
#define E220_CHANNEL            18    // 850.125 + 18 = 868.125 MHz
#define E220_AIR_RATE_BITS      0x05  // 0x02=2.4k (default), 0x03=4.8k, 0x04=9.6k, 0x05=19.2k
#define E220_POWER_BITS         0x00  // 0x00=22dBm, 0x01=17dBm, 0x02=13dBm, 0x03=10dBm

// ── HGLRC M100 PRO GPS + QMC5883L Compass ──────────────────────
#define GPS_RX_PIN              35    // Input-only <- M100 PRO TX (White/Yellow)
#define GPS_TX_PIN              4     // Output     -> M100 PRO RX (Green)
#define GPS_UART_BAUD           115200

#define I2C_SDA_PIN             21    // M100 PRO SDA (Orange)
#define I2C_SCL_PIN             22    // M100 PRO SCL (Blue)
#define QMC5883L_ADDR           0x0D
#define DEFAULT_MAG_DECL_DEG   -0.30f // Magnetic declination (Varanasi/India ~ -0.3 deg)

// Quality gates (u-blox M10)
#define GPS_HDOP_MAX            2.5f
#define GPS_SATS_MIN            4
#define GPS_OUTLIER_MAX_M       20.0f
#define GPS_FIX_MAX_AGE_MS      4000UL

// ── BTS7960 Dual H-Bridge Motor Drivers ────────────────────────
#define LEFT_RPWM_PIN           25
#define LEFT_LPWM_PIN           26
#define LEFT_REN_PIN            27
#define LEFT_LEN_PIN            14

#define RIGHT_RPWM_PIN          32
#define RIGHT_LPWM_PIN          33
#define RIGHT_REN_PIN           23    // Safe bidirectional GPIO (avoids GPIO12 strapping)
#define RIGHT_LEN_PIN           13

#define MOTOR_PWM_FREQ_HZ       20000
#define MOTOR_PWM_RES_BITS      8
#define MOTOR_SLEW_PCT_PER_SEC  500.0f

// ── Battery Voltage Divider (Optional ADC1) ────────────────────
// Wire e.g. 100k (VBAT->GPIO36) and 22k (GPIO36->GND) => factor ~ 5.545
// Set VBAT_ENABLED to 1 when divider is wired, 0 otherwise (reports 0.00V cleanly).
#define VBAT_ENABLED            0
#define VBAT_ADC_PIN            36    // VP (ADC1_CH0)
#define VBAT_DIVIDER_RATIO      5.545f

// ── Status LED ─────────────────────────────────────────────────
#define STATUS_LED_PIN          2

// ── Safety & Autonomous Navigation Tuning ──────────────────────
#define COMMAND_STOP_MS         1000UL   // Stop motors after 1s of lost manual link
#define COMMAND_RTH_MS          60000UL  // Auto-trigger RTH after 60s silence if home set
#define IDLE_RTH_MS             300000UL // Auto-trigger RTH after 5 min of no user command
#define TELEMETRY_LORA_MS       500UL    // Telemetry period on 19.2k half-duplex LoRa
#define TELEMETRY_ESPNOW_MS     250UL    // Faster telemetry on ESP-NOW
#define FAILSAFE_LORA_MS        2200UL   // Failsafe status period on LoRa
#define FAILSAFE_ESPNOW_MS      600UL    // Failsafe status period on ESP-NOW
#define NAV_LOOP_MS             250UL    // RTH / Loiter / Mission PID update rate
#define ARRIVAL_RADIUS_M        3.0f
#define RTH_BASE_SPEED_FAR      55.0f
#define RTH_BASE_SPEED_MID      40.0f
#define RTH_BASE_SPEED_NEAR     22.0f
#define PATROL_DEFAULT_SPEED    45.0f
#define HDG_HOLD_DEFAULT_SPEED  35.0f
#define CRUISE_DEFAULT_SPEED    45.0f
#define ORBIT_DEFAULT_SPEED     40.0f
#define ORBIT_DEFAULT_RADIUS_M  12.0f
#define MAX_WAYPOINTS           32

// ── Failsafe Defaults (persisted in NVS 'swamn_fs') ────────────
#define DEFAULT_IDLE_RTH_S      ((uint16_t)(IDLE_RTH_MS / 1000UL))
#define DEFAULT_LINK_RTH_S      ((uint16_t)(COMMAND_RTH_MS / 1000UL))
#define DEFAULT_VBAT_RTH_MV     0U
#define DEFAULT_FS_FLAGS        ((uint8_t)(FS_FLAG_AUTO_HOME | FS_FLAG_MISSION_RTH | FS_FLAG_GPS_LOSS_HOLD))
#define IDLE_RTH_MIN_DIST_M     5.0
#define AUTO_HOME_MIN_SATS      5
#define AUTO_HOME_MAX_HDOP      2.2f
#define VBAT_RTH_MIN_VALID_MV   3000U
#define VBAT_RTH_HOLD_MS        3000UL
