#pragma once
/*
  SWAMN_GNSS_Compass.h — u-blox M10 GNSS (UBX + NMEA) & QMC5883L Compass
  =======================================================================
  - Parses BOTH binary UBX-NAV-PVT (HGLRC M100 PRO factory default) AND
    ASCII NMEA ($GNRMC/$GNGGA) with zero third-party GPS libraries.
  - Uses 64-bit IEEE-754 double precision for coordinates (sub-cm math).
  - Persists last-known A-GPS position + full compass calibration (hard/soft
    iron, CW/CCW invert, bow heading_offset, declination) in ESP32 NVS Flash.
*/

#include <Arduino.h>
#include <Wire.h>
#include <Preferences.h>
#include <math.h>
#include <string.h>
#include "SWAMN_Config.h"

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
  bool     gpsFix         = false;
  double   lat            = 0.0;
  double   lon            = 0.0;
  double   smoothLat      = 0.0;
  double   smoothLon      = 0.0;
  float    speedKmph      = 0.0f;
  float    gpsCourseDeg   = 0.0f;
  float    hdop           = 0.0f;
  uint8_t  sats           = 0;
  uint32_t lastFixMs      = 0;
  uint32_t fixesAccepted  = 0;
  uint32_t fixesRejected  = 0;

  // Live Compass state
  bool     compassOk      = false;
  float    magHeadingDeg  = 0.0f;
  float    fusedHeadingDeg = 0.0f;
  int16_t  rawX = 0, rawY = 0, rawZ = 0;

  // Calibration routine state
  CompassCalibration cal;
  bool     calSpinActive  = false;
  int16_t  calMinX = 32767,  calMaxX = -32768;
  int16_t  calMinY = 32767,  calMaxY = -32768;
  uint16_t calSamples     = 0;

  void begin() {
    loadCompassCal();
    initCompass();

    Serial1.setRxBufferSize(1024);
    Serial1.begin(GPS_UART_BAUD, SERIAL_8N1, GPS_RX_PIN, GPS_TX_PIN);
    delay(80);
    configureUbxM10();
    injectCachedAgps();
  }

  void update() {
    pollGnssSerial();
    uint32_t now = millis();
    if (now - lastCompassPollMs >= 50) {
      lastCompassPollMs = now;
      pollCompass();
      updateFusedHeading();
    }
    if (gpsFix && (now - lastFixMs > GPS_FIX_MAX_AGE_MS)) {
      gpsFix = false;
    }
  }

  bool isFixValid() const {
    return gpsFix && (lastFixMs > 0) && ((millis() - lastFixMs) < GPS_FIX_MAX_AGE_MS);
  }

  // ── Compass Calibration Commands ─────────────────────────────────
  void startSpinCal() {
    calSpinActive = true;
    calMinX = 32767;  calMaxX = -32768;
    calMinY = 32767;  calMaxY = -32768;
    calSamples = 0;
    Serial.println("[CAL] 360-degree spin calibration started.");
  }

  bool stopSpinCal() {
    calSpinActive = false;
    if (calSamples < 20 || calMaxX <= calMinX || calMaxY <= calMinY) {
      Serial.printf("[CAL] Insufficient spin data (%u samples).\n", calSamples);
      return false;
    }
    float ox = ((float)calMaxX + (float)calMinX) * 0.5f;
    float oy = ((float)calMaxY + (float)calMinY) * 0.5f;
    float dx = ((float)calMaxX - (float)calMinX) * 0.5f;
    float dy = ((float)calMaxY - (float)calMinY) * 0.5f;
    float avg = (dx + dy) * 0.5f;

    cal.offsetX = ox;
    cal.offsetY = oy;
    cal.scaleX  = (dx > 1.0f) ? (avg / dx) : 1.0f;
    cal.scaleY  = (dy > 1.0f) ? (avg / dy) : 1.0f;
    saveCompassCal();
    clearHeadingBuf();
    pollCompass();
    updateFusedHeading();
    Serial.printf("[CAL] Saved 360 spin: ox=%.1f oy=%.1f sx=%.3f sy=%.3f\n",
                  cal.offsetX, cal.offsetY, cal.scaleX, cal.scaleY);
    return true;
  }

  bool alignBowToTarget(float targetDeg) {
    if (!compassOk) {
      pollCompass();
      if (!compassOk) return false;
    }
    float tgt = fmodf(fmodf(targetDeg, 360.0f) + 360.0f, 360.0f);
    float curHdg = (hdgHistCount > 0) ? magHeadingDeg
                 : ((rawX != 0 || rawY != 0) ? computeMagHeading(rawX, rawY) : magHeadingDeg);
    float baseHdg = fmodf(curHdg - cal.headingOffset + 720.0f, 360.0f);
    float newOff  = fmodf(tgt - baseHdg + 540.0f, 360.0f) - 180.0f;
    cal.headingOffset = roundf(newOff * 100.0f) * 0.01f;
    saveCompassCal();
    clearHeadingBuf();
    pushHeadingSample(tgt);
    magHeadingDeg = tgt;
    updateFusedHeading();
    Serial.printf("[CAL] Bow aligned to %.1f deg (headingOffset=%.2f)\n", tgt, cal.headingOffset);
    return true;
  }

  void setManualOffset(float deg) {
    cal.headingOffset = roundf((fmodf(deg + 540.0f, 360.0f) - 180.0f) * 100.0f) * 0.01f;
    saveCompassCal();
    clearHeadingBuf();
    pollCompass();
    updateFusedHeading();
  }

  void toggleInvert(int8_t explicitVal = -1) {
    cal.invert = (explicitVal < 0) ? !cal.invert : (explicitVal != 0);
    saveCompassCal();
    clearHeadingBuf();
    pollCompass();
    updateFusedHeading();
    Serial.printf("[CAL] CW/CCW invert = %s\n", cal.invert ? "true" : "false");
  }

  void setDeclination(float deg) {
    cal.declination = deg;
    saveCompassCal();
    clearHeadingBuf();
    pollCompass();
    updateFusedHeading();
  }

  void resetCompassCal() {
    calSpinActive     = false;
    cal.offsetX       = 0.0f;
    cal.offsetY       = 0.0f;
    cal.scaleX        = 1.0f;
    cal.scaleY        = 1.0f;
    cal.headingOffset = 0.0f;
    cal.invert        = true;
    cal.declination   = DEFAULT_MAG_DECL_DEG;
    saveCompassCal();
    clearHeadingBuf();
    pollCompass();
    updateFusedHeading();
    Serial.println("[CAL] Compass calibration reset to defaults.");
  }

private:
  // Circular heading smoothing (10 samples)
  static constexpr uint8_t HDG_HIST_N = 10;
  float    hdgHist[HDG_HIST_N] = {0};
  uint8_t  hdgHistIdx   = 0;
  uint8_t  hdgHistCount = 0;
  uint8_t  compassErrStreak = 0;
  uint8_t  magSpikeStreak   = 0;
  float    magBaseline      = 0.0f;
  bool     hasMagBaseline   = false;

  uint32_t lastCompassPollMs = 0;
  uint32_t lastAgpsSaveMs    = 0;
  double   lastGoodLat       = 0.0;
  double   lastGoodLon       = 0.0;
  bool     hasGoodPos        = false;
  uint8_t  consecutiveOutliers = 0;
  double   lastSavedAgpsLat  = 0.0;
  double   lastSavedAgpsLon  = 0.0;

  // Dual GNSS parser state (UBX binary + ASCII NMEA)
  uint8_t  ubxState = 0;
  uint8_t  ubxCls = 0, ubxId = 0;
  uint16_t ubxLen = 0, ubxIdx = 0;
  uint8_t  ubxCkA = 0, ubxCkB = 0;
  uint8_t  ubxBuf[160];

  bool     nmeaActive = false;
  uint8_t  nmeaIdx    = 0;
  char     nmeaBuf[128];

  void clearHeadingBuf() {
    hdgHistIdx = 0;
    hdgHistCount = 0;
  }

  void pushHeadingSample(float deg) {
    hdgHist[hdgHistIdx] = deg;
    hdgHistIdx = (hdgHistIdx + 1) % HDG_HIST_N;
    if (hdgHistCount < HDG_HIST_N) hdgHistCount++;
    float ss = 0.0f, sc = 0.0f;
    for (uint8_t i = 0; i < hdgHistCount; i++) {
      float r = hdgHist[i] * (float)(M_PI / 180.0);
      ss += sinf(r);
      sc += cosf(r);
    }
    magHeadingDeg = fmodf(atan2f(ss, sc) * (float)(180.0 / M_PI) + 360.0f, 360.0f);
  }

  void updateFusedHeading() {
    // Only fall back to raw GPS course when compass is unavailable
    if (!compassOk) {
      if (isFixValid() && speedKmph > 1.0f) {
        fusedHeadingDeg = gpsCourseDeg;
      }
      return;
    }
    // When compass is healthy, trust it primarily (75% compass / 25% GPS course)
    // and only blend GPS course when moving steadily forward (> 1.8 km/h) AND
    // GPS course agrees within 75 deg. Prevents slow drift, pivoting, or
    // reversing (COG 180 deg opposite bow) from yanking heading mid-mission.
    if (isFixValid() && speedKmph > 1.8f) {
      float diff = fabsf(SwamnGeo::signedAngleError(gpsCourseDeg, magHeadingDeg));
      if (diff <= 75.0f) {
        float r1 = gpsCourseDeg * (float)(M_PI / 180.0);
        float r2 = magHeadingDeg * (float)(M_PI / 180.0);
        float ss = 0.25f * sinf(r1) + 0.75f * sinf(r2);
        float sc = 0.25f * cosf(r1) + 0.75f * cosf(r2);
        fusedHeadingDeg = fmodf(atan2f(ss, sc) * (float)(180.0 / M_PI) + 360.0f, 360.0f);
        return;
      }
    }
    fusedHeadingDeg = magHeadingDeg;
  }

  // ── NVS Persistence ──────────────────────────────────────────────
  void loadCompassCal() {
    Preferences p;
    if (p.begin("swamn_cal", true)) {
      cal.offsetX       = p.getFloat("ox", 0.0f);
      cal.offsetY       = p.getFloat("oy", 0.0f);
      cal.scaleX        = p.getFloat("sx", 1.0f);
      cal.scaleY        = p.getFloat("sy", 1.0f);
      cal.declination   = p.getFloat("dec", DEFAULT_MAG_DECL_DEG);
      cal.headingOffset = p.getFloat("hoff", 0.0f);
      cal.invert        = p.getBool("inv", true);
      p.end();
      Serial.printf("[CAL] Loaded NVS: ox=%.1f oy=%.1f bow=%.2f inv=%d\n",
                    cal.offsetX, cal.offsetY, cal.headingOffset, cal.invert ? 1 : 0);
    }
  }

  void saveCompassCal() {
    Preferences p;
    if (p.begin("swamn_cal", false)) {
      p.putFloat("ox",   cal.offsetX);
      p.putFloat("oy",   cal.offsetY);
      p.putFloat("sx",   cal.scaleX);
      p.putFloat("sy",   cal.scaleY);
      p.putFloat("dec",  cal.declination);
      p.putFloat("hoff", cal.headingOffset);
      p.putBool("inv",   cal.invert);
      p.end();
    }
  }

  float computeMagHeading(int16_t x, int16_t y) const {
    float cx  = ((float)x - cal.offsetX) * cal.scaleX;
    float cy  = ((float)y - cal.offsetY) * cal.scaleY;
    float deg = atan2f(cy, cx) * (float)(180.0 / M_PI);
    if (cal.invert) deg = -deg;
    return fmodf(deg + cal.declination + cal.headingOffset + 720.0f, 360.0f);
  }

  // ── QMC5883L I2C Compass ─────────────────────────────────────────
  void initCompass() {
    Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN);
    Wire.setClock(100000);
    delay(20);

    Wire.beginTransmission(QMC5883L_ADDR);
    Wire.write(0x0B);  // SET/RESET period
    Wire.write(0x01);
    if (Wire.endTransmission() != 0) {
      compassOk = false;
      Serial.println("[COMPASS] QMC5883L not found at 0x0D (check SDA=21 SCL=22).");
      return;
    }
    Wire.beginTransmission(QMC5883L_ADDR);
    Wire.write(0x09);  // Control 1: Continuous | 100 Hz | 2G | OSR 512
    Wire.write(0x09);
    compassOk = (Wire.endTransmission() == 0);
    if (compassOk) {
      Serial.println("[COMPASS] QMC5883L initialized on I2C 0x0D.");
    }
  }

  void pollCompass() {
    Wire.beginTransmission(QMC5883L_ADDR);
    Wire.write(0x06);  // STATUS
    if (Wire.endTransmission(false) != 0) {
      if (++compassErrStreak >= 5) compassOk = false;
      return;
    }
    if (Wire.requestFrom((uint8_t)QMC5883L_ADDR, (uint8_t)1) < 1) {
      if (++compassErrStreak >= 5) compassOk = false;
      return;
    }
    uint8_t st = Wire.read();
    if (!(st & 0x01)) return;

    Wire.beginTransmission(QMC5883L_ADDR);
    Wire.write(0x00);
    if (Wire.endTransmission(false) != 0) {
      if (++compassErrStreak >= 5) compassOk = false;
      return;
    }
    if (Wire.requestFrom((uint8_t)QMC5883L_ADDR, (uint8_t)6) < 6) {
      if (++compassErrStreak >= 5) compassOk = false;
      return;
    }

    int16_t x = (int16_t)((uint16_t)Wire.read() | ((uint16_t)Wire.read() << 8));
    int16_t y = (int16_t)((uint16_t)Wire.read() | ((uint16_t)Wire.read() << 8));
    int16_t z = (int16_t)((uint16_t)Wire.read() | ((uint16_t)Wire.read() << 8));

    compassErrStreak = 0;

    if (st & 0x02) return;  // Overflow (OVL) — bytes read to clear latch, sample discarded

    float magNorm = sqrtf((float)x * (float)x + (float)y * (float)y + (float)z * (float)z);
    if (magNorm < 10.0f) return;  // ignore zero-vector I2C glitch

    if (!calSpinActive && hasMagBaseline &&
        (magNorm > magBaseline * 2.5f || magNorm < magBaseline * 0.35f)) {
      if (++magSpikeStreak < 5) return;  // reject transient motor-EMI magnetic spike
      magBaseline    = magNorm;
      magSpikeStreak = 0;
    } else if (!calSpinActive) {
      magSpikeStreak = 0;
      magBaseline = hasMagBaseline ? (0.92f * magBaseline + 0.08f * magNorm) : magNorm;
      hasMagBaseline = true;
    } else {
      magSpikeStreak = 0;
    }

    compassOk = true;
    rawX = x; rawY = y; rawZ = z;

    if (calSpinActive) {
      if (x < calMinX) calMinX = x;
      if (x > calMaxX) calMaxX = x;
      if (y < calMinY) calMinY = y;
      if (y > calMaxY) calMaxY = y;
      calSamples++;
    }

    float deg = computeMagHeading(x, y);
    pushHeadingSample(deg);
  }

  // ── u-blox M10 UBX Config & A-GPS Position Seeding ───────────────
  void sendUbx(uint8_t cls, uint8_t id, const uint8_t *payload, uint16_t len) {
    uint8_t hdr[6] = { 0xB5, 0x62, cls, id, (uint8_t)(len & 0xFF), (uint8_t)(len >> 8) };
    uint8_t cka = 0, ckb = 0;
    for (int i = 2; i < 6; i++) { cka += hdr[i]; ckb += cka; }
    for (uint16_t i = 0; i < len; i++) { cka += payload[i]; ckb += cka; }
    Serial1.write(hdr, 6);
    if (len > 0 && payload) Serial1.write(payload, len);
    Serial1.write(cka);
    Serial1.write(ckb);
  }

  void configureUbxM10() {
    // 1. CFG-PRT: UART1 115200, in=UBX+NMEA, out=UBX+NMEA
    uint8_t prt[20] = {
      1, 0, 0, 0,
      0xD0, 0x08, 0x00, 0x00,
      0x00, 0xC2, 0x01, 0x00,  // 115200 little-endian
      0x07, 0x00,              // inProtoMask: UBX+NMEA+RTCM
      0x03, 0x00,              // outProtoMask: UBX+NMEA
      0, 0, 0, 0
    };
    sendUbx(0x06, 0x00, prt, sizeof(prt));
    delay(30);

    // 2. CFG-VALSET: Ensure UBX-NAV-PVT (0x20910007) + NMEA RMC/GGA @ UART1
    uint8_t valset[] = {
      0x00, 0x01, 0x00, 0x00,
      0x01, 0x00, 0x74, 0x10, 0x01,  // CFG-UART1OUTPROT-UBX = 1
      0x02, 0x00, 0x74, 0x10, 0x01,  // CFG-UART1OUTPROT-NMEA = 1
      0x07, 0x00, 0x91, 0x20, 0x01,  // CFG-MSGOUT-UBX_NAV_PVT_UART1 = 1
      0xAC, 0x00, 0x91, 0x20, 0x01,  // CFG-MSGOUT-NMEA_ID_RMC_UART1 = 1
      0xBB, 0x00, 0x91, 0x20, 0x01   // CFG-MSGOUT-NMEA_ID_GGA_UART1 = 1
    };
    sendUbx(0x06, 0x8A, valset, sizeof(valset));
    delay(30);

    // 3. CFG-RATE: 200 ms = 5 Hz navigation updates
    uint8_t rate[6] = { 0xC8, 0x00, 0x01, 0x00, 0x01, 0x00 };
    sendUbx(0x06, 0x08, rate, sizeof(rate));
    delay(30);

    // 4. CFG-SBAS: enable GAGAN/SBAS
    uint8_t sbas[8] = { 0x01, 0x07, 0x03, 0x00, 0x00, 0x11, 0x05, 0x00 };
    sendUbx(0x06, 0x16, sbas, sizeof(sbas));
    Serial.println("[GPS] u-blox M10 configured (UBX+NMEA @ 5 Hz + SBAS/GAGAN).");
  }

  void injectCachedAgps() {
    Preferences p;
    if (!p.begin("swamn_gps", true)) return;
    double cLat = p.getDouble("lat", 0.0);
    double cLon = p.getDouble("lon", 0.0);
    p.end();
    if (fabs(cLat) < 0.001 && fabs(cLon) < 0.001) return;

    int32_t latE7 = (int32_t)(cLat * 1e7);
    int32_t lonE7 = (int32_t)(cLon * 1e7);
    int32_t altCm = 0;
    uint32_t accCm = 2000000;  // 20 km coarse uncertainty

    uint8_t mga[20];
    mga[0] = 0x01; mga[1] = 0x00; mga[2] = 0x00; mga[3] = 0x00;
    memcpy(&mga[4],  &latE7, 4);
    memcpy(&mga[8],  &lonE7, 4);
    memcpy(&mga[12], &altCm, 4);
    memcpy(&mga[16], &accCm, 4);
    sendUbx(0x13, 0x40, mga, sizeof(mga));
    Serial.printf("[AGPS] Seeded cached position (%.5f, %.5f)\n", cLat, cLon);
  }

  void maybeSaveAgpsCache(double gLat, double gLon) {
    uint32_t now = millis();
    if (now - lastAgpsSaveMs < 60000UL) return;
    lastAgpsSaveMs = now;
    if (fabs(lastSavedAgpsLat) > 0.001 &&
        SwamnGeo::haversineM(lastSavedAgpsLat, lastSavedAgpsLon, gLat, gLon) < 25.0) {
      return;  // skip redundant NVS flash writes
    }
    Preferences p;
    if (p.begin("swamn_gps", false)) {
      p.putDouble("lat", gLat);
      p.putDouble("lon", gLon);
      p.end();
      lastSavedAgpsLat = gLat;
      lastSavedAgpsLon = gLon;
    }
  }

  // ── Fix Validation & Smoothing ───────────────────────────────────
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
      return;
    }
    if (svs < GPS_SATS_MIN && svs > 0) {
      fixesRejected++;
      return;
    }
    if (hasGoodPos) {
      bool fixTimedOut = (lastFixMs > 0) && ((millis() - lastFixMs) > GPS_FIX_MAX_AGE_MS);
      double jump = SwamnGeo::haversineM(lastGoodLat, lastGoodLon, newLat, newLon);
      if (jump > GPS_OUTLIER_MAX_M && !fixTimedOut && consecutiveOutliers < 5) {
        consecutiveOutliers++;
        fixesRejected++;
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
    maybeSaveAgpsCache(newLat, newLon);
  }

  // ── Dual Serial Stream Parser (UBX + NMEA) ───────────────────────
  void pollGnssSerial() {
    while (Serial1.available() > 0) {
      uint8_t b = (uint8_t)Serial1.read();

      // 1. Check UBX state machine
      if (ubxState > 0 || b == 0xB5) {
        bool wasWaitSync2 = (ubxState == 1);
        feedUbxByte(b);
        nmeaActive = false;
        if (!(wasWaitSync2 && ubxState == 0 && b == '$')) {
          continue;
        }
      }

      // 2. Check NMEA sentence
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
        }
      }
    }
  }

  void feedUbxByte(uint8_t b) {
    switch (ubxState) {
      case 0:
        if (b == 0xB5) ubxState = 1;
        break;
      case 1:
        if (b == 0x62) ubxState = 2;
        else if (b != 0xB5) ubxState = 0;
        break;
      case 2:
        ubxCls = b; ubxCkA = b; ubxCkB = b; ubxState = 3;
        break;
      case 3:
        ubxId = b; ubxCkA += b; ubxCkB += ubxCkA; ubxState = 4;
        break;
      case 4:
        ubxLen = b; ubxCkA += b; ubxCkB += ubxCkA; ubxState = 5;
        break;
      case 5:
        ubxLen |= ((uint16_t)b << 8);
        ubxCkA += b; ubxCkB += ubxCkA;
        ubxIdx = 0;
        if (ubxLen > 512) { ubxState = 0; break; }
        if (ubxLen == 0) ubxState = 7;
        else ubxState = 6;
        break;
      case 6:
        if (ubxIdx < sizeof(ubxBuf)) ubxBuf[ubxIdx] = b;
        ubxCkA += b; ubxCkB += ubxCkA;
        ubxIdx++;
        if (ubxIdx >= ubxLen) ubxState = 7;
        break;
      case 7:
        ubxState = (b == ubxCkA) ? 8 : 0;
        break;
      case 8:
        ubxState = 0;
        if (b == ubxCkB) handleUbxPacket();
        break;
    }
  }

  void handleUbxPacket() {
    // UBX-NAV-PVT (0x01, 0x07), >= 92 bytes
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
      float newHdop = (float)pDop * 0.01f;

      acceptOrRejectFix(fixOk, (double)latE7 * 1e-7, (double)lonE7 * 1e-7,
                        spdKmph, crsDeg, numSv, newHdop);
    }
    // UBX-NAV-SAT (0x01, 0x35)
    else if (ubxCls == 0x01 && ubxId == 0x35 && ubxLen >= 8) {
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
    if (!star) return true;  // tolerate checksum-less test sentences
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
    if (!verifyNmeaChecksum(line)) return;
    char *f[20];
    int n = splitCsv(line, f, 20);
    if (n < 6) return;

    // Talker-agnostic check ($GPRMC, $GNRMC, $GNGGA, etc.)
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
      if (qual > 0) {
        if (f[7][0]) sats = (uint8_t)atoi(f[7]);
        if (f[8][0]) hdop = (float)atof(f[8]);
      }
    }
  }
};
