#pragma once
/*
  SWAMN_Config.h — Hardware Pinout & AP Configuration (Shore Remote ESP32 DevKit V1)
  ==================================================================================
  Acts as Phone Wi-Fi SoftAP (http://192.168.4.1), hosts the Ground Station
  dashboard (HTTP port 80 + WebSocket port 81), and bridges commands/telemetry
  to SWAMN_Boat_ESP32 over EBYTE E220 LoRa (or ESP-NOW for bench testing).
*/

#include "SWAMN_Protocol.h"

// ── Active Radio Link (MUST match SWAMN_Boat_ESP32) ────────────
#ifndef SWAMN_ACTIVE_LINK
#define SWAMN_ACTIVE_LINK       SWAMN_LINK_ESPNOW
#endif

// ── Shore SoftAP Credentials ───────────────────────────────────
#define AP_SSID                 "SWAMN_NET"
#define AP_PASSWORD             "swamn1234"
#define AP_CHANNEL              1
#define AP_MAX_CONN             6
#define AP_TX_POWER_UNIT        80    // 80 * 0.25 = 20 dBm max

// ── Optional Wi-Fi STA (Router/Hotspot for Google Maps) ────────
#define STA_SSID                ""
#define STA_PASS                ""

// ── EBYTE E220-900T22D LoRa Module (Serial2) ───────────────────
#define LORA_RX_PIN             16    // ESP32 RX2 <- E220 TXD
#define LORA_TX_PIN             17    // ESP32 TX2 -> E220 RXD
#define LORA_AUX_PIN            34    // Input-only
#define LORA_M0_PIN             5     // Output LOW = Normal Mode 0
#define LORA_M1_PIN             15    // Output LOW = Normal Mode 0
#define LORA_UART_BAUD          9600

// E220-900T22D Datasheet Register Config (MUST match SWAMN_Boat_ESP32)
#define E220_AUTO_CONFIG        1
#define E220_CHANNEL            18    // 850.125 + 18 = 868.125 MHz
#define E220_AIR_RATE_BITS      0x05  // 0x02=2.4k, 0x03=4.8k, 0x04=9.6k, 0x05=19.2k
#define E220_POWER_BITS         0x00  // 0x00=22dBm, 0x01=17dBm, 0x02=13dBm, 0x03=10dBm

// ── Optional Hardware Emergency-Stop Button (to GND) ───────────
#define ESTOP_BTN_PIN           33    // INPUT_PULLUP; press to GND = instant E-STOP
#define STATUS_LED_PIN          2

// ── Radio Scheduling & Retry Constants ─────────────────────────
#define DRIVE_MIN_INTERVAL_MS   ((SWAMN_ACTIVE_LINK == SWAMN_LINK_LORA) ? 60UL : 45UL)
#define HEARTBEAT_INTERVAL_MS   650UL
#define RELIABLE_RETRY_MS       ((SWAMN_ACTIVE_LINK == SWAMN_LINK_LORA) ? 500UL : 160UL)
#define RELIABLE_MAX_RETRIES    3
#define LINK_TIMEOUT_MS         8000UL
#define MAX_WAYPOINTS           32

// ── Default Failsafe Cache (synced from Boat via PKT_FAILSAFE_INFO) ─
#define DEFAULT_IDLE_RTH_S      300U
#define DEFAULT_LINK_RTH_S      60U
#define DEFAULT_VBAT_RTH_MV     0U
#define DEFAULT_FS_FLAGS        ((uint8_t)(FS_FLAG_AUTO_HOME | FS_FLAG_MISSION_RTH | FS_FLAG_GPS_LOSS_HOLD))
