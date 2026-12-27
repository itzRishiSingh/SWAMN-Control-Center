/*
  SWAMN_Boat_ESP32.ino — Full Boat Controller on Single ESP32 DevKit V1
  =====================================================================
  Replaces Raspberry Pi 5 completely onboard the vessel:
    - M100 PRO GNSS (Serial1 @ 115200, UBX-NAV-PVT + NMEA + NVS A-GPS)
    - QMC5883L Compass (I2C 0x0D, 360 cal + CW/CCW invert + bow offset in NVS)
    - Dual BTS7960 Tank Drive (20 kHz PWM + 50 Hz Slew Limiter + Watchdog)
    - Autonomous PID Modes (RTH, Loiter/Anchor, 32-Waypoint Mission, Geofence)
    - Battery Voltage Monitor (ADC1_CH0 / GPIO 36)
    - Framed Radio Link (EBYTE E220-900T22D LoRa Serial2 OR ESP-NOW bench link)
*/

#include <Arduino.h>
#include "SWAMN_Config.h"
#include "SWAMN_Protocol.h"
#include "SWAMN_E220.h"
#include "SWAMN_GNSS_Compass.h"
#include "SWAMN_Actuators_Nav.h"

#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>
#include <Preferences.h>

SwamnSensors     sensors;
SwamnBoatControl boat;
SwamnFrameParser rxParser;

uint8_t activeLink      = SWAMN_ACTIVE_LINK;
bool    loraRadioReady  = false;
bool    espNowRadioReady = false;

// Link & sequence tracking
uint8_t  lastRemoteSess = 0;
uint16_t lastRemoteSeq  = 0;
bool     hasRemoteSeq   = false;
uint8_t  boatSessionId  = 0;
uint16_t boatTxSeq      = 1;

uint32_t lastRxAnyMs     = 0;
uint32_t lastTelemetryMs = 0;
uint32_t lastAnyTxMs     = 0;
uint32_t lastCalSendMs   = 0;
uint32_t lastFsInfoMs    = 0;
uint32_t lastLedMs       = 0;
uint32_t wpUploadQuietUntilMs = 0;
bool     ledState        = false;

// Track last ACK for duplicate retries
bool       hasLastAck    = false;
AckPayload lastAckCache  = {0};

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

// ── Radio Transport & NVS Persistence Helpers ────────────────────────────────
uint8_t loadActiveLink() {
  Preferences p;
  if (!p.begin("swamn_radio", true)) return SWAMN_ACTIVE_LINK;
  uint8_t v = p.getUChar("link", SWAMN_ACTIVE_LINK);
  p.end();
  return (v == SWAMN_LINK_LORA || v == SWAMN_LINK_ESPNOW) ? v : SWAMN_ACTIVE_LINK;
}

void saveActiveLink(uint8_t link) {
  Preferences p;
  if (!p.begin("swamn_radio", false)) return;
  p.putUChar("link", link);
  p.end();
}

void initRadio() {
  if (activeLink == SWAMN_LINK_LORA) {
    swamnTestE220Module(LORA_RX_PIN, LORA_TX_PIN, LORA_AUX_PIN, LORA_M0_PIN, LORA_M1_PIN, LORA_UART_BAUD);
    swamnInitE220Module(LORA_RX_PIN, LORA_TX_PIN, LORA_AUX_PIN, LORA_M0_PIN, LORA_M1_PIN,
                        LORA_UART_BAUD, E220_AUTO_CONFIG != 0, E220_CHANNEL,
                        E220_AIR_RATE_BITS, E220_POWER_BITS);
    loraRadioReady = true;
  } else {
    WiFi.mode(WIFI_STA);
    WiFi.disconnect();
    esp_wifi_set_channel(ESPNOW_CHANNEL, WIFI_SECOND_CHAN_NONE);
    if (esp_now_init() == ESP_OK) {
      esp_now_peer_info_t peer = {};
      memcpy(peer.peer_addr, BROADCAST_MAC, 6);
      peer.channel = ESPNOW_CHANNEL;
      peer.encrypt = false;
      esp_now_add_peer(&peer);
      esp_now_register_recv_cb(onEspNowRecv);
      espNowRadioReady = true;
      Serial.printf("[RADIO] ESP-NOW link ready (Channel %d).\n", ESPNOW_CHANNEL);
    } else {
      Serial.println("[RADIO] ERROR: esp_now_init() failed!");
    }
  }
}

void switchRadioLink(uint8_t newLink, bool persist) {
  if (newLink != SWAMN_LINK_LORA && newLink != SWAMN_LINK_ESPNOW) return;
  if (newLink == activeLink && (loraRadioReady || espNowRadioReady)) {
    if (persist) saveActiveLink(newLink);
    return;
  }

  if (espNowRadioReady) {
    esp_now_unregister_recv_cb();
    esp_now_deinit();
    WiFi.mode(WIFI_OFF);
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
  hasRemoteSeq = false;
  hasLastAck   = false;
  if (persist) saveActiveLink(newLink);

  Serial.printf("[RADIO] Switching active link -> %s\n",
                (activeLink == SWAMN_LINK_LORA) ? "LORA" : "ESP-NOW");
  initRadio();
  lastRxAnyMs = millis();
}

bool radioSendRaw(const uint8_t *buf, size_t len) {
  if (activeLink == SWAMN_LINK_LORA) {
    return swamnLoraSendRaw(LORA_AUX_PIN, buf, len);
  }
  return esp_now_send(BROADCAST_MAC, buf, len) == ESP_OK;
}

void sendPacket(uint8_t type, const void *payload, uint8_t len) {
  uint8_t frame[SWAMN_MAX_FRAME];
  size_t flen = swamnBuildFrame(frame, sizeof(frame), type, boatSessionId, boatTxSeq++, payload, len);
  if (flen > 0 && radioSendRaw(frame, flen)) {
    lastAnyTxMs = millis();
  }
}

void sendAck(uint16_t ackSeq, uint8_t ackType, uint8_t status, int32_t value) {
  AckPayload ack;
  ack.ack_seq  = ackSeq;
  ack.ack_type = ackType;
  ack.status   = status;
  ack.value    = value;
  lastAckCache = ack;
  hasLastAck   = true;
  sendPacket(PKT_ACK, &ack, sizeof(ack));
}

// ── Battery Voltage Reader (ADC1 GPIO36) ─────────────────────────────────────
uint16_t readBatteryMv() {
#if VBAT_ENABLED
  uint32_t mv = analogReadMilliVolts(VBAT_ADC_PIN);
  float vbatMv = (float)mv * VBAT_DIVIDER_RATIO;
  return (uint16_t)constrain(vbatMv, 0.0f, 65000.0f);
#else
  return 0;
#endif
}

// ── Telemetry & Status Senders ───────────────────────────────────────────────
void sendTelemetry() {
  TelemetryPayload t = {};
  bool fix = sensors.isFixValid();
  double curLat = (fabs(sensors.smoothLat) > 0.0001) ? sensors.smoothLat : sensors.lat;
  double curLon = (fabs(sensors.smoothLon) > 0.0001) ? sensors.smoothLon : sensors.lon;

  t.lat_e7       = fix ? (int32_t)llround(curLat * 1e7) : 0;
  t.lon_e7       = fix ? (int32_t)llround(curLon * 1e7) : 0;
  t.speed_cms    = (uint16_t)constrain(sensors.speedKmph / 0.036f, 0.0f, 65535.0f);
  t.heading_cdeg = (uint16_t)constrain(sensors.fusedHeadingDeg * 100.0f, 0.0f, 35999.0f);
  t.mag_hdg_cdeg = (uint16_t)constrain(sensors.magHeadingDeg * 100.0f, 0.0f, 35999.0f);
  t.course_cdeg  = (uint16_t)constrain(sensors.gpsCourseDeg * 100.0f, 0.0f, 35999.0f);
  t.hdop_c       = (uint16_t)constrain(sensors.hdop * 100.0f, 0.0f, 65535.0f);
  t.vbat_mv      = readBatteryMv();

  uint16_t dHome = 0;
  if (fix && boat.homeSet) {
    double d = SwamnGeo::haversineM(curLat, curLon, boat.homeLat, boat.homeLon);
    dHome = (uint16_t)constrain(d, 0.0, 65535.0);
  }
  t.dist_home_m = dHome;
  t.sats        = sensors.sats;

  uint8_t fl = 0;
  if (fix)                                 fl |= TLM_FLAG_GPS_FIX;
  if (sensors.compassOk)                   fl |= TLM_FLAG_COMPASS_OK;
  if (boat.navMode == NAV_RTH)             fl |= TLM_FLAG_RTH_ACTIVE;
  if (boat.navMode == NAV_LOITER)          fl |= TLM_FLAG_LOITER_ACTIVE;
  if (boat.navMode == NAV_MISSION)         fl |= TLM_FLAG_MISSION_ACT;
  if (boat.fenceActive)                    fl |= TLM_FLAG_FENCE_ACTIVE;
  if (boat.fenceBreach)                    fl |= TLM_FLAG_FENCE_BREACH;
  if (boat.homeSet)                        fl |= TLM_FLAG_HOME_SET;
  t.flags      = fl;
  t.left_spd   = (int8_t)lroundf(boat.leftCurrent);
  t.right_spd  = (int8_t)lroundf(boat.rightCurrent);
  t.wp_idx     = boat.wpIndex;
  t.wp_total   = boat.wpTotal;
  t.cal_active = sensors.calSpinActive ? 1 : 0;

  sendPacket(PKT_TELEMETRY, &t, sizeof(t));
}

void sendCalStatus() {
  CalStatusPayload cs = {};
  cs.active          = sensors.calSpinActive ? 1 : 0;
  cs.invert          = sensors.cal.invert ? 1 : 0;
  cs.samples         = sensors.calSamples;
  cs.heading_cdeg    = (uint16_t)constrain(sensors.magHeadingDeg * 100.0f, 0.0f, 35999.0f);
  cs.bow_offset_cdeg = (int16_t)constrain(sensors.cal.headingOffset * 100.0f, -18000.0f, 18000.0f);
  cs.decl_cdeg       = (int16_t)constrain(sensors.cal.declination * 100.0f, -18000.0f, 18000.0f);
  cs.off_x           = (int16_t)lroundf(sensors.cal.offsetX);
  cs.off_y           = (int16_t)lroundf(sensors.cal.offsetY);
  cs.raw_x           = sensors.rawX;
  cs.raw_y           = sensors.rawY;
  cs.scale_x_milli   = (uint16_t)constrain(sensors.cal.scaleX * 1000.0f, 100.0f, 10000.0f);
  cs.scale_y_milli   = (uint16_t)constrain(sensors.cal.scaleY * 1000.0f, 100.0f, 10000.0f);
  sendPacket(PKT_CAL_STATUS, &cs, sizeof(cs));
}

void sendHomeInfo() {
  HomeInfoPayload hi = {};
  hi.home_set       = boat.homeSet ? 1 : 0;
  hi.fence_active   = boat.fenceActive ? 1 : 0;
  hi.fence_radius_m = (uint16_t)lroundf(boat.fenceRadM);
  hi.home_lat_e7    = boat.homeSet ? (int32_t)llround(boat.homeLat * 1e7) : 0;
  hi.home_lon_e7    = boat.homeSet ? (int32_t)llround(boat.homeLon * 1e7) : 0;
  hi.fence_dist_m   = (uint16_t)constrain(boat.lastFenceDistM, 0.0f, 65535.0f);
  hi.fence_breach   = boat.fenceBreach ? 1 : 0;
  boat.homeInfoDirty = false;
  sendPacket(PKT_HOME_INFO, &hi, sizeof(hi));
}

void sendFailsafeInfo() {
  uint32_t now = millis();
  FailsafeInfoPayload fi = {};
  fi.idle_rth_s = boat.fsCfg.idle_rth_s;
  if (boat.fsCfg.idle_rth_s > 0) {
    uint32_t elapsed = (now - boat.lastUserCmdMs) / 1000UL;
    fi.idle_rem_s = (elapsed >= boat.fsCfg.idle_rth_s) ? 0 : (uint16_t)(boat.fsCfg.idle_rth_s - elapsed);
  }
  fi.link_rth_s = boat.fsCfg.link_rth_s;
  if (boat.fsCfg.link_rth_s > 0) {
    uint32_t elapsed = (now - boat.lastLinkRxMs) / 1000UL;
    fi.link_rem_s = (elapsed >= boat.fsCfg.link_rth_s) ? 0 : (uint16_t)(boat.fsCfg.link_rth_s - elapsed);
  }
  fi.vbat_rth_mv    = boat.fsCfg.vbat_rth_mv;
  fi.motor_trim     = boat.fsCfg.motor_trim;
  fi.flags          = boat.fsCfg.flags;
  fi.last_fs_reason = boat.lastFsReason;
  fi.extra_mode     = boat.getExtraMode();
  fi.hold_hdg_cdeg  = (uint16_t)constrain(boat.holdHeadingDeg * 100.0f, 0.0f, 35999.0f);
  boat.fsInfoDirty  = false;
  lastFsInfoMs      = now;
  sendPacket(PKT_FAILSAFE_INFO, &fi, sizeof(fi));
}

// ── Incoming Packet Handler ──────────────────────────────────────────────────
void handleParsedPacket() {
  lastRxAnyMs = millis();
  boat.markLinkAlive();

  SwamnSeqResult sq = swamnClassifySeq(rxParser.pktSession, rxParser.pktSeq,
                                       lastRemoteSess, lastRemoteSeq, hasRemoteSeq);

  // Re-send cached ACK on duplicate reliable command retries without double-executing
  bool needsAck = (rxParser.pktType == PKT_DRIVE || rxParser.pktType == PKT_MODE ||
                   rxParser.pktType == PKT_WAYPOINT_ADD || rxParser.pktType == PKT_COMPASS_CAL ||
                   rxParser.pktType == PKT_FAILSAFE_CFG);

  if (sq == SEQ_DUP) {
    if (needsAck && hasLastAck && lastAckCache.ack_seq == rxParser.pktSeq) {
      sendPacket(PKT_ACK, &lastAckCache, sizeof(lastAckCache));
    }
    return;
  }
  if (sq == SEQ_STALE) return;

  switch (rxParser.pktType) {
    case PKT_DRIVE: {
      if (rxParser.pktLen < sizeof(DrivePayload)) break;
      DrivePayload d;
      memcpy(&d, rxParser.pktPayload, sizeof(d));
      boat.setManualDrive(d.left, d.right, d.estop != 0);
      if (d.estop || (d.left == 0 && d.right == 0)) {
        sendAck(rxParser.pktSeq, PKT_DRIVE, 0, d.estop ? 1 : 0);
      }
      break;
    }

    case PKT_HEARTBEAT:
      // Keeps deadman link alive silently (does NOT reset lastUserCmdMs)
      break;

    case PKT_MODE: {
      if (rxParser.pktLen < sizeof(ModePayload)) break;
      ModePayload m;
      memcpy(&m, rxParser.pktPayload, sizeof(m));
      double mLat = (double)m.lat_e7 * 1e-7;
      double mLon = (double)m.lon_e7 * 1e-7;
      uint8_t status = 0;

      if (m.mode != MODE_CMD_REQ_INFO) {
        bool clrReason = (m.mode == MODE_CMD_MANUAL || m.mode == MODE_CMD_RTH ||
                          m.mode == MODE_CMD_LOITER || m.mode == MODE_CMD_MISSION ||
                          m.mode == MODE_CMD_STOP_ALL || m.mode == MODE_CMD_HEADING_HOLD ||
                          m.mode == MODE_CMD_CRUISE_FWD || m.mode == MODE_CMD_ORBIT ||
                          m.mode == MODE_CMD_PING_IDLE);
        boat.markUserCmd(clrReason);
      }

      switch (m.mode) {
        case MODE_CMD_MANUAL:
          boat.estopLatched = false;
          boat.navMode = NAV_MANUAL;
          boat.leftTarget = boat.rightTarget = 0.0f;
          boat.fsInfoDirty = true;
          break;
        case MODE_CMD_STOP_ALL:
          boat.emergencyStop();
          break;
        case MODE_CMD_RTH:
          status = boat.startRth(FS_REASON_NONE) ? 0 : 1;
          break;
        case MODE_CMD_LOITER: {
          double aLat = (fabs(mLat) > 0.0001) ? mLat : (sensors.isFixValid() ? sensors.smoothLat : 0.0);
          double aLon = (fabs(mLon) > 0.0001) ? mLon : (sensors.isFixValid() ? sensors.smoothLon : 0.0);
          float rad   = (m.param_m > 0) ? (float)m.param_m : 2.0f;
          status = boat.startLoiter(aLat, aLon, rad) ? 0 : 1;
          break;
        }
        case MODE_CMD_MISSION:
          if (m.param_m & 0x0C) {
            boat.setMissionFlags((m.param_m & 0x04) != 0, (m.param_m & 0x01) != 0,
                                 (m.param_m & 0x08) != 0, (m.param_m & 0x02) != 0);
          }
          status = boat.startMission() ? 0 : 1;
          break;
        case MODE_CMD_SETHOME_CUR:
          if (sensors.isFixValid()) {
            double hLat = (fabs(sensors.smoothLat) > 0.0001) ? sensors.smoothLat : sensors.lat;
            double hLon = (fabs(sensors.smoothLon) > 0.0001) ? sensors.smoothLon : sensors.lon;
            bool hasHdg = sensors.compassOk && isfinite(sensors.fusedHeadingDeg);
            status = boat.setHome(hLat, hLon, hasHdg, sensors.fusedHeadingDeg) ? 0 : 1;
          } else {
            status = 1;
          }
          sendHomeInfo();
          break;
        case MODE_CMD_SETHOME_LL: {
          bool hasHdg = sensors.compassOk && isfinite(sensors.fusedHeadingDeg);
          status = boat.setHome(mLat, mLon, hasHdg, sensors.fusedHeadingDeg) ? 0 : 1;
          sendHomeInfo();
          break;
        }
        case MODE_CMD_FENCE_SET: {
          double curLat = sensors.isFixValid() ? ((fabs(sensors.smoothLat) > 0.0001) ? sensors.smoothLat : sensors.lat) : 0.0;
          double curLon = sensors.isFixValid() ? ((fabs(sensors.smoothLon) > 0.0001) ? sensors.smoothLon : sensors.lon) : 0.0;
          double fLat = (fabs(mLat) > 0.0001) ? mLat : (boat.homeSet ? boat.homeLat : curLat);
          double fLon = (fabs(mLon) > 0.0001) ? mLon : (boat.homeSet ? boat.homeLon : curLon);
          if (fabs(fLat) > 0.0001 || fabs(fLon) > 0.0001) {
            boat.setGeofence(true, fLat, fLon, (m.param_m > 0) ? (float)m.param_m : 60.0f);
          } else {
            status = 1;
          }
          sendHomeInfo();
          break;
        }
        case MODE_CMD_FENCE_OFF:
          boat.setGeofence(false, 0.0, 0.0, 0.0f);
          sendHomeInfo();
          break;
        case MODE_CMD_WP_CLEAR:
          boat.clearWaypoints();
          wpUploadQuietUntilMs = millis() + 900UL;
          break;
        case MODE_CMD_REQ_INFO:
          sendHomeInfo();
          sendCalStatus();
          sendFailsafeInfo();
          break;
        case MODE_CMD_HEADING_HOLD: {
          float tgtDeg = (m.lat_e7 < 0) ? -1.0f : ((float)m.lat_e7 * 0.01f);
          status = boat.startHeadingHold(tgtDeg, (float)m.param_m, sensors) ? 0 : 1;
          break;
        }
        case MODE_CMD_CRUISE_FWD: {
          float spd = (m.param_m > 0) ? (float)m.param_m : CRUISE_DEFAULT_SPEED;
          status = boat.startCruise(spd, sensors) ? 0 : 1;
          break;
        }
        case MODE_CMD_ORBIT: {
          double curLat = (fabs(sensors.smoothLat) > 0.0001) ? sensors.smoothLat : sensors.lat;
          double curLon = (fabs(sensors.smoothLon) > 0.0001) ? sensors.smoothLon : sensors.lon;
          double cLat   = (fabs(mLat) > 0.0001 || fabs(mLon) > 0.0001)
                            ? mLat : (sensors.isFixValid() ? curLat : (boat.homeSet ? boat.homeLat : 0.0));
          double cLon   = (fabs(mLat) > 0.0001 || fabs(mLon) > 0.0001)
                            ? mLon : (sensors.isFixValid() ? curLon : (boat.homeSet ? boat.homeLon : 0.0));
          float rad     = (m.param_m > 0) ? (float)m.param_m : ORBIT_DEFAULT_RADIUS_M;
          status = boat.startOrbit(cLat, cLon, rad) ? 0 : 1;
          break;
        }
        case MODE_CMD_TRIM_SET: {
          int trimVal = (int)m.param_m - 100;
          boat.setTrim((int8_t)constrain(trimVal, -20, 20));
          break;
        }
        case MODE_CMD_PING_IDLE:
          boat.fsInfoDirty = true;
          break;
        default:
          status = 1;
          break;
      }
      sendAck(rxParser.pktSeq, PKT_MODE, status, m.mode);
      break;
    }

    case PKT_WAYPOINT_ADD: {
      if (rxParser.pktLen < sizeof(WaypointPayload)) break;
      WaypointPayload wp;
      memcpy(&wp, rxParser.pktPayload, sizeof(wp));
      boat.markUserCmd(false);
      bool ok = boat.setWaypoint(wp.index, wp.total, (double)wp.lat_e7 * 1e-7, (double)wp.lon_e7 * 1e-7);
      wpUploadQuietUntilMs = millis() + 900UL;
      sendAck(rxParser.pktSeq, PKT_WAYPOINT_ADD, ok ? 0 : 1, wp.index);
      break;
    }

    case PKT_COMPASS_CAL: {
      if (rxParser.pktLen < sizeof(CompassCalPayload)) break;
      CompassCalPayload c;
      memcpy(&c, rxParser.pktPayload, sizeof(c));
      if (c.subcmd != CAL_CMD_STATUS) {
        boat.markUserCmd(false);
      }
      float argDeg = (float)c.arg_cdeg * 0.01f;
      uint8_t status = 0;
      int32_t retVal = 0;

      switch (c.subcmd) {
        case CAL_CMD_STATUS:
          break;
        case CAL_CMD_START:
          sensors.startSpinCal();
          break;
        case CAL_CMD_STOP:
          status = sensors.stopSpinCal() ? 0 : 1;
          retVal = sensors.calSamples;
          break;
        case CAL_CMD_ALIGN:
          status = sensors.alignBowToTarget(argDeg) ? 0 : 1;
          retVal = (int32_t)lroundf(sensors.cal.headingOffset * 100.0f);
          break;
        case CAL_CMD_INVERT:
          sensors.toggleInvert((c.arg_cdeg < 0) ? -1 : ((c.arg_cdeg > 0) ? 1 : 0));
          retVal = sensors.cal.invert ? 1 : 0;
          break;
        case CAL_CMD_OFFSET:
          sensors.setManualOffset(argDeg);
          retVal = (int32_t)lroundf(sensors.cal.headingOffset * 100.0f);
          break;
        case CAL_CMD_DECLINATION:
          sensors.setDeclination(argDeg);
          break;
        case CAL_CMD_RESET:
          sensors.resetCompassCal();
          break;
      }
      sendAck(rxParser.pktSeq, PKT_COMPASS_CAL, status, retVal);
      sendCalStatus();
      break;
    }

    case PKT_FAILSAFE_CFG: {
      if (rxParser.pktLen < sizeof(FailsafeConfigPayload)) break;
      FailsafeConfigPayload cfg;
      memcpy(&cfg, rxParser.pktPayload, sizeof(cfg));
      boat.markUserCmd(false);
      boat.setFailsafeConfig(cfg);
      sendAck(rxParser.pktSeq, PKT_FAILSAFE_CFG, 0, cfg.idle_rth_s);
      break;
    }

    case PKT_LINK_CFG: {
      if (rxParser.pktLen < sizeof(LinkConfigPayload)) break;
      LinkConfigPayload cfg;
      memcpy(&cfg, rxParser.pktPayload, sizeof(cfg));
      boat.markUserCmd(false);
      if (cfg.link != SWAMN_LINK_LORA && cfg.link != SWAMN_LINK_ESPNOW) {
        sendAck(rxParser.pktSeq, PKT_LINK_CFG, 1, cfg.link);
        break;
      }
      sendAck(rxParser.pktSeq, PKT_LINK_CFG, 0, cfg.link);
      if (cfg.link != activeLink) {
        if (activeLink == SWAMN_LINK_LORA) {
          Serial2.flush();
          swamnWaitLoraAuxHigh(LORA_AUX_PIN, 150);
          delay(30);
        } else {
          delay(60);
        }
        switchRadioLink(cfg.link, true);
      }
      break;
    }
  }
}

void pollRadioRx() {
  if (activeLink == SWAMN_LINK_LORA) {
    while (Serial2.available() > 0) {
      if (rxParser.feed((uint8_t)Serial2.read())) {
        handleParsedPacket();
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
        if (rxParser.feed(buf[i])) {
          handleParsedPacket();
        }
      }
    }
  }
}

// ── USB Serial Diagnostic & Compass Bench Commands ───────────────────────────
void pollUsbSerialCli() {
  if (!Serial.available()) return;
  String line = Serial.readStringUntil('\n');
  line.trim();
  if (line.length() == 0) return;

  String upper = line;
  upper.toUpperCase();

  if (upper == "STATUS") {
    boat.markUserCmd(false);
    Serial.printf("[STAT] Link=%s Fix=%d Sats=%u HDOP=%.2f Lat=%.7f Lon=%.7f Spd=%.1f | "
                  "CompassOK=%d MagHdg=%.1f (raw %d,%d) BowOff=%.2f Inv=%d | "
                  "Motors L=%.0f R=%.0f Mode=%u FS=%u IdleS=%u\n",
                  (activeLink == SWAMN_LINK_LORA) ? "LORA" : "ESP-NOW",
                  sensors.isFixValid() ? 1 : 0, sensors.sats, sensors.hdop,
                  sensors.smoothLat, sensors.smoothLon, sensors.speedKmph,
                  sensors.compassOk ? 1 : 0, sensors.magHeadingDeg,
                  sensors.rawX, sensors.rawY, sensors.cal.headingOffset,
                  sensors.cal.invert ? 1 : 0,
                  boat.leftCurrent, boat.rightCurrent, (unsigned)boat.navMode,
                  (unsigned)boat.lastFsReason, (unsigned)boat.fsCfg.idle_rth_s);
  } else if (upper == "CAL START") {
    boat.markUserCmd(false);
    sensors.startSpinCal();
  } else if (upper == "CAL STOP") {
    boat.markUserCmd(false);
    sensors.stopSpinCal();
  } else if (upper.startsWith("CAL ALIGN")) {
    boat.markUserCmd(false);
    float tgt = (line.length() > 9) ? line.substring(9).toFloat() : 0.0f;
    sensors.alignBowToTarget(tgt);
  } else if (upper == "CAL INVERT") {
    boat.markUserCmd(false);
    sensors.toggleInvert(-1);
  } else if (upper == "CAL RESET") {
    boat.markUserCmd(false);
    sensors.resetCompassCal();
  } else if (upper == "STOP") {
    boat.emergencyStop();
  } else if (upper == "PING") {
    boat.markUserCmd(true);
    boat.fsInfoDirty = true;
    Serial.println("[CLI] Idle timer reset.");
  } else if (upper == "RTH") {
    boat.markUserCmd(true);
    boat.startRth(FS_REASON_NONE);
  } else if (upper == "LINK LORA") {
    switchRadioLink(SWAMN_LINK_LORA, true);
  } else if (upper == "LINK ESPNOW" || upper == "LINK ESP-NOW") {
    switchRadioLink(SWAMN_LINK_ESPNOW, true);
  } else if (upper == "LORA TEST") {
    swamnTestE220Module(LORA_RX_PIN, LORA_TX_PIN, LORA_AUX_PIN, LORA_M0_PIN, LORA_M1_PIN, LORA_UART_BAUD);
    if (activeLink != SWAMN_LINK_LORA) {
      Serial2.end();
    }
  }
}

void setup() {
  Serial.begin(115200);
  delay(250);
  Serial.println("\n================================================");
  Serial.println("  SWAMN_Boat_ESP32 — Autonomous Vessel Firmware");
  Serial.println("================================================");

  pinMode(STATUS_LED_PIN, OUTPUT);
  digitalWrite(STATUS_LED_PIN, LOW);

#if VBAT_ENABLED
  analogSetPinAttenuation(VBAT_ADC_PIN, ADC_11db);
#endif

  boatSessionId = (uint8_t)(esp_random() & 0xFF);
  boat.begin();
  sensors.begin();
  activeLink = loadActiveLink();
  initRadio();

  lastRxAnyMs     = millis();
  lastTelemetryMs = millis();
  lastFsInfoMs    = millis();
  Serial.printf("[BOOT] Ready (Link=%s). USB commands: STATUS, PING, RTH, STOP, LINK LORA|ESPNOW, LORA TEST, CAL START/STOP/ALIGN/INVERT/RESET\n",
                (activeLink == SWAMN_LINK_LORA) ? "LORA" : "ESP-NOW");
}

void loop() {
  sensors.update();
  pollRadioRx();
  boat.update(sensors, readBatteryMv());
  pollUsbSerialCli();

  uint32_t now = millis();
  bool isLora = (activeLink == SWAMN_LINK_LORA);
  uint32_t tlmInterval = isLora ? TELEMETRY_LORA_MS : TELEMETRY_ESPNOW_MS;
  uint32_t fsInterval  = isLora ? FAILSAFE_LORA_MS : FAILSAFE_ESPNOW_MS;
  uint32_t rxQuietMs   = isLora ? 120UL : 55UL;
  uint32_t tlmGapMs    = isLora ? 240UL : 60UL;
  bool     loraIdle    = !isLora ||
                         !swamnLoraAuxSeenHigh || (digitalRead(LORA_AUX_PIN) == HIGH);
  bool     wpQuiet     = isLora && ((int32_t)(wpUploadQuietUntilMs - now) > 0);

  // Schedule half-duplex telemetry cleanly in quiet gap after RX when E220 FIFO is idle
  if (!wpQuiet && loraIdle && (now - lastTelemetryMs >= tlmInterval) && (now - lastRxAnyMs >= rxQuietMs)) {
    lastTelemetryMs = now;
    sendTelemetry();
  } else if (!wpQuiet && loraIdle && (now - lastRxAnyMs >= rxQuietMs) && (now - lastTelemetryMs >= tlmGapMs) && (now - lastAnyTxMs >= tlmGapMs)) {
    // Secondary status frames share quiet gaps without starving primary telemetry
    if (sensors.calSpinActive && (now - lastCalSendMs >= 500)) {
      lastCalSendMs = now;
      sendCalStatus();
    } else if (boat.homeInfoDirty) {
      sendHomeInfo();
    } else if (boat.fsInfoDirty || (now - lastFsInfoMs >= fsInterval)) {
      sendFailsafeInfo();
    }
  }

  // Heartbeat LED: fast blink if GPS locked, slow blink while searching
  uint32_t blinkMs = sensors.isFixValid() ? 250 : 800;
  if (now - lastLedMs >= blinkMs) {
    lastLedMs = now;
    ledState = !ledState;
    digitalWrite(STATUS_LED_PIN, ledState ? HIGH : LOW);
  }
}
