#pragma once
/*
  SWAMN_Config.h — Hardware Pinout & Configuration (Boat: Arduino Nano 33 BLE Sense Rev2)
  ======================================================================================
  All signal pins are 3.3V logic. Power E220 LoRa, M100 PRO GPS, and BTS7960 VCC
  from your external 5V 5A supply (with shared GND to the Nano 33 BLE Sense Rev2).
*/

#include "SWAMN_Protocol.h"

// Nano 33 BLE Sense Rev2 has no Wi-Fi/ESP-NOW — LoRa only
#define SWAMN_ACTIVE_LINK       SWAMN_LINK_LORA

// ── EBYTE E220-900T22D LoRa Module (Serial1: D0/D1) ────────────
#define LORA_RX_PIN             0     // D0 (Serial1 RX) <- E220 TXD
#define LORA_TX_PIN             1     // D1 (Serial1 TX) -> E220 RXD
#define LORA_M0_PIN             2     // D2 -> E220 M0 (LOW = Normal Mode 0)
#define LORA_M1_PIN             3     // D3 -> E220 M1 (LOW = Normal Mode 0)
#define LORA_AUX_PIN            4     // D4 <- E220 AUX (HIGH = idle/ready)
#define LORA_UART_BAUD          9600  // E220 default UART baud

// E220-900T22D Register Config (Mode 3 @ 9600 8N1)
// Set E220_AUTO_CONFIG to 1 on BOTH Boat & Shore Remote if you want to force channel/rate/power.
#define E220_AUTO_CONFIG        1
#define E220_CHANNEL            18    // 850.125 + 18 = 868.125 MHz
#define E220_AIR_RATE_BITS      0x05  // 0x02=2.4k (default), 0x03=4.8k, 0x04=9.6k, 0x05=19.2k
#define E220_POWER_BITS         0x00  // 0x00=22dBm, 0x01=17dBm, 0x02=13dBm, 0x03=10dBm

// ── HGLRC M100 PRO GPS (2nd Hardware UART on A0/A1) & QMC5883L (Wire A4/A5) ──
#define GPS_RX_PIN              A0    // Nano RX <- M100 PRO TX (White/Yellow)
#define GPS_TX_PIN              A1    // Nano TX -> M100 PRO RX (Green)
#define GPS_UART_BAUD           115200
#define QMC5883L_ADDR           0x0D  // External QMC5883L compass on Wire (A4=SDA, A5=SCL)

// Quality gates (u-blox M10)
#define GPS_HDOP_MAX            2.5f
#define GPS_SATS_MIN            4
#define GPS_OUTLIER_MAX_M       20.0f
#define GPS_FIX_MAX_AGE_MS      4000UL

// ── Onboard Nano 33 BLE Sense Rev2 Sensors ─────────────────────
// BMI270 + BMM150 (9-axis IMU), HS3003 (Temp/Humidity), LPS22HB (Baro)
#define DEFAULT_MAG_DECL_DEG   -0.30f // Magnetic declination (deg)
#define TILT_SAFETY_ENABLED     0     // 0 = allow any Nano mounting angle; 1 = stop autonomous modes if |roll|/|pitch| > TILT_SAFETY_DEG
#define TILT_SAFETY_DEG         80.0f // Auto-stop autonomous modes if |roll| or |pitch| exceeds this (when TILT_SAFETY_ENABLED=1)
#define GYRO_YAW_DAMP_GAIN      0.18f // Gyro Z damping gain in autonomous PID

// ── BTS7960 Dual H-Bridge Motor Drivers (20 kHz mbed::PwmOut) ──
#define LEFT_RPWM_PIN           5     // D5
#define LEFT_LPWM_PIN           6     // D6
#define LEFT_REN_PIN            7     // D7
#define LEFT_LEN_PIN            8     // D8

#define RIGHT_RPWM_PIN          9     // D9
#define RIGHT_LPWM_PIN          10    // D10
#define RIGHT_REN_PIN           11    // D11
#define RIGHT_LEN_PIN           12    // D12

#define MOTOR_PWM_PERIOD_US     50    // 20 kHz (1 / 50 us)
#define MOTOR_SLEW_PCT_PER_SEC  500.0f

// ── Battery Voltage Divider (Optional A2) ──────────────────────
// Wire e.g. 100k (VBAT->A2) and 22k (A2->GND) => ratio ~ 5.545 (3.3V ADC)
#define VBAT_ENABLED            0
#define VBAT_ADC_PIN            A2
#define VBAT_DIVIDER_RATIO      5.545f

// ── Safety & Autonomous Navigation Tuning ──────────────────────
#define COMMAND_STOP_MS         1000UL
#define COMMAND_RTH_MS          60000UL
#define LINK_TIMEOUT_MS         8000UL
#define IDLE_RTH_MS             300000UL
#define TELEMETRY_LORA_MS       500UL
#define FAILSAFE_LORA_MS        2200UL
#define NAV_LOOP_MS             250UL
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

// ── Failsafe Defaults ──────────────────────────────────────────
#define DEFAULT_IDLE_RTH_S      ((uint16_t)(IDLE_RTH_MS / 1000UL))
#define DEFAULT_LINK_RTH_S      ((uint16_t)(COMMAND_RTH_MS / 1000UL))
#define DEFAULT_VBAT_RTH_MV     0U
#define DEFAULT_FS_FLAGS        ((uint8_t)(FS_FLAG_AUTO_HOME | FS_FLAG_MISSION_RTH | FS_FLAG_GPS_LOSS_HOLD))
#define IDLE_RTH_MIN_DIST_M     5.0
#define AUTO_HOME_MIN_SATS      5
#define AUTO_HOME_MAX_HDOP      2.2f
#define VBAT_RTH_MIN_VALID_MV   3000U
#define VBAT_RTH_HOLD_MS        3000UL
