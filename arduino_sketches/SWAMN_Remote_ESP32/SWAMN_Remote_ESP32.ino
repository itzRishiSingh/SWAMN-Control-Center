/*
  SWAMN_Remote_ESP32.ino — Shore Ground-Station Bridge (SoftAP + Web/WS + LoRa/ESP-NOW)
  =====================================================================================
  Bridges the phone/browser Ground Station dashboard (http://192.168.4.1, WebSocket :81)
  to SWAMN_Boat_ESP32 over EBYTE E220-900T22D LoRa (Serial2) or ESP-NOW (bench test).
  Zero external third-party Arduino libraries required; supports ESP32 Core v2.x & v3.x.
*/

#include <Arduino.h>
#include <WiFi.h>
#include <WebServer.h>
#include <esp_wifi.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "SWAMN_Config.h"
#include "SWAMN_Protocol.h"
#include "SWAMN_E220.h"
#include "SWAMN_WS_Server.h"
#include "web_ui.h"

#if SWAMN_ACTIVE_LINK == SWAMN_LINK_ESPNOW
#include <esp_now.h>
#endif

// ── Reliable Command Queue Item ───────────────────────────────────────────────
struct ReliableCmd {
  uint8_t type;
  uint8_t len;
  uint8_t payload[SWAMN_MAX_PAYLOAD];
};

static constexpr uint8_t REL_QUEUE_CAP = 64;

WebServer     httpServer(80);
SwamnWsServer wsServer(81);
SwamnFrameParser rxParser;

// Link & sequence tracking
uint8_t  lastBoatSess    = 0;
uint16_t lastBoatSeq     = 0;
bool     hasBoatSeq      = false;
uint8_t  remoteSessionId = 0;
uint16_t remoteTxSeq     = 1;

uint32_t lastBoatRxMs    = 0;
bool     boatRxEver      = false;
bool     needInitialSync = true;
uint32_t lastHeartbeatMs = 0;
uint32_t lastDriveSentMs = 0;
uint32_t lastWsTickMs    = 0;
uint32_t lastLedMs       = 0;
bool     ledState        = false;
bool     lastDriveActive = false;

uint32_t lastClientDriveSid = 0;
uint32_t lastClientDriveSeq = 0;

// Hardware E-STOP debounce state
bool     estopBtnPrev    = false;
uint32_t estopBtnLastMs  = 0;

// Reliable queue state
ReliableCmd relQueue[REL_QUEUE_CAP];
uint8_t     relHead     = 0;
uint8_t     relTail     = 0;
bool        relInFlight = false;
ReliableCmd relCur      = {};
uint16_t    relCurSeq   = 0;
uint32_t    relSentMs   = 0;
uint8_t     relRetries  = 0;

// Cached boat telemetry & state
TelemetryPayload      lastTlm  = {};
CalStatusPayload      lastCal  = {};
HomeInfoPayload       lastHome = {};
FailsafeInfoPayload   lastFs   = {};
FailsafeConfigPayload stagedFs = {
  DEFAULT_IDLE_RTH_S,
  DEFAULT_LINK_RTH_S,
  DEFAULT_VBAT_RTH_MV,
  0,
  DEFAULT_FS_FLAGS
};

#if SWAMN_ACTIVE_LINK == SWAMN_LINK_ESPNOW
static const uint8_t BROADCAST_MAC[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};
static portMUX_TYPE  espNowMux = portMUX_INITIALIZER_UNLOCKED;
static uint8_t       espNowRxRing[8][SWAMN_MAX_FRAME];
static uint8_t       espNowRxLen[8];
static volatile uint8_t espNowHead = 0;
static volatile uint8_t espNowTail = 0;

#if ESP_ARDUINO_VERSION_MAJOR >= 3
void onEspNowRecv(const esp_now_recv_info_t *info, const uint8_t *data, int len) {
  (void)info;
#else
void onEspNowRecv(const uint8_t *mac, const uint8_t *data, int len) {
  (void)mac;
#endif
  if (len <= 0 || len > SWAMN_MAX_FRAME) return;
  portENTER_CRITICAL_ISR(&espNowMux);
  uint8_t next = (espNowHead + 1) & 0x07;
  if (next != espNowTail) {
    memcpy(espNowRxRing[espNowHead], data, len);
    espNowRxLen[espNowHead] = (uint8_t)len;
    espNowHead = next;
  }
  portEXIT_CRITICAL_ISR(&espNowMux);
}
#endif

// ── Minimal Zero-Dependency JSON Helpers ──────────────────────────────────────
const char *jsonFindKey(const char *json, const char *key) {
  if (!json || !key) return nullptr;
  size_t klen = strlen(key);
  const char *p = json;
  bool inStr = false;
  while (*p) {
    if (*p == '\\' && inStr) {
      p++;
      if (*p) p++;
      continue;
    }
    if (*p == '"') {
      if (!inStr) {
        if (strncmp(p + 1, key, klen) == 0 && p[1 + klen] == '"') {
          const char *after = p + 2 + klen;
          while (*after == ' ' || *after == '\t' || *after == '\r' || *after == '\n') after++;
          if (*after == ':') {
            after++;
            while (*after == ' ' || *after == '\t' || *after == '\r' || *after == '\n') after++;
            return after;
          }
        }
      }
      inStr = !inStr;
    }
    p++;
  }
  return nullptr;
}

bool jsonGetStr(const char *json, const char *key, char *out, size_t outMax) {
  if (!out || outMax == 0) return false;
  const char *v = jsonFindKey(json, key);
  if (!v || *v != '"') return false;
  v++;
  size_t i = 0;
  while (*v && *v != '"') {
    if (*v == '\\' && v[1]) v++;
    if (i + 1 < outMax) out[i++] = *v;
    v++;
  }
  out[i] = '\0';
  return true;
}

bool jsonGetNum(const char *json, const char *key, double &outVal) {
  const char *v = jsonFindKey(json, key);
  if (!v) return false;
  if (*v == '"') v++;
  char *endp = nullptr;
  double d = strtod(v, &endp);
  if (endp == v) return false;
  outVal = d;
  return true;
}

bool jsonGetBoolInt(const char *json, const char *key, bool &outVal) {
  const char *v = jsonFindKey(json, key);
  if (!v) return false;
  if (strncmp(v, "true", 4) == 0) { outVal = true; return true; }
  if (strncmp(v, "false", 5) == 0) { outVal = false; return true; }
  char *endp = nullptr;
  long n = strtol(v, &endp, 10);
  if (endp == v) return false;
  outVal = (n != 0);
  return true;
}

// ── Radio Transport Helpers ───────────────────────────────────────────────────
void initRadio() {
#if SWAMN_ACTIVE_LINK == SWAMN_LINK_LORA
  swamnInitE220Module(LORA_RX_PIN, LORA_TX_PIN, LORA_AUX_PIN, LORA_M0_PIN, LORA_M1_PIN,
                      LORA_UART_BAUD, E220_AUTO_CONFIG != 0, E220_CHANNEL,
                      E220_AIR_RATE_BITS, E220_POWER_BITS);
#else
  esp_wifi_set_channel(AP_CHANNEL, WIFI_SECOND_CHAN_NONE);
  if (esp_now_init() == ESP_OK) {
    esp_now_peer_info_t peer = {};
    memcpy(peer.peer_addr, BROADCAST_MAC, 6);
    peer.channel = AP_CHANNEL;
    peer.ifidx   = WIFI_IF_AP;
    peer.encrypt = false;
    esp_now_add_peer(&peer);
    esp_now_register_recv_cb(onEspNowRecv);
    Serial.printf("[RADIO] ESP-NOW bench link ready (Channel %d).\n", AP_CHANNEL);
  } else {
    Serial.println("[RADIO] ERROR: esp_now_init() failed!");
  }
#endif
}

bool radioSendRaw(const uint8_t *buf, size_t len) {
#if SWAMN_ACTIVE_LINK == SWAMN_LINK_LORA
  return swamnLoraSendRaw(LORA_AUX_PIN, buf, len);
#else
  return esp_now_send(BROADCAST_MAC, buf, len) == ESP_OK;
#endif
}

bool sendFrameWithSeq(uint8_t type, uint16_t seq, const void *payload, uint8_t len) {
  uint8_t frame[SWAMN_MAX_FRAME];
  size_t flen = swamnBuildFrame(frame, sizeof(frame), type, remoteSessionId, seq, payload, len);
  if (flen == 0) return false;
  return radioSendRaw(frame, flen);
}

bool sendPacketImmediate(uint8_t type, const void *payload, uint8_t len) {
  return sendFrameWithSeq(type, remoteTxSeq++, payload, len);
}

// ── Reliable Command Queue ────────────────────────────────────────────────────
void clearReliableQueue() {
  relHead     = 0;
  relTail     = 0;
  relInFlight = false;
}

bool enqueueReliable(uint8_t type, const void *payload, uint8_t len) {
  if (len > SWAMN_MAX_PAYLOAD) return false;
  uint8_t next = (uint8_t)((relHead + 1) % REL_QUEUE_CAP);
  if (next == relTail) {
    // Drop oldest queued command if buffer overflows
    relTail = (uint8_t)((relTail + 1) % REL_QUEUE_CAP);
  }
  relQueue[relHead].type = type;
  relQueue[relHead].len  = len;
  if (len > 0 && payload) memcpy(relQueue[relHead].payload, payload, len);
  relHead = next;
  return true;
}

void enqueueModeCmd(uint8_t modeCmd, double latDeg, double lonDeg, uint16_t paramM, int32_t rawLatOverride, bool useRawLat) {
  ModePayload m = {};
  m.mode    = modeCmd;
  m.lat_e7  = useRawLat ? rawLatOverride : (int32_t)llround(latDeg * 1e7);
  m.lon_e7  = (int32_t)llround(lonDeg * 1e7);
  m.param_m = paramM;
  enqueueReliable(PKT_MODE, &m, sizeof(m));
}

void sendStopEstop() {
  clearReliableQueue();
  DrivePayload d = {0, 0, 1};
  relCur.type = PKT_DRIVE;
  relCur.len  = sizeof(d);
  memcpy(relCur.payload, &d, sizeof(d));
  relCurSeq   = remoteTxSeq++;
  relRetries  = 0;
  relInFlight = true;
  relSentMs   = millis();
  lastDriveActive = false;
  sendFrameWithSeq(relCur.type, relCurSeq, relCur.payload, relCur.len);
  Serial.println("[SAFETY] ALL-STOP / E-STOP dispatched to boat.");
}

void serviceReliableQueue() {
  uint32_t now = millis();
  if (relInFlight) {
    if ((now - relSentMs) >= RELIABLE_RETRY_MS) {
      if (relRetries < RELIABLE_MAX_RETRIES) {
        relRetries++;
        relSentMs = now;
        sendFrameWithSeq(relCur.type, relCurSeq, relCur.payload, relCur.len);
      } else {
        relInFlight = false;
      }
    }
  }
  if (!relInFlight && relTail != relHead) {
    relCur = relQueue[relTail];
    relTail = (uint8_t)((relTail + 1) % REL_QUEUE_CAP);
    relCurSeq   = remoteTxSeq++;
    relRetries  = 0;
    relInFlight = true;
    relSentMs   = now;
    sendFrameWithSeq(relCur.type, relCurSeq, relCur.payload, relCur.len);
  }
}

// ── Command Dispatchers (WebSocket + HTTP) ────────────────────────────────────
void dispatchDrive(int leftPct, int rightPct, bool estop, uint32_t sid, uint32_t seq) {
  if (estop) {
    sendStopEstop();
    return;
  }
  int8_t l = (int8_t)constrain(leftPct, -100, 100);
  int8_t r = (int8_t)constrain(rightPct, -100, 100);

  if (sid > 0 && seq > 0 && (l != 0 || r != 0)) {
    if (sid != lastClientDriveSid) {
      lastClientDriveSid = sid;
      lastClientDriveSeq = seq;
    } else if (seq < lastClientDriveSeq && (lastClientDriveSeq - seq) < 1000) {
      return;
    } else {
      lastClientDriveSeq = seq;
    }
  }

  uint32_t now = millis();
  if (l == 0 && r == 0) {
    // Avoid disrupting an in-flight reliable mission upload with redundant 0,0
    if (!lastDriveActive && (relInFlight || relHead != relTail)) return;
    lastDriveActive = false;
    lastDriveSentMs = now;
    DrivePayload d = {0, 0, 0};
    sendPacketImmediate(PKT_DRIVE, &d, sizeof(d));
    return;
  }

  if (now - lastDriveSentMs < DRIVE_MIN_INTERVAL_MS) return;
  lastDriveActive = true;
  lastDriveSentMs = now;
  DrivePayload d = {l, r, 0};
  sendPacketImmediate(PKT_DRIVE, &d, sizeof(d));
}

void dispatchCalCmd(const char *cmd, double val) {
  if (!cmd) return;
  CompassCalPayload c = {};
  if (strcmp(cmd, "start") == 0) {
    c.subcmd = CAL_CMD_START;
  } else if (strcmp(cmd, "stop") == 0) {
    c.subcmd = CAL_CMD_STOP;
  } else if (strcmp(cmd, "align") == 0) {
    c.subcmd   = CAL_CMD_ALIGN;
    c.arg_cdeg = (int32_t)lround(val * 100.0);
  } else if (strcmp(cmd, "invert") == 0) {
    c.subcmd   = CAL_CMD_INVERT;
    c.arg_cdeg = (int32_t)lround(val);
  } else if (strcmp(cmd, "offset") == 0) {
    c.subcmd   = CAL_CMD_OFFSET;
    c.arg_cdeg = (int32_t)lround(val * 100.0);
  } else if (strcmp(cmd, "declination") == 0 || strcmp(cmd, "decl") == 0) {
    c.subcmd   = CAL_CMD_DECLINATION;
    c.arg_cdeg = (int32_t)lround(val * 100.0);
  } else if (strcmp(cmd, "reset") == 0) {
    c.subcmd = CAL_CMD_RESET;
  } else {
    c.subcmd = CAL_CMD_STATUS;
  }
  enqueueReliable(PKT_COMPASS_CAL, &c, sizeof(c));
}

void enqueueFailsafePatch(bool hasIdle, uint16_t idleS,
                          bool hasLink, uint16_t linkS,
                          bool hasVbat, uint16_t vbatMv,
                          bool hasTrim, int8_t trimVal,
                          bool hasAutoHome, bool autoHome,
                          bool hasMisRth, bool misRth,
                          bool hasMisLoop, bool misLoop,
                          bool hasGpsHold, bool gpsHold) {
  if (hasIdle) stagedFs.idle_rth_s = idleS;
  if (hasLink) stagedFs.link_rth_s = linkS;
  if (hasVbat) stagedFs.vbat_rth_mv = vbatMv;
  if (hasTrim) stagedFs.motor_trim = (int8_t)constrain((int)trimVal, -20, 20);
  if (hasAutoHome) {
    if (autoHome) stagedFs.flags |= FS_FLAG_AUTO_HOME;
    else          stagedFs.flags &= ~FS_FLAG_AUTO_HOME;
  }
  if (hasMisRth) {
    if (misRth) stagedFs.flags |= FS_FLAG_MISSION_RTH;
    else        stagedFs.flags &= ~FS_FLAG_MISSION_RTH;
  }
  if (hasMisLoop) {
    if (misLoop) stagedFs.flags |= FS_FLAG_MISSION_LOOP;
    else         stagedFs.flags &= ~FS_FLAG_MISSION_LOOP;
  }
  if (hasGpsHold) {
    if (gpsHold) stagedFs.flags |= FS_FLAG_GPS_LOSS_HOLD;
    else         stagedFs.flags &= ~FS_FLAG_GPS_LOSS_HOLD;
  }
  enqueueReliable(PKT_FAILSAFE_CFG, &stagedFs, sizeof(stagedFs));
}

// ── Telemetry JSON Serializer ─────────────────────────────────────────────────
const char *fsReasonStr(uint8_t r) {
  switch (r) {
    case FS_REASON_IDLE_5MIN: return "idle_timeout";
    case FS_REASON_LINK_LOST: return "link_lost";
    case FS_REASON_GEOFENCE:  return "geofence";
    case FS_REASON_LOW_VBAT:  return "low_vbat";
    case FS_REASON_GPS_LOSS:  return "gps_loss";
    default:                  return "none";
  }
}

const char *extraModeStr(uint8_t m) {
  switch (m) {
    case EXTRA_MODE_HDG_HOLD: return "hdg_hold";
    case EXTRA_MODE_CRUISE:   return "cruise";
    case EXTRA_MODE_ORBIT:    return "orbit";
    default:                  return "none";
  }
}

size_t buildTelemetryJson(char *out, size_t outMax) {
  uint32_t now = millis();
  bool linkOk = boatRxEver && ((now - lastBoatRxMs) < LINK_TIMEOUT_MS);
  const char *linkName = (SWAMN_ACTIVE_LINK == SWAMN_LINK_LORA) ? "LORA" : "ESP-NOW";

  bool fix         = (lastTlm.flags & TLM_FLAG_GPS_FIX) != 0;
  bool compassOk   = (lastTlm.flags & TLM_FLAG_COMPASS_OK) != 0;
  bool rthAct      = (lastTlm.flags & TLM_FLAG_RTH_ACTIVE) != 0;
  bool loiterAct   = (lastTlm.flags & TLM_FLAG_LOITER_ACTIVE) != 0;
  bool missionAct  = (lastTlm.flags & TLM_FLAG_MISSION_ACT) != 0;
  bool fenceAct    = ((lastTlm.flags & TLM_FLAG_FENCE_ACTIVE) != 0) || (lastHome.fence_active != 0);
  bool fenceBreach = ((lastTlm.flags & TLM_FLAG_FENCE_BREACH) != 0) || (lastHome.fence_breach != 0);
  bool homeSet     = ((lastTlm.flags & TLM_FLAG_HOME_SET) != 0) || (lastHome.home_set != 0);
  bool orbitAct    = (lastFs.extra_mode == EXTRA_MODE_ORBIT);

  bool autoHome = (lastFs.flags & FS_FLAG_AUTO_HOME) != 0;
  bool misRth   = (lastFs.flags & FS_FLAG_MISSION_RTH) != 0;
  bool misLoop  = (lastFs.flags & FS_FLAG_MISSION_LOOP) != 0;
  bool gpsHold  = (lastFs.flags & FS_FLAG_GPS_LOSS_HOLD) != 0;

  double lat = (double)lastTlm.lat_e7 * 1e-7;
  double lon = (double)lastTlm.lon_e7 * 1e-7;
  double hLat = (double)lastHome.home_lat_e7 * 1e-7;
  double hLon = (double)lastHome.home_lon_e7 * 1e-7;
  float hdg   = (float)lastTlm.heading_cdeg * 0.01f;
  float magH  = (float)lastTlm.mag_hdg_cdeg * 0.01f;
  float crs   = (float)lastTlm.course_cdeg * 0.01f;
  float spd   = (float)lastTlm.speed_cms * 0.036f;
  float hdop  = (float)lastTlm.hdop_c * 0.01f;
  float vbat  = (float)lastTlm.vbat_mv * 0.001f;
  float hHdg  = (float)lastFs.hold_hdg_cdeg * 0.01f;
  bool  calAct = (lastCal.active != 0) || (lastTlm.cal_active != 0);

  int n = snprintf(
    out, outMax,
    "{\"link\":\"%s\",\"link_ok\":%s,\"fix\":%s,\"compass_ok\":%s,\"vbat\":%.2f,"
    "\"lat\":%.7f,\"lon\":%.7f,\"speed_kmph\":%.2f,"
    "\"fused_heading_deg\":%.2f,\"heading_deg\":%.2f,\"mag_heading_deg\":%.2f,\"course_deg\":%.2f,"
    "\"sats\":%u,\"hdop\":%.2f,\"left\":%d,\"right\":%d,"
    "\"rth_active\":%s,\"loiter_active\":%s,\"mission_active\":%s,\"orbit_active\":%s,"
    "\"fence_active\":%s,\"fence_breach\":%s,\"home_set\":%s,"
    "\"home_lat\":%.7f,\"home_lon\":%.7f,\"dist_home_m\":%u,"
    "\"wp_idx\":%u,\"wp_total\":%u,"
    "\"idle_rth_s\":%u,\"idle_rem_s\":%u,\"link_rth_s\":%u,\"link_rem_s\":%u,"
    "\"vbat_rth_mv\":%u,\"trim\":%d,"
    "\"auto_home\":%s,\"mission_rth\":%s,\"mission_loop\":%s,\"gps_loss_hold\":%s,"
    "\"fs_reason\":\"%s\",\"extra_mode\":\"%s\",\"hold_hdg\":%.2f,"
    "\"cal\":{\"active\":%s,\"invert\":%s,\"samples\":%u,\"bow_off\":%.2f,\"decl\":%.2f,\"ox\":%d,\"oy\":%d}}",
    linkName,
    linkOk ? "true" : "false",
    fix ? "true" : "false",
    compassOk ? "true" : "false",
    vbat,
    lat, lon, spd,
    hdg, hdg, magH, crs,
    (unsigned)lastTlm.sats, hdop, (int)lastTlm.left_spd, (int)lastTlm.right_spd,
    rthAct ? "true" : "false",
    loiterAct ? "true" : "false",
    missionAct ? "true" : "false",
    orbitAct ? "true" : "false",
    fenceAct ? "true" : "false",
    fenceBreach ? "true" : "false",
    homeSet ? "true" : "false",
    hLat, hLon, (unsigned)lastTlm.dist_home_m,
    (unsigned)lastTlm.wp_idx, (unsigned)lastTlm.wp_total,
    (unsigned)lastFs.idle_rth_s, (unsigned)lastFs.idle_rem_s,
    (unsigned)lastFs.link_rth_s, (unsigned)lastFs.link_rem_s,
    (unsigned)lastFs.vbat_rth_mv, (int)lastFs.motor_trim,
    autoHome ? "true" : "false",
    misRth ? "true" : "false",
    misLoop ? "true" : "false",
    gpsHold ? "true" : "false",
    fsReasonStr(lastFs.last_fs_reason),
    extraModeStr(lastFs.extra_mode),
    hHdg,
    calAct ? "true" : "false",
    lastCal.invert ? "true" : "false",
    (unsigned)lastCal.samples,
    (float)lastCal.bow_offset_cdeg * 0.01f,
    (float)lastCal.decl_cdeg * 0.01f,
    (int)lastCal.off_x,
    (int)lastCal.off_y
  );
  if (n < 0) return 0;
  return ((size_t)n >= outMax) ? (outMax - 1) : (size_t)n;
}

void broadcastTelemetry() {
  if (wsServer.connectedCount() == 0) return;
  char buf[1200];
  if (buildTelemetryJson(buf, sizeof(buf)) > 0) {
    wsServer.broadcastText(buf);
  }
}

// ── Incoming Radio Packet Handler ─────────────────────────────────────────────
void handleBoatPacket() {
  bool wasDown = !boatRxEver || ((millis() - lastBoatRxMs) >= LINK_TIMEOUT_MS);
  lastBoatRxMs = millis();
  boatRxEver   = true;
  if (wasDown) needInitialSync = true;

  SwamnSeqResult sq = swamnClassifySeq(rxParser.pktSession, rxParser.pktSeq,
                                       lastBoatSess, lastBoatSeq, hasBoatSeq);
  if (sq != SEQ_NEW) return;

  bool shouldBroadcast = false;
  switch (rxParser.pktType) {
    case PKT_ACK: {
      if (rxParser.pktLen < sizeof(AckPayload)) break;
      AckPayload ack;
      memcpy(&ack, rxParser.pktPayload, sizeof(ack));
      if (relInFlight && ack.ack_seq == relCurSeq && ack.ack_type == relCur.type) {
        relInFlight = false;
      }
      break;
    }

    case PKT_TELEMETRY: {
      if (rxParser.pktLen < sizeof(TelemetryPayload)) break;
      memcpy(&lastTlm, rxParser.pktPayload, sizeof(lastTlm));
      shouldBroadcast = true;
      break;
    }

    case PKT_CAL_STATUS: {
      if (rxParser.pktLen < sizeof(CalStatusPayload)) break;
      memcpy(&lastCal, rxParser.pktPayload, sizeof(lastCal));
      shouldBroadcast = true;
      break;
    }

    case PKT_HOME_INFO: {
      if (rxParser.pktLen < sizeof(HomeInfoPayload)) break;
      memcpy(&lastHome, rxParser.pktPayload, sizeof(lastHome));
      shouldBroadcast = true;
      break;
    }

    case PKT_FAILSAFE_INFO: {
      if (rxParser.pktLen < sizeof(FailsafeInfoPayload)) break;
      memcpy(&lastFs, rxParser.pktPayload, sizeof(lastFs));
      stagedFs.idle_rth_s  = lastFs.idle_rth_s;
      stagedFs.link_rth_s  = lastFs.link_rth_s;
      stagedFs.vbat_rth_mv = lastFs.vbat_rth_mv;
      stagedFs.motor_trim  = lastFs.motor_trim;
      stagedFs.flags       = lastFs.flags;
      shouldBroadcast = true;
      break;
    }
  }

  if (shouldBroadcast) {
    broadcastTelemetry();
  }
}

void pollRadioRx() {
#if SWAMN_ACTIVE_LINK == SWAMN_LINK_LORA
  while (Serial2.available() > 0) {
    if (rxParser.feed((uint8_t)Serial2.read())) {
      handleBoatPacket();
    }
  }
#else
  while (espNowTail != espNowHead) {
    uint8_t buf[SWAMN_MAX_FRAME];
    uint8_t len = 0;
    portENTER_CRITICAL(&espNowMux);
    if (espNowTail != espNowHead) {
      len = espNowRxLen[espNowTail];
      memcpy(buf, espNowRxRing[espNowTail], len);
      espNowTail = (espNowTail + 1) & 0x07;
    }
    portEXIT_CRITICAL(&espNowMux);
    for (uint8_t i = 0; i < len; i++) {
      if (rxParser.feed(buf[i])) {
        handleBoatPacket();
      }
    }
  }
#endif
}

// ── WebSocket Message Handler ─────────────────────────────────────────────────
void onWsMessage(uint8_t clientIdx, const char *msg) {
  (void)clientIdx;
  if (!msg || !*msg) return;

  char op[24] = {0};
  if (!jsonGetStr(msg, "op", op, sizeof(op))) return;

  if (strcmp(op, "drive") == 0) {
    double l = 0, r = 0, seqD = 0, sidD = 0;
    bool estop = false;
    if (!jsonGetNum(msg, "l", l)) jsonGetNum(msg, "left", l);
    if (!jsonGetNum(msg, "r", r)) jsonGetNum(msg, "right", r);
    jsonGetBoolInt(msg, "estop", estop);
    jsonGetNum(msg, "seq", seqD);
    jsonGetNum(msg, "sid", sidD);
    dispatchDrive((int)lround(l), (int)lround(r), estop, (uint32_t)sidD, (uint32_t)seqD);
    return;
  }

  if (strcmp(op, "mode") == 0) {
    char mode[24] = {0};
    if (!jsonGetStr(msg, "mode", mode, sizeof(mode))) return;
    double lat = 0, lon = 0, param = 0, val = 0, deg = -1, rad = 0, spd = 0;
    jsonGetNum(msg, "lat", lat);
    jsonGetNum(msg, "lon", lon);
    jsonGetNum(msg, "param", param);

    if (strcmp(mode, "manual") == 0) {
      enqueueModeCmd(MODE_CMD_MANUAL, 0.0, 0.0, 0, 0, false);
    } else if (strcmp(mode, "stop") == 0 || strcmp(mode, "stop_all") == 0) {
      sendStopEstop();
    } else if (strcmp(mode, "rth") == 0) {
      enqueueModeCmd(MODE_CMD_RTH, 0.0, 0.0, 0, 0, false);
    } else if (strcmp(mode, "sethome") == 0) {
      bool hasLL = (fabs(lat) > 0.0001 || fabs(lon) > 0.0001);
      enqueueModeCmd(hasLL ? MODE_CMD_SETHOME_LL : MODE_CMD_SETHOME_CUR, lat, lon, 0, 0, false);
    } else if (strcmp(mode, "loiter") == 0) {
      uint16_t rM = (uint16_t)constrain((long)lround(param > 0 ? param : 2.0), 1L, 500L);
      enqueueModeCmd(MODE_CMD_LOITER, lat, lon, rM, 0, false);
    } else if (strcmp(mode, "fence_on") == 0) {
      uint16_t rM = (uint16_t)constrain((long)lround(param > 0 ? param : 60.0), 5L, 5000L);
      enqueueModeCmd(MODE_CMD_FENCE_SET, lat, lon, rM, 0, false);
    } else if (strcmp(mode, "fence_off") == 0) {
      enqueueModeCmd(MODE_CMD_FENCE_OFF, 0.0, 0.0, 0, 0, false);
    } else if (strcmp(mode, "wp_clear") == 0) {
      enqueueModeCmd(MODE_CMD_WP_CLEAR, 0.0, 0.0, 0, 0, false);
    } else if (strcmp(mode, "ping_idle") == 0) {
      enqueueModeCmd(MODE_CMD_PING_IDLE, 0.0, 0.0, 0, 0, false);
    } else if (strcmp(mode, "trim") == 0) {
      if (!jsonGetNum(msg, "val", val)) jsonGetNum(msg, "trim", val);
      int tr = constrain((int)lround(val), -20, 20);
      stagedFs.motor_trim = (int8_t)tr;
      enqueueModeCmd(MODE_CMD_TRIM_SET, 0.0, 0.0, (uint16_t)(tr + 100), 0, false);
    } else if (strcmp(mode, "hdg_hold") == 0) {
      if (!jsonGetNum(msg, "deg", deg)) {
        double lTmp = -1.0;
        if (jsonGetNum(msg, "lat", lTmp)) deg = lTmp;
      }
      if (!jsonGetNum(msg, "speed", spd)) spd = (param > 0) ? param : 35.0;
      int32_t rawLat = -1;
      if (deg >= 0.0) {
        double norm = fmod(fmod(deg, 360.0) + 360.0, 360.0);
        rawLat = (int32_t)lround(norm * 100.0);
      }
      uint16_t sp = (uint16_t)constrain((long)lround(spd), 0L, 100L);
      enqueueModeCmd(MODE_CMD_HEADING_HOLD, 0.0, 0.0, sp, rawLat, true);
    } else if (strcmp(mode, "cruise") == 0) {
      if (!jsonGetNum(msg, "speed", spd)) spd = (param > 0) ? param : 45.0;
      uint16_t sp = (uint16_t)constrain((long)lround(spd), 10L, 100L);
      enqueueModeCmd(MODE_CMD_CRUISE_FWD, 0.0, 0.0, sp, 0, false);
    } else if (strcmp(mode, "orbit") == 0) {
      if (!jsonGetNum(msg, "radius", rad)) rad = (param > 0) ? param : 12.0;
      uint16_t rM = (uint16_t)constrain((long)lround(rad), 2L, 500L);
      enqueueModeCmd(MODE_CMD_ORBIT, lat, lon, rM, 0, false);
    }
    return;
  }

  if (strcmp(op, "failsafe") == 0) {
    double idleS = 0, linkS = 0, vbatMv = 0, trimD = 0;
    bool autoHome = false, misRth = false, misLoop = false, gpsHold = false;
    bool hIdle = jsonGetNum(msg, "idle_s", idleS);
    bool hLink = jsonGetNum(msg, "link_s", linkS);
    bool hVbat = jsonGetNum(msg, "vbat_mv", vbatMv);
    bool hTrim = jsonGetNum(msg, "trim", trimD);
    bool hAH   = jsonGetBoolInt(msg, "auto_home", autoHome);
    bool hMR   = jsonGetBoolInt(msg, "mission_rth", misRth);
    bool hML   = jsonGetBoolInt(msg, "mission_loop", misLoop);
    bool hGH   = jsonGetBoolInt(msg, "gps_loss_hold", gpsHold);
    enqueueFailsafePatch(
      hIdle, (uint16_t)constrain((long)lround(idleS), 0L, 3600L),
      hLink, (uint16_t)constrain((long)lround(linkS), 0L, 3600L),
      hVbat, (uint16_t)constrain((long)lround(vbatMv), 0L, 60000L),
      hTrim, (int8_t)constrain((int)lround(trimD), -20, 20),
      hAH, autoHome,
      hMR, misRth,
      hML, misLoop,
      hGH, gpsHold
    );
    return;
  }

  if (strcmp(op, "cal") == 0) {
    char cmd[24] = {0};
    double val = 0.0;
    jsonGetStr(msg, "cmd", cmd, sizeof(cmd));
    jsonGetNum(msg, "val", val);
    dispatchCalCmd(cmd, val);
    return;
  }

  if (strcmp(op, "mission") == 0) {
    const char *wpsVal = jsonFindKey(msg, "wps");
    if (!wpsVal || *wpsVal != '[') return;

    double lats[MAX_WAYPOINTS];
    double lons[MAX_WAYPOINTS];
    uint8_t count = 0;

    const char *p = wpsVal + 1;
    while (*p && *p != ']' && count < MAX_WAYPOINTS) {
      if (*p == '{') {
        const char *endObj = strchr(p, '}');
        if (!endObj) break;
        size_t objLen = (size_t)(endObj - p + 1);
        char objBuf[128];
        if (objLen < sizeof(objBuf)) {
          memcpy(objBuf, p, objLen);
          objBuf[objLen] = '\0';
          double la = 0.0, lo = 0.0;
          if (jsonGetNum(objBuf, "lat", la) && jsonGetNum(objBuf, "lon", lo)) {
            if (isfinite(la) && isfinite(lo) && fabs(la) <= 90.0 && fabs(lo) <= 180.0 &&
                (fabs(la) > 0.0001 || fabs(lo) > 0.0001)) {
              lats[count] = la;
              lons[count] = lo;
              count++;
            }
          }
        }
        p = endObj + 1;
      } else {
        p++;
      }
    }

    if (count == 0) return;
    bool rthEnd = true, loop = false;
    jsonGetBoolInt(msg, "rth_end", rthEnd);
    jsonGetBoolInt(msg, "loop", loop);

    enqueueModeCmd(MODE_CMD_WP_CLEAR, 0.0, 0.0, 0, 0, false);
    for (uint8_t i = 0; i < count; i++) {
      WaypointPayload wp = {};
      wp.index  = i;
      wp.total  = count;
      wp.lat_e7 = (int32_t)llround(lats[i] * 1e7);
      wp.lon_e7 = (int32_t)llround(lons[i] * 1e7);
      enqueueReliable(PKT_WAYPOINT_ADD, &wp, sizeof(wp));
    }
    uint16_t flagsParam = (uint16_t)(0x04 | 0x08 | (rthEnd ? 0x01 : 0x00) | (loop ? 0x02 : 0x00));
    enqueueModeCmd(MODE_CMD_MISSION, 0.0, 0.0, flagsParam, 0, false);
  }
}

// ── HTTP Server Handlers ──────────────────────────────────────────────────────
void sendHttpJson(const char *body, int code = 200) {
  httpServer.sendHeader("Access-Control-Allow-Origin", "*");
  httpServer.send(code, "application/json", body);
}

void handleRoot() {
  httpServer.send_P(200, "text/html", SWAMN_INDEX_HTML);
}

void handleApiGps() {
  char buf[1200];
  buildTelemetryJson(buf, sizeof(buf));
  sendHttpJson(buf);
}

void handleStatus() {
  uint32_t now = millis();
  bool linkOk = boatRxEver && ((now - lastBoatRxMs) < LINK_TIMEOUT_MS);
  char buf[256];
  snprintf(buf, sizeof(buf),
           "{\"device\":\"swamn_remote\",\"link\":\"%s\",\"link_ok\":%s,"
           "\"ip\":\"%s\",\"ap_clients\":%u,\"ws_clients\":%u}",
           (SWAMN_ACTIVE_LINK == SWAMN_LINK_LORA) ? "LORA" : "ESP-NOW",
           linkOk ? "true" : "false",
           WiFi.softAPIP().toString().c_str(),
           (unsigned)WiFi.softAPgetStationNum(),
           (unsigned)wsServer.connectedCount());
  sendHttpJson(buf);
}

void handleApiDrive() {
  int left  = httpServer.hasArg("left")  ? httpServer.arg("left").toInt()  : 0;
  int right = httpServer.hasArg("right") ? httpServer.arg("right").toInt() : 0;
  bool estop = httpServer.hasArg("estop") && (httpServer.arg("estop").toInt() != 0);
  uint32_t sid = httpServer.hasArg("sid") ? (uint32_t)httpServer.arg("sid").toInt() : 0;
  uint32_t seq = httpServer.hasArg("seq") ? (uint32_t)httpServer.arg("seq").toInt() : 0;
  dispatchDrive(left, right, estop, sid, seq);
  sendHttpJson("{\"ok\":true}");
}

void handleApiStop() {
  sendStopEstop();
  sendHttpJson("{\"ok\":true,\"estop\":true}");
}

void handleApiRth() {
  enqueueModeCmd(MODE_CMD_RTH, 0.0, 0.0, 0, 0, false);
  sendHttpJson("{\"ok\":true}");
}

void handleApiRthCancel() {
  enqueueModeCmd(MODE_CMD_MANUAL, 0.0, 0.0, 0, 0, false);
  sendHttpJson("{\"ok\":true}");
}

void handleApiHomeSet() {
  double lat = httpServer.hasArg("lat") ? httpServer.arg("lat").toDouble() : 0.0;
  double lon = httpServer.hasArg("lon") ? httpServer.arg("lon").toDouble() : 0.0;
  bool hasLL = (fabs(lat) > 0.0001 || fabs(lon) > 0.0001);
  enqueueModeCmd(hasLL ? MODE_CMD_SETHOME_LL : MODE_CMD_SETHOME_CUR, lat, lon, 0, 0, false);
  sendHttpJson("{\"ok\":true}");
}

void handleApiLoiter() {
  double lat = httpServer.hasArg("lat") ? httpServer.arg("lat").toDouble() : 0.0;
  double lon = httpServer.hasArg("lon") ? httpServer.arg("lon").toDouble() : 0.0;
  float  rad = httpServer.hasArg("radius") ? httpServer.arg("radius").toFloat() : 2.0f;
  uint16_t rM = (uint16_t)constrain((long)lround(rad > 0.0f ? rad : 2.0f), 1L, 500L);
  enqueueModeCmd(MODE_CMD_LOITER, lat, lon, rM, 0, false);
  sendHttpJson("{\"ok\":true}");
}

void handleApiFenceSet() {
  double lat = httpServer.hasArg("lat") ? httpServer.arg("lat").toDouble() : 0.0;
  double lon = httpServer.hasArg("lon") ? httpServer.arg("lon").toDouble() : 0.0;
  float  rad = httpServer.hasArg("radius") ? httpServer.arg("radius").toFloat() : 60.0f;
  uint16_t rM = (uint16_t)constrain((long)lround(rad > 0.0f ? rad : 60.0f), 5L, 5000L);
  enqueueModeCmd(MODE_CMD_FENCE_SET, lat, lon, rM, 0, false);
  sendHttpJson("{\"ok\":true}");
}

void handleApiFenceOff() {
  enqueueModeCmd(MODE_CMD_FENCE_OFF, 0.0, 0.0, 0, 0, false);
  sendHttpJson("{\"ok\":true}");
}

void handleApiWpClear() {
  enqueueModeCmd(MODE_CMD_WP_CLEAR, 0.0, 0.0, 0, 0, false);
  sendHttpJson("{\"ok\":true}");
}

void handleApiWpAdd() {
  if (!httpServer.hasArg("lat") || !httpServer.hasArg("lon") || !httpServer.hasArg("idx")) {
    sendHttpJson("{\"ok\":false,\"error\":\"missing args\"}", 400);
    return;
  }
  int idx   = httpServer.arg("idx").toInt();
  int total = httpServer.hasArg("total") ? httpServer.arg("total").toInt() : 0;
  double lat = httpServer.arg("lat").toDouble();
  double lon = httpServer.arg("lon").toDouble();
  if (idx < 0 || idx >= MAX_WAYPOINTS || total < 0 || total > MAX_WAYPOINTS) {
    sendHttpJson("{\"ok\":false,\"error\":\"index out of range\"}", 400);
    return;
  }
  WaypointPayload wp = {};
  wp.index  = (uint8_t)idx;
  wp.total  = (uint8_t)total;
  wp.lat_e7 = (int32_t)llround(lat * 1e7);
  wp.lon_e7 = (int32_t)llround(lon * 1e7);
  enqueueReliable(PKT_WAYPOINT_ADD, &wp, sizeof(wp));
  sendHttpJson("{\"ok\":true}");
}

void handleApiWpStart() {
  bool rthEnd = !httpServer.hasArg("rth_end") || (httpServer.arg("rth_end").toInt() != 0);
  bool loop   = httpServer.hasArg("loop") && (httpServer.arg("loop").toInt() != 0);
  uint16_t flagsParam = (uint16_t)(0x04 | 0x08 | (rthEnd ? 0x01 : 0x00) | (loop ? 0x02 : 0x00));
  enqueueModeCmd(MODE_CMD_MISSION, 0.0, 0.0, flagsParam, 0, false);
  sendHttpJson("{\"ok\":true}");
}

void handleApiCompassCal() {
  String cmd = httpServer.arg("cmd");
  double val = httpServer.hasArg("val") ? httpServer.arg("val").toDouble()
             : (httpServer.hasArg("target") ? httpServer.arg("target").toDouble() : 0.0);
  dispatchCalCmd(cmd.c_str(), val);
  sendHttpJson("{\"ok\":true}");
}

void handleApiFailsafe() {
  bool hIdle = httpServer.hasArg("idle_s");
  bool hLink = httpServer.hasArg("link_s");
  bool hVbat = httpServer.hasArg("vbat_mv");
  bool hTrim = httpServer.hasArg("trim");
  bool hAH   = httpServer.hasArg("auto_home");
  bool hMR   = httpServer.hasArg("mission_rth");
  bool hML   = httpServer.hasArg("mission_loop");
  bool hGH   = httpServer.hasArg("gps_loss_hold");
  enqueueFailsafePatch(
    hIdle, (uint16_t)constrain(httpServer.arg("idle_s").toInt(), 0, 3600),
    hLink, (uint16_t)constrain(httpServer.arg("link_s").toInt(), 0, 3600),
    hVbat, (uint16_t)constrain(httpServer.arg("vbat_mv").toInt(), 0, 60000),
    hTrim, (int8_t)constrain(httpServer.arg("trim").toInt(), -20, 20),
    hAH, httpServer.arg("auto_home").toInt() != 0,
    hMR, httpServer.arg("mission_rth").toInt() != 0,
    hML, httpServer.arg("mission_loop").toInt() != 0,
    hGH, httpServer.arg("gps_loss_hold").toInt() != 0
  );
  sendHttpJson("{\"ok\":true}");
}

void handleApiFailsafePing() {
  enqueueModeCmd(MODE_CMD_PING_IDLE, 0.0, 0.0, 0, 0, false);
  sendHttpJson("{\"ok\":true}");
}

void handleApiTrim() {
  int val = httpServer.hasArg("val") ? httpServer.arg("val").toInt() : 0;
  int tr  = constrain(val, -20, 20);
  stagedFs.motor_trim = (int8_t)tr;
  enqueueModeCmd(MODE_CMD_TRIM_SET, 0.0, 0.0, (uint16_t)(tr + 100), 0, false);
  sendHttpJson("{\"ok\":true}");
}

void handleApiHdgHold() {
  double deg = httpServer.hasArg("deg") ? httpServer.arg("deg").toDouble() : -1.0;
  int spd    = httpServer.hasArg("speed") ? httpServer.arg("speed").toInt() : 35;
  int32_t rawLat = -1;
  if (deg >= 0.0) {
    double norm = fmod(fmod(deg, 360.0) + 360.0, 360.0);
    rawLat = (int32_t)lround(norm * 100.0);
  }
  enqueueModeCmd(MODE_CMD_HEADING_HOLD, 0.0, 0.0, (uint16_t)constrain(spd, 0, 100), rawLat, true);
  sendHttpJson("{\"ok\":true}");
}

void handleApiCruise() {
  int spd = httpServer.hasArg("speed") ? httpServer.arg("speed").toInt() : 45;
  enqueueModeCmd(MODE_CMD_CRUISE_FWD, 0.0, 0.0, (uint16_t)constrain(spd, 10, 100), 0, false);
  sendHttpJson("{\"ok\":true}");
}

void handleApiOrbit() {
  double lat = httpServer.hasArg("lat") ? httpServer.arg("lat").toDouble() : 0.0;
  double lon = httpServer.hasArg("lon") ? httpServer.arg("lon").toDouble() : 0.0;
  float  rad = httpServer.hasArg("radius") ? httpServer.arg("radius").toFloat() : 12.0f;
  uint16_t rM = (uint16_t)constrain((long)lround(rad > 0.0f ? rad : 12.0f), 2L, 500L);
  enqueueModeCmd(MODE_CMD_ORBIT, lat, lon, rM, 0, false);
  sendHttpJson("{\"ok\":true}");
}

void setupHttpAndWs() {
  httpServer.on("/",                       HTTP_GET, handleRoot);
  httpServer.on("/status",                 HTTP_GET, handleStatus);
  httpServer.on("/api/gps",                HTTP_GET, handleApiGps);
  httpServer.on("/api/drive",              HTTP_GET, handleApiDrive);
  httpServer.on("/api/stop",               HTTP_GET, handleApiStop);
  httpServer.on("/api/rth",                HTTP_GET, handleApiRth);
  httpServer.on("/api/rth/cancel",         HTTP_GET, handleApiRthCancel);
  httpServer.on("/api/home/set",           HTTP_GET, handleApiHomeSet);
  httpServer.on("/api/loiter",             HTTP_GET, handleApiLoiter);
  httpServer.on("/api/geofence/set",       HTTP_GET, handleApiFenceSet);
  httpServer.on("/api/geofence/off",       HTTP_GET, handleApiFenceOff);
  httpServer.on("/api/waypoints/clear",    HTTP_GET, handleApiWpClear);
  httpServer.on("/api/waypoints/add",      HTTP_GET, handleApiWpAdd);
  httpServer.on("/api/waypoints/start",    HTTP_GET, handleApiWpStart);
  httpServer.on("/api/compass/calibrate",  HTTP_GET, handleApiCompassCal);
  httpServer.on("/api/failsafe",           HTTP_GET, handleApiFailsafe);
  httpServer.on("/api/failsafe/ping",      HTTP_GET, handleApiFailsafePing);
  httpServer.on("/api/trim",               HTTP_GET, handleApiTrim);
  httpServer.on("/api/hdg_hold",           HTTP_GET, handleApiHdgHold);
  httpServer.on("/api/cruise",             HTTP_GET, handleApiCruise);
  httpServer.on("/api/orbit",              HTTP_GET, handleApiOrbit);
  httpServer.onNotFound([]() {
    sendHttpJson("{\"ok\":false,\"error\":\"not found\"}", 404);
  });
  httpServer.begin();
  wsServer.begin(onWsMessage);
}

void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.println("\n================================================");
  Serial.println("  SWAMN_Remote_ESP32 — Shore Ground Station");
  Serial.println("================================================");

  pinMode(ESTOP_BTN_PIN, INPUT_PULLUP);
  pinMode(STATUS_LED_PIN, OUTPUT);
  digitalWrite(STATUS_LED_PIN, LOW);

  lastFs.idle_rth_s  = DEFAULT_IDLE_RTH_S;
  lastFs.idle_rem_s  = DEFAULT_IDLE_RTH_S;
  lastFs.link_rth_s  = DEFAULT_LINK_RTH_S;
  lastFs.link_rem_s  = DEFAULT_LINK_RTH_S;
  lastFs.vbat_rth_mv = DEFAULT_VBAT_RTH_MV;
  lastFs.flags       = DEFAULT_FS_FLAGS;

  remoteSessionId = (uint8_t)((esp_random() & 0xFF) | 0x01);

#if SWAMN_ACTIVE_LINK == SWAMN_LINK_ESPNOW
  WiFi.mode(WIFI_AP_STA);
#else
  WiFi.mode(WIFI_AP);
#endif
  WiFi.softAPConfig(IPAddress(192, 168, 4, 1), IPAddress(192, 168, 4, 1), IPAddress(255, 255, 255, 0));
  WiFi.softAP(AP_SSID, AP_PASSWORD, AP_CHANNEL, 0, AP_MAX_CONN);
  esp_wifi_set_max_tx_power(AP_TX_POWER_UNIT);

  Serial.printf("[AP] SSID=%s  IP=%s  Ch=%d\n",
                AP_SSID, WiFi.softAPIP().toString().c_str(), AP_CHANNEL);

  initRadio();
  setupHttpAndWs();

  lastHeartbeatMs = millis();
  lastWsTickMs    = millis();
  Serial.println("[BOOT] Shore Ground Station ready at http://192.168.4.1 (WS :81)");
}

void loop() {
  uint32_t now = millis();

  // 1. Poll physical hardware E-STOP button (active LOW, edge-triggered)
  bool btnDown = (digitalRead(ESTOP_BTN_PIN) == LOW);
  if (btnDown != estopBtnPrev && (now - estopBtnLastMs > 30)) {
    estopBtnPrev   = btnDown;
    estopBtnLastMs = now;
    if (btnDown) {
      sendStopEstop();
    }
  }

  // 2. Service HTTP + WebSocket + Radio RX + Reliable Queue
  httpServer.handleClient();
  wsServer.loop();
  pollRadioRx();

  if (needInitialSync && !relInFlight && relHead == relTail) {
    needInitialSync = false;
    enqueueModeCmd(MODE_CMD_REQ_INFO, 0.0, 0.0, 0, 0, false);
  }

  serviceReliableQueue();

  // 3. Periodic heartbeat keeps Boat's 60s link-lost RTH watchdog alive
  if (!relInFlight && relHead == relTail && (now - lastHeartbeatMs >= HEARTBEAT_INTERVAL_MS)) {
    lastHeartbeatMs = now;
    HeartbeatPayload hb = {0};
    sendPacketImmediate(PKT_HEARTBEAT, &hb, sizeof(hb));
  }

  // 4. Push periodic WS status update so link_ok=false reflects promptly if boat disconnects
  if (now - lastWsTickMs >= 1000) {
    lastWsTickMs = now;
    broadcastTelemetry();
  }

  // 5. Status LED: fast blink when boat link active, slow blink when waiting
  bool linkOk = boatRxEver && ((now - lastBoatRxMs) < LINK_TIMEOUT_MS);
  uint32_t blinkMs = linkOk ? 250 : 800;
  if (now - lastLedMs >= blinkMs) {
    lastLedMs = now;
    ledState = !ledState;
    digitalWrite(STATUS_LED_PIN, ledState ? HIGH : LOW);
  }
}
