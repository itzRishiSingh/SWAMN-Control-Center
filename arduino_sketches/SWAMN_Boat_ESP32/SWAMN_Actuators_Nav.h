#pragma once
/*
  SWAMN_Actuators_Nav.h — BTS7960 Slew-Limited Motors, PID Autonomy
                          (RTH, Loiter, Mission, Geofence) & Failsafe
  ===================================================================
  Zero external libraries required; supports ESP32 Core v2.x & v3.x.
*/

#include <Arduino.h>
#include <Preferences.h>
#include <math.h>
#include "SWAMN_Config.h"
#include "SWAMN_GNSS_Compass.h"

#ifndef ESP_ARDUINO_VERSION_MAJOR
#define ESP_ARDUINO_VERSION_MAJOR 2
#endif

struct NavWaypoint {
  double lat;
  double lon;
};

enum NavMode : uint8_t {
  NAV_MANUAL   = 0,
  NAV_RTH      = 1,
  NAV_LOITER   = 2,
  NAV_MISSION  = 3,
  NAV_HDG_HOLD = 4,
  NAV_CRUISE   = 5,
  NAV_ORBIT    = 6,
};

struct SimplePid {
  float kp, ki, kd;
  float outLimit;
  float intLimit;
  float integral = 0.0f;
  float prevErr  = 0.0f;
  bool  hasPrev  = false;

  void reset() {
    integral = 0.0f;
    prevErr  = 0.0f;
    hasPrev  = false;
  }

  float compute(float err, float dtSec) {
    if (dtSec <= 0.001f) dtSec = 0.25f;
    else if (dtSec > 1.0f) dtSec = 1.0f;
    integral += err * dtSec;
    if (integral >  intLimit) integral =  intLimit;
    if (integral < -intLimit) integral = -intLimit;

    float deriv = hasPrev ? ((err - prevErr) / dtSec) : 0.0f;
    prevErr = err;
    hasPrev = true;

    float out = kp * err + ki * integral + kd * deriv;
    if (out >  outLimit) out =  outLimit;
    if (out < -outLimit) out = -outLimit;
    return out;
  }
};

class SwamnBoatControl {
public:
  // Motor speeds (-100..100)
  float leftCurrent  = 0.0f;
  float rightCurrent = 0.0f;
  float leftTarget   = 0.0f;
  float rightTarget  = 0.0f;

  // Autonomy & safety state
  NavMode  navMode       = NAV_MANUAL;
  bool     estopLatched  = false;
  uint32_t lastLinkRxMs  = 0;
  uint32_t lastDriveMs   = 0;
  uint32_t lastUserCmdMs = 0;

  // Failsafe config & extra mode state
  FailsafeConfigPayload fsCfg = {
    DEFAULT_IDLE_RTH_S,
    DEFAULT_LINK_RTH_S,
    DEFAULT_VBAT_RTH_MV,
    0,
    DEFAULT_FS_FLAGS
  };
  uint8_t  lastFsReason   = FS_REASON_NONE;
  float    holdHeadingDeg = 0.0f;
  float    holdSpeedPct   = HDG_HOLD_DEFAULT_SPEED;
  float    orbitRadM      = ORBIT_DEFAULT_RADIUS_M;
  bool     fsInfoDirty    = false;
  bool     homeInfoDirty  = false;

  // Home & Geofence
  bool   homeSet        = false;
  bool   homeHeadingSet = false;
  double homeLat        = 0.0;
  double homeLon        = 0.0;
  float  homeHeadingDeg = 0.0f;

  double anchorLat    = 0.0;
  double anchorLon    = 0.0;
  float  loiterRadM   = 2.0f;
  bool   loiterHolding = false;

  bool   fenceActive  = false;
  bool   fenceBreach  = false;
  double fenceLat     = 0.0;
  double fenceLon     = 0.0;
  float  fenceRadM    = 60.0f;
  float  lastFenceDistM = 0.0f;

  // Waypoint Mission
  NavWaypoint waypoints[MAX_WAYPOINTS];
  uint8_t  wpTotal = 0;
  uint8_t  wpIndex = 0;
  uint32_t wpMask  = 0;

  void begin() {
    // 1. Safe-boot motor enables LOW first
    pinMode(LEFT_REN_PIN, OUTPUT);  digitalWrite(LEFT_REN_PIN, LOW);
    pinMode(LEFT_LEN_PIN, OUTPUT);  digitalWrite(LEFT_LEN_PIN, LOW);
    pinMode(RIGHT_REN_PIN, OUTPUT); digitalWrite(RIGHT_REN_PIN, LOW);
    pinMode(RIGHT_LEN_PIN, OUTPUT); digitalWrite(RIGHT_LEN_PIN, LOW);

    attachLedc(LEFT_RPWM_PIN,  0, MOTOR_PWM_FREQ_HZ, MOTOR_PWM_RES_BITS);
    attachLedc(LEFT_LPWM_PIN,  1, MOTOR_PWM_FREQ_HZ, MOTOR_PWM_RES_BITS);
    attachLedc(RIGHT_RPWM_PIN, 2, MOTOR_PWM_FREQ_HZ, MOTOR_PWM_RES_BITS);
    attachLedc(RIGHT_LPWM_PIN, 3, MOTOR_PWM_FREQ_HZ, MOTOR_PWM_RES_BITS);
    applyMotorPwm(0.0f, 0.0f);

    digitalWrite(LEFT_REN_PIN, HIGH);
    digitalWrite(LEFT_LEN_PIN, HIGH);
    digitalWrite(RIGHT_REN_PIN, HIGH);
    digitalWrite(RIGHT_LEN_PIN, HIGH);

    loadHome();
    loadFailsafeCfg();
    uint32_t now = millis();
    lastLinkRxMs  = now;
    lastDriveMs   = now;
    lastUserCmdMs = now;
    lastSlewMs    = now;
    lastNavMs     = now;
  }

  void markLinkAlive() {
    lastLinkRxMs = millis();
  }

  void markUserCmd(bool clearReason = false) {
    lastUserCmdMs = millis();
    if (clearReason && lastFsReason != FS_REASON_NONE) {
      lastFsReason = FS_REASON_NONE;
      fsInfoDirty  = true;
    }
  }

  uint8_t getExtraMode() const {
    if (navMode == NAV_HDG_HOLD) return EXTRA_MODE_HDG_HOLD;
    if (navMode == NAV_CRUISE)   return EXTRA_MODE_CRUISE;
    if (navMode == NAV_ORBIT)    return EXTRA_MODE_ORBIT;
    return EXTRA_MODE_NONE;
  }

  void setManualDrive(int8_t left, int8_t right, bool estop) {
    lastLinkRxMs = millis();
    lastDriveMs  = millis();
    if (estop) {
      emergencyStop();
      return;
    }
    if (left == 0 && right == 0) {
      if (navMode == NAV_MANUAL) {
        leftTarget  = 0.0f;
        rightTarget = 0.0f;
      }
      return;
    }
    estopLatched = false;
    markUserCmd(true);
    if (navMode != NAV_MANUAL) {
      navMode = NAV_MANUAL;
      fsInfoDirty = true;
      Serial.println("[NAV] Manual stick override -> autonomous cancelled.");
    }
    float l = constrain((float)left,  -100.0f, 100.0f);
    float r = constrain((float)right, -100.0f, 100.0f);
    if (fsCfg.motor_trim > 0) {
      r *= (1.0f - (float)fsCfg.motor_trim * 0.01f);
    } else if (fsCfg.motor_trim < 0) {
      l *= (1.0f + (float)fsCfg.motor_trim * 0.01f);
    }
    leftTarget  = constrain(l, -100.0f, 100.0f);
    rightTarget = constrain(r, -100.0f, 100.0f);
  }

  void emergencyStop() {
    navMode       = NAV_MANUAL;
    wpTurnPhase   = WP_TURN_NONE;
    rthAlignPhase = RTH_ALIGN_NONE;
    hasWpPivotErr = false;
    hasRthAlignErr = false;
    estopLatched  = true;
    leftTarget   = 0.0f;
    rightTarget  = 0.0f;
    leftCurrent  = 0.0f;
    rightCurrent = 0.0f;
    applyMotorPwm(0.0f, 0.0f);
    markUserCmd(true);
    fsInfoDirty  = true;
    Serial.println("[SAFETY] EMERGENCY STOP executed.");
  }

  // ── Autonomous / Geofence / Failsafe Commands ────────────────────
  bool setHome(double lat, double lon, bool hasHeading = false, float headingDeg = 0.0f) {
    if (fabs(lat) < 0.0001 && fabs(lon) < 0.0001) return false;
    homeLat = lat;
    homeLon = lon;
    homeSet = true;
    if (hasHeading && isfinite(headingDeg)) {
      homeHeadingDeg = fmodf(fmodf(headingDeg, 360.0f) + 360.0f, 360.0f);
      homeHeadingSet = true;
    } else {
      homeHeadingSet = false;
    }
    saveHome();
    homeInfoDirty = true;
    Serial.printf("[HOME] Saved %.6f, %.6f (hdg=%.1f set=%d)\n",
                  homeLat, homeLon, homeHeadingDeg, homeHeadingSet ? 1 : 0);
    return true;
  }

  bool startRth(uint8_t reason = FS_REASON_NONE) {
    if (!homeSet) return false;
    estopLatched   = false;
    navMode        = NAV_RTH;
    rthAlignPhase  = RTH_ALIGN_NONE;
    wpTurnPhase    = WP_TURN_NONE;
    hasWpPivotErr  = false;
    hasRthAlignErr = false;
    navPid         = {1.2f, 0.008f, 0.15f, 60.0f, 500.0f};
    navPid.reset();
    lastFsReason   = reason;
    fsInfoDirty    = true;
    Serial.printf("[RTH] Engaged (reason=%u) -> returning home.\n", (unsigned)reason);
    return true;
  }

  bool startLoiter(double lat, double lon, float radiusM) {
    if (fabs(lat) < 0.0001 && fabs(lon) < 0.0001) return false;
    estopLatched = false;
    anchorLat     = lat;
    anchorLon     = lon;
    loiterRadM    = fmaxf(1.0f, radiusM);
    loiterHolding = false;
    navMode       = NAV_LOITER;
    navPid       = {0.8f, 0.003f, 0.10f, 45.0f, 300.0f};
    navPid.reset();
    fsInfoDirty  = true;
    Serial.printf("[LOITER] Anchor set at %.6f, %.6f (r=%.1fm)\n", anchorLat, anchorLon, loiterRadM);
    return true;
  }

  bool startHeadingHold(float targetDeg, float speedPct, const SwamnSensors &sensors) {
    if (!sensors.compassOk && !sensors.isFixValid()) return false;
    estopLatched   = false;
    holdHeadingDeg = (targetDeg < 0.0f) ? sensors.fusedHeadingDeg
                                        : fmodf(fmodf(targetDeg, 360.0f) + 360.0f, 360.0f);
    holdSpeedPct   = constrain(speedPct, 0.0f, 100.0f);
    navMode        = NAV_HDG_HOLD;
    navPid         = {0.9f, 0.004f, 0.12f, 50.0f, 300.0f};
    navPid.reset();
    fsInfoDirty    = true;
    Serial.printf("[HDG_HOLD] Target=%.1f deg @ %.0f%%\n", holdHeadingDeg, holdSpeedPct);
    return true;
  }

  bool startCruise(float speedPct, const SwamnSensors &sensors) {
    if (!sensors.compassOk && !sensors.isFixValid()) return false;
    estopLatched   = false;
    holdHeadingDeg = sensors.fusedHeadingDeg;
    holdSpeedPct   = (speedPct > 0.0f) ? constrain(speedPct, 10.0f, 100.0f) : CRUISE_DEFAULT_SPEED;
    navMode        = NAV_CRUISE;
    navPid         = {0.9f, 0.004f, 0.12f, 50.0f, 300.0f};
    navPid.reset();
    fsInfoDirty    = true;
    Serial.printf("[CRUISE] Locked %.1f deg @ %.0f%%\n", holdHeadingDeg, holdSpeedPct);
    return true;
  }

  bool startOrbit(double lat, double lon, float radiusM) {
    if (fabs(lat) < 0.0001 && fabs(lon) < 0.0001) return false;
    estopLatched = false;
    anchorLat    = lat;
    anchorLon    = lon;
    orbitRadM    = (radiusM > 0.0f) ? fmaxf(3.0f, radiusM) : ORBIT_DEFAULT_RADIUS_M;
    navMode      = NAV_ORBIT;
    navPid       = {1.0f, 0.005f, 0.12f, 55.0f, 350.0f};
    navPid.reset();
    fsInfoDirty  = true;
    Serial.printf("[ORBIT] Center %.6f, %.6f (r=%.1fm)\n", anchorLat, anchorLon, orbitRadM);
    return true;
  }

  void setTrim(int8_t trim) {
    fsCfg.motor_trim = (int8_t)constrain((int)trim, -20, 20);
    saveFailsafeCfg();
    fsInfoDirty = true;
    Serial.printf("[TRIM] Motor trim = %d\n", (int)fsCfg.motor_trim);
  }

  void setFailsafeConfig(const FailsafeConfigPayload &cfg) {
    fsCfg.idle_rth_s  = cfg.idle_rth_s;
    fsCfg.link_rth_s  = cfg.link_rth_s;
    fsCfg.vbat_rth_mv = cfg.vbat_rth_mv;
    fsCfg.motor_trim  = (int8_t)constrain((int)cfg.motor_trim, -20, 20);
    fsCfg.flags       = cfg.flags & (FS_FLAG_AUTO_HOME | FS_FLAG_MISSION_RTH | FS_FLAG_MISSION_LOOP | FS_FLAG_GPS_LOSS_HOLD);
    saveFailsafeCfg();
    fsInfoDirty = true;
    Serial.printf("[FS] Config: idle=%us link=%us vbat=%umV trim=%d flags=0x%02X\n",
                  fsCfg.idle_rth_s, fsCfg.link_rth_s, fsCfg.vbat_rth_mv,
                  (int)fsCfg.motor_trim, fsCfg.flags);
  }

  void setMissionFlags(bool hasRthEnd, bool rthEnd, bool hasLoop, bool loop) {
    uint8_t nf = fsCfg.flags;
    if (hasRthEnd) {
      if (rthEnd) nf |= FS_FLAG_MISSION_RTH;
      else        nf &= ~FS_FLAG_MISSION_RTH;
    }
    if (hasLoop) {
      if (loop) nf |= FS_FLAG_MISSION_LOOP;
      else      nf &= ~FS_FLAG_MISSION_LOOP;
    }
    if (nf != fsCfg.flags) {
      fsCfg.flags = nf;
      saveFailsafeCfg();
      fsInfoDirty = true;
    }
  }

  void clearWaypoints() {
    wpTotal       = 0;
    wpIndex       = 0;
    wpMask        = 0;
    wpTurnPhase   = WP_TURN_NONE;
    hasWpPivotErr = false;
    if (navMode == NAV_MISSION) {
      navMode = NAV_MANUAL;
      leftTarget = rightTarget = 0.0f;
      fsInfoDirty = true;
    }
  }

  bool setWaypoint(uint8_t idx, uint8_t total, double lat, double lon) {
    if (idx >= MAX_WAYPOINTS || total > MAX_WAYPOINTS) return false;
    if (total > 0 && idx >= total) return false;
    if (!isfinite(lat) || !isfinite(lon) || fabs(lat) > 90.0 || fabs(lon) > 180.0) return false;
    if (fabs(lat) < 0.0001 && fabs(lon) < 0.0001) return false;
    waypoints[idx] = { lat, lon };
    wpMask |= (1UL << idx);
    if (total > 0) wpTotal = total;
    else if (idx + 1 > wpTotal) wpTotal = idx + 1;
    return true;
  }

  bool startMission() {
    if (wpTotal == 0 || wpTotal > MAX_WAYPOINTS) return false;
    uint32_t expectedMask = (wpTotal == 32) ? 0xFFFFFFFFUL : ((1UL << wpTotal) - 1UL);
    if ((wpMask & expectedMask) != expectedMask) {
      Serial.printf("[MISSION] Incomplete waypoints (mask=0x%08lX expected=0x%08lX).\n",
                    (unsigned long)wpMask, (unsigned long)expectedMask);
      return false;
    }
    estopLatched   = false;
    wpIndex        = 0;
    wpTurnPhase    = WP_TURN_NONE;
    rthAlignPhase  = RTH_ALIGN_NONE;
    hasWpPivotErr  = false;
    hasRthAlignErr = false;
    navMode      = NAV_MISSION;
    navPid       = {1.0f, 0.005f, 0.12f, 55.0f, 400.0f};
    navPid.reset();
    fsInfoDirty  = true;
    Serial.printf("[MISSION] Started %u waypoints.\n", wpTotal);
    return true;
  }

  void setGeofence(bool active, double lat, double lon, float radiusM) {
    fenceActive = active;
    fenceBreach = false;
    if (active) {
      fenceLat  = lat;
      fenceLon  = lon;
      fenceRadM = fmaxf(5.0f, radiusM);
      Serial.printf("[FENCE] Armed @ %.6f, %.6f r=%.1fm\n", fenceLat, fenceLon, fenceRadM);
    } else {
      Serial.println("[FENCE] Disabled.");
    }
  }

  // ── Main Non-Blocking Update Loop ────────────────────────────────
  void update(const SwamnSensors &sensors, uint16_t vbatMv = 0) {
    uint32_t now = millis();

    // 1. 50 Hz motor slew limiter
    if (now - lastSlewMs >= 20) {
      float dt = (now - lastSlewMs) * 0.001f;
      lastSlewMs = now;
      if (estopLatched) {
        leftCurrent = rightCurrent = leftTarget = rightTarget = 0.0f;
        applyMotorPwm(0.0f, 0.0f);
      } else {
        float maxD = MOTOR_SLEW_PCT_PER_SEC * dt;
        leftCurrent  += constrain(leftTarget  - leftCurrent,  -maxD, maxD);
        rightCurrent += constrain(rightTarget - rightCurrent, -maxD, maxD);
        applyMotorPwm(leftCurrent, rightCurrent);
      }
    }

    // 2. Smart Auto-Home on solid GNSS fix
    if ((fsCfg.flags & FS_FLAG_AUTO_HOME) && !homeSet &&
        sensors.isFixValid() && sensors.sats >= AUTO_HOME_MIN_SATS &&
        sensors.hdop > 0.0f && sensors.hdop <= AUTO_HOME_MAX_HDOP) {
      double curLat = (fabs(sensors.smoothLat) > 0.0001) ? sensors.smoothLat : sensors.lat;
      double curLon = (fabs(sensors.smoothLon) > 0.0001) ? sensors.smoothLon : sensors.lon;
      bool hasHdg   = sensors.compassOk && isfinite(sensors.fusedHeadingDeg);
      if (setHome(curLat, curLon, hasHdg, sensors.fusedHeadingDeg)) {
        fsInfoDirty = true;
        Serial.println("[AUTO-HOME] Solid GNSS fix captured as Home.");
      }
    }

    // 3. Safety watchdogs
    if (navMode == NAV_MANUAL) {
      if ((now - lastDriveMs > COMMAND_STOP_MS) && (fabsf(leftTarget) > 0.1f || fabsf(rightTarget) > 0.1f)) {
        leftTarget  = 0.0f;
        rightTarget = 0.0f;
        Serial.printf("[WATCHDOG] Drive silence > %lus -> cutting throttle.\n",
                      (unsigned long)(COMMAND_STOP_MS / 1000UL));
      }
    }

    // Link-lost RTH (applies in manual, loiter, heading-hold, cruise, orbit)
    if (!estopLatched && homeSet && fsCfg.link_rth_s > 0 &&
        navMode != NAV_RTH && navMode != NAV_MISSION &&
        (now - lastLinkRxMs >= (uint32_t)fsCfg.link_rth_s * 1000UL)) {
      bool farEnough = true;
      if (sensors.isFixValid()) {
        double curLat = (fabs(sensors.smoothLat) > 0.0001) ? sensors.smoothLat : sensors.lat;
        double curLon = (fabs(sensors.smoothLon) > 0.0001) ? sensors.smoothLon : sensors.lon;
        if (SwamnGeo::haversineM(curLat, curLon, homeLat, homeLon) <= IDLE_RTH_MIN_DIST_M) {
          farEnough = false;
        }
      }
      if (farEnough) {
        Serial.printf("[WATCHDOG] Link lost > %us -> launching onboard RTH!\n", fsCfg.link_rth_s);
        startRth(FS_REASON_LINK_LOST);
      } else if (navMode != NAV_MANUAL) {
        navMode = NAV_MANUAL;
        leftTarget = rightTarget = 0.0f;
        fsInfoDirty = true;
      }
    }

    // 5-Minute No-Command Idle Auto-RTH (applies in NAV_MANUAL only when > 5m from Home)
    if (fsCfg.idle_rth_s > 0 && !estopLatched && homeSet && navMode == NAV_MANUAL &&
        sensors.isFixValid() && (now - lastUserCmdMs >= (uint32_t)fsCfg.idle_rth_s * 1000UL)) {
      double curLat = (fabs(sensors.smoothLat) > 0.0001) ? sensors.smoothLat : sensors.lat;
      double curLon = (fabs(sensors.smoothLon) > 0.0001) ? sensors.smoothLon : sensors.lon;
      double dist = SwamnGeo::haversineM(curLat, curLon, homeLat, homeLon);
      if (dist > IDLE_RTH_MIN_DIST_M) {
        Serial.printf("[FAILSAFE] User idle >= %us (dist=%.1fm) -> launching RTH!\n",
                      fsCfg.idle_rth_s, dist);
        startRth(FS_REASON_IDLE_5MIN);
      }
    }

    // Low-battery RTH (debounced >3s)
    if (fsCfg.vbat_rth_mv > 0 && vbatMv >= VBAT_RTH_MIN_VALID_MV && vbatMv <= fsCfg.vbat_rth_mv) {
      if (lowVbatStartMs == 0) lowVbatStartMs = now;
      if ((now - lowVbatStartMs > VBAT_RTH_HOLD_MS) && !estopLatched && homeSet && navMode != NAV_RTH) {
        bool farEnough = true;
        if (sensors.isFixValid()) {
          double curLat = (fabs(sensors.smoothLat) > 0.0001) ? sensors.smoothLat : sensors.lat;
          double curLon = (fabs(sensors.smoothLon) > 0.0001) ? sensors.smoothLon : sensors.lon;
          if (SwamnGeo::haversineM(curLat, curLon, homeLat, homeLon) <= IDLE_RTH_MIN_DIST_M) {
            farEnough = false;
          }
        }
        if (farEnough) {
          Serial.printf("[FAILSAFE] Low battery (%umV <= %umV) -> launching RTH!\n",
                        vbatMv, fsCfg.vbat_rth_mv);
          startRth(FS_REASON_LOW_VBAT);
        }
      }
    } else {
      lowVbatStartMs = 0;
    }

    // 4. Autonomous navigation & geofence loop (4 Hz)
    if (now - lastNavMs >= NAV_LOOP_MS) {
      float dtSec = (now - lastNavMs) * 0.001f;
      lastNavMs = now;
      updateGeofence(sensors);
      updateNavigation(sensors, dtSec);
    }
  }

private:
  SimplePid navPid = {1.2f, 0.008f, 0.15f, 60.0f, 500.0f};
  uint32_t  lastSlewMs     = 0;
  uint32_t  lastNavMs      = 0;
  uint32_t  lowVbatStartMs = 0;

  // Non-blocking stop -> pivot state for waypoints & RTH home-heading alignment
  enum WpTurnPhase : uint8_t { WP_TURN_NONE = 0, WP_TURN_PAUSE = 1, WP_TURN_PIVOT = 2 };
  enum RthAlignPhase : uint8_t { RTH_ALIGN_NONE = 0, RTH_ALIGN_PAUSE = 1, RTH_ALIGN_PIVOT = 2 };
  WpTurnPhase   wpTurnPhase       = WP_TURN_NONE;
  uint32_t      wpTurnStartMs     = 0;
  float         wpTurnTargetDeg   = 0.0f;
  float         prevWpPivotErr    = 0.0f;
  bool          hasWpPivotErr     = false;
  RthAlignPhase rthAlignPhase     = RTH_ALIGN_NONE;
  uint32_t      rthAlignStartMs   = 0;
  float         prevRthAlignErr   = 0.0f;
  bool          hasRthAlignErr    = false;

  void setFsReason(uint8_t reason) {
    if (lastFsReason != reason) {
      lastFsReason = reason;
      fsInfoDirty  = true;
    }
  }

  void attachLedc(int pin, int ch, uint32_t freq, uint8_t bits) {
#if ESP_ARDUINO_VERSION_MAJOR >= 3
    (void)ch;
    ledcAttach(pin, freq, bits);
#else
    ledcSetup(ch, freq, bits);
    ledcAttachPin(pin, ch);
#endif
  }

  void writeLedc(int pin, int ch, uint32_t duty) {
#if ESP_ARDUINO_VERSION_MAJOR >= 3
    (void)ch;
    ledcWrite(pin, duty);
#else
    ledcWrite(ch, duty);
#endif
  }

  void writeMotorSide(int rPin, int lPin, int rCh, int lCh, float pct) {
    float c = constrain(pct, -100.0f, 100.0f);
    uint8_t duty = (uint8_t)(fabsf(c) * 2.55f + 0.5f);
    if (c > 1.0f) {
      writeLedc(rPin, rCh, duty);
      writeLedc(lPin, lCh, 0);
    } else if (c < -1.0f) {
      writeLedc(rPin, rCh, 0);
      writeLedc(lPin, lCh, duty);
    } else {
      writeLedc(rPin, rCh, 0);
      writeLedc(lPin, lCh, 0);
    }
  }

  void applyMotorPwm(float leftPct, float rightPct) {
    writeMotorSide(LEFT_RPWM_PIN,  LEFT_LPWM_PIN,  0, 1, leftPct);
    writeMotorSide(RIGHT_RPWM_PIN, RIGHT_LPWM_PIN, 2, 3, rightPct);
  }

  void loadHome() {
    Preferences p;
    if (p.begin("swamn_home", true)) {
      homeSet        = p.getBool("set", false);
      homeLat        = p.getDouble("lat", 0.0);
      homeLon        = p.getDouble("lon", 0.0);
      homeHeadingSet = p.getBool("hdg_set", false);
      homeHeadingDeg = p.getFloat("hdg", 0.0f);
      p.end();
      if (homeSet) {
        Serial.printf("[HOME] Loaded NVS: %.6f, %.6f (hdg=%.1f set=%d)\n",
                      homeLat, homeLon, homeHeadingDeg, homeHeadingSet ? 1 : 0);
      }
    }
  }

  void saveHome() {
    Preferences p;
    if (p.begin("swamn_home", false)) {
      p.putBool("set",     homeSet);
      p.putDouble("lat",   homeLat);
      p.putDouble("lon",   homeLon);
      p.putBool("hdg_set", homeHeadingSet);
      p.putFloat("hdg",    homeHeadingDeg);
      p.end();
    }
  }

  void loadFailsafeCfg() {
    fsCfg.idle_rth_s  = DEFAULT_IDLE_RTH_S;
    fsCfg.link_rth_s  = DEFAULT_LINK_RTH_S;
    fsCfg.vbat_rth_mv = DEFAULT_VBAT_RTH_MV;
    fsCfg.motor_trim  = 0;
    fsCfg.flags       = DEFAULT_FS_FLAGS;
    Preferences p;
    if (p.begin("swamn_fs", true)) {
      fsCfg.idle_rth_s  = p.getUShort("idle_s", DEFAULT_IDLE_RTH_S);
      fsCfg.link_rth_s  = p.getUShort("link_s", DEFAULT_LINK_RTH_S);
      fsCfg.vbat_rth_mv = p.getUShort("vbat_mv", DEFAULT_VBAT_RTH_MV);
      int8_t tr         = (int8_t)p.getChar("trim", 0);
      fsCfg.motor_trim  = (int8_t)constrain((int)tr, -20, 20);
      fsCfg.flags       = p.getUChar("flags", DEFAULT_FS_FLAGS) &
                          (FS_FLAG_AUTO_HOME | FS_FLAG_MISSION_RTH | FS_FLAG_MISSION_LOOP | FS_FLAG_GPS_LOSS_HOLD);
      p.end();
      Serial.printf("[FS] Loaded NVS: idle=%us link=%us vbat=%umV trim=%d flags=0x%02X\n",
                    fsCfg.idle_rth_s, fsCfg.link_rth_s, fsCfg.vbat_rth_mv,
                    (int)fsCfg.motor_trim, fsCfg.flags);
    }
  }

  void saveFailsafeCfg() {
    Preferences p;
    if (p.begin("swamn_fs", false)) {
      p.putUShort("idle_s",  fsCfg.idle_rth_s);
      p.putUShort("link_s",  fsCfg.link_rth_s);
      p.putUShort("vbat_mv", fsCfg.vbat_rth_mv);
      p.putChar("trim",      fsCfg.motor_trim);
      p.putUChar("flags",    fsCfg.flags);
      p.end();
    }
  }

  void updateGeofence(const SwamnSensors &sensors) {
    if (!fenceActive || !sensors.isFixValid()) {
      fenceBreach = false;
      return;
    }
    double curLat = (fabs(sensors.smoothLat) > 0.0001) ? sensors.smoothLat : sensors.lat;
    double curLon = (fabs(sensors.smoothLon) > 0.0001) ? sensors.smoothLon : sensors.lon;
    lastFenceDistM = (float)SwamnGeo::haversineM(curLat, curLon, fenceLat, fenceLon);
    if (lastFenceDistM > fenceRadM) {
      bool wasBreach = fenceBreach;
      fenceBreach = true;
      if (estopLatched) {
        navMode = NAV_MANUAL;
        leftTarget = rightTarget = 0.0f;
      } else if (navMode != NAV_RTH) {
        if (!wasBreach) {
          Serial.printf("[FENCE] Breach (%.1fm > %.1fm)!\n", lastFenceDistM, fenceRadM);
        }
        if (homeSet) {
          startRth(FS_REASON_GEOFENCE);
        } else if (!wasBreach || navMode != NAV_MANUAL) {
          // Stop autonomous mode or initial manual breach once; allow manual recovery steering inward
          navMode = NAV_MANUAL;
          leftTarget = rightTarget = 0.0f;
          setFsReason(FS_REASON_GEOFENCE);
        }
      }
    } else if (lastFenceDistM <= fmaxf(0.0f, fenceRadM - 2.0f)) {
      fenceBreach = false;
    }
  }

  void steerTowardHeading(float curHdg, float desiredDeg, float baseSpeed, float dtSec,
                          bool allowReverse = false) {
    float err = SwamnGeo::signedAngleError(desiredDeg, curHdg);
    if (baseSpeed <= 0.5f) {
      if (fabsf(err) <= 3.0f) {
        leftTarget = rightTarget = 0.0f;
        return;
      }
      // Aggressive counter-rotating spin in place (up to +50% / -50%)
      float spin = (fabsf(err) > 20.0f) ? 50.0f : constrain(fabsf(err) * 2.0f, 30.0f, 50.0f);
      if (err > 0.0f) {
        leftTarget  =  spin;
        rightTarget = -spin;
      } else {
        leftTarget  = -spin;
        rightTarget =  spin;
      }
      return;
    }

    // Reverse positioning correction when target is behind the boat (|err| > 125 deg)
    if (allowReverse && fabsf(err) > 125.0f) {
      float revErr  = SwamnGeo::signedAngleError(err, 180.0f);
      float revBase = -fminf(baseSpeed, 45.0f);
      navPid.reset();
      float revCorr = constrain(navPid.kp * revErr, -45.0f, 45.0f);
      leftTarget    = constrain(revBase + revCorr, -100.0f, 100.0f);
      rightTarget   = constrain(revBase - revCorr, -100.0f, 100.0f);
      return;
    }

    // Aggressive counter-rotating turn (+50% left, -50% right for right turn)
    if (fabsf(err) > 45.0f) {
      navPid.reset();
      if (err > 0.0f) {
        leftTarget  =  50.0f;
        rightTarget = -50.0f;
      } else {
        leftTarget  = -50.0f;
        rightTarget =  50.0f;
      }
      return;
    }
    float corr  = navPid.compute(err, dtSec);
    leftTarget  = constrain(baseSpeed + corr, -100.0f, 100.0f);
    rightTarget = constrain(baseSpeed - corr, -100.0f, 100.0f);
  }

  void steerToward(double curLat, double curLon, float curHdg,
                   double tgtLat, double tgtLon, float baseSpeed, float dtSec,
                   bool allowReverse = false) {
    float desired = SwamnGeo::bearingDeg(curLat, curLon, tgtLat, tgtLon);
    steerTowardHeading(curHdg, desired, baseSpeed, dtSec, allowReverse);
  }

  void finishMission() {
    if ((fsCfg.flags & FS_FLAG_MISSION_LOOP) && wpTotal > 0) {
      wpIndex = 0;
      navPid.reset();
      fsInfoDirty = true;
      Serial.printf("[MISSION] Loop patrol -> restarting at WP 1/%u.\n", wpTotal);
    } else if ((fsCfg.flags & FS_FLAG_MISSION_RTH) && homeSet) {
      Serial.println("[MISSION] Complete -> launching auto-RTH.");
      startRth(FS_REASON_NONE);
    } else {
      navMode = NAV_MANUAL;
      leftTarget = rightTarget = 0.0f;
      fsInfoDirty = true;
      Serial.println("[MISSION] Mission complete!");
    }
  }

  void updateNavigation(const SwamnSensors &sensors, float dtSec) {
    if (navMode == NAV_MANUAL || estopLatched) return;

    float curHdg = sensors.fusedHeadingDeg;
    bool headingUsable = isfinite(curHdg) &&
                         (sensors.compassOk || sensors.speedKmph > 1.2f);

    if (navMode == NAV_HDG_HOLD || navMode == NAV_CRUISE) {
      bool gpsLossHold = (fsCfg.flags & FS_FLAG_GPS_LOSS_HOLD) &&
                         (sensors.fixesAccepted > 0) && !sensors.isFixValid();
      if (gpsLossHold || (!sensors.compassOk && !sensors.isFixValid()) || !headingUsable) {
        leftTarget = rightTarget = 0.0f;
        if (gpsLossHold) setFsReason(FS_REASON_GPS_LOSS);
        return;
      }
      if (lastFsReason == FS_REASON_GPS_LOSS && sensors.isFixValid()) {
        setFsReason(FS_REASON_NONE);
      }
      steerTowardHeading(curHdg, holdHeadingDeg, holdSpeedPct, dtSec);
      return;
    }

    if (!sensors.isFixValid()) {
      leftTarget = rightTarget = 0.0f;
      setFsReason(FS_REASON_GPS_LOSS);
      return;
    }
    if (lastFsReason == FS_REASON_GPS_LOSS) {
      setFsReason(FS_REASON_NONE);
    }

    if (!headingUsable) {
      leftTarget = rightTarget = 0.0f;
      return;
    }

    double curLat = (fabs(sensors.smoothLat) > 0.0001) ? sensors.smoothLat : sensors.lat;
    double curLon = (fabs(sensors.smoothLon) > 0.0001) ? sensors.smoothLon : sensors.lon;

    if (navMode == NAV_RTH) {
      uint32_t now = millis();
      if (rthAlignPhase == RTH_ALIGN_PAUSE) {
        leftTarget = rightTarget = 0.0f;
        if (now - rthAlignStartMs >= 800UL) {
          rthAlignPhase   = RTH_ALIGN_PIVOT;
          rthAlignStartMs = now;
          hasRthAlignErr  = false;
          Serial.printf("[RTH-ALIGN] Rotating to home heading %.1f deg\n", homeHeadingDeg);
        }
        return;
      }
      if (rthAlignPhase == RTH_ALIGN_PIVOT) {
        float err = SwamnGeo::signedAngleError(homeHeadingDeg, curHdg);
        bool crossedZero = hasRthAlignErr && (prevRthAlignErr * err <= 0.0f) && (fabsf(err) <= 45.0f);
        if (fabsf(err) <= 8.0f || crossedZero || (now - rthAlignStartMs >= 12000UL)) {
          leftTarget = rightTarget = 0.0f;
          rthAlignPhase  = RTH_ALIGN_NONE;
          hasRthAlignErr = false;
          navMode        = NAV_MANUAL;
          fsInfoDirty    = true;
          Serial.printf("[RTH-ALIGN] Done (hdg=%.1f target=%.1f err=%+.1f deg%s).\n",
                        curHdg, homeHeadingDeg, err, crossedZero ? " crossed" : "");
          return;
        }
        prevRthAlignErr = err;
        hasRthAlignErr  = true;
        float spin = (fabsf(err) > 35.0f) ? 50.0f : constrain(fabsf(err) * 1.4f, 25.0f, 45.0f);
        leftTarget  = (err > 0.0f) ?  spin : -spin;
        rightTarget = (err > 0.0f) ? -spin :  spin;
        return;
      }

      double dist = SwamnGeo::haversineM(curLat, curLon, homeLat, homeLon);
      if (dist <= ARRIVAL_RADIUS_M) {
        leftTarget = rightTarget = 0.0f;
        if (homeHeadingSet) {
          rthAlignPhase   = RTH_ALIGN_PAUSE;
          rthAlignStartMs = now;
          Serial.println("[RTH] Arrived home — pausing before heading alignment.");
        } else {
          navMode     = NAV_MANUAL;
          fsInfoDirty = true;
          Serial.println("[RTH] Arrived home.");
        }
        return;
      }
      float base = (dist > 20.0) ? RTH_BASE_SPEED_FAR :
                   (dist > 5.0)  ? RTH_BASE_SPEED_MID : RTH_BASE_SPEED_NEAR;
      steerToward(curLat, curLon, curHdg, homeLat, homeLon, base, dtSec, dist <= 12.0);
    }
    else if (navMode == NAV_LOITER) {
      double drift = SwamnGeo::haversineM(curLat, curLon, anchorLat, anchorLon);
      float holdExitM  = loiterRadM;
      float holdEnterM = fmaxf(0.5f, loiterRadM * 0.65f);
      if (loiterHolding) {
        if (drift > holdExitM) {
          loiterHolding = false;
        } else {
          leftTarget = rightTarget = 0.0f;
        }
      }
      if (!loiterHolding) {
        if (drift <= holdEnterM) {
          loiterHolding = true;
          navPid.reset();
          leftTarget = rightTarget = 0.0f;
        } else {
          float base = constrain((float)drift * 4.0f, 15.0f, 40.0f);
          steerToward(curLat, curLon, curHdg, anchorLat, anchorLon, base, dtSec, true);
        }
      }
    }
    else if (navMode == NAV_ORBIT) {
      double dist = SwamnGeo::haversineM(curLat, curLon, anchorLat, anchorLon);
      float desiredDeg = curHdg;
      if (dist >= 0.5) {
        float radialOut = SwamnGeo::bearingDeg(anchorLat, anchorLon, curLat, curLon);
        float tangentCw = fmodf(radialOut + 90.0f, 360.0f);
        float radErr    = (float)(dist - orbitRadM);
        float approach  = atan2f(radErr, fmaxf(orbitRadM * 0.6f, 4.0f)) * (180.0f / (float)M_PI);
        desiredDeg      = fmodf(tangentCw + approach + 360.0f, 360.0f);
      }
      holdHeadingDeg = desiredDeg;
      steerTowardHeading(curHdg, desiredDeg, ORBIT_DEFAULT_SPEED, dtSec);
    }
    else if (navMode == NAV_MISSION) {
      uint32_t now = millis();
      if (wpTurnPhase == WP_TURN_PAUSE) {
        leftTarget = rightTarget = 0.0f;
        if (now - wpTurnStartMs >= 1000UL) {
          wpTurnPhase   = WP_TURN_PIVOT;
          wpTurnStartMs = now;
          hasWpPivotErr = false;
          Serial.printf("[MISSION] Pivoting toward WP %u (bearing=%.1f deg)\n",
                        wpIndex + 1, wpTurnTargetDeg);
        }
        return;
      }
      if (wpTurnPhase == WP_TURN_PIVOT) {
        float err = SwamnGeo::signedAngleError(wpTurnTargetDeg, curHdg);
        bool crossedZero = hasWpPivotErr && (prevWpPivotErr * err <= 0.0f) && (fabsf(err) <= 45.0f);
        if (fabsf(err) <= 15.0f || crossedZero || (now - wpTurnStartMs >= 10000UL)) {
          leftTarget = rightTarget = 0.0f;
          wpTurnPhase   = WP_TURN_NONE;
          hasWpPivotErr = false;
          navPid.reset();
          Serial.printf("[MISSION] Pivot complete (hdg=%.1f target=%.1f%s).\n",
                        curHdg, wpTurnTargetDeg, crossedZero ? " crossed" : "");
          return;
        }
        prevWpPivotErr = err;
        hasWpPivotErr  = true;
        float spin = (fabsf(err) > 35.0f) ? 50.0f : constrain(fabsf(err) * 1.4f, 25.0f, 45.0f);
        leftTarget  = (err > 0.0f) ?  spin : -spin;
        rightTarget = (err > 0.0f) ? -spin :  spin;
        return;
      }

      if (wpIndex >= wpTotal) {
        finishMission();
        return;
      }
      double tgtLat = waypoints[wpIndex].lat;
      double tgtLon = waypoints[wpIndex].lon;
      double dist   = SwamnGeo::haversineM(curLat, curLon, tgtLat, tgtLon);
      if (dist <= ARRIVAL_RADIUS_M) {
        Serial.printf("[MISSION] Waypoint %u/%u reached — stopping.\n", wpIndex + 1, wpTotal);
        leftTarget = rightTarget = 0.0f;
        wpIndex++;
        navPid.reset();
        if (wpIndex >= wpTotal) {
          if ((fsCfg.flags & FS_FLAG_MISSION_LOOP) && wpTotal > 1) {
            wpIndex         = 0;
            wpTurnTargetDeg = SwamnGeo::bearingDeg(curLat, curLon, waypoints[0].lat, waypoints[0].lon);
            wpTurnPhase     = WP_TURN_PAUSE;
            wpTurnStartMs   = now;
            fsInfoDirty     = true;
            return;
          }
          finishMission();
          return;
        }
        wpTurnTargetDeg = SwamnGeo::bearingDeg(curLat, curLon, waypoints[wpIndex].lat, waypoints[wpIndex].lon);
        wpTurnPhase     = WP_TURN_PAUSE;
        wpTurnStartMs   = now;
        return;
      }
      float base = (dist > 10.0) ? PATROL_DEFAULT_SPEED : fmaxf(20.0f, PATROL_DEFAULT_SPEED * 0.55f);
      steerToward(curLat, curLon, curHdg, tgtLat, tgtLon, base, dtSec, dist <= ARRIVAL_RADIUS_M * 3.0);
    }
  }
};
