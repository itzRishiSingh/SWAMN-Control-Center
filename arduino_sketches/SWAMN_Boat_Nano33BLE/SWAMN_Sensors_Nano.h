#pragma once
/*
  SWAMN_Sensors_Nano.h — 9-Axis IMU (BMI270+BMM150), HS3003, LPS22HB & M100 PRO GNSS
  ===================================================================================
  For Arduino Nano 33 BLE Sense Rev2:
    - Uses onboard BMI270 (accel/gyro) + BMM150 (mag) for tilt-compensated heading,
      gyro yaw-rate damping, and capsize/excessive-tilt safety.
    - Uses onboard HS3003 (hull temp/humidity) & LPS22HB (barometer).
    - Uses nRF52840 2nd hardware UART (gpsSerial on A0/A1) for M100 PRO GNSS.
*/

#include <Arduino.h>
#include <Wire.h>
#include <Arduino_BMI270_BMM150.h>
#include <Arduino_HS300x.h>
#include <Arduino_LPS22HB.h>
#include <math.h>
#include <string.h>
#include "SWAMN_Config.h"

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

// Second hardware UART (UARTE1) on nRF52840 for M100 PRO GNSS
static arduino::UART gpsSerial(GPS_TX_PIN, GPS_RX_PIN, NC, NC);

namespace SwamnGeo {
  static inline double deg2rad(double d) { return d * (M_PI / 180.0); }

  static inline double haversineM(double lat1, double lon1, double lat2, double lon2) {
    const double R = 6371000.0;
    double p1 = deg2rad(lat1), p2 = deg2rad(lat2);
    double dp = deg2rad(lat2 - lat1), dl = deg2rad(lon2 - lon1);
    double a  = sin(dp * 0.5) * sin(dp * 0.5) +
                cos(p1) * cos(p2) * sin(dl * 0.5) * sin(dl * 0.5);
    return R * 2.0 * atan2(sqrt(a), sqrt(fmax(0.0, 1.0 - a)));
  }

  static inline float bearingDeg(double lat1, double lon1, double lat2, double lon2) {
    double p1 = deg2rad(lat1), p2 = deg2rad(lat2);
    double dl = deg2rad(lon2 - lon1);
    double y  = sin(dl) * cos(p2);
    double x  = cos(p1) * sin(p2) - sin(p1) * cos(p2) * cos(dl);
    float  b  = (float)fmod(atan2(y, x) * (180.0 / M_PI) + 360.0, 360.0);
    return b;
  }

  static inline float signedAngleError(float targetDeg, float currentDeg) {
    float e = fmodf(targetDeg - currentDeg + 540.0f, 360.0f) - 180.0f;
    return e;
  }
}

struct CompassCalibration {
  float offsetX       = 0.0f;
  float offsetY       = 0.0f;
  float scaleX        = 1.0f;
  float scaleY        = 1.0f;
  float declination   = DEFAULT_MAG_DECL_DEG;
  float headingOffset = 0.0f;
  bool  invert        = true;
};

class SwamnSensors {
public:
  // Live GNSS state
  bool     gpsFix          = false;
  double   lat             = 0.0;
  double   lon             = 0.0;
  double   smoothLat       = 0.0;
  double   smoothLon       = 0.0;
  float    speedKmph       = 0.0f;
  float    gpsCourseDeg    = 0.0f;
  float    hdop            = 0.0f;
  uint8_t  sats            = 0;
  uint32_t lastFixMs       = 0;
  uint32_t fixesAccepted   = 0;
  uint32_t fixesRejected   = 0;

  // Error-reporting telemetry & pulse flags
  uint32_t lastGnssByteMs     = 0;
  bool     gnssAnyRx          = false;
  bool     gnssParseErrPulse  = false;
  bool     gpsQualityRejPulse = false;
  bool     gpsOutlierRejPulse = false;
  bool     calFailPulse       = false;

  // Live IMU & External QMC5883L Compass state
  bool     imuOk           = false;
  bool     compassOk       = false;
  float    magHeadingDeg   = 0.0f;
  float    fusedHeadingDeg = 0.0f;
  int16_t  rawX = 0, rawY = 0, rawZ = 0;
  float    rollDeg         = 0.0f;
  float    pitchDeg        = 0.0f;
  float    yawRateDps      = 0.0f;
  bool     tiltAlert       = false;

  // Environmental sensors (HS3003 + LPS22HB)
  bool     envOk           = false;
  bool     baroOk          = false;
  float    hullTempC       = 0.0f;
  float    hullHumPct      = 0.0f;
  float    baroKpa         = 0.0f;

  // Calibration routine state
  CompassCalibration cal;
  bool     calSpinActive   = false;
  int16_t  calMinX = 32767,  calMaxX = -32768;
  int16_t  calMinY = 32767,  calMaxY = -32768;
  uint16_t calSamples      = 0;

  void begin() {
    if (IMU.begin()) {
      imuOk = true;
      Serial.println("[IMU] BMI270 accel/gyro ready (tilt-compensation + yaw damping).");
    } else {
      imuOk = false;
      Serial.println("[IMU] WARN: BMI270 init failed.");
    }

    initQmcCompass();

    if (HS300x.begin()) {
      envOk = true;
      Serial.println("[ENV] HS3003 hull temp/humidity sensor ready.");
    }
    if (BARO.begin()) {
      baroOk = true;
      Serial.println("[ENV] LPS22HB barometer ready.");
    }

    gpsSerial.begin(GPS_UART_BAUD);
    lastGnssByteMs = millis();
    gnssAnyRx = false;
    delay(80);
    configureUbxM10();
  }

  void update() {
    pollGnssSerial();
    pollImuAndCompass();
    pollEnvironment();
    if (gpsFix && (millis() - lastFixMs > GPS_FIX_MAX_AGE_MS)) {
      gpsFix = false;
    }
    if (!compassOk) {
      updateFusedHeading();
    }
  }

  bool isFixValid() const {
    return gpsFix && (millis() - lastFixMs <= GPS_FIX_MAX_AGE_MS) &&
           (fabs(smoothLat) > 0.0001 || fabs(smoothLon) > 0.0001);
  }

  // ── Compass Calibration Helpers ──────────────────────────────────
  void startSpinCal() {
    calSpinActive = true;
    calMinX = 32767;  calMaxX = -32768;
    calMinY = 32767;  calMaxY = -32768;
    calSamples = 0;
    Serial.println("[CAL] 360 spin calibration started.");
  }

  bool stopSpinCal() {
    if (!calSpinActive) {
      calFailPulse = true;
      return false;
    }
    calSpinActive = false;
    if (calSamples < 25 || calMaxX <= calMinX || calMaxY <= calMinY) {
      calFailPulse = true;
      Serial.println("[CAL] Spin stopped — insufficient samples.");
      return false;
    }
    cal.offsetX = 0.5f * (float)(calMinX + calMaxX);
    cal.offsetY = 0.5f * (float)(calMinY + calMaxY);
    float rx = 0.5f * (float)(calMaxX - calMinX);
    float ry = 0.5f * (float)(calMaxY - calMinY);
    float avg = 0.5f * (rx + ry);
    cal.scaleX = (rx > 10.0f) ? (avg / rx) : 1.0f;
    cal.scaleY = (ry > 10.0f) ? (avg / ry) : 1.0f;
    clearHeadingBuf();
    Serial.print("[CAL] Spin saved: samples=");
    Serial.println(calSamples);
    return true;
  }

  bool alignBowToTarget(float targetDeg) {
    if (!compassOk) {
      calFailPulse = true;
      return false;
    }
    float normTgt = fmodf(fmodf(targetDeg, 360.0f) + 360.0f, 360.0f);
    float rawWithCal = fmodf(fmodf(magHeadingDeg - cal.headingOffset, 360.0f) + 360.0f, 360.0f);
    cal.headingOffset = SwamnGeo::signedAngleError(normTgt, rawWithCal);
    clearHeadingBuf();
    pushHeadingSample(normTgt);
    magHeadingDeg = normTgt;
    updateFusedHeading();
    return true;
  }

  void setManualOffset(float deg) {
    cal.headingOffset = fmodf(deg + 540.0f, 360.0f) - 180.0f;
    clearHeadingBuf();
  }

  void toggleInvert(int8_t explicitVal = -1) {
    if (explicitVal == 0) cal.invert = false;
    else if (explicitVal == 1) cal.invert = true;
    else cal.invert = !cal.invert;
    clearHeadingBuf();
  }

  void setDeclination(float deg) {
    cal.declination = deg;
  }

  void resetCompassCal() {
    cal = CompassCalibration{};
    calSpinActive = false;
    clearHeadingBuf();
    Serial.println("[CAL] Compass calibration reset.");
  }

private:
  // Circular heading median/mean buffer
  static constexpr uint8_t HDG_BUF_LEN = 5;
  float   hdgSinBuf[HDG_BUF_LEN] = {0};
  float   hdgCosBuf[HDG_BUF_LEN] = {0};
  uint8_t hdgIdx   = 0;
  uint8_t hdgCount = 0;

  uint32_t lastImuMs      = 0;
  uint32_t lastEnvMs      = 0;
  uint32_t lastQmcRetryMs = 0;
  uint8_t  envStep        = 0;

  // GNSS state
  double   lastGoodLat = 0.0, lastGoodLon = 0.0;
  bool     hasGoodPos  = false;
  uint8_t  consecutiveOutliers = 0;

  // UBX / NMEA parsers
  uint8_t  ubxState = 0, ubxCls = 0, ubxId = 0, ubxCkA = 0, ubxCkB = 0;
  uint16_t ubxLen = 0, ubxIdx = 0;
  uint8_t  ubxBuf[128];
  char     nmeaBuf[128];
  uint8_t  nmeaIdx = 0;
  bool     nmeaActive = false;

  void clearHeadingBuf() {
    hdgIdx = 0;
    hdgCount = 0;
  }

  void pushHeadingSample(float deg) {
    float rad = deg * (float)(M_PI / 180.0);
    hdgSinBuf[hdgIdx] = sinf(rad);
    hdgCosBuf[hdgIdx] = cosf(rad);
    hdgIdx = (hdgIdx + 1) % HDG_BUF_LEN;
    if (hdgCount < HDG_BUF_LEN) hdgCount++;

    float s = 0.0f, c = 0.0f;
    for (uint8_t i = 0; i < hdgCount; i++) {
      s += hdgSinBuf[i];
      c += hdgCosBuf[i];
    }
    magHeadingDeg = fmodf(atan2f(s, c) * (float)(180.0 / M_PI) + 360.0f, 360.0f);
  }

  void updateFusedHeading() {
    if (!compassOk) {
      fusedHeadingDeg = gpsCourseDeg;
      return;
    }
    if (isFixValid() && speedKmph >= 2.2f) {
      float diff = SwamnGeo::signedAngleError(gpsCourseDeg, magHeadingDeg);
      fusedHeadingDeg = fmodf(magHeadingDeg + 0.18f * diff + 360.0f, 360.0f);
    } else {
      fusedHeadingDeg = magHeadingDeg;
    }
  }

  void initQmcCompass(bool quiet = false) {
    Wire.begin();
    Wire.setClock(100000);
    delay(10);

    Wire.beginTransmission(QMC5883L_ADDR);
    Wire.write(0x0B);  // SET/RESET period
    Wire.write(0x01);
    if (Wire.endTransmission() != 0) {
      compassOk = false;
      if (!quiet) {
        Serial.println("[COMPASS] QMC5883L not found at 0x0D (check SDA=A4 SCL=A5).");
      }
      return;
    }
    Wire.beginTransmission(QMC5883L_ADDR);
    Wire.write(0x09);  // Control 1: Continuous | 100 Hz | 2G | OSR 512
    Wire.write(0x09);
    compassOk = (Wire.endTransmission() == 0);
    if (compassOk) {
      Serial.println("[COMPASS] M100 PRO QMC5883L initialized on Wire 0x0D (A4/A5).");
    }
  }

  void pollQmcCompass(uint32_t now) {
    if (!compassOk) {
      if (now - lastQmcRetryMs >= 2000UL) {
        lastQmcRetryMs = now;
        initQmcCompass(true);
      }
      if (!compassOk) return;
    }

    Wire.beginTransmission(QMC5883L_ADDR);
    Wire.write(0x06);  // STATUS
    if (Wire.endTransmission(false) != 0) {
      compassOk = false;
      return;
    }
    if (Wire.requestFrom((uint8_t)QMC5883L_ADDR, (uint8_t)1) < 1) {
      compassOk = false;
      return;
    }
    uint8_t st = Wire.read();
    if (!(st & 0x01)) return;

    Wire.beginTransmission(QMC5883L_ADDR);
    Wire.write(0x00);
    if (Wire.endTransmission(false) != 0) {
      compassOk = false;
      return;
    }
    if (Wire.requestFrom((uint8_t)QMC5883L_ADDR, (uint8_t)6) < 6) {
      compassOk = false;
      return;
    }

    rawX = (int16_t)((uint16_t)Wire.read() | ((uint16_t)Wire.read() << 8));
    rawY = (int16_t)((uint16_t)Wire.read() | ((uint16_t)Wire.read() << 8));
    rawZ = (int16_t)((uint16_t)Wire.read() | ((uint16_t)Wire.read() << 8));
    compassOk = true;

    if (calSpinActive) {
      if (rawX < calMinX) calMinX = rawX;
      if (rawX > calMaxX) calMaxX = rawX;
      if (rawY < calMinY) calMinY = rawY;
      if (rawY > calMaxY) calMaxY = rawY;
      calSamples++;
    }

    float cx = ((float)rawX - cal.offsetX) * cal.scaleX;
    float cy = ((float)rawY - cal.offsetY) * cal.scaleY;
    float cz = (float)rawZ;

    // Tilt compensation using roll/pitch from onboard BMI270 only when Nano is mounted roughly flat;
    // if Nano is mounted sideways/vertically (>60 deg), use raw 2D X/Y from the flat M100 PRO puck.
    float xh = cx;
    float yh = cy;
    if (imuOk && fabsf(rollDeg) <= 60.0f && fabsf(pitchDeg) <= 60.0f) {
      float rRad = rollDeg * (float)(M_PI / 180.0);
      float pRad = pitchDeg * (float)(M_PI / 180.0);
      xh = cx * cosf(pRad) + cz * sinf(pRad);
      yh = cx * sinf(rRad) * sinf(pRad) + cy * cosf(rRad) - cz * sinf(rRad) * cosf(pRad);
    }

    float hdg = atan2f(yh, xh) * (float)(180.0 / M_PI);
    if (cal.invert) hdg = -hdg;
    hdg += cal.declination + cal.headingOffset;
    hdg = fmodf(fmodf(hdg, 360.0f) + 360.0f, 360.0f);

    pushHeadingSample(hdg);
    updateFusedHeading();
  }

  void pollImuAndCompass() {
    uint32_t now = millis();
    if (now - lastImuMs < 20) return;  // 50 Hz
    lastImuMs = now;

    if (imuOk) {
      float ax = 0.0f, ay = 0.0f, az = 1.0f;
      if (IMU.accelerationAvailable()) {
        IMU.readAcceleration(ax, ay, az);
        rollDeg  = atan2f(ay, az) * (float)(180.0 / M_PI);
        pitchDeg = atan2f(-ax, sqrtf(ay * ay + az * az)) * (float)(180.0 / M_PI);
        tiltAlert = (fabsf(rollDeg) > TILT_SAFETY_DEG) || (fabsf(pitchDeg) > TILT_SAFETY_DEG);
      }

      float gx = 0.0f, gy = 0.0f, gz = 0.0f;
      if (IMU.gyroscopeAvailable()) {
        IMU.readGyroscope(gx, gy, gz);
        yawRateDps = gz;
      }
    }

    pollQmcCompass(now);
  }

  void pollEnvironment() {
    uint32_t now = millis();
    if (now - lastEnvMs < 2000) return;
    lastEnvMs = now;
    // Stagger blocking I2C sensor reads (1 per 2s tick) and drain GNSS UART around each read
    // so the 256B gpsSerial RX buffer at 115200 baud does not overflow.
    pollGnssSerial();
    if (envStep == 0) {
      if (envOk) hullTempC = HS300x.readTemperature();
    } else if (envStep == 1) {
      if (envOk) hullHumPct = HS300x.readHumidity();
    } else {
      if (baroOk) baroKpa = BARO.readPressure();
    }
    envStep = (envStep + 1) % 3;
    pollGnssSerial();
  }

  // ── u-blox M10 UBX Configuration ─────────────────────────────────
  void sendUbx(uint8_t cls, uint8_t id, const uint8_t *payload, uint16_t len) {
    uint8_t ckA = 0, ckB = 0;
    auto feedCk = [&](uint8_t b) { ckA += b; ckB += ckA; };
    gpsSerial.write((uint8_t)0xB5);
    gpsSerial.write((uint8_t)0x62);
    gpsSerial.write(cls); feedCk(cls);
    gpsSerial.write(id);  feedCk(id);
    uint8_t l0 = (uint8_t)(len & 0xFF), l1 = (uint8_t)(len >> 8);
    gpsSerial.write(l0);  feedCk(l0);
    gpsSerial.write(l1);  feedCk(l1);
    for (uint16_t i = 0; i < len; i++) {
      gpsSerial.write(payload[i]);
      feedCk(payload[i]);
    }
    gpsSerial.write(ckA);
    gpsSerial.write(ckB);
  }

  void configureUbxM10() {
    uint8_t prt[20] = {
      0x01, 0x00, 0x00, 0x00,
      0xD0, 0x08, 0x00, 0x00,
      0x00, 0xC2, 0x01, 0x00,
      0x03, 0x00, 0x03, 0x00,
      0x00, 0x00, 0x00, 0x00
    };
    sendUbx(0x06, 0x00, prt, sizeof(prt));
    delay(30);

    uint8_t valset[] = {
      0x00, 0x01, 0x00, 0x00,
      0x01, 0x00, 0x74, 0x10, 0x01,
      0x02, 0x00, 0x74, 0x10, 0x01,
      0x07, 0x00, 0x91, 0x20, 0x01,
      0xAC, 0x00, 0x91, 0x20, 0x01,
      0xBB, 0x00, 0x91, 0x20, 0x01
    };
    sendUbx(0x06, 0x8A, valset, sizeof(valset));
    delay(30);

    uint8_t rate[6] = { 0xC8, 0x00, 0x01, 0x00, 0x01, 0x00 };
    sendUbx(0x06, 0x08, rate, sizeof(rate));
    delay(30);

    uint8_t sbas[8] = { 0x01, 0x07, 0x03, 0x00, 0x00, 0x11, 0x05, 0x00 };
    sendUbx(0x06, 0x16, sbas, sizeof(sbas));
    Serial.println("[GPS] u-blox M10 configured (UBX+NMEA @ 5 Hz + SBAS/GAGAN).");
  }

  void acceptOrRejectFix(bool ok, double newLat, double newLon,
                         float spdKmph, float crsDeg, uint8_t svs, float newHdop) {
    if (svs > 0) sats = svs;
    if (newHdop > 0.0f) hdop = newHdop;

    if (!ok) {
      gpsFix = false;
      return;
    }
    if (newHdop > GPS_HDOP_MAX && newHdop > 0.0f) {
      fixesRejected++;
      gpsQualityRejPulse = true;
      return;
    }
    if (svs < GPS_SATS_MIN && svs > 0) {
      fixesRejected++;
      gpsQualityRejPulse = true;
      return;
    }
    if (hasGoodPos) {
      bool fixTimedOut = (lastFixMs > 0) && ((millis() - lastFixMs) > GPS_FIX_MAX_AGE_MS);
      double jump = SwamnGeo::haversineM(lastGoodLat, lastGoodLon, newLat, newLon);
      if (jump > GPS_OUTLIER_MAX_M && !fixTimedOut && consecutiveOutliers < 5) {
        consecutiveOutliers++;
        fixesRejected++;
        gpsOutlierRejPulse = true;
        return;
      }
      consecutiveOutliers = 0;
      if (jump > GPS_OUTLIER_MAX_M) {
        smoothLat = newLat;
        smoothLon = newLon;
      } else {
        smoothLat = smoothLat * 0.45 + newLat * 0.55;
        smoothLon = smoothLon * 0.45 + newLon * 0.55;
      }
    } else {
      consecutiveOutliers = 0;
      smoothLat = newLat;
      smoothLon = newLon;
    }

    gpsFix       = true;
    lat          = newLat;
    lon          = newLon;
    speedKmph    = spdKmph;
    gpsCourseDeg = crsDeg;
    lastFixMs    = millis();
    lastGoodLat  = newLat;
    lastGoodLon  = newLon;
    hasGoodPos   = true;
    fixesAccepted++;
  }

  void pollGnssSerial() {
    uint16_t budget = 256;
    while (gpsSerial.available() > 0 && budget-- > 0) {
      uint8_t b = (uint8_t)gpsSerial.read();
      lastGnssByteMs = millis();
      gnssAnyRx = true;
      if (ubxState > 0 || b == 0xB5) {
        bool wasWaitSync2 = (ubxState == 1);
        feedUbxByte(b);
        nmeaActive = false;
        if (!(wasWaitSync2 && ubxState == 0 && b == '$')) {
          continue;
        }
      }
      if (b == '$') {
        nmeaActive = true;
        nmeaIdx    = 0;
        nmeaBuf[nmeaIdx++] = '$';
      } else if (nmeaActive) {
        if (b == '\n' || b == '\r') {
          nmeaBuf[nmeaIdx] = '\0';
          nmeaActive = false;
          if (nmeaIdx > 10) parseNmeaLine(nmeaBuf);
        } else if (nmeaIdx < sizeof(nmeaBuf) - 1) {
          nmeaBuf[nmeaIdx++] = (char)b;
        } else {
          nmeaActive = false;
          gnssParseErrPulse = true;
        }
      }
    }
  }

  void feedUbxByte(uint8_t b) {
    switch (ubxState) {
      case 0: if (b == 0xB5) ubxState = 1; break;
      case 1: if (b == 0x62) ubxState = 2; else if (b != 0xB5) ubxState = 0; break;
      case 2: ubxCls = b; ubxCkA = b; ubxCkB = b; ubxState = 3; break;
      case 3: ubxId = b; ubxCkA += b; ubxCkB += ubxCkA; ubxState = 4; break;
      case 4: ubxLen = b; ubxCkA += b; ubxCkB += ubxCkA; ubxState = 5; break;
      case 5:
        ubxLen |= ((uint16_t)b << 8);
        ubxCkA += b; ubxCkB += ubxCkA;
        ubxIdx = 0;
        if (ubxLen > 384) { gnssParseErrPulse = true; ubxState = 0; break; }
        ubxState = (ubxLen == 0) ? 7 : 6;
        break;
      case 6:
        if (ubxIdx < sizeof(ubxBuf)) ubxBuf[ubxIdx] = b;
        ubxCkA += b; ubxCkB += ubxCkA;
        ubxIdx++;
        if (ubxIdx >= ubxLen) ubxState = 7;
        break;
      case 7:
        if (b == ubxCkA) {
          ubxState = 8;
        } else {
          gnssParseErrPulse = true;
          ubxState = 0;
        }
        break;
      case 8:
        ubxState = 0;
        if (b == ubxCkB) handleUbxPacket();
        else gnssParseErrPulse = true;
        break;
    }
  }

  void handleUbxPacket() {
    if (ubxCls == 0x01 && ubxId == 0x07 && ubxLen >= 92) {
      uint8_t  fixType = ubxBuf[20];
      uint8_t  flags   = ubxBuf[21];
      uint8_t  numSv   = ubxBuf[23];
      int32_t  lonE7, latE7, gSpd, headMot;
      uint16_t pDop;
      memcpy(&lonE7,   &ubxBuf[24], 4);
      memcpy(&latE7,   &ubxBuf[28], 4);
      memcpy(&gSpd,    &ubxBuf[60], 4);
      memcpy(&headMot, &ubxBuf[64], 4);
      memcpy(&pDop,    &ubxBuf[76], 2);

      bool  fixOk   = (fixType >= 2 && fixType <= 4) && (flags & 0x01);
      float spdKmph = fmaxf(0.0f, ((float)gSpd / 1000.0f) * 3.6f);
      float crsDeg  = fmodf((float)headMot / 100000.0f + 360.0f, 360.0f);
      float pdopVal = (float)pDop * 0.01f;
      if (fixOk && pdopVal > (GPS_HDOP_MAX * 2.0f) && pDop > 0) {
        fixOk = false;
        fixesRejected++;
        gpsQualityRejPulse = true;
      }

      // Pass 0.0f for newHdop because UBX-NAV-PVT provides 3D pDOP, not HDOP (GGA provides HDOP).
      acceptOrRejectFix(fixOk, (double)latE7 * 1e-7, (double)lonE7 * 1e-7,
                        spdKmph, crsDeg, numSv, 0.0f);
    } else if (ubxCls == 0x01 && ubxId == 0x35 && ubxLen >= 8) {
      if (ubxBuf[5] > 0) sats = ubxBuf[5];
    }
  }

  static double nmeaCoordToDeg(const char *val, char hemi) {
    if (!val || !*val) return 0.0;
    double raw = atof(val);
    int    deg = (int)(raw / 100.0);
    double min = raw - (deg * 100.0);
    double res = (double)deg + min / 60.0;
    if (hemi == 'S' || hemi == 'W') res = -res;
    return res;
  }

  static int splitCsv(char *line, char *fields[], int maxFields) {
    int count = 0;
    fields[count++] = line;
    for (char *p = line; *p && count < maxFields; p++) {
      if (*p == ',' || *p == '*') {
        *p = '\0';
        fields[count++] = p + 1;
      }
    }
    return count;
  }

  static bool verifyNmeaChecksum(const char *line) {
    if (!line || line[0] != '$') return false;
    const char *star = strchr(line + 1, '*');
    if (!star) return true;
    if (!star[1] || !star[2]) return false;
    uint8_t calc = 0;
    for (const char *p = line + 1; p < star; p++) calc ^= (uint8_t)(*p);
    char hex[3] = { star[1], star[2], '\0' };
    char *endp = nullptr;
    long got = strtol(hex, &endp, 16);
    if (endp != hex + 2) return false;
    return (uint8_t)got == calc;
  }

  void parseNmeaLine(char *line) {
    if (!verifyNmeaChecksum(line)) {
      gnssParseErrPulse = true;
      return;
    }
    char *f[20];
    int n = splitCsv(line, f, 20);
    if (n < 6) return;

    size_t hdrLen = strlen(f[0]);
    if (hdrLen < 5) return;
    const char *type = f[0] + hdrLen - 3;

    if (strcmp(type, "RMC") == 0 && n >= 9) {
      bool active = (f[2][0] == 'A');
      if (!active) {
        acceptOrRejectFix(false, 0.0, 0.0, 0.0f, 0.0f, sats, hdop);
        return;
      }
      if (!f[3][0] || !f[5][0]) return;
      double nLat = nmeaCoordToDeg(f[3], f[4][0]);
      double nLon = nmeaCoordToDeg(f[5], f[6][0]);
      if (fabs(nLat) < 0.0001 && fabs(nLon) < 0.0001) return;
      float  knots = f[7][0] ? (float)atof(f[7]) : 0.0f;
      float  crs   = f[8][0] ? (float)atof(f[8]) : gpsCourseDeg;
      acceptOrRejectFix(true, nLat, nLon, knots * 1.852f, crs, sats, hdop);
    } else if (strcmp(type, "GGA") == 0 && n >= 9) {
      int qual = atoi(f[6]);
      if (f[7][0]) sats = (uint8_t)atoi(f[7]);
      if (qual > 0 && f[8][0]) {
        hdop = (float)atof(f[8]);
      }
    }
  }
};
