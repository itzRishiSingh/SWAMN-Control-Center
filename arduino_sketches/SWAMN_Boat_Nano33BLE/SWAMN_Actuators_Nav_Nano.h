#pragma once
/*
  SWAMN_Actuators_Nav.h — BTS7960 Slew-Limited Motors, PID Autonomy
                          (RTH, Loiter, Mission, Geofence) & Failsafe
  ===================================================================
  Zero external libraries required; supports ESP32 Core v2.x & v3.x.
*/

#include <Arduino.h>
#include <math.h>
#include <stdarg.h>
static inline void swamnLogf(const char *fmt, ...) {
  if (!Serial) return;
  char buf[192];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(buf, sizeof(buf), fmt, ap);
  va_end(ap);
  Serial.print(buf);
}
#include "SWAMN_Config.h"
#include "SWAMN_Sensors_Nano.h"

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
  bool     driveWatchdogTripped = false;
  bool     navHeadingBlocked    = false;
  bool     lowVbatAlert         = false;

  // Home & Geofence
  bool   homeSet      = false;
  double homeLat      = 0.0;
  double homeLon      = 0.0;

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

    analogWriteResolution(8);
    pinMode(LEFT_RPWM_PIN,  OUTPUT); analogWrite(LEFT_RPWM_PIN,  0); digitalWrite(LEFT_RPWM_PIN,  LOW);
    pinMode(LEFT_LPWM_PIN,  OUTPUT); analogWrite(LEFT_LPWM_PIN,  0); digitalWrite(LEFT_LPWM_PIN,  LOW);
    pinMode(RIGHT_RPWM_PIN, OUTPUT); analogWrite(RIGHT_RPWM_PIN, 0); digitalWrite(RIGHT_RPWM_PIN, LOW);
    pinMode(RIGHT_LPWM_PIN, OUTPUT); analogWrite(RIGHT_LPWM_PIN, 0); digitalWrite(RIGHT_LPWM_PIN, LOW);
    lastDutyLR = lastDutyLL = lastDutyRR = lastDutyRL = 0;
    motorsEnabled = false;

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
        forceStopMotors();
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

  void forceStopMotors() {
    leftTarget   = 0.0f;
    rightTarget  = 0.0f;
    leftCurrent  = 0.0f;
    rightCurrent = 0.0f;
    lastDutyLR = lastDutyLL = lastDutyRR = lastDutyRL = -1;
    applyMotorPwm(0.0f, 0.0f);
    setMotorEnables(false);
  }

  void emergencyStop() {
    navMode      = NAV_MANUAL;
    estopLatched = true;
    forceStopMotors();
    markUserCmd(true);
    fsInfoDirty  = true;
    Serial.println("[SAFETY] EMERGENCY STOP executed.");
  }

  // ── Autonomous / Geofence / Failsafe Commands ────────────────────
  bool setHome(double lat, double lon) {
    if (fabs(lat) < 0.0001 && fabs(lon) < 0.0001) return false;
    homeLat = lat;
    homeLon = lon;
    homeSet = true;
    saveHome();
    homeInfoDirty = true;
    swamnLogf("[HOME] Saved %.6f, %.6f\n", homeLat, homeLon);
    return true;
  }

  bool startRth(uint8_t reason = FS_REASON_NONE) {
    if (!homeSet) return false;
    estopLatched = false;
    navMode      = NAV_RTH;
    navPid       = {1.2f, 0.008f, 0.15f, 60.0f, 500.0f};
    navPid.reset();
    lastFsReason = reason;
    fsInfoDirty  = true;
    swamnLogf("[RTH] Engaged (reason=%u) -> returning home.\n", (unsigned)reason);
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
    swamnLogf("[LOITER] Anchor set at %.6f, %.6f (r=%.1fm)\n", anchorLat, anchorLon, loiterRadM);
    return true;
  }

  bool startHeadingHold(float targetDeg, float speedPct, const SwamnSensors &sensors) {
    if (!sensors.compassOk && !sensors.isFixValid()) return false;
    if (targetDeg < 0.0f && (!isfinite(sensors.fusedHeadingDeg) || (!sensors.compassOk && sensors.speedKmph <= 1.2f))) {
      return false;
    }
    estopLatched   = false;
    holdHeadingDeg = (targetDeg < 0.0f) ? sensors.fusedHeadingDeg
                                        : fmodf(fmodf(targetDeg, 360.0f) + 360.0f, 360.0f);
    holdSpeedPct   = constrain(speedPct, 0.0f, 100.0f);
    navMode        = NAV_HDG_HOLD;
    navPid         = {0.9f, 0.004f, 0.12f, 50.0f, 300.0f};
    navPid.reset();
    fsInfoDirty    = true;
    swamnLogf("[HDG_HOLD] Target=%.1f deg @ %.0f%%\n", holdHeadingDeg, holdSpeedPct);
    return true;
  }

  bool startCruise(float speedPct, const SwamnSensors &sensors) {
    if (!sensors.compassOk && !sensors.isFixValid()) return false;
    if (!isfinite(sensors.fusedHeadingDeg) || (!sensors.compassOk && sensors.speedKmph <= 1.2f)) {
      return false;
    }
    estopLatched   = false;
    holdHeadingDeg = sensors.fusedHeadingDeg;
    holdSpeedPct   = (speedPct > 0.0f) ? constrain(speedPct, 10.0f, 100.0f) : CRUISE_DEFAULT_SPEED;
    navMode        = NAV_CRUISE;
    navPid         = {0.9f, 0.004f, 0.12f, 50.0f, 300.0f};
    navPid.reset();
    fsInfoDirty    = true;
    swamnLogf("[CRUISE] Locked %.1f deg @ %.0f%%\n", holdHeadingDeg, holdSpeedPct);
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
    swamnLogf("[ORBIT] Center %.6f, %.6f (r=%.1fm)\n", anchorLat, anchorLon, orbitRadM);
    return true;
  }

  void setTrim(int8_t trim) {
    fsCfg.motor_trim = (int8_t)constrain((int)trim, -20, 20);
    saveFailsafeCfg();
    fsInfoDirty = true;
    swamnLogf("[TRIM] Motor trim = %d\n", (int)fsCfg.motor_trim);
  }

  void setFailsafeConfig(const FailsafeConfigPayload &cfg) {
    fsCfg.idle_rth_s  = cfg.idle_rth_s;
    fsCfg.link_rth_s  = cfg.link_rth_s;
    fsCfg.vbat_rth_mv = cfg.vbat_rth_mv;
    fsCfg.motor_trim  = (int8_t)constrain((int)cfg.motor_trim, -20, 20);
    fsCfg.flags       = cfg.flags & (FS_FLAG_AUTO_HOME | FS_FLAG_MISSION_RTH | FS_FLAG_MISSION_LOOP | FS_FLAG_GPS_LOSS_HOLD);
    saveFailsafeCfg();
    fsInfoDirty = true;
    swamnLogf("[FS] Config: idle=%us link=%us vbat=%umV trim=%d flags=0x%02X\n",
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
    wpTotal = 0;
    wpIndex = 0;
    wpMask  = 0;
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
      swamnLogf("[MISSION] Incomplete waypoints (mask=0x%08lX expected=0x%08lX).\n",
                    (unsigned long)wpMask, (unsigned long)expectedMask);
      return false;
    }
    estopLatched = false;
    wpIndex      = 0;
    navMode      = NAV_MISSION;
    navPid       = {1.0f, 0.005f, 0.12f, 55.0f, 400.0f};
    navPid.reset();
    fsInfoDirty  = true;
    swamnLogf("[MISSION] Started %u waypoints.\n", wpTotal);
    return true;
  }

  void setGeofence(bool active, double lat, double lon, float radiusM) {
    fenceActive = active;
    fenceBreach = false;
    if (active) {
      fenceLat  = lat;
      fenceLon  = lon;
      fenceRadM = fmaxf(5.0f, radiusM);
      swamnLogf("[FENCE] Armed @ %.6f, %.6f r=%.1fm\n", fenceLat, fenceLon, fenceRadM);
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
      if (estopLatched || (navMode == NAV_MANUAL && fabsf(leftTarget) <= 1.0f && fabsf(rightTarget) <= 1.0f)) {
        forceStopMotors();
      } else {
        float maxD = MOTOR_SLEW_PCT_PER_SEC * dt;
        leftCurrent  += constrain(leftTarget  - leftCurrent,  -maxD, maxD);
        rightCurrent += constrain(rightTarget - rightCurrent, -maxD, maxD);
        applyMotorPwm(leftCurrent, rightCurrent);
      }
    }

    // 2. Smart Auto-Home on solid GNSS fix
    // Note: UBX-NAV-PVT reports 3D pDOP (gated in sensors) and leaves hdop=0.0f unless GGA arrives.
    bool hdopOk = (sensors.hdop <= 0.0f) || (sensors.hdop <= AUTO_HOME_MAX_HDOP);
    if ((fsCfg.flags & FS_FLAG_AUTO_HOME) && !homeSet &&
        sensors.isFixValid() && sensors.sats >= AUTO_HOME_MIN_SATS && hdopOk) {
      double curLat = (fabs(sensors.smoothLat) > 0.0001) ? sensors.smoothLat : sensors.lat;
      double curLon = (fabs(sensors.smoothLon) > 0.0001) ? sensors.smoothLon : sensors.lon;
      if (setHome(curLat, curLon)) {
        fsInfoDirty = true;
        Serial.println("[AUTO-HOME] Solid GNSS fix captured as Home.");
      }
    }

    // 3. Safety watchdogs
    if (navMode == NAV_MANUAL) {
      if ((now - lastDriveMs > COMMAND_STOP_MS) &&
          (fabsf(leftTarget) > 0.1f || fabsf(rightTarget) > 0.1f ||
           fabsf(leftCurrent) > 0.1f || fabsf(rightCurrent) > 0.1f || motorsEnabled)) {
        forceStopMotors();
        driveWatchdogTripped = true;
        Serial.println("[WATCHDOG] Drive silence > 1s -> cutting throttle & disabling H-bridges.");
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
        swamnLogf("[WATCHDOG] Link lost > %us -> launching onboard RTH!\n", fsCfg.link_rth_s);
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
        swamnLogf("[FAILSAFE] User idle >= %us (dist=%.1fm) -> launching RTH!\n",
                      fsCfg.idle_rth_s, dist);
        startRth(FS_REASON_IDLE_5MIN);
      }
    }

    // Low-battery RTH (debounced >3s)
    if (fsCfg.vbat_rth_mv > 0 && vbatMv >= VBAT_RTH_MIN_VALID_MV && vbatMv <= fsCfg.vbat_rth_mv) {
      if (lowVbatStartMs == 0) lowVbatStartMs = now;
      lowVbatAlert = ((now - lowVbatStartMs) > VBAT_RTH_HOLD_MS);
      if (lowVbatAlert && !estopLatched && homeSet && navMode != NAV_RTH) {
        bool farEnough = true;
        if (sensors.isFixValid()) {
          double curLat = (fabs(sensors.smoothLat) > 0.0001) ? sensors.smoothLat : sensors.lat;
          double curLon = (fabs(sensors.smoothLon) > 0.0001) ? sensors.smoothLon : sensors.lon;
          if (SwamnGeo::haversineM(curLat, curLon, homeLat, homeLon) <= IDLE_RTH_MIN_DIST_M) {
            farEnough = false;
          }
        }
        if (farEnough) {
          swamnLogf("[FAILSAFE] Low battery (%umV <= %umV) -> launching RTH!\n",
                        vbatMv, fsCfg.vbat_rth_mv);
          startRth(FS_REASON_LOW_VBAT);
        }
      }
    } else {
      lowVbatStartMs = 0;
      lowVbatAlert   = false;
    }

    if (navMode == NAV_MANUAL || estopLatched) {
      navHeadingBlocked = false;
    }

    // 4. Autonomous navigation & geofence loop (4 Hz)
#if TILT_SAFETY_ENABLED
    if (sensors.tiltAlert && navMode != NAV_MANUAL) {
      lastNavMs = now;
      leftTarget = rightTarget = 0.0f;
      leftCurrent = rightCurrent = 0.0f;
      applyMotorPwm(0.0f, 0.0f);
      return;
    }
#endif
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

  uint8_t   preGpsLossReason = FS_REASON_NONE;
  void setFsReason(uint8_t reason) {
    if (lastFsReason != reason) {
      lastFsReason = reason;
      fsInfoDirty  = true;
    }
  }

  float lastYawRateDps = 0.0f;
  int lastDutyLR = -1, lastDutyLL = -1, lastDutyRR = -1, lastDutyRL = -1;
  bool motorsEnabled = false;

  void setMotorEnables(bool en) {
    if (en == motorsEnabled) return;
    motorsEnabled = en;
    uint8_t lvl = en ? HIGH : LOW;
    digitalWrite(LEFT_REN_PIN,  lvl);
    digitalWrite(LEFT_LEN_PIN,  lvl);
    digitalWrite(RIGHT_REN_PIN, lvl);
    digitalWrite(RIGHT_LEN_PIN, lvl);
  }

  void writePinDuty(int pin, int duty, int &cached) {
    if (duty <= 0) {
      if (cached != 0) {
        cached = 0;
        analogWrite(pin, 0);
      }
      digitalWrite(pin, LOW);
      return;
    }
    if (duty != cached) {
      cached = duty;
      analogWrite(pin, duty);
    }
  }

  void writeMotorSide(int rPin, int lPin, int &rCached, int &lCached, float pct) {
    float c = constrain(pct, -100.0f, 100.0f);
    int duty = (int)(fabsf(c) * 2.55f + 0.5f);
    if (duty > 255) duty = 255;
    if (c > 1.0f) {
      writePinDuty(lPin, 0,    lCached);
      writePinDuty(rPin, duty, rCached);
    } else if (c < -1.0f) {
      writePinDuty(rPin, 0,    rCached);
      writePinDuty(lPin, duty, lCached);
    } else {
      writePinDuty(rPin, 0, rCached);
      writePinDuty(lPin, 0, lCached);
    }
  }

  void applyMotorPwm(float leftPct, float rightPct) {
    bool active = (fabsf(leftPct) > 1.0f) || (fabsf(rightPct) > 1.0f);
    if (!active) {
      writeMotorSide(LEFT_RPWM_PIN,  LEFT_LPWM_PIN,  lastDutyLR, lastDutyLL, 0.0f);
      writeMotorSide(RIGHT_RPWM_PIN, RIGHT_LPWM_PIN, lastDutyRR, lastDutyRL, 0.0f);
      setMotorEnables(false);
      return;
    }
    setMotorEnables(true);
    writeMotorSide(LEFT_RPWM_PIN,  LEFT_LPWM_PIN,  lastDutyLR, lastDutyLL, leftPct);
    writeMotorSide(RIGHT_RPWM_PIN, RIGHT_LPWM_PIN, lastDutyRR, lastDutyRL, rightPct);
  }

  void loadHome() {
    homeSet = false;
    homeLat = 0.0;
    homeLon = 0.0;
  }

  void saveHome() {
    // Stored in RAM on Nano 33 BLE Sense Rev2
  }

  void loadFailsafeCfg() {
    fsCfg.idle_rth_s  = DEFAULT_IDLE_RTH_S;
    fsCfg.link_rth_s  = DEFAULT_LINK_RTH_S;
    fsCfg.vbat_rth_mv = DEFAULT_VBAT_RTH_MV;
    fsCfg.motor_trim  = 0;
    fsCfg.flags       = DEFAULT_FS_FLAGS;
  }

  void saveFailsafeCfg() {
    // Stored in RAM on Nano 33 BLE Sense Rev2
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
          swamnLogf("[FENCE] Breach (%.1fm > %.1fm)!\n", lastFenceDistM, fenceRadM);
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

  void steerTowardHeading(float curHdg, float desiredDeg, float baseSpeed, float dtSec) {
    float err = SwamnGeo::signedAngleError(desiredDeg, curHdg);
    if (baseSpeed <= 0.5f) {
      if (fabsf(err) <= 3.0f) {
        leftTarget = rightTarget = 0.0f;
        return;
      }
      if (fabsf(err) > 75.0f) {
        navPid.reset();
        if (err > 0.0f) {
          leftTarget  = 35.0f;
          rightTarget = 0.0f;
        } else {
          leftTarget  = 0.0f;
          rightTarget = 35.0f;
        }
        return;
      }
      float spin = navPid.compute(err, dtSec);
      float mag  = constrain(fabsf(spin), 0.0f, 100.0f);
      if (spin > 0.0f) {
        leftTarget  = mag;
        rightTarget = 0.0f;
      } else {
        leftTarget  = 0.0f;
        rightTarget = mag;
      }
      return;
    }
    if (fabsf(err) > 75.0f) {
      navPid.reset();
      if (err > 0.0f) {
        leftTarget  = baseSpeed;
        rightTarget = 0.0f;
      } else {
        leftTarget  = 0.0f;
        rightTarget = baseSpeed;
      }
      return;
    }
    float corr  = navPid.compute(err, dtSec) - (lastYawRateDps * GYRO_YAW_DAMP_GAIN);
    leftTarget  = constrain(baseSpeed + corr, 0.0f, 100.0f);
    rightTarget = constrain(baseSpeed - corr, 0.0f, 100.0f);
  }

  void steerToward(double curLat, double curLon, float curHdg,
                   double tgtLat, double tgtLon, float baseSpeed, float dtSec) {
    float desired = SwamnGeo::bearingDeg(curLat, curLon, tgtLat, tgtLon);
    steerTowardHeading(curHdg, desired, baseSpeed, dtSec);
  }

  void finishMission() {
    if ((fsCfg.flags & FS_FLAG_MISSION_LOOP) && wpTotal > 0) {
      wpIndex = 0;
      navPid.reset();
      fsInfoDirty = true;
      swamnLogf("[MISSION] Loop patrol -> restarting at WP 1/%u.\n", wpTotal);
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
    lastYawRateDps = isfinite(sensors.yawRateDps) ? sensors.yawRateDps : 0.0f;
    if (navMode == NAV_MANUAL || estopLatched) {
      navHeadingBlocked = false;
      return;
    }

    float curHdg = sensors.fusedHeadingDeg;
    bool headingUsable = isfinite(curHdg) &&
                         (sensors.compassOk || sensors.speedKmph > 1.2f);

    if (navMode == NAV_HDG_HOLD || navMode == NAV_CRUISE) {
      bool gpsLossHold = (fsCfg.flags & FS_FLAG_GPS_LOSS_HOLD) &&
                         (sensors.fixesAccepted > 0) && !sensors.isFixValid();
      if (gpsLossHold || (!sensors.compassOk && !sensors.isFixValid()) || !headingUsable) {
        leftTarget = rightTarget = 0.0f;
        if (gpsLossHold && lastFsReason != FS_REASON_GPS_LOSS) {
          preGpsLossReason = lastFsReason;
          setFsReason(FS_REASON_GPS_LOSS);
        }
        navHeadingBlocked = !headingUsable;
        return;
      }
      navHeadingBlocked = false;
      if (lastFsReason == FS_REASON_GPS_LOSS && sensors.isFixValid()) {
        setFsReason(preGpsLossReason);
        preGpsLossReason = FS_REASON_NONE;
      }
      steerTowardHeading(curHdg, holdHeadingDeg, holdSpeedPct, dtSec);
      return;
    }

    if (!sensors.isFixValid()) {
      leftTarget = rightTarget = 0.0f;
      navHeadingBlocked = false;
      if (lastFsReason != FS_REASON_GPS_LOSS) {
        preGpsLossReason = lastFsReason;
        setFsReason(FS_REASON_GPS_LOSS);
      }
      return;
    }
    if (lastFsReason == FS_REASON_GPS_LOSS) {
      setFsReason(preGpsLossReason);
      preGpsLossReason = FS_REASON_NONE;
    }

    if (!headingUsable) {
      leftTarget = rightTarget = 0.0f;
      navHeadingBlocked = true;
      return;
    }
    navHeadingBlocked = false;

    double curLat = (fabs(sensors.smoothLat) > 0.0001) ? sensors.smoothLat : sensors.lat;
    double curLon = (fabs(sensors.smoothLon) > 0.0001) ? sensors.smoothLon : sensors.lon;

    if (navMode == NAV_RTH) {
      double dist = SwamnGeo::haversineM(curLat, curLon, homeLat, homeLon);
      if (dist <= ARRIVAL_RADIUS_M) {
        navMode = NAV_MANUAL;
        leftTarget = rightTarget = 0.0f;
        fsInfoDirty = true;
        Serial.println("[RTH] Arrived home.");
        return;
      }
      float base = (dist > 20.0) ? RTH_BASE_SPEED_FAR :
                   (dist > 5.0)  ? RTH_BASE_SPEED_MID : RTH_BASE_SPEED_NEAR;
      steerToward(curLat, curLon, curHdg, homeLat, homeLon, base, dtSec);
    }
    else if (navMode == NAV_LOITER) {
      double drift = SwamnGeo::haversineM(curLat, curLon, anchorLat, anchorLon);
      float holdExitM  = loiterRadM;
      float holdEnterM = fmaxf(0.5f, loiterRadM * 0.65f);
      if (loiterHolding) {
        if (drift > holdExitM) {
          loiterHolding = false;
          navPid.reset();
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
          steerToward(curLat, curLon, curHdg, anchorLat, anchorLon, base, dtSec);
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
      if (wpIndex >= wpTotal) {
        finishMission();
        return;
      }
      double tgtLat = waypoints[wpIndex].lat;
      double tgtLon = waypoints[wpIndex].lon;
      double dist   = SwamnGeo::haversineM(curLat, curLon, tgtLat, tgtLon);
      if (dist <= ARRIVAL_RADIUS_M) {
        swamnLogf("[MISSION] Waypoint %u/%u reached.\n", wpIndex + 1, wpTotal);
        wpIndex++;
        navPid.reset();
        if (wpIndex >= wpTotal) {
          if ((fsCfg.flags & FS_FLAG_MISSION_LOOP) && wpTotal == 1) {
            leftTarget = rightTarget = 0.0f;
          }
          finishMission();
        }
        return;
      }
      float base = (dist > 10.0) ? PATROL_DEFAULT_SPEED : fmaxf(20.0f, PATROL_DEFAULT_SPEED * 0.55f);
      steerToward(curLat, curLon, curHdg, tgtLat, tgtLon, base, dtSec);
    }
  }
};
