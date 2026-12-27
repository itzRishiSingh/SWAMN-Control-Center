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
#include <ESPmDNS.h>
#include <esp_wifi.h>
#include <esp_now.h>
#include <Preferences.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "SWAMN_Config.h"
#include "SWAMN_Protocol.h"
#include "SWAMN_E220.h"
#include "SWAMN_WS_Server.h"
#include "SWAMN_ErrorLed.h"
#include "web_ui.h"

// ── Reliable Command Queue Item ───────────────────────────────────────────────
struct ReliableCmd {
  uint8_t type;
  uint8_t len;
  uint8_t payload[SWAMN_MAX_PAYLOAD];
};

static constexpr uint8_t REL_QUEUE_CAP = 64;

WebServer              httpServer(80);
SwamnWsServer          wsServer(81);
SwamnFrameParser       rxParser;
SwamnErrorLedScheduler errLed;

// Link & sequence tracking
uint8_t  lastBoatSess    = 0;
uint16_t lastBoatSeq     = 0;
bool     hasBoatSeq      = false;
uint8_t  remoteSessionId = 0;
uint16_t remoteTxSeq     = 1;

uint32_t lastBoatRxMs     = 0;
bool     boatRxEver       = false;
bool     needInitialSync  = true;
uint32_t lastInitialSyncMs = 0;

// Radio diagnostics counters (exposed on /api/debug)
uint32_t dbgTxDrive = 0;
uint32_t dbgTxHb    = 0;
uint32_t dbgTxRel   = 0;
uint32_t dbgRxTlm     = 0;
uint32_t dbgRxFs      = 0;
uint32_t dbgRxAck     = 0;
uint32_t dbgRxBytes   = 0;
uint32_t dbgRxFrames  = 0;
uint32_t dbgRxSeqDrop = 0;
int8_t   dbgLastDrvL  = 0;
int8_t   dbgLastDrvR  = 0;
uint8_t  dbgLastAckType = 0;
uint16_t dbgLastAckSeq  = 0;
uint32_t dbgRxCalStatus = 0;
uint8_t  dbgLastCalAckStatus = 0;
int32_t  dbgLastCalAckVal    = 0;
uint8_t  dbgLastRxType  = 0;
uint8_t  dbgLastRxLen   = 0;
uint8_t  dbgLastRxSess  = 0;
uint16_t dbgLastRxSeq   = 0;
uint32_t lastHeartbeatMs = 0;
uint32_t lastDriveSentMs = 0;
uint32_t lastLoraTxMs    = 0;
uint32_t lastWsTickMs    = 0;
uint32_t lastLedMs       = 0;
bool     ledState        = false;
bool     lastDriveActive        = false;
bool     pendingZeroDrive       = false;
uint8_t  pendingZeroConfirmLeft = 0;
uint32_t zeroConfirmAtMs        = 0;
bool     estopLatched    = false;
uint32_t lastCommandMs   = 0;

struct CachedWaypoint {
  double lat;
  double lon;
};
CachedWaypoint cachedWps[MAX_WAYPOINTS];
uint8_t        cachedWpCount = 0;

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

uint8_t  activeLink         = SWAMN_ACTIVE_LINK;
bool     loraRadioReady     = false;
bool     espNowRadioReady   = false;
bool     wifiApOk           = false;
uint8_t  pendingLinkTarget  = 0;
uint32_t pendingLinkStartMs = 0;

String staSsid          = STA_SSID;
String staPass          = STA_PASS;
bool   staPrevConnected = false;
bool   mdnsStarted      = false;

static const uint8_t BROADCAST_MAC[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};
static portMUX_TYPE  espNowMux = portMUX_INITIALIZER_UNLOCKED;
static uint8_t       espNowRxRing[8][SWAMN_MAX_FRAME];
static uint8_t       espNowRxLen[8];
static volatile uint8_t espNowHead = 0;
static volatile uint8_t espNowTail = 0;
static volatile bool    espNowOverflow = false;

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
  } else {
    espNowOverflow = true;
  }
  portEXIT_CRITICAL_ISR(&espNowMux);
}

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
  if (endp == v || !isfinite(d)) return false;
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

// ── Radio Transport & NVS Persistence Helpers ─────────────────────────────────
inline uint32_t driveMinIntervalMs() {
  return (activeLink == SWAMN_LINK_LORA) ? 60UL : 45UL;
}

inline uint32_t reliableRetryMs() {
  return (activeLink == SWAMN_LINK_LORA) ? 700UL : 160UL;
}

inline bool loraQuietForTx(uint32_t now, uint32_t minRxQuietMs = 60UL, uint32_t minTxSpaceMs = 90UL) {
  if (activeLink != SWAMN_LINK_LORA) return true;
  if (swamnLoraAuxSeenHigh && digitalRead(LORA_AUX_PIN) == LOW) return false;
  if (boatRxEver && (now - lastBoatRxMs) < minRxQuietMs) return false;
  if (lastLoraTxMs != 0 && (now - lastLoraTxMs) < minTxSpaceMs) return false;
  return true;
}

uint8_t loadActiveLink() {
  Preferences p;
  if (!p.begin("swamn_radio", true)) return SWAMN_ACTIVE_LINK;
  uint8_t v = p.getUChar("link", SWAMN_ACTIVE_LINK);
  p.end();
  return (v == SWAMN_LINK_LORA || v == SWAMN_LINK_ESPNOW) ? v : SWAMN_ACTIVE_LINK;
}

void saveActiveLink(uint8_t link) {
  Preferences p;
  if (!p.begin("swamn_radio", false)) {
    errLed.triggerTransient(ERR_NVS_FAIL, millis());
    return;
  }
  size_t w = p.putUChar("link", link);
  p.end();
  if (w != 1) {
    errLed.triggerTransient(ERR_NVS_FAIL, millis());
  }
}

void loadStaConfig() {
  Preferences p;
  if (!p.begin("swamn_wifi", true)) return;
  String s = p.getString("ssid", STA_SSID);
  String pw = p.getString("pass", STA_PASS);
  p.end();
  staSsid = s;
  staPass = pw;
}

void saveStaConfig(const String &ssid, const String &pass) {
  Preferences p;
  if (!p.begin("swamn_wifi", false)) {
    errLed.triggerTransient(ERR_NVS_FAIL, millis());
    return;
  }
  size_t ws = p.putString("ssid", ssid);
  size_t wp = p.putString("pass", pass);
  p.end();
  if ((ssid.length() > 0 && ws != ssid.length()) ||
      (pass.length() > 0 && wp != pass.length())) {
    errLed.triggerTransient(ERR_NVS_FAIL, millis());
  }
}

void sanitizeJsonStr(const String &in, char *out, size_t outMax) {
  if (!out || outMax == 0) return;
  size_t j = 0;
  for (size_t i = 0; i < (size_t)in.length() && j + 1 < outMax; i++) {
    char c = in.charAt(i);
    if (c == '"' || c == '\\' || (uint8_t)c < 0x20) c = '_';
    out[j++] = c;
  }
  out[j] = '\0';
}

void broadcastTelemetry();
bool enqueueReliable(uint8_t type, const void *payload, uint8_t len);

void initRadio() {
  if (activeLink == SWAMN_LINK_LORA) {
    swamnTestE220Module(LORA_RX_PIN, LORA_TX_PIN, LORA_AUX_PIN, LORA_M0_PIN, LORA_M1_PIN, LORA_UART_BAUD);
    swamnInitE220Module(LORA_RX_PIN, LORA_TX_PIN, LORA_AUX_PIN, LORA_M0_PIN, LORA_M1_PIN,
                        LORA_UART_BAUD, E220_AUTO_CONFIG != 0, E220_CHANNEL,
                        E220_AIR_RATE_BITS, E220_POWER_BITS);
    loraRadioReady = true;
  } else {
    esp_wifi_set_channel(AP_CHANNEL, WIFI_SECOND_CHAN_NONE);
    if (esp_now_init() == ESP_OK) {
      esp_now_peer_info_t peer = {};
      memcpy(peer.peer_addr, BROADCAST_MAC, 6);
      peer.channel = AP_CHANNEL;
      peer.ifidx   = WIFI_IF_AP;
      peer.encrypt = false;
      bool peerOk = (esp_now_add_peer(&peer) == ESP_OK);
      bool cbOk   = (esp_now_register_recv_cb(onEspNowRecv) == ESP_OK);
      if (peerOk && cbOk) {
        espNowRadioReady = true;
        Serial.printf("[RADIO] ESP-NOW link ready (Channel %d).\n", AP_CHANNEL);
      } else {
        espNowRadioReady = false;
        esp_now_deinit();
        Serial.println("[RADIO] ERROR: esp_now_add_peer/register_recv_cb failed!");
      }
    } else {
      espNowRadioReady = false;
      Serial.println("[RADIO] ERROR: esp_now_init() failed!");
    }
  }
}

void switchRadioLink(uint8_t newLink, bool persist) {
  if (newLink != SWAMN_LINK_LORA && newLink != SWAMN_LINK_ESPNOW) return;
  if (newLink == activeLink && (loraRadioReady || espNowRadioReady)) {
    if (persist) saveActiveLink(newLink);
    broadcastTelemetry();
    return;
  }

  if (espNowRadioReady) {
    esp_now_unregister_recv_cb();
    esp_now_deinit();
    espNowRadioReady = false;
  }
  if (loraRadioReady) {
    Serial2.flush();
    Serial2.end();
    loraRadioReady = false;
    swamnLoraAuxSeenHigh = false;
  }

  activeLink = newLink;
  rxParser.reset();
  portENTER_CRITICAL(&espNowMux);
  espNowHead = 0;
  espNowTail = 0;
  portEXIT_CRITICAL(&espNowMux);
  relInFlight     = false;
  relHead         = 0;
  relTail         = 0;
  hasBoatSeq         = false;
  boatRxEver         = false;
  needInitialSync    = true;
  lastLoraTxMs           = 0;
  pendingZeroDrive       = false;
  pendingZeroConfirmLeft = 0;
  if (persist) saveActiveLink(newLink);

  Serial.printf("[RADIO] Switching active link -> %s\n",
                (activeLink == SWAMN_LINK_LORA) ? "LORA" : "ESP-NOW");
  initRadio();
  broadcastTelemetry();
}

const char *requestLinkSwitch(uint8_t targetLink, bool localOnly) {
  if (targetLink != SWAMN_LINK_LORA && targetLink != SWAMN_LINK_ESPNOW) return "invalid";
  if (localOnly) {
    pendingLinkTarget = 0;
    switchRadioLink(targetLink, true);
    return "switched_local";
  }
  if (targetLink == activeLink) {
    pendingLinkTarget = 0;
    saveActiveLink(targetLink);
    broadcastTelemetry();
    return "already_active";
  }
  LinkConfigPayload cfg = { targetLink };
  pendingLinkTarget  = targetLink;
  pendingLinkStartMs = millis();
  enqueueReliable(PKT_LINK_CFG, &cfg, sizeof(cfg));
  return "pending_boat_ack";
}

bool radioSendRaw(const uint8_t *buf, size_t len) {
  if (activeLink == SWAMN_LINK_LORA) {
    bool ok = swamnLoraSendRaw(LORA_AUX_PIN, buf, len);
    if (ok) lastLoraTxMs = millis();
    return ok;
  }
  return esp_now_send(BROADCAST_MAC, buf, len) == ESP_OK;
}

bool sendFrameWithSeq(uint8_t type, uint16_t seq, const void *payload, uint8_t len) {
  uint8_t frame[SWAMN_MAX_FRAME];
  size_t flen = swamnBuildFrame(frame, sizeof(frame), type, remoteSessionId, seq, payload, len);
  if (flen == 0 || !radioSendRaw(frame, flen)) {
    errLed.triggerTransient(ERR_RADIO_TX_FAIL, millis());
    return false;
  }
  return true;
}

bool sendPacketImmediate(uint8_t type, const void *payload, uint8_t len) {
  bool ok = sendFrameWithSeq(type, remoteTxSeq++, payload, len);
  if (ok) {
    if (type == PKT_DRIVE) dbgTxDrive++;
    else if (type == PKT_HEARTBEAT) dbgTxHb++;
  }
  return ok;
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
    errLed.triggerTransient(ERR_RADIO_BUF_OVERFLOW, millis());
  }
  relQueue[relHead].type = type;
  relQueue[relHead].len  = len;
  if (len > 0 && payload) memcpy(relQueue[relHead].payload, payload, len);
  relHead = next;
  return true;
}

void enqueueModeCmd(uint8_t modeCmd, double latDeg, double lonDeg, uint16_t paramM, int32_t rawLatOverride, bool useRawLat) {
  lastCommandMs = millis();
  if (modeCmd == MODE_CMD_MANUAL ||
      modeCmd == MODE_CMD_RTH ||
      modeCmd == MODE_CMD_LOITER ||
      modeCmd == MODE_CMD_MISSION ||
      modeCmd == MODE_CMD_HEADING_HOLD ||
      modeCmd == MODE_CMD_CRUISE_FWD ||
      modeCmd == MODE_CMD_ORBIT) {
    estopLatched = false;
  }
  ModePayload m = {};
  m.mode    = modeCmd;
  m.lat_e7  = useRawLat ? rawLatOverride : (int32_t)llround(latDeg * 1e7);
  m.lon_e7  = (int32_t)llround(lonDeg * 1e7);
  m.param_m = paramM;
  enqueueReliable(PKT_MODE, &m, sizeof(m));
}

inline double safeFinite(double v, double fallback = 0.0) {
  return isfinite(v) ? v : fallback;
}

void sendStopEstop() {
  clearReliableQueue();
  estopLatched           = true;
  pendingZeroDrive       = false;
  pendingZeroConfirmLeft = 0;
  lastCommandMs          = millis();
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

void abortQueuedMission(bool dropClear = false) {
  // Drop remaining queued PKT_WAYPOINT_ADD / MODE_CMD_MISSION (and optionally WP_CLEAR)
  // items so a partial or replaced mission is not streamed out of order.
  ReliableCmd kept[REL_QUEUE_CAP];
  uint8_t keptCount = 0;
  while (relTail != relHead) {
    ReliableCmd item = relQueue[relTail];
    relTail = (uint8_t)((relTail + 1) % REL_QUEUE_CAP);
    bool isWp  = (item.type == PKT_WAYPOINT_ADD);
    bool isMis = false;
    if (item.type == PKT_MODE && item.len >= sizeof(ModePayload)) {
      ModePayload m;
      memcpy(&m, item.payload, sizeof(m));
      isMis = (m.mode == MODE_CMD_MISSION) || (dropClear && m.mode == MODE_CMD_WP_CLEAR);
    }
    if (!isWp && !isMis && keptCount < REL_QUEUE_CAP - 1) {
      kept[keptCount++] = item;
    }
  }
  relHead = 0;
  relTail = 0;
  for (uint8_t i = 0; i < keptCount; i++) {
    relQueue[relHead] = kept[i];
    relHead = (uint8_t)((relHead + 1) % REL_QUEUE_CAP);
  }
}

void serviceReliableQueue() {
  uint32_t now = millis();
  if (relInFlight) {
    if ((now - relSentMs) >= reliableRetryMs()) {
      if (relRetries < RELIABLE_MAX_RETRIES) {
        if (!loraQuietForTx(now)) return;
        if (sendFrameWithSeq(relCur.type, relCurSeq, relCur.payload, relCur.len)) {
          relRetries++;
          relSentMs = millis();
          dbgTxRel++;
        }
      } else {
        uint8_t timedOutType = relCur.type;
        uint8_t timedOutMode = 0xFF;
        int     timedOutWpIdx = -1;
        if (timedOutType == PKT_MODE && relCur.len >= sizeof(ModePayload)) {
          ModePayload m;
          memcpy(&m, relCur.payload, sizeof(m));
          timedOutMode = m.mode;
        } else if (timedOutType == PKT_WAYPOINT_ADD && relCur.len >= sizeof(WaypointPayload)) {
          WaypointPayload wp;
          memcpy(&wp, relCur.payload, sizeof(wp));
          timedOutWpIdx = (int)wp.index;
        }
        relInFlight = false;
        errLed.triggerTransient(ERR_REL_CMD_TIMEOUT, now);
        if (timedOutType == PKT_WAYPOINT_ADD) {
          abortQueuedMission();
          char buf[128];
          snprintf(buf, sizeof(buf),
                   "{\"event\":\"cmd_timeout\",\"cmd\":\"waypoint\",\"idx\":%d,\"total\":%u}",
                   timedOutWpIdx, (unsigned)cachedWpCount);
          wsServer.broadcastText(buf);
        } else if (timedOutType == PKT_MODE && timedOutMode == MODE_CMD_MISSION) {
          wsServer.broadcastText("{\"event\":\"cmd_timeout\",\"cmd\":\"mission\"}");
        } else if (timedOutType == PKT_MODE && timedOutMode == MODE_CMD_WP_CLEAR) {
          abortQueuedMission();
          wsServer.broadcastText("{\"event\":\"cmd_timeout\",\"cmd\":\"wp_clear\"}");
        }
      }
    }
  }
  if (!relInFlight && relTail != relHead) {
    if (!loraQuietForTx(now)) return;
    relCur = relQueue[relTail];
    relTail = (uint8_t)((relTail + 1) % REL_QUEUE_CAP);
    relCurSeq   = remoteTxSeq++;
    relRetries  = 0;
    relInFlight = true;
    relSentMs   = millis();
    dbgTxRel++;
    sendFrameWithSeq(relCur.type, relCurSeq, relCur.payload, relCur.len);
  }
}

// ── Command Dispatchers (WebSocket + HTTP) ────────────────────────────────────
void dispatchDrive(int leftPct, int rightPct, bool estop, uint32_t sid, uint32_t seq) {
  if (estop) {
    sendStopEstop();
    return;
  }
  lastCommandMs = millis();
  int8_t l = (int8_t)constrain(leftPct, -100, 100);
  int8_t r = (int8_t)constrain(rightPct, -100, 100);
  if (l != 0 || r != 0) estopLatched = false;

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
    if (!lastDriveActive && !pendingZeroDrive && pendingZeroConfirmLeft == 0 && (relInFlight || relHead != relTail)) return;
    dbgLastDrvL = 0;
    dbgLastDrvR = 0;
    pendingZeroDrive = false;
    DrivePayload d = {0, 0, 0};
    if (sendPacketImmediate(PKT_DRIVE, &d, sizeof(d))) {
      lastDriveActive        = false;
      pendingZeroConfirmLeft = 2;
      zeroConfirmAtMs        = millis() + 120UL;
      lastDriveSentMs        = millis();
    } else {
      pendingZeroDrive = true;
    }
    return;
  }

  pendingZeroDrive       = false;
  pendingZeroConfirmLeft = 0;
  if (now - lastDriveSentMs < driveMinIntervalMs()) return;
  if (!loraQuietForTx(now, 40UL, 60UL)) return;
  DrivePayload d = {l, r, 0};
  if (sendPacketImmediate(PKT_DRIVE, &d, sizeof(d))) {
    lastDriveActive = true;
    lastDriveSentMs = millis();
    dbgLastDrvL = l;
    dbgLastDrvR = r;
  }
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
  const char *linkName = (activeLink == SWAMN_LINK_LORA) ? "LORA" : "ESP-NOW";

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

  char safeStaSsid[64];
  sanitizeJsonStr(staSsid, safeStaSsid, sizeof(safeStaSsid));
  bool staConn = (WiFi.status() == WL_CONNECTED);
  String staIpStr = staConn ? WiFi.localIP().toString() : "";

  int n = snprintf(
    out, outMax,
    "{\"link\":\"%s\",\"link_ok\":%s,\"fix\":%s,\"compass_ok\":%s,\"vbat\":%.2f,"
    "\"sta_connected\":%s,\"sta_ssid\":\"%s\",\"sta_ip\":\"%s\","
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
    staConn ? "true" : "false",
    safeStaSsid,
    staIpStr.c_str(),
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
  char buf[1400];
  if (buildTelemetryJson(buf, sizeof(buf)) > 0) {
    wsServer.broadcastText(buf);
  }
}

// ── Incoming Radio Packet Handler ─────────────────────────────────────────────
void handleBoatPacket() {
  dbgRxFrames++;
  dbgLastRxType = rxParser.pktType;
  dbgLastRxLen  = rxParser.pktLen;
  dbgLastRxSess = rxParser.pktSession;
  dbgLastRxSeq  = rxParser.pktSeq;

  bool wasDown = !boatRxEver || ((millis() - lastBoatRxMs) >= LINK_TIMEOUT_MS);
  lastBoatRxMs = millis();
  boatRxEver   = true;
  if (wasDown && (millis() - lastInitialSyncMs >= 15000UL)) {
    needInitialSync = true;
  }

  SwamnSeqResult sq = swamnClassifySeq(rxParser.pktSession, rxParser.pktSeq,
                                       lastBoatSess, lastBoatSeq, hasBoatSeq);
  if (sq != SEQ_NEW) {
    dbgRxSeqDrop++;
    errLed.triggerTransient(ERR_RADIO_SEQ_DROP, millis());
    return;
  }

  bool shouldBroadcast = false;
  switch (rxParser.pktType) {
    case PKT_ACK: {
      if (rxParser.pktLen < sizeof(AckPayload)) {
        errLed.triggerTransient(ERR_PKT_MALFORMED, millis());
        break;
      }
      AckPayload ack;
      memcpy(&ack, rxParser.pktPayload, sizeof(ack));
      dbgRxAck++;
      dbgLastAckType = ack.ack_type;
      dbgLastAckSeq  = ack.ack_seq;
      if (ack.ack_type == PKT_COMPASS_CAL) {
        dbgLastCalAckStatus = ack.status;
        dbgLastCalAckVal    = ack.value;
      }
      const char *ackMode = "mode";
      bool wasMissionStart = false;
      bool wasMatched = false;
      if (relInFlight && ack.ack_seq == relCurSeq && ack.ack_type == relCur.type) {
        wasMatched = true;
        if (relCur.type == PKT_MODE && relCur.len >= sizeof(ModePayload)) {
          ModePayload m;
          memcpy(&m, relCur.payload, sizeof(m));
          switch (m.mode) {
            case MODE_CMD_RTH:          ackMode = "rth"; break;
            case MODE_CMD_LOITER:       ackMode = "loiter"; break;
            case MODE_CMD_MISSION:      ackMode = "mission"; wasMissionStart = true; break;
            case MODE_CMD_SETHOME_CUR:
            case MODE_CMD_SETHOME_LL:   ackMode = "sethome"; break;
            case MODE_CMD_FENCE_SET:    ackMode = "fence_on"; break;
            case MODE_CMD_HEADING_HOLD: ackMode = "hdg_hold"; break;
            case MODE_CMD_CRUISE_FWD:   ackMode = "cruise"; break;
            case MODE_CMD_ORBIT:        ackMode = "orbit"; break;
            default:                    ackMode = "mode"; break;
          }
        }
        relInFlight = false;
      }
      if (ack.status != 0) {
        errLed.triggerTransient(ERR_CMD_REJECTED, millis());
        if (ack.ack_type == PKT_WAYPOINT_ADD) {
          abortQueuedMission();
          char errBuf[128];
          snprintf(errBuf, sizeof(errBuf),
                   "{\"event\":\"cmd_rejected\",\"cmd\":\"waypoint\",\"status\":%u,\"idx\":%ld}",
                   (unsigned)ack.status, (long)ack.value);
          wsServer.broadcastText(errBuf);
        } else if (ack.ack_type == PKT_MODE) {
          bool hSet = ((lastTlm.flags & TLM_FLAG_HOME_SET) != 0) || (lastHome.home_set != 0);
          bool fOk  = (lastTlm.flags & TLM_FLAG_GPS_FIX) != 0;
          bool cOk  = (lastTlm.flags & TLM_FLAG_COMPASS_OK) != 0;
          char errBuf[176];
          snprintf(errBuf, sizeof(errBuf),
                   "{\"event\":\"cmd_rejected\",\"cmd\":\"%s\",\"status\":%u,\"home_set\":%s,\"fix\":%s,\"compass_ok\":%s}",
                   ackMode,
                   (unsigned)ack.status,
                   hSet ? "true" : "false",
                   fOk  ? "true" : "false",
                   cOk  ? "true" : "false");
          wsServer.broadcastText(errBuf);
        }
      } else if (wasMatched && wasMissionStart) {
        char okBuf[96];
        snprintf(okBuf, sizeof(okBuf),
                 "{\"event\":\"mission_started\",\"total\":%u}",
                 (unsigned)cachedWpCount);
        wsServer.broadcastText(okBuf);
      }
      if (ack.ack_type == PKT_LINK_CFG && pendingLinkTarget != 0) {
        if (ack.status == 0) {
          uint8_t tgt = pendingLinkTarget;
          pendingLinkTarget = 0;
          switchRadioLink(tgt, true);
          return;
        } else {
          pendingLinkTarget = 0;
        }
      }
      break;
    }

    case PKT_TELEMETRY: {
      if (rxParser.pktLen < sizeof(TelemetryPayload)) {
        errLed.triggerTransient(ERR_PKT_MALFORMED, millis());
        break;
      }
      memcpy(&lastTlm, rxParser.pktPayload, sizeof(lastTlm));
      dbgRxTlm++;
      shouldBroadcast = true;
      break;
    }

    case PKT_CAL_STATUS: {
      if (rxParser.pktLen < sizeof(CalStatusPayload)) {
        errLed.triggerTransient(ERR_PKT_MALFORMED, millis());
        break;
      }
      memcpy(&lastCal, rxParser.pktPayload, sizeof(lastCal));
      dbgRxCalStatus++;
      shouldBroadcast = true;
      break;
    }

    case PKT_HOME_INFO: {
      if (rxParser.pktLen < sizeof(HomeInfoPayload)) {
        errLed.triggerTransient(ERR_PKT_MALFORMED, millis());
        break;
      }
      memcpy(&lastHome, rxParser.pktPayload, sizeof(lastHome));
      shouldBroadcast = true;
      break;
    }

    case PKT_FAILSAFE_INFO: {
      if (rxParser.pktLen < sizeof(FailsafeInfoPayload)) {
        errLed.triggerTransient(ERR_PKT_MALFORMED, millis());
        break;
      }
      memcpy(&lastFs, rxParser.pktPayload, sizeof(lastFs));
      dbgRxFs++;
      stagedFs.idle_rth_s  = lastFs.idle_rth_s;
      stagedFs.link_rth_s  = lastFs.link_rth_s;
      stagedFs.vbat_rth_mv = lastFs.vbat_rth_mv;
      stagedFs.motor_trim  = lastFs.motor_trim;
      stagedFs.flags       = lastFs.flags;
      shouldBroadcast = true;
      break;
    }

    default:
      errLed.triggerTransient(ERR_PKT_MALFORMED, millis());
      break;
  }

  if (shouldBroadcast) {
    broadcastTelemetry();
  }
}

static inline bool swamnFeedParserWithErrors(SwamnFrameParser &p, uint8_t b,
                                             SwamnErrorLedScheduler &sched, uint32_t nowMs) {
  uint8_t prevState = p.state;
  uint8_t prevIdx   = p.idx;
  bool ok = p.feed(b);
  if (!ok && (prevState == 5 || (prevState == 2 && prevIdx == 4 && p.state == 0))) {
    sched.triggerTransient(ERR_RADIO_CRC_FRAME, nowMs);
  }
  return ok;
}

void pollRadioRx() {
  uint32_t now = millis();
  if (activeLink == SWAMN_LINK_LORA) {
    while (Serial2.available() > 0) {
      dbgRxBytes++;
      if (swamnFeedParserWithErrors(rxParser, (uint8_t)Serial2.read(), errLed, now)) {
        handleBoatPacket();
      }
    }
  } else {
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
        if (swamnFeedParserWithErrors(rxParser, buf[i], errLed, now)) {
          handleBoatPacket();
        }
      }
    }
  }
}

// ── Shared Waypoint Queue & JSON Helpers ──────────────────────────────────────
void queueWaypointClear() {
  cachedWpCount = 0;
  enqueueModeCmd(MODE_CMD_WP_CLEAR, 0.0, 0.0, 0, 0, false);
}

void queueWaypointSet(const double *lats, const double *lons, uint8_t count) {
  uint8_t n = (count > MAX_WAYPOINTS) ? MAX_WAYPOINTS : count;
  cachedWpCount = n;
  for (uint8_t i = 0; i < n; i++) {
    cachedWps[i].lat = lats[i];
    cachedWps[i].lon = lons[i];
    WaypointPayload wp = {};
    wp.index  = i;
    wp.total  = n;
    wp.lat_e7 = (int32_t)llround(lats[i] * 1e7);
    wp.lon_e7 = (int32_t)llround(lons[i] * 1e7);
    enqueueReliable(PKT_WAYPOINT_ADD, &wp, sizeof(wp));
  }
}

bool parseWaypointArray(const char *json, double *lats, double *lons, uint8_t maxCount, uint8_t &outCount) {
  outCount = 0;
  if (!json || !*json) return false;
  const char *arr = json;
  while (*arr == ' ' || *arr == '\t' || *arr == '\r' || *arr == '\n') arr++;
  if (*arr != '[') {
    arr = jsonFindKey(json, "points");
    if (!arr || *arr != '[') arr = jsonFindKey(json, "waypoints");
    if (!arr || *arr != '[') arr = jsonFindKey(json, "wps");
    if (!arr || *arr != '[') arr = jsonFindKey(json, "corners");
  }
  if (!arr || *arr != '[') return false;

  const char *p = arr + 1;
  while (*p && *p != ']' && outCount < maxCount) {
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
            lats[outCount] = la;
            lons[outCount] = lo;
            outCount++;
          }
        }
      }
      p = endObj + 1;
    } else {
      p++;
    }
  }
  return true;
}

// ── WebSocket Message Handler ─────────────────────────────────────────────────
void onWsMessage(uint8_t clientIdx, const char *msg) {
  (void)clientIdx;
  if (!msg || !*msg) {
    errLed.triggerTransient(ERR_WS_JSON_INVALID, millis());
    return;
  }

  char op[24] = {0};
  if (!jsonGetStr(msg, "op", op, sizeof(op))) {
    errLed.triggerTransient(ERR_WS_JSON_INVALID, millis());
    return;
  }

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
    if (!jsonGetStr(msg, "mode", mode, sizeof(mode))) {
      errLed.triggerTransient(ERR_WS_JSON_INVALID, millis());
      return;
    }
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
    } else {
      errLed.triggerTransient(ERR_WS_JSON_INVALID, millis());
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

  if (strcmp(op, "link") == 0) {
    char mode[16] = {0};
    bool localOnly = false;
    jsonGetStr(msg, "mode", mode, sizeof(mode));
    jsonGetBoolInt(msg, "local_only", localOnly);
    uint8_t target = 0;
    if (strcasecmp(mode, "lora") == 0) target = SWAMN_LINK_LORA;
    else if (strcasecmp(mode, "espnow") == 0 || strcasecmp(mode, "esp-now") == 0) target = SWAMN_LINK_ESPNOW;
    if (target != 0) {
      requestLinkSwitch(target, localOnly);
    } else {
      errLed.triggerTransient(ERR_WS_JSON_INVALID, millis());
    }
    return;
  }

  if (strcmp(op, "mission") == 0) {
    double lats[MAX_WAYPOINTS];
    double lons[MAX_WAYPOINTS];
    uint8_t count = 0;
    if (!parseWaypointArray(msg, lats, lons, MAX_WAYPOINTS, count) || count == 0) {
      errLed.triggerTransient(ERR_WS_JSON_INVALID, millis());
      wsServer.broadcastText("{\"event\":\"cmd_rejected\",\"cmd\":\"mission\",\"status\":1}");
      return;
    }

    bool rthEnd = true, loop = false;
    jsonGetBoolInt(msg, "rth_end", rthEnd);
    jsonGetBoolInt(msg, "loop", loop);

    // Replace any pending mission upload cleanly so double-taps cannot overflow REL_QUEUE_CAP
    abortQueuedMission(true);
    queueWaypointClear();
    queueWaypointSet(lats, lons, count);
    uint16_t flagsParam = (uint16_t)(0x04 | 0x08 | (rthEnd ? 0x01 : 0x00) | (loop ? 0x02 : 0x00));
    enqueueModeCmd(MODE_CMD_MISSION, 0.0, 0.0, flagsParam, 0, false);
    return;
  }

  errLed.triggerTransient(ERR_WS_JSON_INVALID, millis());
}

// ── HTTP Server Helpers & Handlers ────────────────────────────────────────────
void sendHttpCorsHeaders() {
  httpServer.sendHeader("Access-Control-Allow-Origin", "*");
  httpServer.sendHeader("Access-Control-Allow-Methods", "GET, POST, OPTIONS");
  httpServer.sendHeader("Access-Control-Allow-Headers", "Content-Type");
}

void sendHttpJson(const char *body, int code = 200) {
  if (code == 400) {
    errLed.triggerTransient(ERR_HTTP_BAD_REQ, millis());
  }
  sendHttpCorsHeaders();
  httpServer.send(code, "application/json", body);
}

bool httpGetNum(const char *key, double &outVal) {
  if (httpServer.hasArg(key)) {
    String s = httpServer.arg(key);
    s.trim();
    if (s.length() > 0) {
      char *endp = nullptr;
      double d = strtod(s.c_str(), &endp);
      if (endp != s.c_str() && isfinite(d)) {
        outVal = d;
        return true;
      }
    }
  }
  if (httpServer.hasArg("plain")) {
    return jsonGetNum(httpServer.arg("plain").c_str(), key, outVal);
  }
  return false;
}

bool httpGetBool(const char *key, bool &outVal) {
  if (httpServer.hasArg(key)) {
    String s = httpServer.arg(key);
    s.trim();
    s.toLowerCase();
    if (s == "1" || s == "true" || s == "yes") { outVal = true; return true; }
    if (s == "0" || s == "false" || s == "no") { outVal = false; return true; }
  }
  if (httpServer.hasArg("plain")) {
    return jsonGetBoolInt(httpServer.arg("plain").c_str(), key, outVal);
  }
  return false;
}

const char *headingCardinal(float deg) {
  static const char *dirs[8] = {"N", "NE", "E", "SE", "S", "SW", "W", "NW"};
  float norm = fmodf(fmodf(deg, 360.0f) + 360.0f, 360.0f);
  int idx = ((int)lroundf(norm / 45.0f)) & 7;
  return dirs[idx];
}

const char *currentModeStr() {
  if (estopLatched) return "estop";
  if ((lastTlm.flags & TLM_FLAG_RTH_ACTIVE) != 0) return "rth";
  if ((lastTlm.flags & TLM_FLAG_MISSION_ACT) != 0) return "patrol";
  if ((lastTlm.flags & TLM_FLAG_LOITER_ACTIVE) != 0) return "loiter";
  if (lastFs.extra_mode == EXTRA_MODE_HDG_HOLD) return "heading_hold";
  if (lastFs.extra_mode == EXTRA_MODE_CRUISE)   return "cruise";
  if (lastFs.extra_mode == EXTRA_MODE_ORBIT)    return "orbit";
  return "manual";
}

void handleRoot() {
  httpServer.send_P(200, "text/html", SWAMN_INDEX_HTML);
}

void handlePing() {
  uint32_t now = millis();
  bool linkOk = boatRxEver && ((now - lastBoatRxMs) < LINK_TIMEOUT_MS);
  char buf[160];
  snprintf(buf, sizeof(buf),
           "{\"ok\":true,\"pong\":true,\"device\":\"SWAMN_Remote_ESP32\",\"link_alive\":%s}",
           linkOk ? "true" : "false");
  sendHttpJson(buf);
}

void handleApiGps() {
  char buf[1400];
  buildTelemetryJson(buf, sizeof(buf));
  sendHttpJson(buf);
}

void handleStatus() {
  uint32_t now = millis();
  bool linkOk      = boatRxEver && ((now - lastBoatRxMs) < LINK_TIMEOUT_MS);
  bool rthAct      = (lastTlm.flags & TLM_FLAG_RTH_ACTIVE) != 0;
  bool loiterAct   = (lastTlm.flags & TLM_FLAG_LOITER_ACTIVE) != 0;
  bool patrolAct   = (lastTlm.flags & TLM_FLAG_MISSION_ACT) != 0;
  bool fenceAct    = ((lastTlm.flags & TLM_FLAG_FENCE_ACTIVE) != 0) || (lastHome.fence_active != 0);
  bool fenceBreach = ((lastTlm.flags & TLM_FLAG_FENCE_BREACH) != 0) || (lastHome.fence_breach != 0);
  bool homeSet     = ((lastTlm.flags & TLM_FLAG_HOME_SET) != 0) || (lastHome.home_set != 0);
  double hLat      = (double)lastHome.home_lat_e7 * 1e-7;
  double hLon      = (double)lastHome.home_lon_e7 * 1e-7;
  uint32_t msCmd   = (lastCommandMs > 0) ? (now - lastCommandMs) : 0UL;
  bool staConn     = (WiFi.status() == WL_CONNECTED);
  String staIpStr  = staConn ? WiFi.localIP().toString() : "";
  char safeStaSsid[64];
  sanitizeJsonStr(staSsid, safeStaSsid, sizeof(safeStaSsid));

  char buf[960];
  snprintf(buf, sizeof(buf),
           "{\"ok\":true,\"device\":\"SWAMN_Remote_ESP32\",\"link\":\"%s\",\"link_ok\":%s,\"link_alive\":%s,"
           "\"ip\":\"%s\",\"ap_clients\":%u,\"ws_clients\":%u,"
           "\"sta_connected\":%s,\"sta_ssid\":\"%s\",\"sta_ip\":\"%s\","
           "\"left\":%d,\"right\":%d,\"estop\":%s,\"mode\":\"%s\","
           "\"rth_active\":%s,\"boat_rth\":%s,\"loiter_active\":%s,"
           "\"patrol_active\":%s,\"patrol_wp\":%u,\"patrol_total\":%u,"
           "\"geofence_active\":%s,\"geofence_breach\":%s,"
           "\"home_set\":%s,\"home_lat\":%.7f,\"home_lon\":%.7f,"
           "\"ms_since_command\":%lu,\"vbat\":%.2f,\"trim\":%d,"
           "\"idle_rth_s\":%u,\"idle_rem_s\":%u,\"link_rth_s\":%u,\"link_rem_s\":%u}",
           (activeLink == SWAMN_LINK_LORA) ? "LORA" : "ESP-NOW",
           linkOk ? "true" : "false",
           linkOk ? "true" : "false",
           WiFi.softAPIP().toString().c_str(),
           (unsigned)WiFi.softAPgetStationNum(),
           (unsigned)wsServer.connectedCount(),
           staConn ? "true" : "false",
           safeStaSsid,
           staIpStr.c_str(),
           (int)lastTlm.left_spd, (int)lastTlm.right_spd,
           estopLatched ? "true" : "false",
           currentModeStr(),
           rthAct ? "true" : "false",
           rthAct ? "true" : "false",
           loiterAct ? "true" : "false",
           patrolAct ? "true" : "false",
           (unsigned)lastTlm.wp_idx, (unsigned)lastTlm.wp_total,
           fenceAct ? "true" : "false",
           fenceBreach ? "true" : "false",
           homeSet ? "true" : "false",
           hLat, hLon,
           (unsigned long)msCmd,
           (float)lastTlm.vbat_mv * 0.001f,
           (int)lastFs.motor_trim,
           (unsigned)lastFs.idle_rth_s, (unsigned)lastFs.idle_rem_s,
           (unsigned)lastFs.link_rth_s, (unsigned)lastFs.link_rem_s);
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
  double lat = safeFinite(httpServer.hasArg("lat") ? httpServer.arg("lat").toDouble() : 0.0);
  double lon = safeFinite(httpServer.hasArg("lon") ? httpServer.arg("lon").toDouble() : 0.0);
  bool hasLL = (fabs(lat) <= 90.0 && fabs(lon) <= 180.0 && (fabs(lat) > 0.0001 || fabs(lon) > 0.0001));
  enqueueModeCmd(hasLL ? MODE_CMD_SETHOME_LL : MODE_CMD_SETHOME_CUR, lat, lon, 0, 0, false);
  sendHttpJson("{\"ok\":true}");
}

void handleApiLoiter() {
  double lat = safeFinite(httpServer.hasArg("lat") ? httpServer.arg("lat").toDouble() : 0.0);
  double lon = safeFinite(httpServer.hasArg("lon") ? httpServer.arg("lon").toDouble() : 0.0);
  float  rad = (float)safeFinite(httpServer.hasArg("radius") ? httpServer.arg("radius").toDouble() : 2.0, 2.0);
  uint16_t rM = (uint16_t)constrain((long)lround(rad > 0.0f ? rad : 2.0f), 1L, 500L);
  enqueueModeCmd(MODE_CMD_LOITER, lat, lon, rM, 0, false);
  sendHttpJson("{\"ok\":true}");
}

void handleApiFenceSet() {
  double lat = safeFinite(httpServer.hasArg("lat") ? httpServer.arg("lat").toDouble() : 0.0);
  double lon = safeFinite(httpServer.hasArg("lon") ? httpServer.arg("lon").toDouble() : 0.0);
  float  rad = (float)safeFinite(httpServer.hasArg("radius") ? httpServer.arg("radius").toDouble() : 60.0, 60.0);
  uint16_t rM = (uint16_t)constrain((long)lround(rad > 0.0f ? rad : 60.0f), 5L, 5000L);
  enqueueModeCmd(MODE_CMD_FENCE_SET, lat, lon, rM, 0, false);
  sendHttpJson("{\"ok\":true}");
}

void handleApiFenceOff() {
  enqueueModeCmd(MODE_CMD_FENCE_OFF, 0.0, 0.0, 0, 0, false);
  sendHttpJson("{\"ok\":true}");
}

void handleApiWpClear() {
  queueWaypointClear();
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
  if (idx < 0 || idx >= MAX_WAYPOINTS || total < 0 || total > MAX_WAYPOINTS || (total > 0 && idx >= total)) {
    sendHttpJson("{\"ok\":false,\"error\":\"index out of range\"}", 400);
    return;
  }
  if (!isfinite(lat) || !isfinite(lon) || fabs(lat) > 90.0 || fabs(lon) > 180.0 ||
      (fabs(lat) < 0.0001 && fabs(lon) < 0.0001)) {
    sendHttpJson("{\"ok\":false,\"error\":\"invalid lat/lon\"}", 400);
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
  String cmd = httpServer.hasArg("cmd") ? httpServer.arg("cmd") : String("status");
  cmd.trim();
  cmd.toLowerCase();

  double val = 0.0;
  bool hasVal = httpServer.hasArg("val") || httpServer.hasArg("target") || httpServer.hasArg("deg");
  if (httpServer.hasArg("val")) {
    String vs = httpServer.arg("val");
    vs.trim();
    vs.toLowerCase();
    if (cmd == "invert" && (vs == "true" || vs == "on" || vs == "yes")) val = 1.0;
    else if (cmd == "invert" && (vs == "false" || vs == "off" || vs == "no")) val = 0.0;
    else val = vs.toDouble();
  } else if (httpServer.hasArg("target")) {
    val = httpServer.arg("target").toDouble();
  } else if (httpServer.hasArg("deg")) {
    val = httpServer.arg("deg").toDouble();
  } else if (cmd == "invert") {
    val = -1.0;  // toggle when no explicit value provided
  }
  (void)hasVal;

  uint32_t prevAck = dbgRxAck;
  uint32_t prevCal = dbgRxCalStatus;
  bool gotAck = false;
  bool gotCal = false;

  if (cmd != "status") {
    dispatchCalCmd(cmd.c_str(), val);
    bool linkOk = boatRxEver && ((millis() - lastBoatRxMs) < LINK_TIMEOUT_MS);
    if (linkOk) {
      uint32_t t0 = millis();
      while ((millis() - t0) < 500UL) {
        if (digitalRead(ESTOP_BTN_PIN) == LOW) {
          estopBtnPrev   = true;
          estopBtnLastMs = millis();
          sendStopEstop();
          break;
        }
        pollRadioRx();
        serviceReliableQueue();
        if (!gotAck && dbgRxAck != prevAck && dbgLastAckType == PKT_COMPASS_CAL) {
          gotAck = true;
        }
        if (dbgRxCalStatus != prevCal) {
          gotCal = true;
        }
        if (gotAck && gotCal) break;
        delay(5);
      }
      if (gotAck && dbgLastCalAckStatus != 0) {
        sendHttpJson("{\"ok\":false,\"status\":\"error\",\"message\":\"Compass not ready / command failed on boat.\"}", 400);
        return;
      }
    }
  }

  bool calAct = (lastCal.active != 0) || (lastTlm.cal_active != 0);
  bool inv    = (lastCal.invert != 0);
  float bowOff = (float)lastCal.bow_offset_cdeg * 0.01f;
  float decl   = (float)lastCal.decl_cdeg * 0.01f;
  float sx     = (lastCal.scale_x_milli > 0) ? ((float)lastCal.scale_x_milli * 0.001f) : 1.0f;
  float sy     = (lastCal.scale_y_milli > 0) ? ((float)lastCal.scale_y_milli * 0.001f) : 1.0f;
  float hdg    = gotCal ? ((float)lastCal.heading_cdeg * 0.01f) : ((float)lastTlm.heading_cdeg * 0.01f);
  const char *card = headingCardinal(hdg);

  char buf[640];
  snprintf(buf, sizeof(buf),
           "{\"ok\":true,\"status\":\"ok\",\"active\":%s,\"samples\":%u,\"invert\":%s,"
           "\"heading_offset\":%.2f,\"declination\":%.2f,"
           "\"heading_deg\":%.2f,\"heading_cardinal\":\"%s\","
           "\"new_heading_deg\":%.2f,\"new_heading_cardinal\":\"%s\","
           "\"calibration\":{\"offset_x\":%d,\"offset_y\":%d,\"scale_x\":%.3f,\"scale_y\":%.3f,"
           "\"declination\":%.2f,\"heading_offset\":%.2f,\"invert\":%s}}",
           calAct ? "true" : "false",
           (unsigned)lastCal.samples,
           inv ? "true" : "false",
           bowOff, decl,
           hdg, card,
           hdg, card,
           (int)lastCal.off_x, (int)lastCal.off_y, sx, sy,
           decl, bowOff, inv ? "true" : "false");
  sendHttpJson(buf);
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
  double lat = safeFinite(httpServer.hasArg("lat") ? httpServer.arg("lat").toDouble() : 0.0);
  double lon = safeFinite(httpServer.hasArg("lon") ? httpServer.arg("lon").toDouble() : 0.0);
  float  rad = (float)safeFinite(httpServer.hasArg("radius") ? httpServer.arg("radius").toDouble() : 12.0, 12.0);
  uint16_t rM = (uint16_t)constrain((long)lround(rad > 0.0f ? rad : 12.0f), 2L, 500L);
  enqueueModeCmd(MODE_CMD_ORBIT, lat, lon, rM, 0, false);
  sendHttpJson("{\"ok\":true}");
}

// ── PC Control Center Compatibility Handlers ──────────────────────────────────
void handlePcGpsCompass() {
  uint32_t now = millis();
  bool linkOk    = boatRxEver && ((now - lastBoatRxMs) < LINK_TIMEOUT_MS);
  bool fix       = (lastTlm.flags & TLM_FLAG_GPS_FIX) != 0;
  bool compassOk = (lastTlm.flags & TLM_FLAG_COMPASS_OK) != 0;
  bool calAct    = (lastCal.active != 0) || (lastTlm.cal_active != 0);

  double lat  = (double)lastTlm.lat_e7 * 1e-7;
  double lon  = (double)lastTlm.lon_e7 * 1e-7;
  float  spd  = (float)lastTlm.speed_cms * 0.036f;
  float  hdg  = (float)lastTlm.heading_cdeg * 0.01f;
  float  magH = (float)lastTlm.mag_hdg_cdeg * 0.01f;
  float  crs  = (float)lastTlm.course_cdeg * 0.01f;
  float  hdop = (float)lastTlm.hdop_c * 0.01f;
  uint32_t ageMs = boatRxEver ? (now - lastBoatRxMs) : 0UL;
  const char *hdgSrc = compassOk ? "qmc5883l" : ((fix && spd > 0.5f) ? "gps_course" : "none");

  char buf[512];
  snprintf(buf, sizeof(buf),
           "{\"ok\":true,\"device\":\"SWAMN_Remote_ESP32\",\"link_ok\":%s,"
           "\"fix\":%s,\"lat\":%.7f,\"lon\":%.7f,\"sats\":%u,\"hdop\":%.2f,\"speed_kmph\":%.2f,"
           "\"heading_deg\":%.2f,\"heading_cardinal\":\"%s\",\"fused_heading_deg\":%.2f,"
           "\"mag_heading_deg\":%.2f,\"course_deg\":%.2f,"
           "\"compass_ok\":%s,\"calibrating\":%s,\"age_ms\":%lu,\"heading_source\":\"%s\"}",
           linkOk ? "true" : "false",
           fix ? "true" : "false",
           lat, lon, (unsigned)lastTlm.sats, hdop, spd,
           hdg, headingCardinal(hdg), hdg, magH, crs,
           compassOk ? "true" : "false",
           calAct ? "true" : "false",
           (unsigned long)ageMs, hdgSrc);
  sendHttpJson(buf);
}

void handlePcDrive() {
  double l = 0.0, r = 0.0, sidD = 0.0, seqD = 0.0;
  bool estop = false;
  httpGetNum("left", l);
  httpGetNum("right", r);
  httpGetNum("sid", sidD);
  httpGetNum("seq", seqD);
  httpGetBool("estop", estop);
  int li = constrain((int)lround(l), -100, 100);
  int ri = constrain((int)lround(r), -100, 100);
  dispatchDrive(li, ri, estop, (uint32_t)sidD, (uint32_t)seqD);
  char buf[96];
  snprintf(buf, sizeof(buf), "{\"ok\":true,\"left\":%d,\"right\":%d}", li, ri);
  sendHttpJson(buf);
}

void handlePcStop() {
  bool estop = false;
  httpGetBool("estop", estop);
  if (estop) {
    sendStopEstop();
    sendHttpJson("{\"ok\":true,\"estop\":true}");
    return;
  }
  lastCommandMs   = millis();
  lastDriveActive = false;
  DrivePayload d = {0, 0, 0};
  sendPacketImmediate(PKT_DRIVE, &d, sizeof(d));
  sendHttpJson("{\"ok\":true,\"estop\":false}");
}

void handlePcEstop() {
  sendStopEstop();
  sendHttpJson("{\"ok\":true,\"estop\":true,\"estop_latched\":true}");
}

void handlePcEstopClear() {
  estopLatched    = false;
  lastCommandMs   = millis();
  lastDriveActive = false;
  DrivePayload d = {0, 0, 0};
  sendPacketImmediate(PKT_DRIVE, &d, sizeof(d));
  sendHttpJson("{\"ok\":true,\"estop\":false,\"estop_latched\":false}");
}

void handlePcHomeSet() {
  double lat = 0.0, lon = 0.0;
  httpGetNum("lat", lat);
  httpGetNum("lon", lon);
  bool hasLL = (fabs(lat) > 0.0001 || fabs(lon) > 0.0001);
  enqueueModeCmd(hasLL ? MODE_CMD_SETHOME_LL : MODE_CMD_SETHOME_CUR, lat, lon, 0, 0, false);

  double outLat = hasLL ? lat : ((lastTlm.flags & TLM_FLAG_GPS_FIX) ? (double)lastTlm.lat_e7 * 1e-7 : 0.0);
  double outLon = hasLL ? lon : ((lastTlm.flags & TLM_FLAG_GPS_FIX) ? (double)lastTlm.lon_e7 * 1e-7 : 0.0);
  if (hasLL || (lastTlm.flags & TLM_FLAG_GPS_FIX)) {
    char buf[160];
    snprintf(buf, sizeof(buf), "{\"ok\":true,\"set\":true,\"lat\":%.7f,\"lon\":%.7f}", outLat, outLon);
    sendHttpJson(buf);
  } else {
    sendHttpJson("{\"ok\":true,\"set\":false,\"lat\":null,\"lon\":null}");
  }
}

void handlePcHomeGet() {
  bool homeSet = ((lastTlm.flags & TLM_FLAG_HOME_SET) != 0) || (lastHome.home_set != 0);
  if (homeSet) {
    double hLat = (double)lastHome.home_lat_e7 * 1e-7;
    double hLon = (double)lastHome.home_lon_e7 * 1e-7;
    char buf[160];
    snprintf(buf, sizeof(buf), "{\"ok\":true,\"set\":true,\"home_set\":true,\"lat\":%.7f,\"lon\":%.7f}", hLat, hLon);
    sendHttpJson(buf);
  } else {
    sendHttpJson("{\"ok\":true,\"set\":false,\"home_set\":false,\"lat\":null,\"lon\":null}");
  }
}

void handlePcLoiter() {
  double lat = 0.0, lon = 0.0, rad = 2.0;
  httpGetNum("lat", lat);
  httpGetNum("lon", lon);
  httpGetNum("radius", rad);
  uint16_t rM = (uint16_t)constrain((long)lround(rad > 0.0 ? rad : 2.0), 1L, 500L);
  enqueueModeCmd(MODE_CMD_LOITER, lat, lon, rM, 0, false);
  char buf[128];
  snprintf(buf, sizeof(buf), "{\"ok\":true,\"loiter_active\":true,\"radius\":%u}", (unsigned)rM);
  sendHttpJson(buf);
}

void handlePcLoiterCancel() {
  enqueueModeCmd(MODE_CMD_MANUAL, 0.0, 0.0, 0, 0, false);
  sendHttpJson("{\"ok\":true,\"loiter_active\":false}");
}

void handlePcWaypointsGet() {
  char buf[1536];
  int pos = snprintf(buf, sizeof(buf), "{\"ok\":true,\"count\":%u,\"points\":[", (unsigned)cachedWpCount);
  if (pos < 0) pos = 0;
  for (uint8_t i = 0; i < cachedWpCount && (size_t)pos + 64 < sizeof(buf); i++) {
    int w = snprintf(buf + pos, sizeof(buf) - (size_t)pos,
                     "%s{\"lat\":%.7f,\"lon\":%.7f}",
                     (i > 0) ? "," : "", cachedWps[i].lat, cachedWps[i].lon);
    if (w > 0) pos += w;
  }
  snprintf(buf + pos, sizeof(buf) - (size_t)pos, "]}");
  sendHttpJson(buf);
}

void handlePcWaypointsPost() {
  if (!httpServer.hasArg("plain")) {
    sendHttpJson("{\"ok\":false,\"error\":\"missing json body\"}", 400);
    return;
  }
  double lats[MAX_WAYPOINTS];
  double lons[MAX_WAYPOINTS];
  uint8_t count = 0;
  if (!parseWaypointArray(httpServer.arg("plain").c_str(), lats, lons, MAX_WAYPOINTS, count)) {
    sendHttpJson("{\"ok\":false,\"error\":\"invalid waypoints payload\"}", 400);
    return;
  }
  abortQueuedMission(true);
  queueWaypointClear();
  if (count > 0) {
    queueWaypointSet(lats, lons, count);
  }
  char buf[96];
  snprintf(buf, sizeof(buf), "{\"ok\":true,\"count\":%u,\"waypoints\":%u}", (unsigned)count, (unsigned)count);
  sendHttpJson(buf);
}

void handlePcWaypointsClear() {
  queueWaypointClear();
  sendHttpJson("{\"ok\":true,\"count\":0}");
}

void handlePcPatrol() {
  uint8_t count = cachedWpCount;
  if (httpServer.hasArg("plain")) {
    double lats[MAX_WAYPOINTS];
    double lons[MAX_WAYPOINTS];
    uint8_t parsedCount = 0;
    if (parseWaypointArray(httpServer.arg("plain").c_str(), lats, lons, MAX_WAYPOINTS, parsedCount) && parsedCount > 0) {
      abortQueuedMission(true);
      queueWaypointClear();
      queueWaypointSet(lats, lons, parsedCount);
      count = parsedCount;
    }
  }
  bool loop   = false;
  bool rthEnd = true;
  httpGetBool("loop", loop);
  if (!httpGetBool("rth_after", rthEnd)) {
    httpGetBool("rth_end", rthEnd);
  }
  uint16_t flagsParam = (uint16_t)(0x04 | 0x08 | (rthEnd ? 0x01 : 0x00) | (loop ? 0x02 : 0x00));
  enqueueModeCmd(MODE_CMD_MISSION, 0.0, 0.0, flagsParam, 0, false);

  char buf[160];
  snprintf(buf, sizeof(buf),
           "{\"ok\":true,\"status\":\"ok\",\"waypoints\":%u,\"loop\":%s,\"rth_after\":%s}",
           (unsigned)count, loop ? "true" : "false", rthEnd ? "true" : "false");
  sendHttpJson(buf);
}

void handlePcPatrolCancel() {
  enqueueModeCmd(MODE_CMD_MANUAL, 0.0, 0.0, 0, 0, false);
  sendHttpJson("{\"ok\":true,\"patrol_active\":false}");
}

void handlePcPatrolStatus() {
  bool patrolAct = (lastTlm.flags & TLM_FLAG_MISSION_ACT) != 0;
  uint8_t total  = lastTlm.wp_total;
  uint8_t idx    = lastTlm.wp_idx;
  int pct        = (total > 0) ? (int)((idx * 100U) / total) : 0;
  char buf[160];
  snprintf(buf, sizeof(buf),
           "{\"ok\":true,\"patrol_active\":%s,\"waypoint_index\":%u,\"total_waypoints\":%u,\"percent_done\":%d}",
           patrolAct ? "true" : "false", (unsigned)idx, (unsigned)total, pct);
  sendHttpJson(buf);
}

void handlePcFenceSet() {
  double lat = 0.0, lon = 0.0, rad = 60.0;
  httpGetNum("lat", lat);
  httpGetNum("lon", lon);
  httpGetNum("radius", rad);
  uint16_t rM = (uint16_t)constrain((long)lround(rad > 0.0 ? rad : 60.0), 5L, 5000L);
  enqueueModeCmd(MODE_CMD_FENCE_SET, lat, lon, rM, 0, false);
  char buf[160];
  snprintf(buf, sizeof(buf),
           "{\"ok\":true,\"active\":true,\"center_lat\":%.7f,\"center_lon\":%.7f,\"radius_m\":%u}",
           lat, lon, (unsigned)rM);
  sendHttpJson(buf);
}

void handlePcFenceStatus() {
  bool fenceAct    = ((lastTlm.flags & TLM_FLAG_FENCE_ACTIVE) != 0) || (lastHome.fence_active != 0);
  bool fenceBreach = ((lastTlm.flags & TLM_FLAG_FENCE_BREACH) != 0) || (lastHome.fence_breach != 0);
  char buf[160];
  snprintf(buf, sizeof(buf),
           "{\"ok\":true,\"active\":%s,\"inside\":%s,\"breach\":%s,\"distance_m\":%u,\"radius_m\":%u}",
           fenceAct ? "true" : "false",
           fenceBreach ? "false" : "true",
           fenceBreach ? "true" : "false",
           (unsigned)lastHome.fence_dist_m,
           (unsigned)lastHome.fence_radius_m);
  sendHttpJson(buf);
}

void handlePcFenceOff() {
  enqueueModeCmd(MODE_CMD_FENCE_OFF, 0.0, 0.0, 0, 0, false);
  sendHttpJson("{\"ok\":true,\"active\":false}");
}

void handlePcHeadingHold() {
  bool cancel = false, off = false;
  httpGetBool("cancel", cancel);
  httpGetBool("off", off);
  if (cancel || off) {
    enqueueModeCmd(MODE_CMD_MANUAL, 0.0, 0.0, 0, 0, false);
    sendHttpJson("{\"ok\":true,\"stopped\":true}");
    return;
  }
  double deg = -1.0, spdD = 35.0;
  httpGetNum("deg", deg);
  httpGetNum("speed", spdD);
  int spd = constrain((int)lround(spdD), 0, 100);
  int32_t rawLat = -1;
  if (deg >= 0.0) {
    double norm = fmod(fmod(deg, 360.0) + 360.0, 360.0);
    rawLat = (int32_t)lround(norm * 100.0);
  }
  enqueueModeCmd(MODE_CMD_HEADING_HOLD, 0.0, 0.0, (uint16_t)spd, rawLat, true);
  char buf[128];
  snprintf(buf, sizeof(buf), "{\"ok\":true,\"deg\":%.1f,\"speed\":%d}", deg, spd);
  sendHttpJson(buf);
}

void handlePcCruise() {
  bool cancel = false, off = false;
  httpGetBool("cancel", cancel);
  httpGetBool("off", off);
  if (cancel || off) {
    enqueueModeCmd(MODE_CMD_MANUAL, 0.0, 0.0, 0, 0, false);
    sendHttpJson("{\"ok\":true,\"stopped\":true}");
    return;
  }
  double spdD = 45.0;
  httpGetNum("speed", spdD);
  int spd = constrain((int)lround(spdD), 10, 100);
  enqueueModeCmd(MODE_CMD_CRUISE_FWD, 0.0, 0.0, (uint16_t)spd, 0, false);
  char buf[96];
  snprintf(buf, sizeof(buf), "{\"ok\":true,\"speed\":%d}", spd);
  sendHttpJson(buf);
}

void handlePcOrbit() {
  bool cancel = false, off = false;
  httpGetBool("cancel", cancel);
  httpGetBool("off", off);
  if (cancel || off) {
    enqueueModeCmd(MODE_CMD_MANUAL, 0.0, 0.0, 0, 0, false);
    sendHttpJson("{\"ok\":true,\"stopped\":true}");
    return;
  }
  double lat = 0.0, lon = 0.0, rad = 12.0;
  bool cw = true;
  httpGetNum("lat", lat);
  httpGetNum("lon", lon);
  httpGetNum("radius", rad);
  httpGetBool("cw", cw);
  uint16_t rM = (uint16_t)constrain((long)lround(rad > 0.0 ? rad : 12.0), 2L, 500L);
  enqueueModeCmd(MODE_CMD_ORBIT, lat, lon, rM, 0, false);
  char buf[160];
  snprintf(buf, sizeof(buf), "{\"ok\":true,\"lat\":%.7f,\"lon\":%.7f,\"radius\":%u,\"cw\":%s}",
           lat, lon, (unsigned)rM, cw ? "true" : "false");
  sendHttpJson(buf);
}

void handlePcTrim() {
  double val = 0.0, lTrim = 0.0, rTrim = 0.0;
  bool hasVal  = httpGetNum("val", val) || httpGetNum("trim", val);
  bool hasL    = httpGetNum("l", lTrim);
  bool hasR    = httpGetNum("r", rTrim);

  int tr = (int)stagedFs.motor_trim;
  if (hasVal) {
    tr = constrain((int)lround(val), -20, 20);
  } else if (hasL || hasR) {
    tr = constrain((int)lround(rTrim - lTrim), -20, 20);
  } else {
    char buf[64];
    snprintf(buf, sizeof(buf), "{\"ok\":true,\"trim\":%d}", tr);
    sendHttpJson(buf);
    return;
  }
  stagedFs.motor_trim = (int8_t)tr;
  enqueueModeCmd(MODE_CMD_TRIM_SET, 0.0, 0.0, (uint16_t)(tr + 100), 0, false);
  char buf[64];
  snprintf(buf, sizeof(buf), "{\"ok\":true,\"trim\":%d}", tr);
  sendHttpJson(buf);
}

void handleApiLink() {
  String mode = "";
  if (httpServer.hasArg("mode")) mode = httpServer.arg("mode");
  else if (httpServer.hasArg("link")) mode = httpServer.arg("link");
  mode.trim();
  mode.toLowerCase();

  bool localOnly = false;
  if (httpServer.hasArg("local_only")) {
    String lo = httpServer.arg("local_only");
    lo.trim();
    localOnly = (lo == "1" || lo == "true" || lo == "yes");
  } else if (httpServer.hasArg("plain")) {
    char mBuf[16] = {0};
    if (mode.length() == 0 && jsonGetStr(httpServer.arg("plain").c_str(), "mode", mBuf, sizeof(mBuf))) {
      mode = String(mBuf);
      mode.trim();
      mode.toLowerCase();
    }
    jsonGetBoolInt(httpServer.arg("plain").c_str(), "local_only", localOnly);
  }

  if (mode.length() == 0) {
    char buf[128];
    snprintf(buf, sizeof(buf), "{\"ok\":true,\"link\":\"%s\",\"pending\":%s}",
             (activeLink == SWAMN_LINK_LORA) ? "LORA" : "ESP-NOW",
             (pendingLinkTarget != 0) ? "true" : "false");
    sendHttpJson(buf);
    return;
  }

  uint8_t target = 0;
  if (mode == "lora") target = SWAMN_LINK_LORA;
  else if (mode == "espnow" || mode == "esp-now") target = SWAMN_LINK_ESPNOW;
  if (target == 0) {
    sendHttpJson("{\"ok\":false,\"error\":\"invalid mode (use lora or espnow)\"}", 400);
    return;
  }

  const char *res = requestLinkSwitch(target, localOnly);
  char buf[192];
  snprintf(buf, sizeof(buf),
           "{\"ok\":true,\"status\":\"%s\",\"link\":\"%s\",\"target\":\"%s\",\"local_only\":%s}",
           res,
           (activeLink == SWAMN_LINK_LORA) ? "LORA" : "ESP-NOW",
           (target == SWAMN_LINK_LORA) ? "LORA" : "ESP-NOW",
           localOnly ? "true" : "false");
  sendHttpJson(buf);
}

void handleApiWifi() {
  String ssid = "";
  String pass = "";
  bool hasSsid = false;
  bool hasPass = false;
  bool doClear = false;

  if (httpServer.hasArg("ssid")) { ssid = httpServer.arg("ssid"); hasSsid = true; }
  if (httpServer.hasArg("pass")) { pass = httpServer.arg("pass"); hasPass = true; }
  if (httpServer.hasArg("clear")) {
    String c = httpServer.arg("clear");
    c.trim();
    doClear = (c == "1" || c == "true" || c == "yes");
  }
  if (httpServer.hasArg("plain")) {
    const char *pl = httpServer.arg("plain").c_str();
    char sBuf[64] = {0}, pBuf[64] = {0};
    if (!hasSsid && jsonGetStr(pl, "ssid", sBuf, sizeof(sBuf))) { ssid = String(sBuf); hasSsid = true; }
    if (!hasPass && jsonGetStr(pl, "pass", pBuf, sizeof(pBuf))) { pass = String(pBuf); hasPass = true; }
    bool cBool = false;
    if (!doClear && jsonGetBoolInt(pl, "clear", cBool)) doClear = cBool;
  }

  if (doClear) {
    staSsid = "";
    staPass = "";
    saveStaConfig("", "");
    WiFi.disconnect(false, true);
    staPrevConnected = false;
    broadcastTelemetry();
    Serial.println("[STA] Cleared Wi-Fi credentials & disconnected.");
  } else if (hasSsid) {
    ssid.trim();
    if (ssid.length() == 0) {
      sendHttpJson("{\"ok\":false,\"error\":\"empty ssid\"}", 400);
      return;
    }
    staSsid = ssid;
    staPass = pass;
    saveStaConfig(staSsid, staPass);
    WiFi.disconnect(false);
    WiFi.begin(staSsid.c_str(), staPass.c_str());
    staPrevConnected = false;
    broadcastTelemetry();
    Serial.printf("[STA] Saving & connecting to \"%s\"...\n", staSsid.c_str());
  }

  bool staConn = (WiFi.status() == WL_CONNECTED);
  String staIpStr = staConn ? WiFi.localIP().toString() : "";
  char safeStaSsid[64];
  sanitizeJsonStr(staSsid, safeStaSsid, sizeof(safeStaSsid));
  char buf[256];
  snprintf(buf, sizeof(buf),
           "{\"ok\":true,\"sta_connected\":%s,\"sta_ssid\":\"%s\",\"sta_ip\":\"%s\",\"mdns\":\"swamn.local\"}",
           staConn ? "true" : "false", safeStaSsid, staIpStr.c_str());
  sendHttpJson(buf);
}

void handleApiLoraTest() {
  SwamnE220Diag d = swamnTestE220Module(LORA_RX_PIN, LORA_TX_PIN, LORA_AUX_PIN, LORA_M0_PIN, LORA_M1_PIN, LORA_UART_BAUD);
  if (activeLink != SWAMN_LINK_LORA) {
    Serial2.end();
  }
  bool linkOk = boatRxEver && ((millis() - lastBoatRxMs) < LINK_TIMEOUT_MS);
  char buf[320];
  snprintf(buf, sizeof(buf),
           "{\"ok\":%s,\"aux_ok\":%s,\"uart_ok\":%s,\"raw_bytes\":%u,"
           "\"addh\":%u,\"addl\":%u,"
           "\"channel\":%u,\"freq_mhz\":%.3f,\"reg0\":%u,\"reg1\":%u,\"reg2\":%u,\"reg3\":%u,\"link_ok\":%s}",
           (d.auxHigh && d.uartOk) ? "true" : "false",
           d.auxHigh ? "true" : "false",
           d.uartOk ? "true" : "false",
           (unsigned)d.rawBytes,
           (unsigned)d.addh, (unsigned)d.addl,
           (unsigned)d.reg2,
           850.125f + (float)d.reg2,
           (unsigned)d.reg0, (unsigned)d.reg1, (unsigned)d.reg2, (unsigned)d.reg3,
           linkOk ? "true" : "false");
  sendHttpJson(buf);
}

void handleApiDebug() {
  uint32_t now = millis();
  uint32_t rxAgo = boatRxEver ? (now - lastBoatRxMs) : 0UL;
  bool fix = (lastTlm.flags & TLM_FLAG_GPS_FIX) != 0;
  bool compassOk = (lastTlm.flags & TLM_FLAG_COMPASS_OK) != 0;
  bool missionAct = (lastTlm.flags & TLM_FLAG_MISSION_ACT) != 0;
  char buf[768];
  snprintf(buf, sizeof(buf),
           "{\"ok\":true,\"link\":\"%s\",\"aux\":%d,\"rx_ago_ms\":%lu,"
           "\"tx_drive\":%lu,\"tx_hb\":%lu,\"tx_rel\":%lu,"
           "\"rx_tlm\":%lu,\"rx_fs\":%lu,\"rx_ack\":%lu,\"rx_bytes\":%lu,"
           "\"rx_frames\":%lu,\"rx_seq_drop\":%lu,"
           "\"last_rx_type\":%u,\"last_rx_len\":%u,\"last_rx_sess\":%u,\"last_rx_seq\":%u,"
           "\"last_drv_l\":%d,\"last_drv_r\":%d,"
           "\"boat_l\":%d,\"boat_r\":%d,\"sats\":%u,\"hdg\":%.1f,"
           "\"fix\":%s,\"compass_ok\":%s,\"mission_active\":%s,\"wp_idx\":%u,\"wp_total\":%u,"
           "\"mode\":\"%s\",\"fs_reason\":\"%s\","
           "\"idle_rem_s\":%u,\"link_rem_s\":%u,"
           "\"last_ack_type\":%u,\"last_ack_seq\":%u}",
           (activeLink == SWAMN_LINK_LORA) ? "LORA" : "ESP-NOW",
           digitalRead(LORA_AUX_PIN),
           (unsigned long)rxAgo,
           (unsigned long)dbgTxDrive, (unsigned long)dbgTxHb, (unsigned long)dbgTxRel,
           (unsigned long)dbgRxTlm, (unsigned long)dbgRxFs, (unsigned long)dbgRxAck, (unsigned long)dbgRxBytes,
           (unsigned long)dbgRxFrames, (unsigned long)dbgRxSeqDrop,
           (unsigned)dbgLastRxType, (unsigned)dbgLastRxLen, (unsigned)dbgLastRxSess, (unsigned)dbgLastRxSeq,
           (int)dbgLastDrvL, (int)dbgLastDrvR,
           (int)lastTlm.left_spd, (int)lastTlm.right_spd,
           (unsigned)lastTlm.sats, (float)lastTlm.heading_cdeg * 0.01f,
           fix ? "true" : "false",
           compassOk ? "true" : "false",
           missionAct ? "true" : "false",
           (unsigned)lastTlm.wp_idx, (unsigned)lastTlm.wp_total,
           currentModeStr(), fsReasonStr(lastFs.last_fs_reason),
           (unsigned)lastFs.idle_rem_s, (unsigned)lastFs.link_rem_s,
           (unsigned)dbgLastAckType, (unsigned)dbgLastAckSeq);
  sendHttpJson(buf);
}

void setupHttpAndWs() {
  httpServer.on("/",                       HTTP_GET,  handleRoot);
  httpServer.on("/ping",                   HTTP_GET,  handlePing);
  httpServer.on("/status",                 HTTP_GET,  handleStatus);

  // Native Shore Ground Station /api/* routes (kept 100% intact)
  httpServer.on("/api/gps",                HTTP_GET,  handleApiGps);
  httpServer.on("/api/drive",              HTTP_GET,  handleApiDrive);
  httpServer.on("/api/stop",               HTTP_GET,  handleApiStop);
  httpServer.on("/api/rth",                HTTP_GET,  handleApiRth);
  httpServer.on("/api/rth/cancel",         HTTP_GET,  handleApiRthCancel);
  httpServer.on("/api/home/set",           HTTP_GET,  handleApiHomeSet);
  httpServer.on("/api/loiter",             HTTP_GET,  handleApiLoiter);
  httpServer.on("/api/geofence/set",       HTTP_GET,  handleApiFenceSet);
  httpServer.on("/api/geofence/off",       HTTP_GET,  handleApiFenceOff);
  httpServer.on("/api/waypoints/clear",    HTTP_GET,  handleApiWpClear);
  httpServer.on("/api/waypoints/add",      HTTP_GET,  handleApiWpAdd);
  httpServer.on("/api/waypoints/start",    HTTP_GET,  handleApiWpStart);
  httpServer.on("/api/compass/calibrate",  HTTP_GET,  handleApiCompassCal);
  httpServer.on("/api/failsafe",           HTTP_GET,  handleApiFailsafe);
  httpServer.on("/api/failsafe/ping",      HTTP_GET,  handleApiFailsafePing);
  httpServer.on("/api/trim",               HTTP_GET,  handleApiTrim);
  httpServer.on("/api/hdg_hold",           HTTP_GET,  handleApiHdgHold);
  httpServer.on("/api/cruise",             HTTP_GET,  handleApiCruise);
  httpServer.on("/api/orbit",              HTTP_GET,  handleApiOrbit);
  httpServer.on("/api/link",               HTTP_GET,  handleApiLink);
  httpServer.on("/api/link",               HTTP_POST, handleApiLink);
  httpServer.on("/link",                   HTTP_GET,  handleApiLink);
  httpServer.on("/link",                   HTTP_POST, handleApiLink);
  httpServer.on("/api/lora/test",          HTTP_GET,  handleApiLoraTest);
  httpServer.on("/api/debug",              HTTP_GET,  handleApiDebug);
  httpServer.on("/api/wifi",               HTTP_GET,  handleApiWifi);
  httpServer.on("/api/wifi",               HTTP_POST, handleApiWifi);

  // PC Control Center & WebServer compatibility routes
  httpServer.on("/gps",                    HTTP_GET,  handlePcGpsCompass);
  httpServer.on("/gps/smooth",             HTTP_GET,  handlePcGpsCompass);
  httpServer.on("/compass",                HTTP_GET,  handlePcGpsCompass);
  httpServer.on("/compass/calibrate",      HTTP_GET,  handleApiCompassCal);
  httpServer.on("/compass/calibrate",      HTTP_POST, handleApiCompassCal);
  httpServer.on("/drive",                  HTTP_GET,  handlePcDrive);
  httpServer.on("/drive",                  HTTP_POST, handlePcDrive);
  httpServer.on("/stop",                   HTTP_GET,  handlePcStop);
  httpServer.on("/stop",                   HTTP_POST, handlePcStop);
  httpServer.on("/estop",                  HTTP_GET,  handlePcEstop);
  httpServer.on("/estop",                  HTTP_POST, handlePcEstop);
  httpServer.on("/estop/clear",            HTTP_GET,  handlePcEstopClear);
  httpServer.on("/estop/clear",            HTTP_POST, handlePcEstopClear);
  httpServer.on("/rth",                    HTTP_GET,  handleApiRth);
  httpServer.on("/rth",                    HTTP_POST, handleApiRth);
  httpServer.on("/rth/cancel",             HTTP_GET,  handleApiRthCancel);
  httpServer.on("/rth/cancel",             HTTP_POST, handleApiRthCancel);
  httpServer.on("/home/set",               HTTP_GET,  handlePcHomeSet);
  httpServer.on("/home/set",               HTTP_POST, handlePcHomeSet);
  httpServer.on("/home/get",               HTTP_GET,  handlePcHomeGet);
  httpServer.on("/loiter",                 HTTP_GET,  handlePcLoiter);
  httpServer.on("/loiter",                 HTTP_POST, handlePcLoiter);
  httpServer.on("/loiter/cancel",          HTTP_GET,  handlePcLoiterCancel);
  httpServer.on("/loiter/cancel",          HTTP_POST, handlePcLoiterCancel);
  httpServer.on("/waypoints",              HTTP_GET,  handlePcWaypointsGet);
  httpServer.on("/waypoints",              HTTP_POST, handlePcWaypointsPost);
  httpServer.on("/waypoints/clear",        HTTP_GET,  handlePcWaypointsClear);
  httpServer.on("/waypoints/clear",        HTTP_POST, handlePcWaypointsClear);
  httpServer.on("/patrol",                 HTTP_GET,  handlePcPatrol);
  httpServer.on("/patrol",                 HTTP_POST, handlePcPatrol);
  httpServer.on("/patrol/cancel",          HTTP_GET,  handlePcPatrolCancel);
  httpServer.on("/patrol/cancel",          HTTP_POST, handlePcPatrolCancel);
  httpServer.on("/patrol/status",          HTTP_GET,  handlePcPatrolStatus);
  httpServer.on("/geofence/set",           HTTP_GET,  handlePcFenceSet);
  httpServer.on("/geofence/set",           HTTP_POST, handlePcFenceSet);
  httpServer.on("/geofence/status",        HTTP_GET,  handlePcFenceStatus);
  httpServer.on("/geofence/off",           HTTP_GET,  handlePcFenceOff);
  httpServer.on("/geofence/off",           HTTP_POST, handlePcFenceOff);
  httpServer.on("/heading_hold",           HTTP_GET,  handlePcHeadingHold);
  httpServer.on("/heading_hold",           HTTP_POST, handlePcHeadingHold);
  httpServer.on("/cruise",                 HTTP_GET,  handlePcCruise);
  httpServer.on("/cruise",                 HTTP_POST, handlePcCruise);
  httpServer.on("/orbit",                  HTTP_GET,  handlePcOrbit);
  httpServer.on("/orbit",                  HTTP_POST, handlePcOrbit);
  httpServer.on("/trim",                   HTTP_GET,  handlePcTrim);
  httpServer.on("/trim",                   HTTP_POST, handlePcTrim);
  httpServer.on("/failsafe",               HTTP_GET,  handleApiFailsafe);
  httpServer.on("/failsafe",               HTTP_POST, handleApiFailsafe);
  httpServer.on("/failsafe/ping",          HTTP_GET,  handleApiFailsafePing);
  httpServer.on("/failsafe/ping",          HTTP_POST, handleApiFailsafePing);

  httpServer.onNotFound([]() {
    if (httpServer.method() == HTTP_OPTIONS) {
      sendHttpCorsHeaders();
      httpServer.send(204, "text/plain", "");
      return;
    }
    sendHttpJson("{\"ok\":false,\"error\":\"not found\"}", 404);
  });
  httpServer.begin();
  wsServer.begin(onWsMessage);
}

void updateRemoteErrorStates(uint32_t now);
void updateRemoteStatusLed(uint32_t now);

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

  WiFi.mode(WIFI_AP_STA);
  WiFi.softAPConfig(IPAddress(192, 168, 4, 1), IPAddress(192, 168, 4, 1), IPAddress(255, 255, 255, 0));
  wifiApOk = WiFi.softAP(AP_SSID, AP_PASSWORD, AP_CHANNEL, 0, AP_MAX_CONN);
  esp_wifi_set_max_tx_power(AP_TX_POWER_UNIT);

  Serial.printf("[AP] SSID=%s  IP=%s  Ch=%d\n",
                AP_SSID, WiFi.softAPIP().toString().c_str(), AP_CHANNEL);

  loadStaConfig();
  if (staSsid.length() > 0) {
    WiFi.begin(staSsid.c_str(), staPass.c_str());
    Serial.printf("[STA] Connecting to \"%s\"...\n", staSsid.c_str());
  }

  activeLink = loadActiveLink();
  initRadio();
  setupHttpAndWs();

  lastHeartbeatMs = millis();
  lastWsTickMs    = millis();
  updateRemoteErrorStates(millis());
  updateRemoteStatusLed(millis());
  Serial.println("[BOOT] Shore Ground Station ready at http://192.168.4.1 (WS :81)");
}

void updateRemoteErrorStates(uint32_t now) {
  bool linkOk = boatRxEver && ((uint32_t)(now - lastBoatRxMs) < LINK_TIMEOUT_MS);

  // Consume ISR overflow flag safely outside ISR context
  bool rxOv = false;
  portENTER_CRITICAL(&espNowMux);
  if (espNowOverflow) {
    rxOv = true;
    espNowOverflow = false;
  }
  portEXIT_CRITICAL(&espNowMux);
  if (rxOv) {
    errLed.triggerTransient(ERR_RADIO_BUF_OVERFLOW, now);
  }

  // Consume WebSocket server error flags
  if (wsServer.errConnDrop || wsServer.errHandshakeOrFrame || wsServer.errBroadcastLen) {
    wsServer.errConnDrop         = false;
    wsServer.errHandshakeOrFrame = false;
    wsServer.errBroadcastLen     = false;
    errLed.triggerTransient(ERR_WS_CONN_FAIL, now);
  }

  // Group 1: Safety & Failsafe (boat-mirrored faults gated on boatRxEver && linkOk)
  errLed.setPersistent(ERR_ESTOP_LATCHED, estopLatched);
  errLed.setPersistent(ERR_GEOFENCE_BREACH,
                       boatRxEver && linkOk &&
                       (((lastTlm.flags & TLM_FLAG_FENCE_BREACH) != 0) || (lastHome.fence_breach != 0)));
  errLed.setPersistent(ERR_LOW_BATTERY,
                       boatRxEver && linkOk && (lastFs.last_fs_reason == FS_REASON_LOW_VBAT));
  errLed.setPersistent(ERR_IDLE_FAILSAFE,
                       boatRxEver && linkOk && (lastFs.last_fs_reason == FS_REASON_IDLE_5MIN));

  // Group 2: Hardware & Init
  errLed.setPersistent(ERR_WIFI_AP_FAIL, !wifiApOk);
  errLed.setPersistent(ERR_COMPASS_FAIL,
                       boatRxEver && linkOk && ((lastTlm.flags & TLM_FLAG_COMPASS_OK) == 0));
  wl_status_t staSt = WiFi.status();
  errLed.setPersistent(ERR_WIFI_STA_FAIL,
                       (staSsid.length() > 0) &&
                       (staSt == WL_CONNECT_FAILED || staSt == WL_NO_SSID_AVAIL));
  errLed.setPersistent(ERR_LORA_HW_FAIL,
                       (activeLink == SWAMN_LINK_LORA) && !swamnE220HwOk());
  errLed.setPersistent(ERR_ESPNOW_INIT,
                       (activeLink == SWAMN_LINK_ESPNOW) && !espNowRadioReady);

  // Group 3: Radio & Link
  errLed.setPersistent(ERR_LINK_LOST, boatRxEver && !linkOk);

  // Group 4: Navigation & GNSS
  errLed.setPersistent(ERR_GPS_FIX_LOST,
                       boatRxEver && linkOk && (lastFs.last_fs_reason == FS_REASON_GPS_LOSS));
}

void updateRemoteStatusLed(uint32_t now) {
  static bool prevOverride = false;
  SwamnLedOutput errOut = errLed.update(now);
  if (errOut.overrideActive) {
    swamnApplyMonoErrorLed(STATUS_LED_PIN, true, errOut.monoOn);
    prevOverride = true;
    return;
  }
  bool forceRefresh = false;
  if (prevOverride) {
    prevOverride = false;
    forceRefresh = true;
  }

  // Normal Status LED: fast blink when boat link active, slow blink when waiting
  bool linkOk = boatRxEver && ((uint32_t)(now - lastBoatRxMs) < LINK_TIMEOUT_MS);
  uint32_t blinkMs = linkOk ? 250 : 800;
  if (forceRefresh || (now - lastLedMs >= blinkMs)) {
    lastLedMs = now;
    ledState = forceRefresh ? true : !ledState;
    digitalWrite(STATUS_LED_PIN, ledState ? HIGH : LOW);
  }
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

  bool staNow = (WiFi.status() == WL_CONNECTED);
  if (staNow && !staPrevConnected) {
    staPrevConnected = true;
    if (!mdnsStarted) {
      mdnsStarted = MDNS.begin("swamn");
    }
    Serial.printf("[STA] Connected! Open http://%s or http://swamn.local\n",
                  WiFi.localIP().toString().c_str());
    broadcastTelemetry();
  } else if (!staNow && staPrevConnected) {
    staPrevConnected = false;
    broadcastTelemetry();
  }

  if (needInitialSync && !relInFlight && relHead == relTail) {
    needInitialSync = false;
    lastInitialSyncMs = now;
    enqueueModeCmd(MODE_CMD_REQ_INFO, 0.0, 0.0, 0, 0, false);
  }

  serviceReliableQueue();

  if (pendingZeroDrive) {
    if (!relInFlight && relHead == relTail && loraQuietForTx(now, 30UL, 60UL)) {
      DrivePayload d = {0, 0, 0};
      if (sendPacketImmediate(PKT_DRIVE, &d, sizeof(d))) {
        lastDriveActive        = false;
        pendingZeroDrive       = false;
        pendingZeroConfirmLeft = 2;
        zeroConfirmAtMs        = millis() + 120UL;
        lastDriveSentMs        = millis();
      }
    }
  } else if (pendingZeroConfirmLeft > 0 && (int32_t)(now - zeroConfirmAtMs) >= 0) {
    if (lastDriveActive || relInFlight || relHead != relTail) {
      // Do not advance remoteTxSeq with redundant zero-confirm during an active reliable upload
      pendingZeroConfirmLeft = 0;
    } else if (loraQuietForTx(now, 30UL, 60UL)) {
      DrivePayload d = {0, 0, 0};
      if (sendPacketImmediate(PKT_DRIVE, &d, sizeof(d))) {
        pendingZeroConfirmLeft--;
        zeroConfirmAtMs = millis() + 120UL;
        lastDriveSentMs = millis();
      }
    }
  }

  if (pendingLinkTarget != 0 && ((!relInFlight && relHead == relTail) || (now - pendingLinkStartMs) > 3000UL)) {
    if ((now - pendingLinkStartMs) > 3000UL) {
      errLed.triggerTransient(ERR_REL_CMD_TIMEOUT, now);
      if (relInFlight && relCur.type == PKT_LINK_CFG) {
        relInFlight = false;
      }
    }
    pendingLinkTarget = 0;
    broadcastTelemetry();
  }

  // 3. Periodic heartbeat keeps Boat's link-lost watchdog alive without colliding on half-duplex LoRa
  uint32_t hbInterval = (activeLink == SWAMN_LINK_LORA) ? 1500UL : HEARTBEAT_INTERVAL_MS;
  bool     loraQuiet  = (activeLink != SWAMN_LINK_LORA) ||
                        (loraQuietForTx(now, 60UL, 90UL) &&
                         (now - lastDriveSentMs >= 160UL));
  if (loraQuiet && !relInFlight && relHead == relTail && (now - lastHeartbeatMs >= hbInterval)) {
    lastHeartbeatMs = now;
    HeartbeatPayload hb = {0};
    sendPacketImmediate(PKT_HEARTBEAT, &hb, sizeof(hb));
  }

  // 4. Push periodic WS status update so link_ok=false reflects promptly if boat disconnects
  if (now - lastWsTickMs >= 1000) {
    lastWsTickMs = now;
    broadcastTelemetry();
  }

  // 5. Update Error LED Scheduler & Status LED (with immediate restore on error clear)
  updateRemoteErrorStates(now);
  updateRemoteStatusLed(now);
}
