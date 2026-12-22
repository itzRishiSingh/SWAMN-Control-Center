#pragma once
/*
  SWAMN_ErrorLed.h — Shared Non-Blocking LED Error Code Scheduler (Pure C++14)
  =============================================================================
  Keep byte-identical in:
    - arduino_sketches/SWAMN_Boat_Nano33BLE/SWAMN_ErrorLed.h
    - arduino_sketches/SWAMN_Remote_ESP32/SWAMN_ErrorLed.h

  Encoding:
    - Group   (1..5 Long flashes):  350 ms ON / 180 ms OFF, then 400 ms dark pause
    - Subcode (1..7 Short flashes): 120 ms ON / 160 ms OFF, then 900 ms inter-error gap
    - Longest pattern (5-6) cycle = 5*350 + 4*180 + 400 + 6*120 + 5*160 + 900 = 5290 ms
*/

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum SwamnErrorId : uint8_t {
  ERR_NONE               = 0,
  ERR_ESTOP_LATCHED      = 1,
  ERR_TILT_SAFETY        = 2,
  ERR_GEOFENCE_BREACH    = 3,
  ERR_LOW_BATTERY        = 4,
  ERR_IDLE_FAILSAFE      = 5,
  ERR_DRIVE_WATCHDOG     = 6,
  ERR_IMU_INIT           = 7,
  ERR_WIFI_AP_FAIL       = 8,
  ERR_COMPASS_FAIL       = 9,
  ERR_ENV_SENSOR         = 10,
  ERR_WIFI_STA_FAIL      = 11,
  ERR_BARO_SENSOR        = 12,
  ERR_NVS_FAIL           = 13,
  ERR_LORA_HW_FAIL       = 14,
  ERR_ESPNOW_INIT        = 15,
  ERR_LINK_LOST          = 16,
  ERR_RADIO_TX_FAIL      = 17,
  ERR_RADIO_CRC_FRAME    = 18,
  ERR_RADIO_SEQ_DROP     = 19,
  ERR_REL_CMD_TIMEOUT    = 20,
  ERR_RADIO_BUF_OVERFLOW = 21,
  ERR_GPS_NO_DATA        = 22,
  ERR_GPS_FIX_LOST       = 23,
  ERR_GPS_QUALITY_REJ    = 24,
  ERR_GPS_OUTLIER        = 25,
  ERR_GPS_PARSE_ERR      = 26,
  ERR_NAV_NO_HEADING     = 27,
  ERR_COMPASS_CAL_FAIL   = 28,
  ERR_CMD_REJECTED       = 29,
  ERR_PKT_MALFORMED      = 30,
  ERR_WS_JSON_INVALID    = 31,
  ERR_HTTP_BAD_REQ       = 32,
  ERR_WS_CONN_FAIL       = 33,
  ERR_CLI_CMD_UNKNOWN    = 34,
  SWAMN_ERR_COUNT        = 35
};

enum SwamnLedColor : uint8_t {
  SWAMN_RGB_OFF     = 0,
  SWAMN_RGB_RED     = 1,
  SWAMN_RGB_GREEN   = 2,
  SWAMN_RGB_YELLOW  = 3,
  SWAMN_RGB_BLUE    = 4,
  SWAMN_RGB_MAGENTA = 5,
  SWAMN_RGB_CYAN    = 6,
  SWAMN_RGB_WHITE   = 7
};

enum SwamnErrPrio : uint8_t {
  PRIO_CRITICAL = 0,
  PRIO_HARDWARE = 1,
  PRIO_LINK_NAV = 2,
  PRIO_PROTOCOL = 3
};

enum SwamnErrBoardMask : uint8_t {
  BOARD_BOAT   = 1,
  BOARD_REMOTE = 2,
  BOARD_BOTH   = 3
};

struct SwamnErrorDef {
  uint8_t     id;
  uint8_t     group;
  uint8_t     subcode;
  uint8_t     color;
  uint8_t     prio;
  uint8_t     boardMask;
  uint16_t    defaultHoldMs;
  const char *name;
};

struct SwamnLedOutput {
  bool    overrideActive;
  bool    monoOn;
  uint8_t rgbMask;
  uint8_t activeErrorId;
  uint8_t activeCount;
};

static inline const SwamnErrorDef &swamnGetErrorDef(uint8_t errId) {
  static const SwamnErrorDef defs[SWAMN_ERR_COUNT] = {
    { ERR_NONE,               0, 0, SWAMN_RGB_OFF,     PRIO_PROTOCOL, BOARD_BOTH,   0,    "ERR_NONE"               },
    { ERR_ESTOP_LATCHED,      1, 1, SWAMN_RGB_RED,     PRIO_CRITICAL, BOARD_BOTH,   0,    "ERR_ESTOP_LATCHED"      },
    { ERR_TILT_SAFETY,        1, 2, SWAMN_RGB_RED,     PRIO_CRITICAL, BOARD_BOAT,   0,    "ERR_TILT_SAFETY"        },
    { ERR_GEOFENCE_BREACH,    1, 3, SWAMN_RGB_RED,     PRIO_CRITICAL, BOARD_BOTH,   0,    "ERR_GEOFENCE_BREACH"    },
    { ERR_LOW_BATTERY,        1, 4, SWAMN_RGB_RED,     PRIO_CRITICAL, BOARD_BOTH,   0,    "ERR_LOW_BATTERY"        },
    { ERR_IDLE_FAILSAFE,      1, 5, SWAMN_RGB_RED,     PRIO_CRITICAL, BOARD_BOTH,   0,    "ERR_IDLE_FAILSAFE"      },
    { ERR_DRIVE_WATCHDOG,     1, 6, SWAMN_RGB_RED,     PRIO_CRITICAL, BOARD_BOAT,   5500, "ERR_DRIVE_WATCHDOG"     },
    { ERR_IMU_INIT,           2, 1, SWAMN_RGB_YELLOW,  PRIO_HARDWARE, BOARD_BOAT,   0,    "ERR_IMU_INIT"           },
    { ERR_WIFI_AP_FAIL,       2, 1, SWAMN_RGB_YELLOW,  PRIO_HARDWARE, BOARD_REMOTE, 0,    "ERR_WIFI_AP_FAIL"       },
    { ERR_COMPASS_FAIL,       2, 2, SWAMN_RGB_YELLOW,  PRIO_HARDWARE, BOARD_BOTH,   0,    "ERR_COMPASS_FAIL"       },
    { ERR_ENV_SENSOR,         2, 3, SWAMN_RGB_YELLOW,  PRIO_HARDWARE, BOARD_BOAT,   0,    "ERR_ENV_SENSOR"         },
    { ERR_WIFI_STA_FAIL,      2, 3, SWAMN_RGB_YELLOW,  PRIO_HARDWARE, BOARD_REMOTE, 0,    "ERR_WIFI_STA_FAIL"      },
    { ERR_BARO_SENSOR,        2, 4, SWAMN_RGB_YELLOW,  PRIO_HARDWARE, BOARD_BOAT,   0,    "ERR_BARO_SENSOR"        },
    { ERR_NVS_FAIL,           2, 4, SWAMN_RGB_YELLOW,  PRIO_HARDWARE, BOARD_REMOTE, 5500, "ERR_NVS_FAIL"           },
    { ERR_LORA_HW_FAIL,       2, 5, SWAMN_RGB_YELLOW,  PRIO_HARDWARE, BOARD_BOTH,   0,    "ERR_LORA_HW_FAIL"       },
    { ERR_ESPNOW_INIT,        2, 6, SWAMN_RGB_YELLOW,  PRIO_HARDWARE, BOARD_REMOTE, 0,    "ERR_ESPNOW_INIT"        },
    { ERR_LINK_LOST,          3, 1, SWAMN_RGB_MAGENTA, PRIO_LINK_NAV, BOARD_BOTH,   0,    "ERR_LINK_LOST"          },
    { ERR_RADIO_TX_FAIL,      3, 2, SWAMN_RGB_MAGENTA, PRIO_LINK_NAV, BOARD_BOTH,   5500, "ERR_RADIO_TX_FAIL"      },
    { ERR_RADIO_CRC_FRAME,    3, 3, SWAMN_RGB_MAGENTA, PRIO_LINK_NAV, BOARD_BOTH,   5500, "ERR_RADIO_CRC_FRAME"    },
    { ERR_RADIO_SEQ_DROP,     3, 4, SWAMN_RGB_MAGENTA, PRIO_LINK_NAV, BOARD_BOTH,   5500, "ERR_RADIO_SEQ_DROP"     },
    { ERR_REL_CMD_TIMEOUT,    3, 5, SWAMN_RGB_MAGENTA, PRIO_LINK_NAV, BOARD_REMOTE, 5500, "ERR_REL_CMD_TIMEOUT"    },
    { ERR_RADIO_BUF_OVERFLOW, 3, 6, SWAMN_RGB_MAGENTA, PRIO_LINK_NAV, BOARD_REMOTE, 5500, "ERR_RADIO_BUF_OVERFLOW" },
    { ERR_GPS_NO_DATA,        4, 1, SWAMN_RGB_CYAN,    PRIO_LINK_NAV, BOARD_BOAT,   0,    "ERR_GPS_NO_DATA"        },
    { ERR_GPS_FIX_LOST,       4, 2, SWAMN_RGB_CYAN,    PRIO_LINK_NAV, BOARD_BOTH,   0,    "ERR_GPS_FIX_LOST"       },
    { ERR_GPS_QUALITY_REJ,    4, 3, SWAMN_RGB_CYAN,    PRIO_LINK_NAV, BOARD_BOAT,   5500, "ERR_GPS_QUALITY_REJ"    },
    { ERR_GPS_OUTLIER,        4, 4, SWAMN_RGB_CYAN,    PRIO_LINK_NAV, BOARD_BOAT,   5500, "ERR_GPS_OUTLIER"        },
    { ERR_GPS_PARSE_ERR,      4, 5, SWAMN_RGB_CYAN,    PRIO_LINK_NAV, BOARD_BOAT,   5500, "ERR_GPS_PARSE_ERR"      },
    { ERR_NAV_NO_HEADING,     4, 6, SWAMN_RGB_CYAN,    PRIO_LINK_NAV, BOARD_BOAT,   0,    "ERR_NAV_NO_HEADING"     },
    { ERR_COMPASS_CAL_FAIL,   4, 7, SWAMN_RGB_CYAN,    PRIO_LINK_NAV, BOARD_BOAT,   6000, "ERR_COMPASS_CAL_FAIL"   },
    { ERR_CMD_REJECTED,       5, 1, SWAMN_RGB_WHITE,   PRIO_PROTOCOL, BOARD_BOTH,   6000, "ERR_CMD_REJECTED"       },
    { ERR_PKT_MALFORMED,      5, 2, SWAMN_RGB_WHITE,   PRIO_PROTOCOL, BOARD_BOTH,   6000, "ERR_PKT_MALFORMED"      },
    { ERR_WS_JSON_INVALID,    5, 3, SWAMN_RGB_WHITE,   PRIO_PROTOCOL, BOARD_REMOTE, 6000, "ERR_WS_JSON_INVALID"    },
    { ERR_HTTP_BAD_REQ,       5, 4, SWAMN_RGB_WHITE,   PRIO_PROTOCOL, BOARD_REMOTE, 6000, "ERR_HTTP_BAD_REQ"       },
    { ERR_WS_CONN_FAIL,       5, 5, SWAMN_RGB_WHITE,   PRIO_PROTOCOL, BOARD_REMOTE, 6000, "ERR_WS_CONN_FAIL"       },
    { ERR_CLI_CMD_UNKNOWN,    5, 6, SWAMN_RGB_WHITE,   PRIO_PROTOCOL, BOARD_BOAT,   6000, "ERR_CLI_CMD_UNKNOWN"    }
  };
  return (errId < SWAMN_ERR_COUNT) ? defs[errId] : defs[ERR_NONE];
}

class SwamnErrorLedScheduler {
public:
  static constexpr uint16_t LONG_ON_MS   = 350U;
  static constexpr uint16_t LONG_OFF_MS  = 180U;
  static constexpr uint16_t GROUP_GAP_MS = 400U;
  static constexpr uint16_t SHORT_ON_MS  = 120U;
  static constexpr uint16_t SHORT_OFF_MS = 160U;
  static constexpr uint16_t INTER_GAP_MS = 900U;

  SwamnErrorLedScheduler() { reset(); }

  void reset() {
    persistentMask              = 0ULL;
    transientMask               = 0ULL;
    transientPendingDisplayMask = 0ULL;
    for (uint8_t i = 0; i < SWAMN_ERR_COUNT; i++) {
      transientUntilMs[i] = 0U;
    }
    curErr       = ERR_NONE;
    phase        = PHASE_IDLE;
    pulseIdx     = 0U;
    phaseStartMs = 0U;
  }

  void setPersistent(uint8_t errId, bool active) {
    if (errId == ERR_NONE || errId >= SWAMN_ERR_COUNT) return;
    const uint64_t bit = ((uint64_t)1ULL << errId);
    if (active) {
      persistentMask |= bit;
    } else {
      persistentMask &= ~bit;
      if (curErr == errId && (transientMask & bit) == 0ULL) {
        curErr   = ERR_NONE;
        phase    = PHASE_IDLE;
        pulseIdx = 0U;
      }
    }
  }

  void triggerTransient(uint8_t errId, uint32_t nowMs, uint32_t holdMs = 0U) {
    if (errId == ERR_NONE || errId >= SWAMN_ERR_COUNT) return;
    const SwamnErrorDef &def = swamnGetErrorDef(errId);
    uint32_t effectiveHold = (holdMs > 0U) ? holdMs : (uint32_t)def.defaultHoldMs;
    if (effectiveHold == 0U) effectiveHold = 5500U;
    const uint64_t bit = ((uint64_t)1ULL << errId);
    transientMask               |= bit;
    transientPendingDisplayMask |= bit;
    transientUntilMs[errId]      = nowMs + effectiveHold;
  }

  void clear(uint8_t errId) {
    if (errId == ERR_NONE || errId >= SWAMN_ERR_COUNT) return;
    const uint64_t bit = ((uint64_t)1ULL << errId);
    persistentMask              &= ~bit;
    transientMask               &= ~bit;
    transientPendingDisplayMask &= ~bit;
    transientUntilMs[errId]      = 0U;
    if (curErr == errId) {
      curErr   = ERR_NONE;
      phase    = PHASE_IDLE;
      pulseIdx = 0U;
    }
  }

  void clearAll() {
    reset();
  }

  bool isActive(uint8_t errId, uint32_t nowMs) const {
    if (errId == ERR_NONE || errId >= SWAMN_ERR_COUNT) return false;
    const uint64_t bit = ((uint64_t)1ULL << errId);
    if ((persistentMask & bit) != 0ULL) return true;
    if ((transientMask & bit) == 0ULL) return false;
    if ((transientPendingDisplayMask & bit) != 0ULL) return true;
    if (curErr == errId) return true;
    return (int32_t)(nowMs - transientUntilMs[errId]) < 0;
  }

  uint8_t activeCount(uint32_t nowMs) const {
    uint8_t count = 0U;
    for (uint8_t id = 1U; id < SWAMN_ERR_COUNT; id++) {
      if (isActive(id, nowMs)) count++;
    }
    return count;
  }

  SwamnLedOutput update(uint32_t nowMs) {
    // 1. If current playing error was cleared (persistent cleared & no transient), stop immediately
    if (curErr != ERR_NONE) {
      const uint64_t curBit = ((uint64_t)1ULL << curErr);
      if ((persistentMask & curBit) == 0ULL && (transientMask & curBit) == 0ULL) {
        curErr   = ERR_NONE;
        phase    = PHASE_IDLE;
        pulseIdx = 0U;
      }
    }

    // 2. Expire non-playing transients that have already completed >= 1 cycle
    expireTransients(nowMs, false);

    // 3. Check if any error remains active
    uint64_t mask = computeActiveMask(nowMs);
    if (mask == 0ULL) {
      curErr       = ERR_NONE;
      phase        = PHASE_IDLE;
      pulseIdx     = 0U;
      phaseStartMs = nowMs;
      return { false, false, SWAMN_RGB_OFF, ERR_NONE, 0U };
    }

    // 4. If idle, pick highest-priority (lowest prio, lowest id) error and start playback
    if (curErr == ERR_NONE) {
      curErr       = selectNextError(ERR_NONE, mask);
      phase        = PHASE_LONG_ON;
      pulseIdx     = 0U;
      phaseStartMs = nowMs;
    } else {
      // 5. Advance phase non-blockingly using 32-bit wraparound-safe delta
      uint8_t steps = 0U;
      while (curErr != ERR_NONE && steps < 64U) {
        uint32_t dur = phaseDurationMs(curErr, phase);
        if ((uint32_t)(nowMs - phaseStartMs) < dur) break;
        phaseStartMs += dur;
        steps++;
        advancePhase(nowMs);
      }
      if (steps >= 64U && curErr != ERR_NONE) {
        phaseStartMs = nowMs;
      }
    }

    if (curErr == ERR_NONE) {
      return { false, false, SWAMN_RGB_OFF, ERR_NONE, 0U };
    }

    const uint8_t cnt   = activeCount(nowMs);
    const bool    ledOn = (phase == PHASE_LONG_ON || phase == PHASE_SHORT_ON);
    const uint8_t rgb   = ledOn ? swamnGetErrorDef(curErr).color : (uint8_t)SWAMN_RGB_OFF;
    return { true, ledOn, rgb, curErr, cnt };
  }

  uint8_t currentErrorId() const { return curErr; }

private:
  enum Phase : uint8_t {
    PHASE_IDLE      = 0,
    PHASE_LONG_ON   = 1,
    PHASE_LONG_OFF  = 2,
    PHASE_GROUP_GAP = 3,
    PHASE_SHORT_ON  = 4,
    PHASE_SHORT_OFF = 5,
    PHASE_INTER_GAP = 6
  };

  uint64_t persistentMask;
  uint64_t transientMask;
  uint64_t transientPendingDisplayMask;
  uint32_t transientUntilMs[SWAMN_ERR_COUNT];
  uint8_t  curErr;
  uint8_t  phase;
  uint8_t  pulseIdx;
  uint32_t phaseStartMs;

  void expireTransients(uint32_t nowMs, bool allowCur) {
    for (uint8_t id = 1U; id < SWAMN_ERR_COUNT; id++) {
      const uint64_t bit = ((uint64_t)1ULL << id);
      if ((transientMask & bit) == 0ULL) continue;
      if (!allowCur && id == curErr) continue;
      if ((transientPendingDisplayMask & bit) != 0ULL) continue;
      if ((int32_t)(nowMs - transientUntilMs[id]) >= 0) {
        transientMask &= ~bit;
      }
    }
  }

  uint64_t computeActiveMask(uint32_t nowMs) const {
    uint64_t mask = persistentMask;
    for (uint8_t id = 1U; id < SWAMN_ERR_COUNT; id++) {
      if (isActive(id, nowMs)) {
        mask |= ((uint64_t)1ULL << id);
      }
    }
    return mask;
  }

  static uint16_t sortKey(uint8_t errId) {
    const SwamnErrorDef &def = swamnGetErrorDef(errId);
    return (uint16_t)(((uint16_t)def.prio << 8) | (uint16_t)errId);
  }

  static uint8_t selectNextError(uint8_t afterId, uint64_t mask) {
    if (mask == 0ULL) return ERR_NONE;

    uint8_t  bestFirstId  = ERR_NONE;
    uint16_t bestFirstKey = 0xFFFFU;
    uint8_t  bestNextId   = ERR_NONE;
    uint16_t bestNextKey  = 0xFFFFU;
    const uint16_t afterKey = (afterId != ERR_NONE && afterId < SWAMN_ERR_COUNT)
                                ? sortKey(afterId) : 0U;

    for (uint8_t id = 1U; id < SWAMN_ERR_COUNT; id++) {
      if ((mask & ((uint64_t)1ULL << id)) == 0ULL) continue;
      const uint16_t k = sortKey(id);
      if (k < bestFirstKey) {
        bestFirstKey = k;
        bestFirstId  = id;
      }
      if (afterId != ERR_NONE && k > afterKey && k < bestNextKey) {
        bestNextKey = k;
        bestNextId  = id;
      }
    }
    return (bestNextId != ERR_NONE) ? bestNextId : bestFirstId;
  }

  static uint32_t phaseDurationMs(uint8_t errId, uint8_t ph) {
    (void)errId;
    switch (ph) {
      case PHASE_LONG_ON:   return LONG_ON_MS;
      case PHASE_LONG_OFF:  return LONG_OFF_MS;
      case PHASE_GROUP_GAP: return GROUP_GAP_MS;
      case PHASE_SHORT_ON:  return SHORT_ON_MS;
      case PHASE_SHORT_OFF: return SHORT_OFF_MS;
      case PHASE_INTER_GAP: return INTER_GAP_MS;
      default:              return 0U;
    }
  }

  void advancePhase(uint32_t nowMs) {
    const SwamnErrorDef &def = swamnGetErrorDef(curErr);
    switch (phase) {
      case PHASE_LONG_ON:
        if ((uint8_t)(pulseIdx + 1U) < def.group) {
          phase = PHASE_LONG_OFF;
        } else {
          phase = PHASE_GROUP_GAP;
        }
        break;

      case PHASE_LONG_OFF:
        pulseIdx++;
        phase = PHASE_LONG_ON;
        break;

      case PHASE_GROUP_GAP:
        pulseIdx = 0U;
        phase    = (def.subcode > 0U) ? PHASE_SHORT_ON : PHASE_INTER_GAP;
        break;

      case PHASE_SHORT_ON:
        if ((uint8_t)(pulseIdx + 1U) < def.subcode) {
          phase = PHASE_SHORT_OFF;
        } else {
          phase = PHASE_INTER_GAP;
        }
        break;

      case PHASE_SHORT_OFF:
        pulseIdx++;
        phase = PHASE_SHORT_ON;
        break;

      case PHASE_INTER_GAP: {
        const uint8_t  finishedId = curErr;
        const uint64_t finBit     = ((uint64_t)1ULL << finishedId);
        transientPendingDisplayMask &= ~finBit;
        expireTransients(nowMs, true);
        const uint64_t mask = computeActiveMask(nowMs);
        curErr   = selectNextError(finishedId, mask);
        pulseIdx = 0U;
        phase    = (curErr != ERR_NONE) ? PHASE_LONG_ON : PHASE_IDLE;
        break;
      }

      default:
        curErr   = ERR_NONE;
        phase    = PHASE_IDLE;
        pulseIdx = 0U;
        break;
    }
  }
};

#ifdef ARDUINO
#include <Arduino.h>

static inline void swamnApplyMonoErrorLed(uint8_t pin, bool activeHigh, bool on) {
  digitalWrite(pin, (on == activeHigh) ? HIGH : LOW);
}

#if defined(LEDR) && defined(LEDG) && defined(LEDB)
static inline void swamnApplyNanoRgbErrorLed(const SwamnLedOutput &out) {
  // Nano 33 BLE onboard RGB LED pins are active LOW
  digitalWrite(LEDR, (out.rgbMask & SWAMN_RGB_RED)   ? LOW : HIGH);
  digitalWrite(LEDG, (out.rgbMask & SWAMN_RGB_GREEN) ? LOW : HIGH);
  digitalWrite(LEDB, (out.rgbMask & SWAMN_RGB_BLUE)  ? LOW : HIGH);
#ifdef LED_BUILTIN
  digitalWrite(LED_BUILTIN, out.monoOn ? HIGH : LOW);
#endif
}
#endif
#endif
