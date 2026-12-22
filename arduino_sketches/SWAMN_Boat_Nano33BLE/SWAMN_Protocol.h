#pragma once
/*
  SWAMN_Protocol.h — Shared Framed Binary Radio Protocol (LoRa E220 & ESP-NOW)
  ===========================================================================
  Keep byte-identical in both SWAMN_Boat_ESP32/ and SWAMN_Remote_ESP32/.

  Frame Wire Format (max 64 bytes):
    [0]      0xAA  (Sync 1)
    [1]      0x55  (Sync 2)
    [2]      type  (SwamnPktType)
    [3]      session (Random ID per remote boot, avoids stale-seq lockout)
    [4..5]   seq   (uint16_t little-endian sequence number)
    [6]      len   (payload length, 0..SWAMN_MAX_PAYLOAD)
    [7..7+len-1]   payload bytes
    [7+len..8+len] CRC-16/CCITT-FALSE over bytes [2 .. 6+len]
*/

#include <Arduino.h>
#include <stdint.h>
#include <string.h>

// Link transport options
#define SWAMN_LINK_LORA   1   // EBYTE E220-900T22D UART module on Serial2
#define SWAMN_LINK_ESPNOW 2   // Built-in 2.4GHz ESP-NOW (bench test without LoRa)

#define SWAMN_SYNC_0      0xAA
#define SWAMN_SYNC_1      0x55
#define SWAMN_MAX_PAYLOAD 48
#define SWAMN_MAX_FRAME   (9 + SWAMN_MAX_PAYLOAD)

enum SwamnPktType : uint8_t {
  // Shore -> Boat commands
  PKT_DRIVE        = 0x01,
  PKT_MODE         = 0x03,
  PKT_WAYPOINT_ADD = 0x04,
  PKT_COMPASS_CAL  = 0x05,
  PKT_HEARTBEAT    = 0x06,
  PKT_FAILSAFE_CFG = 0x07,
  PKT_LINK_CFG     = 0x08,

  // Boat -> Shore responses & telemetry
  PKT_ACK           = 0x80,
  PKT_TELEMETRY     = 0x81,
  PKT_CAL_STATUS    = 0x82,
  PKT_HOME_INFO     = 0x83,
  PKT_FAILSAFE_INFO = 0x84,
};

enum SwamnModeCmd : uint8_t {
  MODE_CMD_MANUAL       = 0,
  MODE_CMD_RTH          = 1,
  MODE_CMD_LOITER       = 2,
  MODE_CMD_MISSION      = 3,
  MODE_CMD_SETHOME_CUR  = 4,
  MODE_CMD_SETHOME_LL   = 5,
  MODE_CMD_FENCE_SET    = 6,
  MODE_CMD_FENCE_OFF    = 7,
  MODE_CMD_WP_CLEAR     = 8,
  MODE_CMD_STOP_ALL     = 9,
  MODE_CMD_REQ_INFO     = 10,
  MODE_CMD_HEADING_HOLD = 11,
  MODE_CMD_CRUISE_FWD   = 12,
  MODE_CMD_ORBIT        = 13,
  MODE_CMD_TRIM_SET     = 14,
  MODE_CMD_PING_IDLE    = 15,
};

enum SwamnCalCmd : uint8_t {
  CAL_CMD_STATUS      = 0,
  CAL_CMD_START       = 1,
  CAL_CMD_STOP        = 2,
  CAL_CMD_ALIGN       = 3,
  CAL_CMD_INVERT      = 4,
  CAL_CMD_OFFSET      = 5,
  CAL_CMD_DECLINATION = 6,
  CAL_CMD_RESET       = 7,
};

// Telemetry flag bits
#define TLM_FLAG_GPS_FIX       (1u << 0)
#define TLM_FLAG_COMPASS_OK    (1u << 1)
#define TLM_FLAG_RTH_ACTIVE    (1u << 2)
#define TLM_FLAG_LOITER_ACTIVE (1u << 3)
#define TLM_FLAG_MISSION_ACT   (1u << 4)
#define TLM_FLAG_FENCE_ACTIVE  (1u << 5)
#define TLM_FLAG_FENCE_BREACH  (1u << 6)
#define TLM_FLAG_HOME_SET      (1u << 7)

// Failsafe configuration flags
#define FS_FLAG_AUTO_HOME      (1u << 0)
#define FS_FLAG_MISSION_RTH    (1u << 1)
#define FS_FLAG_MISSION_LOOP   (1u << 2)
#define FS_FLAG_GPS_LOSS_HOLD  (1u << 3)

enum SwamnFsReason : uint8_t {
  FS_REASON_NONE      = 0,
  FS_REASON_IDLE_5MIN = 1,
  FS_REASON_LINK_LOST = 2,
  FS_REASON_GEOFENCE  = 3,
  FS_REASON_LOW_VBAT  = 4,
  FS_REASON_GPS_LOSS  = 5,
};

enum SwamnExtraMode : uint8_t {
  EXTRA_MODE_NONE     = 0,
  EXTRA_MODE_HDG_HOLD = 1,
  EXTRA_MODE_CRUISE   = 2,
  EXTRA_MODE_ORBIT    = 3,
};

#pragma pack(push, 1)

struct DrivePayload {
  int8_t  left;    // -100..100
  int8_t  right;   // -100..100
  uint8_t estop;   // 1 = immediate E-STOP
};

struct ModePayload {
  uint8_t  mode;     // SwamnModeCmd
  int32_t  lat_e7;   // degrees * 1e7
  int32_t  lon_e7;   // degrees * 1e7
  uint16_t param_m;  // radius in metres (Loiter/Fence) or arrival radius
};

struct WaypointPayload {
  uint8_t index;
  uint8_t total;
  int32_t lat_e7;
  int32_t lon_e7;
};

struct CompassCalPayload {
  uint8_t subcmd;    // SwamnCalCmd
  int32_t arg_cdeg;  // centidegrees (value * 100)
};

struct HeartbeatPayload {
  uint8_t flags;
};

struct LinkConfigPayload {
  uint8_t link;      // SWAMN_LINK_LORA (1) or SWAMN_LINK_ESPNOW (2)
};

struct AckPayload {
  uint16_t ack_seq;
  uint8_t  ack_type;
  uint8_t  status;   // 0 = ok, 1 = error
  int32_t  value;    // auxiliary return (e.g. heading_offset_cdeg or samples)
};

struct TelemetryPayload {
  int32_t  lat_e7;
  int32_t  lon_e7;
  uint16_t speed_cms;       // cm/s -> km/h = speed_cms * 0.036
  uint16_t heading_cdeg;    // fused heading [0..35999] -> deg * 100
  uint16_t mag_hdg_cdeg;    // pure magnetometer heading [0..35999]
  uint16_t course_cdeg;     // GPS course over ground [0..35999]
  uint16_t hdop_c;          // HDOP * 100
  uint16_t vbat_mv;         // battery millivolts
  uint16_t dist_home_m;     // distance to home in metres (0..65535)
  uint8_t  sats;
  uint8_t  flags;           // TLM_FLAG_*
  int8_t   left_spd;        // actual slewed left %
  int8_t   right_spd;       // actual slewed right %
  uint8_t  wp_idx;          // current mission waypoint index
  uint8_t  wp_total;        // total stored mission waypoints
  uint8_t  cal_active;      // 1 if 360 compass scan active
};

struct CalStatusPayload {
  uint8_t  active;
  uint8_t  invert;
  uint16_t samples;
  uint16_t heading_cdeg;
  int16_t  bow_offset_cdeg;
  int16_t  decl_cdeg;
  int16_t  off_x;
  int16_t  off_y;
  int16_t  raw_x;
  int16_t  raw_y;
  uint16_t scale_x_milli;
  uint16_t scale_y_milli;
};

struct HomeInfoPayload {
  uint8_t  home_set;
  uint8_t  fence_active;
  uint16_t fence_radius_m;
  int32_t  home_lat_e7;
  int32_t  home_lon_e7;
  uint16_t fence_dist_m;
  uint8_t  fence_breach;
};

struct FailsafeConfigPayload {
  uint16_t idle_rth_s;
  uint16_t link_rth_s;
  uint16_t vbat_rth_mv;
  int8_t   motor_trim;
  uint8_t  flags;
};

struct FailsafeInfoPayload {
  uint16_t idle_rth_s;
  uint16_t idle_rem_s;
  uint16_t link_rth_s;
  uint16_t link_rem_s;
  uint16_t vbat_rth_mv;
  int8_t   motor_trim;
  uint8_t  flags;
  uint8_t  last_fs_reason; // SwamnFsReason (0..5)
  uint8_t  extra_mode;     // SwamnExtraMode (0..3)
  uint16_t hold_hdg_cdeg;  // 0..35999
};

#pragma pack(pop)

// CRC-16/CCITT-FALSE
static inline uint16_t swamnCrc16(const uint8_t *data, size_t len) {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < len; i++) {
    crc ^= (uint16_t)data[i] << 8;
    for (uint8_t b = 0; b < 8; b++) {
      crc = (crc & 0x8000) ? ((crc << 1) ^ 0x1021) : (crc << 1);
    }
  }
  return crc;
}

// Build complete framed packet into outBuf; returns total frame byte length (0 on overflow).
static inline size_t swamnBuildFrame(uint8_t *outBuf, size_t outMax,
                                     uint8_t type, uint8_t session, uint16_t seq,
                                     const void *payload, uint8_t len) {
  if (len > SWAMN_MAX_PAYLOAD || outMax < (size_t)(9 + len)) return 0;
  outBuf[0] = SWAMN_SYNC_0;
  outBuf[1] = SWAMN_SYNC_1;
  outBuf[2] = type;
  outBuf[3] = session;
  outBuf[4] = (uint8_t)(seq & 0xFF);
  outBuf[5] = (uint8_t)((seq >> 8) & 0xFF);
  outBuf[6] = len;
  if (len > 0 && payload != nullptr) {
    memcpy(&outBuf[7], payload, len);
  }
  uint16_t crc = swamnCrc16(&outBuf[2], 5 + len);
  outBuf[7 + len] = (uint8_t)(crc & 0xFF);
  outBuf[8 + len] = (uint8_t)((crc >> 8) & 0xFF);
  return 9 + len;
}

enum SwamnSeqResult : uint8_t {
  SEQ_NEW   = 0,
  SEQ_DUP   = 1,
  SEQ_STALE = 2,
};

static inline SwamnSeqResult swamnClassifySeq(uint8_t sess, uint16_t seq,
                                              uint8_t &lastSess, uint16_t &lastSeq,
                                              bool &hasSeq) {
  if (!hasSeq || sess != lastSess) {
    lastSess = sess;
    lastSeq  = seq;
    hasSeq   = true;
    return SEQ_NEW;
  }
  int16_t diff = (int16_t)(seq - lastSeq);
  if (diff > 0) {
    lastSeq = seq;
    return SEQ_NEW;
  }
  if (diff == 0) return SEQ_DUP;
  return SEQ_STALE;
}

// Non-blocking byte stream parser (works identically on LoRa Serial2 or ESP-NOW buffers)
struct SwamnFrameParser {
  uint8_t state = 0;
  uint8_t buf[SWAMN_MAX_FRAME];
  uint8_t payloadLen = 0;
  uint8_t idx = 0;

  uint8_t  pktType = 0;
  uint8_t  pktSession = 0;
  uint16_t pktSeq = 0;
  uint8_t  pktLen = 0;
  uint8_t  pktPayload[SWAMN_MAX_PAYLOAD];

  void reset() { state = 0; idx = 0; payloadLen = 0; }

  // Feed one byte. Returns true when a valid CRC-checked packet is ready in pkt*.
  bool feed(uint8_t b) {
    switch (state) {
      case 0:
        if (b == SWAMN_SYNC_0) state = 1;
        return false;
      case 1:
        if (b == SWAMN_SYNC_1) {
          state = 2;
          idx   = 0;
        } else if (b != SWAMN_SYNC_0) {
          state = 0;
        }
        return false;
      case 2:
        // Collect [type, session, seqL, seqH, len] into buf[0..4]
        buf[idx++] = b;
        if (idx == 5) {
          payloadLen = buf[4];
          if (payloadLen > SWAMN_MAX_PAYLOAD) {
            reset();
            return false;
          }
          state = (payloadLen == 0) ? 4 : 3;
        }
        return false;
      case 3:
        buf[idx++] = b;
        if (idx >= (uint8_t)(5 + payloadLen)) {
          state = 4;
        }
        return false;
      case 4:
        buf[idx++] = b;
        state = 5;
        return false;
      case 5: {
        buf[idx++] = b;
        uint8_t  len  = payloadLen;
        uint16_t calc = swamnCrc16(buf, 5 + len);
        uint16_t got  = (uint16_t)buf[5 + len] | ((uint16_t)buf[6 + len] << 8);
        reset();
        if (calc != got) return false;
        pktType    = buf[0];
        pktSession = buf[1];
        pktSeq     = (uint16_t)buf[2] | ((uint16_t)buf[3] << 8);
        pktLen     = len;
        if (pktLen > 0) memcpy(pktPayload, &buf[5], pktLen);
        return true;
      }
      default:
        reset();
        return false;
    }
  }
};
