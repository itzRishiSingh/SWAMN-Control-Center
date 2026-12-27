/*
  SWAMN_Boat_Nano33BLE.ino — Full Boat Controller on Arduino Nano 33 BLE Sense Rev2
  ==================================================================================
  Uses Nano 33 BLE Sense Rev2 onboard sensors + LoRa E220 + M100 PRO GPS + BTS7960:
    - BMI270 + BMM150 9-axis IMU (tilt-compensated compass, gyro yaw damping, capsize safety)
    - HS3003 (hull temp/humidity monitor) + LPS22HB (barometer)
    - HGLRC M100 PRO GNSS (2nd hardware UART on A0/A1 @ 115200)
    - Dual BTS7960 Tank Drive (20 kHz mbed::PwmOut + slew limiter + watchdog)
    - EBYTE E220-900T22D LoRa (Serial1 on D0/D1 @ 9600) -> talks to SWAMN_Remote_ESP32
*/

#include <Arduino.h>
#include "SWAMN_Config.h"
#include "SWAMN_Protocol.h"
#include "SWAMN_E220_Nano.h"
#include "SWAMN_Sensors_Nano.h"
#include "SWAMN_Actuators_Nav_Nano.h"
#include "SWAMN_ErrorLed.h"

SwamnSensors           sensors;
SwamnBoatControl       boat;
SwamnFrameParser       rxParser;
SwamnErrorLedScheduler errLed;

// Link & sequence tracking
uint8_t  lastRemoteSess = 0;
uint16_t lastRemoteSeq  = 0;
bool     hasRemoteSeq   = false;
uint8_t  boatSessionId  = 1;
uint16_t boatTxSeq      = 1;

uint32_t lastRxAnyMs     = 0;
uint32_t lastTelemetryMs = 0;
uint32_t lastAnyTxMs     = 0;
uint32_t lastCalSendMs   = 0;
uint32_t lastFsInfoMs    = 0;
uint32_t lastLedMs       = 0;
uint32_t lastDriveLedMs  = 0;
uint32_t wpUploadQuietUntilMs = 0;
bool     ledState        = false;
bool     calInfoDirty    = false;

// Track last ACK for duplicate retries
bool       hasLastAck   = false;
AckPayload lastAckCache = {0};

void sendPacket(uint8_t type, const void *payload, uint8_t len) {
  uint8_t frame[SWAMN_MAX_FRAME];
  size_t flen = swamnBuildFrame(frame, sizeof(frame), type, boatSessionId, boatTxSeq++, payload, len);
  if (flen > 0 && swamnLoraSendRaw(LORA_AUX_PIN, frame, flen)) {
    lastAnyTxMs = millis();
  } else {
    errLed.triggerTransient(ERR_RADIO_TX_FAIL, millis());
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
  if (status != 0) {
    errLed.triggerTransient(ERR_CMD_REJECTED, millis());
  }
  sendPacket(PKT_ACK, &ack, sizeof(ack));
}

uint16_t readBatteryMv() {
#if VBAT_ENABLED
  uint32_t raw = analogRead(VBAT_ADC_PIN);
  float mv = ((float)raw / 1023.0f) * 3300.0f * VBAT_DIVIDER_RATIO;
  return (uint16_t)constrain((long)lroundf(mv), 0L, 60000L);
#else
  return 0;
#endif
}

void sendTelemetry() {
  TelemetryPayload t = {};
  double curLat = (fabs(sensors.smoothLat) > 0.0001) ? sensors.smoothLat : sensors.lat;
  double curLon = (fabs(sensors.smoothLon) > 0.0001) ? sensors.smoothLon : sensors.lon;

  t.lat_e7       = (int32_t)llround(curLat * 1e7);
  t.lon_e7       = (int32_t)llround(curLon * 1e7);
  t.speed_cms    = (uint16_t)constrain((long)lroundf(sensors.speedKmph / 0.036f), 0L, 65535L);
  t.heading_cdeg = (uint16_t)constrain((long)lroundf(sensors.fusedHeadingDeg * 100.0f), 0L, 35999L);
  t.mag_hdg_cdeg = (uint16_t)constrain((long)lroundf(sensors.magHeadingDeg * 100.0f), 0L, 35999L);
  t.course_cdeg  = (uint16_t)constrain((long)lroundf(sensors.gpsCourseDeg * 100.0f), 0L, 35999L);
  t.hdop_c       = (uint16_t)constrain((long)lroundf(sensors.hdop * 100.0f), 0L, 65535L);
  t.vbat_mv      = readBatteryMv();
  t.sats         = sensors.sats;

  if (boat.homeSet && sensors.isFixValid()) {
    double dh = SwamnGeo::haversineM(curLat, curLon, boat.homeLat, boat.homeLon);
    t.dist_home_m = (uint16_t)constrain((long)llround(dh), 0L, 65535L);
  }

  uint8_t flags = 0;
  if (sensors.isFixValid())             flags |= TLM_FLAG_GPS_FIX;
  if (sensors.compassOk)                flags |= TLM_FLAG_COMPASS_OK;
  if (boat.navMode == NAV_RTH)          flags |= TLM_FLAG_RTH_ACTIVE;
  if (boat.navMode == NAV_LOITER)       flags |= TLM_FLAG_LOITER_ACTIVE;
  if (boat.navMode == NAV_MISSION)      flags |= TLM_FLAG_MISSION_ACT;
  if (boat.fenceActive)                 flags |= TLM_FLAG_FENCE_ACTIVE;
  if (boat.fenceBreach)                 flags |= TLM_FLAG_FENCE_BREACH;
  if (boat.homeSet)                     flags |= TLM_FLAG_HOME_SET;

  t.flags      = flags;
  t.left_spd   = (int8_t)constrain((int)lroundf(boat.leftCurrent), -100, 100);
  t.right_spd  = (int8_t)constrain((int)lroundf(boat.rightCurrent), -100, 100);
  t.wp_idx     = boat.wpIndex;
  t.wp_total   = boat.wpTotal;
  t.cal_active = sensors.calSpinActive ? 1 : 0;

  sendPacket(PKT_TELEMETRY, &t, sizeof(t));
}

void sendCalStatus() {
  CalStatusPayload c = {};
  c.active          = sensors.calSpinActive ? 1 : 0;
  c.invert          = sensors.cal.invert ? 1 : 0;
  c.samples         = sensors.calSamples;
  c.heading_cdeg    = (uint16_t)constrain((long)lroundf(sensors.magHeadingDeg * 100.0f), 0L, 35999L);
  c.bow_offset_cdeg = (int16_t)constrain((long)lroundf(sensors.cal.headingOffset * 100.0f), -18000L, 18000L);
  c.decl_cdeg       = (int16_t)constrain((long)lroundf(sensors.cal.declination * 100.0f), -18000L, 18000L);
  c.off_x           = (int16_t)lroundf(sensors.cal.offsetX);
  c.off_y           = (int16_t)lroundf(sensors.cal.offsetY);
  c.raw_x           = sensors.rawX;
  c.raw_y           = sensors.rawY;
  c.scale_x_milli   = (uint16_t)constrain((long)lroundf(sensors.cal.scaleX * 1000.0f), 100L, 10000L);
  c.scale_y_milli   = (uint16_t)constrain((long)lroundf(sensors.cal.scaleY * 1000.0f), 100L, 10000L);

  sendPacket(PKT_CAL_STATUS, &c, sizeof(c));
}

void sendHomeInfo() {
  HomeInfoPayload h = {};
  h.home_set       = boat.homeSet ? 1 : 0;
  h.fence_active   = boat.fenceActive ? 1 : 0;
  h.fence_radius_m = (uint16_t)constrain((long)lroundf(boat.fenceRadM), 0L, 65535L);
  h.home_lat_e7    = (int32_t)llround(boat.homeLat * 1e7);
  h.home_lon_e7    = (int32_t)llround(boat.homeLon * 1e7);
  h.fence_dist_m   = (uint16_t)constrain((long)lroundf(boat.lastFenceDistM), 0L, 65535L);
  h.fence_breach   = boat.fenceBreach ? 1 : 0;
  boat.homeInfoDirty = false;
  sendPacket(PKT_HOME_INFO, &h, sizeof(h));
}

void sendFailsafeInfo() {
  FailsafeInfoPayload f = {};
  uint32_t now = millis();
  f.idle_rth_s = boat.fsCfg.idle_rth_s;
  if (boat.fsCfg.idle_rth_s > 0) {
    uint32_t elapS = (now - boat.lastUserCmdMs) / 1000UL;
    f.idle_rem_s = (elapS >= boat.fsCfg.idle_rth_s) ? 0 : (uint16_t)(boat.fsCfg.idle_rth_s - elapS);
  }
  f.link_rth_s = boat.fsCfg.link_rth_s;
  if (boat.fsCfg.link_rth_s > 0) {
    uint32_t elapS = (now - boat.lastLinkRxMs) / 1000UL;
    f.link_rem_s = (elapS >= boat.fsCfg.link_rth_s) ? 0 : (uint16_t)(boat.fsCfg.link_rth_s - elapS);
  }
  f.vbat_rth_mv    = boat.fsCfg.vbat_rth_mv;
  f.motor_trim     = boat.fsCfg.motor_trim;
  f.flags          = boat.fsCfg.flags;
  f.last_fs_reason = boat.lastFsReason;
  f.extra_mode     = boat.getExtraMode();
  f.hold_hdg_cdeg  = (uint16_t)constrain((long)lroundf(boat.holdHeadingDeg * 100.0f), 0L, 35999L);
  boat.fsInfoDirty = false;
  lastFsInfoMs     = now;
  sendPacket(PKT_FAILSAFE_INFO, &f, sizeof(f));
}

void handleParsedPacket() {
  lastRxAnyMs = millis();
  boat.markLinkAlive();

  SwamnSeqResult sq = swamnClassifySeq(rxParser.pktSession, rxParser.pktSeq,
                                       lastRemoteSess, lastRemoteSeq, hasRemoteSeq);
  if (sq == SEQ_DUP) {
    if (rxParser.pktType != PKT_DRIVE && rxParser.pktType != PKT_HEARTBEAT &&
        hasLastAck && lastAckCache.ack_seq == rxParser.pktSeq &&
        lastAckCache.ack_type == rxParser.pktType) {
      sendPacket(PKT_ACK, &lastAckCache, sizeof(lastAckCache));
    }
    return;
  }
  if (sq == SEQ_STALE) {
    errLed.triggerTransient(ERR_RADIO_SEQ_DROP, millis());
    return;
  }

  switch (rxParser.pktType) {
    case PKT_HEARTBEAT:
      break;

    case PKT_DRIVE: {
      if (rxParser.pktLen < sizeof(DrivePayload)) {
        errLed.triggerTransient(ERR_PKT_MALFORMED, millis());
        break;
      }
      DrivePayload d;
      memcpy(&d, rxParser.pktPayload, sizeof(d));
      if (d.left != 0 || d.right != 0 || d.estop) {
        if (!d.estop) lastDriveLedMs = millis();
        else lastDriveLedMs = 0;
        swamnLogf("[DRV] L=%d R=%d E=%u\n", (int)d.left, (int)d.right, (unsigned)d.estop);
      } else {
        lastDriveLedMs = 0;
      }
      boat.setManualDrive(d.left, d.right, d.estop != 0);
      if (d.estop || (d.left == 0 && d.right == 0)) {
        sendAck(rxParser.pktSeq, PKT_DRIVE, 0, d.estop ? 1 : 0);
      }
      break;
    }

    case PKT_MODE: {
      if (rxParser.pktLen < sizeof(ModePayload)) {
        errLed.triggerTransient(ERR_PKT_MALFORMED, millis());
        break;
      }
      ModePayload m;
      memcpy(&m, rxParser.pktPayload, sizeof(m));
      uint8_t status = 0;
      int32_t retVal = 0;
      double lat = (double)m.lat_e7 * 1e-7;
      double lon = (double)m.lon_e7 * 1e-7;

      if (m.mode != MODE_CMD_REQ_INFO) {
        boat.markUserCmd(m.mode != MODE_CMD_STOP_ALL);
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
          if (!boat.startRth(FS_REASON_NONE)) status = 1;
          break;
        case MODE_CMD_LOITER: {
          double curLat = (fabs(sensors.smoothLat) > 0.0001) ? sensors.smoothLat : sensors.lat;
          double curLon = (fabs(sensors.smoothLon) > 0.0001) ? sensors.smoothLon : sensors.lon;
          double aLat   = (fabs(lat) > 0.0001 || fabs(lon) > 0.0001)
                            ? lat : (sensors.isFixValid() ? curLat : 0.0);
          double aLon   = (fabs(lat) > 0.0001 || fabs(lon) > 0.0001)
                            ? lon : (sensors.isFixValid() ? curLon : 0.0);
          if (!boat.startLoiter(aLat, aLon, (float)m.param_m)) status = 1;
          break;
        }
        case MODE_CMD_MISSION:
          if (m.param_m & 0x0C) {
            boat.setMissionFlags((m.param_m & 0x04) != 0, (m.param_m & 0x01) != 0,
                                 (m.param_m & 0x08) != 0, (m.param_m & 0x02) != 0);
          }
          if (!boat.startMission()) status = 1;
          break;
        case MODE_CMD_SETHOME_CUR:
          if (sensors.isFixValid()) {
            double hLat = (fabs(sensors.smoothLat) > 0.0001) ? sensors.smoothLat : sensors.lat;
            double hLon = (fabs(sensors.smoothLon) > 0.0001) ? sensors.smoothLon : sensors.lon;
            boat.setHome(hLat, hLon);
          } else {
            status = 1;
          }
          break;
        case MODE_CMD_SETHOME_LL:
          if (!boat.setHome(lat, lon)) status = 1;
          break;
        case MODE_CMD_FENCE_SET: {
          double curLat = sensors.isFixValid() ? ((fabs(sensors.smoothLat) > 0.0001) ? sensors.smoothLat : sensors.lat) : 0.0;
          double curLon = sensors.isFixValid() ? ((fabs(sensors.smoothLon) > 0.0001) ? sensors.smoothLon : sensors.lon) : 0.0;
          double fLat = (fabs(lat) > 0.0001) ? lat : (boat.homeSet ? boat.homeLat : curLat);
          double fLon = (fabs(lon) > 0.0001) ? lon : (boat.homeSet ? boat.homeLon : curLon);
          if (fabs(fLat) > 0.0001 || fabs(fLon) > 0.0001) {
            boat.setGeofence(true, fLat, fLon, (m.param_m > 0) ? (float)m.param_m : 60.0f);
          } else {
            status = 1;
          }
          boat.homeInfoDirty = true;
          break;
        }
        case MODE_CMD_FENCE_OFF:
          boat.setGeofence(false, 0.0, 0.0, 0.0f);
          boat.homeInfoDirty = true;
          break;
        case MODE_CMD_WP_CLEAR:
          boat.clearWaypoints();
          wpUploadQuietUntilMs = millis() + 900UL;
          break;
        case MODE_CMD_REQ_INFO:
          boat.homeInfoDirty = true;
          boat.fsInfoDirty   = true;
          break;
        case MODE_CMD_HEADING_HOLD: {
          float tgtDeg = (m.lat_e7 < 0) ? -1.0f : ((float)m.lat_e7 * 0.01f);
          if (!boat.startHeadingHold(tgtDeg, (float)m.param_m, sensors)) status = 1;
          retVal = (int32_t)lroundf(boat.holdHeadingDeg * 100.0f);
          break;
        }
        case MODE_CMD_CRUISE_FWD: {
          float spd = (m.param_m > 0) ? (float)m.param_m : CRUISE_DEFAULT_SPEED;
          if (!boat.startCruise(spd, sensors)) status = 1;
          retVal = (int32_t)lroundf(boat.holdHeadingDeg * 100.0f);
          break;
        }
        case MODE_CMD_ORBIT: {
          double curLat = (fabs(sensors.smoothLat) > 0.0001) ? sensors.smoothLat : sensors.lat;
          double curLon = (fabs(sensors.smoothLon) > 0.0001) ? sensors.smoothLon : sensors.lon;
          double cLat   = (fabs(lat) > 0.0001 || fabs(lon) > 0.0001)
                            ? lat : (sensors.isFixValid() ? curLat : (boat.homeSet ? boat.homeLat : 0.0));
          double cLon   = (fabs(lat) > 0.0001 || fabs(lon) > 0.0001)
                            ? lon : (sensors.isFixValid() ? curLon : (boat.homeSet ? boat.homeLon : 0.0));
          float rad     = (m.param_m > 0) ? (float)m.param_m : ORBIT_DEFAULT_RADIUS_M;
          if (!boat.startOrbit(cLat, cLon, rad)) status = 1;
          break;
        }
        case MODE_CMD_TRIM_SET: {
          int tr = (int)m.param_m - 100;
          boat.setTrim(tr);
          retVal = boat.fsCfg.motor_trim;
          break;
        }
        case MODE_CMD_PING_IDLE:
          boat.markUserCmd(true);
          boat.fsInfoDirty = true;
          break;
        default:
          status = 1;
          break;
      }

      sendAck(rxParser.pktSeq, PKT_MODE, status, retVal);
      if (m.mode == MODE_CMD_REQ_INFO) {
        boat.homeInfoDirty = true;
        boat.fsInfoDirty   = true;
        calInfoDirty       = true;
      }
      break;
    }

    case PKT_WAYPOINT_ADD: {
      if (rxParser.pktLen < sizeof(WaypointPayload)) {
        errLed.triggerTransient(ERR_PKT_MALFORMED, millis());
        break;
      }
      WaypointPayload wp;
      memcpy(&wp, rxParser.pktPayload, sizeof(wp));
      boat.markUserCmd(false);
      bool ok = boat.setWaypoint(wp.index, wp.total, (double)wp.lat_e7 * 1e-7, (double)wp.lon_e7 * 1e-7);
      wpUploadQuietUntilMs = millis() + 900UL;
      sendAck(rxParser.pktSeq, PKT_WAYPOINT_ADD, ok ? 0 : 1, wp.index);
      break;
    }

    case PKT_COMPASS_CAL: {
      if (rxParser.pktLen < sizeof(CompassCalPayload)) {
        errLed.triggerTransient(ERR_PKT_MALFORMED, millis());
        break;
      }
      CompassCalPayload c;
      memcpy(&c, rxParser.pktPayload, sizeof(c));
      boat.markUserCmd(false);
      uint8_t status = 0;
      int32_t retVal = 0;
      switch (c.subcmd) {
        case CAL_CMD_STATUS:
          break;
        case CAL_CMD_START:
          sensors.startSpinCal();
          break;
        case CAL_CMD_STOP:
          if (!sensors.stopSpinCal()) status = 1;
          retVal = sensors.calSamples;
          break;
        case CAL_CMD_ALIGN:
          if (!sensors.alignBowToTarget((float)c.arg_cdeg * 0.01f)) status = 1;
          retVal = (int32_t)lroundf(sensors.cal.headingOffset * 100.0f);
          break;
        case CAL_CMD_INVERT: {
          int8_t explicitVal = -1;
          if (c.arg_cdeg == 0) explicitVal = 0;
          else if (c.arg_cdeg > 0) explicitVal = 1;
          sensors.toggleInvert(explicitVal);
          retVal = sensors.cal.invert ? 1 : 0;
          break;
        }
        case CAL_CMD_OFFSET:
          sensors.setManualOffset((float)c.arg_cdeg * 0.01f);
          retVal = (int32_t)lroundf(sensors.cal.headingOffset * 100.0f);
          break;
        case CAL_CMD_DECLINATION:
          sensors.setDeclination((float)c.arg_cdeg * 0.01f);
          retVal = (int32_t)lroundf(sensors.cal.declination * 100.0f);
          break;
        case CAL_CMD_RESET:
          sensors.resetCompassCal();
          break;
        default:
          status = 1;
          break;
      }
      sendAck(rxParser.pktSeq, PKT_COMPASS_CAL, status, retVal);
      calInfoDirty = true;
      break;
    }

    case PKT_FAILSAFE_CFG: {
      if (rxParser.pktLen < sizeof(FailsafeConfigPayload)) {
        errLed.triggerTransient(ERR_PKT_MALFORMED, millis());
        break;
      }
      FailsafeConfigPayload cfg;
      memcpy(&cfg, rxParser.pktPayload, sizeof(cfg));
      boat.markUserCmd(false);
      boat.setFailsafeConfig(cfg);
      sendAck(rxParser.pktSeq, PKT_FAILSAFE_CFG, 0, cfg.idle_rth_s);
      break;
    }

    case PKT_LINK_CFG: {
      if (rxParser.pktLen < sizeof(LinkConfigPayload)) {
        errLed.triggerTransient(ERR_PKT_MALFORMED, millis());
        break;
      }
      LinkConfigPayload cfg;
      memcpy(&cfg, rxParser.pktPayload, sizeof(cfg));
      boat.markUserCmd(false);
      // Nano 33 BLE Sense Rev2 only supports LoRa (no Wi-Fi/ESP-NOW)
      sendAck(rxParser.pktSeq, PKT_LINK_CFG, (cfg.link == SWAMN_LINK_LORA) ? 0 : 1, cfg.link);
      break;
    }

    default:
      errLed.triggerTransient(ERR_PKT_MALFORMED, millis());
      break;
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
  while (Serial1.available() > 0) {
    if (swamnFeedParserWithErrors(rxParser, (uint8_t)Serial1.read(), errLed, now)) {
      handleParsedPacket();
    }
  }
}

void pollUsbSerialCli() {
  static char cliBuf[64];
  static uint8_t cliLen = 0;
  String line;
  bool gotLine = false;

  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\r' || c == '\n') {
      if (cliLen > 0) {
        cliBuf[cliLen] = '\0';
        line = String(cliBuf);
        cliLen = 0;
        gotLine = true;
        break;
      }
    } else if (cliLen < sizeof(cliBuf) - 1) {
      cliBuf[cliLen++] = c;
    }
  }
  if (!gotLine) return;
  line.trim();
  if (line.length() == 0) return;

  String upper = line;
  upper.toUpperCase();

  if (upper == "STATUS") {
    boat.markUserCmd(false);
    swamnLogf(
      "[STAT] Link=LORA Fix=%d Sats=%u HDOP=%.2f Lat=%.7f Lon=%.7f Spd=%.1f | "
      "CompassOk=%d Hdg=%.1f Roll=%.1f Pitch=%.1f YawRate=%.1f TiltAlert=%d | "
      "Env Temp=%.1fC Hum=%.1f%% Baro=%.2fkPa | Motors L=%.0f R=%.0f Mode=%u Fs=%u\n",
      sensors.isFixValid() ? 1 : 0, sensors.sats, sensors.hdop,
      sensors.smoothLat, sensors.smoothLon, sensors.speedKmph,
      sensors.compassOk ? 1 : 0, sensors.fusedHeadingDeg, sensors.rollDeg, sensors.pitchDeg,
      sensors.yawRateDps, sensors.tiltAlert ? 1 : 0,
      sensors.hullTempC, sensors.hullHumPct, sensors.baroKpa,
      boat.leftCurrent, boat.rightCurrent, (unsigned)boat.navMode, (unsigned)boat.lastFsReason);
  } else if (upper == "LORA TEST") {
    swamnTestE220Module(LORA_AUX_PIN, LORA_M0_PIN, LORA_M1_PIN, LORA_UART_BAUD);
  } else if (upper == "MOTOR TEST") {
    Serial.println("[TEST] Left motor +50% (1s)...");
    digitalWrite(LEFT_REN_PIN, HIGH); digitalWrite(LEFT_LEN_PIN, HIGH);
    analogWrite(LEFT_RPWM_PIN, 128); analogWrite(LEFT_LPWM_PIN, 0);
    delay(1000);
    analogWrite(LEFT_RPWM_PIN, 0); digitalWrite(LEFT_RPWM_PIN, LOW);
    Serial.println("[TEST] Right motor +50% (1s)...");
    digitalWrite(RIGHT_REN_PIN, HIGH); digitalWrite(RIGHT_LEN_PIN, HIGH);
    analogWrite(RIGHT_RPWM_PIN, 128); analogWrite(RIGHT_LPWM_PIN, 0);
    delay(1000);
    analogWrite(RIGHT_RPWM_PIN, 0); digitalWrite(RIGHT_RPWM_PIN, LOW);
    boat.forceStopMotors();
    Serial.println("[TEST] Motor test done.");
  } else if (upper == "GPS RAW") {
    Serial.println("[TEST] Listening to M100 PRO on A0/A1 for 1s...");
    uint32_t t0 = millis();
    uint32_t cnt = 0;
    while (millis() - t0 < 1000) {
      while (gpsSerial.available() > 0) {
        Serial.write((uint8_t)gpsSerial.read());
        sensors.lastGnssByteMs = millis();
        sensors.gnssAnyRx = true;
        cnt++;
      }
    }
    swamnLogf("\n[TEST] GPS bytes received in 1s: %lu\n", (unsigned long)cnt);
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
  } else {
    errLed.triggerTransient(ERR_CLI_CMD_UNKNOWN, millis());
    Serial.println("[CLI] ERR: Unknown command.");
  }
}

void updateErrorStates(uint32_t now) {
  // Group 1: Safety & Failsafe
  errLed.setPersistent(ERR_ESTOP_LATCHED,   boat.estopLatched);
#if TILT_SAFETY_ENABLED
  errLed.setPersistent(ERR_TILT_SAFETY,     sensors.tiltAlert);
#else
  errLed.setPersistent(ERR_TILT_SAFETY,     false);
#endif
  errLed.setPersistent(ERR_GEOFENCE_BREACH, boat.fenceBreach);
  errLed.setPersistent(ERR_LOW_BATTERY,
                       (boat.lastFsReason == FS_REASON_LOW_VBAT) || boat.lowVbatAlert);
  errLed.setPersistent(ERR_IDLE_FAILSAFE,   boat.lastFsReason == FS_REASON_IDLE_5MIN);
  if (boat.driveWatchdogTripped) {
    boat.driveWatchdogTripped = false;
    errLed.triggerTransient(ERR_DRIVE_WATCHDOG, now);
  }

  // Group 2: Hardware & Init
  errLed.setPersistent(ERR_IMU_INIT,     !sensors.imuOk);
  errLed.setPersistent(ERR_COMPASS_FAIL, !sensors.compassOk);
  errLed.setPersistent(ERR_ENV_SENSOR,   false); // HS3003 humidity/temp disabled
  errLed.setPersistent(ERR_BARO_SENSOR,  !sensors.baroOk);
  errLed.setPersistent(ERR_LORA_HW_FAIL, !swamnE220HwOk());

  // Group 3: Radio & Link
  bool linkLost = (boat.lastFsReason == FS_REASON_LINK_LOST) ||
                  (hasRemoteSeq && ((uint32_t)(now - lastRxAnyMs) >= LINK_TIMEOUT_MS));
  errLed.setPersistent(ERR_LINK_LOST, linkLost);

  // Group 4: Navigation, GNSS & Compass
  bool gpsNoData = ((int32_t)(now - sensors.lastGnssByteMs) > (int32_t)GPS_FIX_MAX_AGE_MS);
  errLed.setPersistent(ERR_GPS_NO_DATA, gpsNoData);
  bool gpsFixLost = (boat.lastFsReason == FS_REASON_GPS_LOSS) ||
                    (sensors.fixesAccepted > 0 && !sensors.isFixValid());
  errLed.setPersistent(ERR_GPS_FIX_LOST, gpsFixLost);
  if (sensors.gpsQualityRejPulse) {
    sensors.gpsQualityRejPulse = false;
    errLed.triggerTransient(ERR_GPS_QUALITY_REJ, now);
  }
  if (sensors.gpsOutlierRejPulse) {
    sensors.gpsOutlierRejPulse = false;
    errLed.triggerTransient(ERR_GPS_OUTLIER, now);
  }
  if (sensors.gnssParseErrPulse) {
    sensors.gnssParseErrPulse = false;
    errLed.triggerTransient(ERR_GPS_PARSE_ERR, now);
  }
  errLed.setPersistent(ERR_NAV_NO_HEADING, boat.navHeadingBlocked);
  if (sensors.calFailPulse) {
    sensors.calFailPulse = false;
    errLed.triggerTransient(ERR_COMPASS_CAL_FAIL, now);
  }
}

void updateStatusRgbLed(uint32_t now) {
  static bool prevOverride = false;
  SwamnLedOutput errOut = errLed.update(now);
  if (errOut.overrideActive) {
    swamnApplyNanoRgbErrorLed(errOut);
    prevOverride = true;
    return;
  }
  bool forceRefresh = false;
  if (prevOverride) {
    prevOverride = false;
    forceRefresh = true;
    digitalWrite(LED_BUILTIN, LOW);
  }

  // Nano 33 BLE RGB LED pins are active LOW
  if (!boat.estopLatched &&
      (fabsf(boat.leftTarget) > 1.0f || fabsf(boat.rightTarget) > 1.0f ||
       (lastDriveLedMs > 0 && (now - lastDriveLedMs) < 1000UL && (now - boat.lastDriveMs) < COMMAND_STOP_MS))) {
    digitalWrite(LEDR, LOW);
    digitalWrite(LEDG, LOW);
    digitalWrite(LEDB, LOW); // Solid White while driving (1s latch)
    return;
  }
  if (lastDriveLedMs > 0 && (boat.estopLatched || (now - lastDriveLedMs) >= 1000UL)) {
    lastDriveLedMs = 0;
  }
  uint32_t blinkMs = sensors.isFixValid() ? 250 : 800;
  if (forceRefresh || (now - lastLedMs >= blinkMs)) {
    lastLedMs = now;
    ledState = forceRefresh ? true : !ledState;
    bool r = false, g = false, b = false;
    if (boat.estopLatched || sensors.tiltAlert) {
      r = ledState;
    } else if (boat.navMode != NAV_MANUAL) {
      g = ledState; b = ledState; // Cyan in autonomous mode
    } else if (sensors.isFixValid()) {
      g = ledState;               // Green when GPS fixed
    } else {
      b = ledState;               // Blue while searching GPS
    }
    digitalWrite(LEDR, r ? LOW : HIGH);
    digitalWrite(LEDG, g ? LOW : HIGH);
    digitalWrite(LEDB, b ? LOW : HIGH);
  }
}

void setup() {
  Serial.begin(115200);
  uint32_t t0 = millis();
  while (!Serial && (millis() - t0 < 1500)) { delay(10); }

  Serial.println("\n=======================================================");
  Serial.println("  SWAMN_Boat_Nano33BLE — Nano 33 BLE Sense Rev2 Boat");
  Serial.println("=======================================================");

  pinMode(LEDR, OUTPUT); digitalWrite(LEDR, HIGH);
  pinMode(LEDG, OUTPUT); digitalWrite(LEDG, HIGH);
  pinMode(LEDB, OUTPUT); digitalWrite(LEDB, HIGH);
  pinMode(LED_BUILTIN, OUTPUT); digitalWrite(LED_BUILTIN, LOW);

  randomSeed((unsigned long)(analogRead(A3) ^ micros()));
  boatSessionId = (uint8_t)random(1, 255);

  boat.begin();
  sensors.begin();

  swamnTestE220Module(LORA_AUX_PIN, LORA_M0_PIN, LORA_M1_PIN, LORA_UART_BAUD);
  swamnInitE220Module(LORA_AUX_PIN, LORA_M0_PIN, LORA_M1_PIN, LORA_UART_BAUD,
                      E220_AUTO_CONFIG != 0, E220_CHANNEL,
                      E220_AIR_RATE_BITS, E220_POWER_BITS);

  lastRxAnyMs     = millis();
  lastTelemetryMs = millis();
  lastFsInfoMs    = millis();
  updateErrorStates(millis());
  updateStatusRgbLed(millis());
  Serial.println("[BOOT] Ready (LoRa). USB CLI: STATUS, LORA TEST, MOTOR TEST, GPS RAW, PING, RTH, STOP, CAL ...");
}

void loop() {
  sensors.update();
  pollRadioRx();
  boat.update(sensors, readBatteryMv());
  pollUsbSerialCli();

  uint32_t now = millis();
  bool loraIdle = !swamnLoraAuxSeenHigh || (digitalRead(LORA_AUX_PIN) == HIGH);
  bool wpQuiet  = (int32_t)(wpUploadQuietUntilMs - now) > 0;

  if (!wpQuiet && loraIdle &&
      (((now - lastTelemetryMs >= TELEMETRY_LORA_MS) && (now - lastRxAnyMs >= 100UL) && (now - lastAnyTxMs >= 80UL)) ||
       (now - lastTelemetryMs >= 1200UL))) {
    lastTelemetryMs = now;
    sendTelemetry();
  } else if (!wpQuiet && loraIdle && (now - lastRxAnyMs >= 100UL) && (now - lastTelemetryMs >= 80UL) && (now - lastAnyTxMs >= 80UL)) {
    if ((sensors.calSpinActive && (now - lastCalSendMs >= 500)) || calInfoDirty) {
      calInfoDirty  = false;
      lastCalSendMs = now;
      sendCalStatus();
    } else if (boat.homeInfoDirty) {
      sendHomeInfo();
    } else if (boat.fsInfoDirty || (now - lastFsInfoMs >= FAILSAFE_LORA_MS)) {
      sendFailsafeInfo();
    }
  }

  updateErrorStates(now);
  updateStatusRgbLed(now);
}
