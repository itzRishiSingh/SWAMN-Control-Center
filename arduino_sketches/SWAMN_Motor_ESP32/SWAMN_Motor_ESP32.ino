/*
  SWAMN_Motor_ESP32  v2.0
  ========================
  Tank-drive controller + onboard Return-to-Home (RTH).

  Changes from v1:
    - NVS storage for home GPS coordinate (persists reboots)
    - New endpoints: /home/set  /home/get  /rth  /rth/cancel
    - FreeRTOS RTH task (Core 0) — autonomous nav when PC disconnects
    - Watchdog: 5 s stop (unchanged) + 60 s → auto-launch RTH if home is set
    - HTTPClient polls GPS ESP8266 (192.168.4.4/gps) during RTH

  Network:
    Static IP : 192.168.4.101
    GPS board  : http://192.168.4.103  (must be alive for RTH to work)

  Drive API (unchanged):
    GET /drive?left=N&right=N   N = -100..100
    GET /stop
    GET /status

  Home / RTH API (new):
    GET /home/set?lat=X&lon=Y   → save home to flash, reply {ok:true}
    GET /home/get               → {set:true,lat:X,lon:Y} or {set:false}
    GET /rth                    → trigger RTH immediately
    GET /rth/cancel             → cancel RTH, resume PC control
*/

#include <Arduino.h>
#include <WebServer.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <Preferences.h>
#include <math.h>
#include <esp_wifi.h>    // esp_wifi_set_max_tx_power()

// ── WiFi ──────────────────────────────────────────────────────
const char *WIFI_SSID     = "SWAMN_NET";
const char *WIFI_PASSWORD = "swamn1234";
const char *DEVICE_HOSTNAME = "swamn-motor";

// ── GPS board ─────────────────────────────────────────────────
const char *GPS_URL = "http://192.168.4.103";

// -- Timing ----------------------------------------------------------
const uint32_t SERIAL_BAUD            = 115200;
const uint32_t WIFI_CONNECT_TIMEOUT_MS = 15000;  // 15 s initial connect
const uint32_t WIFI_RECONNECT_MS      = 5000;    // retry every 5 s if dropped
const uint32_t COMMAND_STOP_MS        = 5000;    // stop if no cmd for 5 s
const uint32_t COMMAND_RTH_MS         = 60000;   // launch RTH if no cmd for 60 s

// ── RTH settings ──────────────────────────────────────────────
const float    RTH_HOME_RADIUS_M = 3.0f;   // consider home reached within 3 m
const int      RTH_SPEED         = 35;     // motor % during RTH (keep gentle)
const uint32_t RTH_GPS_POLL_MS   = 600;    // how often to poll GPS during RTH

// ── Motor pins (BTS7960 dual H-bridge) ───────────────────────
const int LEFT_RPWM_PIN  = 25;
const int LEFT_LPWM_PIN  = 26;
const int LEFT_REN_PIN   = 27;
const int LEFT_LEN_PIN   = 14;
const int RIGHT_RPWM_PIN = 32;
const int RIGHT_LPWM_PIN = 33;
const int RIGHT_REN_PIN  = 12;
const int RIGHT_LEN_PIN  = 13;

const int PWM_FREQ      = 20000;
const int PWM_RES_BITS  = 8;
const int LEFT_RPWM_CH  = 8;
const int LEFT_LPWM_CH  = 9;
const int RIGHT_RPWM_CH = 10;
const int RIGHT_LPWM_CH = 11;

#ifndef ESP_ARDUINO_VERSION_MAJOR
#define ESP_ARDUINO_VERSION_MAJOR 2
#endif

// -- Global state -----------------------------------------------------
WebServer   server(80);
Preferences prefs;

int      currentLeft       = 0;
int      currentRight      = 0;
uint32_t lastDriveCommandMs = 0;
bool     rthActive         = false;
bool     homeSet           = false;
float    homeLat           = 0.0f;
float    homeLon           = 0.0f;
TaskHandle_t rthTaskHandle = nullptr;
uint32_t lastReconnectAttemptMs = 0;  // Wi-Fi reconnect watchdog

// ── Motor driver descriptor (must be global for auto-prototype gen) ───────────
struct MotorDriver { int rpwm, lpwm, ren, len, rpwmCh, lpwmCh; };
const MotorDriver L = {LEFT_RPWM_PIN, LEFT_LPWM_PIN, LEFT_REN_PIN, LEFT_LEN_PIN, LEFT_RPWM_CH, LEFT_LPWM_CH};
const MotorDriver R = {RIGHT_RPWM_PIN, RIGHT_LPWM_PIN, RIGHT_REN_PIN, RIGHT_LEN_PIN, RIGHT_RPWM_CH, RIGHT_LPWM_CH};

// ─────────────────────────────────────────────────────────────
//  Math helpers (Haversine + bearing)
// ─────────────────────────────────────────────────────────────
static float deg2rad(float d) { return d * (float)M_PI / 180.0f; }

float haversineM(float lat1, float lon1, float lat2, float lon2) {
  float rlat1 = deg2rad(lat1), rlon1 = deg2rad(lon1);
  float rlat2 = deg2rad(lat2), rlon2 = deg2rad(lon2);
  float dlat = rlat2 - rlat1, dlon = rlon2 - rlon1;
  float a = sinf(dlat/2)*sinf(dlat/2) +
            cosf(rlat1)*cosf(rlat2)*sinf(dlon/2)*sinf(dlon/2);
  return 6371000.0f * 2.0f * atan2f(sqrtf(a), sqrtf(1.0f - a));
}

float bearingDeg(float lat1, float lon1, float lat2, float lon2) {
  float rlat1 = deg2rad(lat1), rlon1 = deg2rad(lon1);
  float rlat2 = deg2rad(lat2), rlon2 = deg2rad(lon2);
  float dlon  = rlon2 - rlon1;
  float y = sinf(dlon) * cosf(rlat2);
  float x = cosf(rlat1)*sinf(rlat2) - sinf(rlat1)*cosf(rlat2)*cosf(dlon);
  float b = fmod(atan2f(y, x) * 180.0f / (float)M_PI + 360.0f, 360.0f);
  return b;
}

// Signed angle error: -180..+180, positive = turn right
float signedError(float target, float current) {
  float e = fmod(target - current + 540.0f, 360.0f) - 180.0f;
  return e;
}

// ─────────────────────────────────────────────────────────────
//  Minimal JSON field extractor (no library needed)
//  Extracts the numeric value after "key": from a JSON string.
// ─────────────────────────────────────────────────────────────
static float jsonFloat(const String &body, const char *key, float def = 0.0f) {
  String search = String("\"") + key + "\":";
  int idx = body.indexOf(search);
  if (idx < 0) return def;
  idx += search.length();
  // Skip whitespace
  while (idx < (int)body.length() && body[idx] == ' ') idx++;
  // Handle null/false/true
  if (body[idx] == 'n' || body[idx] == 'f') return def;
  return body.substring(idx).toFloat();
}

static bool jsonBool(const String &body, const char *key) {
  String search = String("\"") + key + "\":true";
  return body.indexOf(search) >= 0;
}

// ─────────────────────────────────────────────────────────────
//  Motor control
// ─────────────────────────────────────────────────────────────
int clampPercent(int v) { return constrain(v, -100, 100); }
uint8_t percentToDuty(int p) { return (uint8_t)map(abs(clampPercent(p)), 0, 100, 0, 255); }

void attachPwm(int pin, int ch) {
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  ledcAttachChannel(pin, PWM_FREQ, PWM_RES_BITS, ch);
#else
  ledcSetup(ch, PWM_FREQ, PWM_RES_BITS); ledcAttachPin(pin, ch);
#endif
}
void writePwm(int pin, int ch, uint8_t duty) {
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  ledcWrite(pin, duty);
#else
  ledcWrite(ch, duty);
#endif
}



void configureMotor(const MotorDriver &m) {
  pinMode(m.ren, OUTPUT); pinMode(m.len, OUTPUT);
  digitalWrite(m.ren, HIGH); digitalWrite(m.len, HIGH);
  attachPwm(m.rpwm, m.rpwmCh); attachPwm(m.lpwm, m.lpwmCh);
  writePwm(m.rpwm, m.rpwmCh, 0); writePwm(m.lpwm, m.lpwmCh, 0);
}

void setMotor(const MotorDriver &m, int pct) {
  int c = clampPercent(pct); uint8_t d = percentToDuty(c);
  if      (c > 0) { writePwm(m.rpwm,m.rpwmCh,d); writePwm(m.lpwm,m.lpwmCh,0); }
  else if (c < 0) { writePwm(m.rpwm,m.rpwmCh,0); writePwm(m.lpwm,m.lpwmCh,d); }
  else            { writePwm(m.rpwm,m.rpwmCh,0); writePwm(m.lpwm,m.lpwmCh,0); }
}

void drive(int leftPct, int rightPct) {
  currentLeft  = clampPercent(leftPct);
  currentRight = clampPercent(rightPct);
  setMotor(L, currentLeft);
  setMotor(R, currentRight);
  lastDriveCommandMs = millis();
}

void stopMotors() {
  currentLeft = 0; currentRight = 0;
  setMotor(L, 0); setMotor(R, 0);
}

// ─────────────────────────────────────────────────────────────
//  RTH FreeRTOS Task (runs on Core 0)
// ─────────────────────────────────────────────────────────────
void rthTask(void *param) {
  Serial.println("[RTH] Task started — heading home.");
  HTTPClient http;
  uint32_t startMs = millis();

  while (rthActive) {
    // Fetch GPS data from GPS ESP8266
    http.begin(String(GPS_URL) + "/gps");
    http.setTimeout(1500);
    int code = http.GET();

    if (code == 200) {
      String body = http.getString();
      bool fix     = jsonBool(body, "fix");
      float curLat = jsonFloat(body, "lat");
      float curLon = jsonFloat(body, "lon");
      float curHdg = jsonFloat(body, "heading_deg", -1.0f);
      bool compassOk = jsonBool(body, "compass_ok");

      if (!fix) {
        // No GPS fix — stop and wait
        stopMotors();
        Serial.println("[RTH] Waiting for GPS fix…");
        http.end();
        vTaskDelay(1000 / portTICK_PERIOD_MS);
        continue;
      }

      float dist = haversineM(curLat, curLon, homeLat, homeLon);
      Serial.printf("[RTH] Dist to home: %.1f m  heading: %.0f°\n", dist, curHdg);

      if (dist <= RTH_HOME_RADIUS_M) {
        stopMotors();
        rthActive = false;
        Serial.println("[RTH] ✅ HOME REACHED — motors stopped.");
        http.end();
        break;
      }

      // Valid heading from compass?
      if (!compassOk || curHdg < 0) {
        // No heading — just drive straight and wait
        drive(RTH_SPEED, RTH_SPEED);
        http.end();
        vTaskDelay(RTH_GPS_POLL_MS / portTICK_PERIOD_MS);
        continue;
      }

      // Proportional heading controller (same logic as PC)
      float desired = bearingDeg(curLat, curLon, homeLat, homeLon);
      float err     = signedError(desired, curHdg);
      int l, r;
      if (fabsf(err) > 70.0f) {
        // Full in-place spin turn
        l = (err > 0) ?  RTH_SPEED : -RTH_SPEED;
        r = -l;
      } else {
        float corr = constrain((err / 60.0f) * RTH_SPEED, -(float)RTH_SPEED, (float)RTH_SPEED);
        l = (int)constrain(RTH_SPEED + corr, -100.0f, 100.0f);
        r = (int)constrain(RTH_SPEED - corr, -100.0f, 100.0f);
      }
      drive(l, r);
    } else {
      Serial.printf("[RTH] GPS poll failed (HTTP %d) — holding course.\n", code);
    }
    http.end();
    vTaskDelay(RTH_GPS_POLL_MS / portTICK_PERIOD_MS);
  }

  // Clean up
  stopMotors();
  rthTaskHandle = nullptr;
  Serial.println("[RTH] Task ended.");
  vTaskDelete(NULL);
}

void startRTH() {
  if (!homeSet) { Serial.println("[RTH] No home set — cannot RTH."); return; }
  if (rthActive) return;
  rthActive = true;
  // lastDriveCommandMs update prevents the 5s watchdog from fighting RTH
  lastDriveCommandMs = millis();
  xTaskCreatePinnedToCore(rthTask, "RTH", 8192, nullptr, 1, &rthTaskHandle, 0);
  Serial.printf("[RTH] Launched. Home: %.6f, %.6f\n", homeLat, homeLon);
}

void cancelRTH() {
  if (!rthActive) return;
  rthActive = false;
  // rthTaskHandle will self-delete when it sees rthActive == false
  stopMotors();
  lastDriveCommandMs = millis();
  Serial.println("[RTH] Cancelled by PC command.");
}

// ─────────────────────────────────────────────────────────────
//  NVS home storage
// ─────────────────────────────────────────────────────────────
void loadHome() {
  prefs.begin("swamn", true);   // read-only
  homeSet = prefs.getBool("home_set", false);
  homeLat = prefs.getFloat("home_lat", 0.0f);
  homeLon = prefs.getFloat("home_lon", 0.0f);
  prefs.end();
  if (homeSet) Serial.printf("Home loaded from flash: %.6f, %.6f\n", homeLat, homeLon);
  else         Serial.println("No home saved in flash.");
}

void saveHome(float lat, float lon) {
  prefs.begin("swamn", false);  // read-write
  prefs.putBool("home_set", true);
  prefs.putFloat("home_lat", lat);
  prefs.putFloat("home_lon", lon);
  prefs.end();
  homeLat = lat; homeLon = lon; homeSet = true;
  Serial.printf("Home saved: %.6f, %.6f\n", lat, lon);
}

// ─────────────────────────────────────────────────────────────
//  HTTP helpers
// ─────────────────────────────────────────────────────────────
void addCors() {
  server.sendHeader("Access-Control-Allow-Origin",  "*");
  server.sendHeader("Access-Control-Allow-Methods", "GET,OPTIONS");
  server.sendHeader("Access-Control-Allow-Headers", "Content-Type");
}
void sendJson(String body, int code = 200) {
  addCors(); server.send(code, "application/json", body);
}

String statusJson() {
  String b = "{";
  b += "\"device\":\"motor_esp32\",";
  b += "\"left\":"  + String(currentLeft)  + ",";
  b += "\"right\":" + String(currentRight) + ",";
  b += "\"rth_active\":" + String(rthActive ? "true" : "false") + ",";
  b += "\"home_set\":" + String(homeSet ? "true" : "false") + ",";
  if (homeSet) {
    b += "\"home_lat\":" + String(homeLat, 6) + ",";
    b += "\"home_lon\":" + String(homeLon, 6) + ",";
  }
  b += "\"wifi\":\"" + String(WiFi.status() == WL_CONNECTED ? "connected" : "disconnected") + "\",";
  b += "\"ip\":\"" + WiFi.localIP().toString() + "\",";
  b += "\"ms_since_command\":" + String(millis() - lastDriveCommandMs);
  b += "}";
  return b;
}

// ─────────────────────────────────────────────────────────────
//  Route handlers
// ─────────────────────────────────────────────────────────────
void handleRoot() {
  addCors();
  server.send(200, "text/plain",
    "SWAMN Motor ESP32 v2.0\n"
    "GET /drive?left=-100..100&right=-100..100\n"
    "GET /stop\n"
    "GET /status\n"
    "GET /home/set?lat=X&lon=Y\n"
    "GET /home/get\n"
    "GET /rth\n"
    "GET /rth/cancel\n");
}

void handleDrive() {
  if (rthActive) { sendJson("{\"ok\":false,\"error\":\"RTH active — cancel first\"}",409); return; }
  if (!server.hasArg("left") || !server.hasArg("right")) {
    sendJson("{\"ok\":false,\"error\":\"missing left or right\"}", 400); return;
  }
  drive(server.arg("left").toInt(), server.arg("right").toInt());
  sendJson(statusJson());
}

void handleStop() {
  cancelRTH();
  stopMotors();
  sendJson(statusJson());
}

void handleStatus() { sendJson(statusJson()); }

void handleHomeSet() {
  if (!server.hasArg("lat") || !server.hasArg("lon")) {
    sendJson("{\"ok\":false,\"error\":\"missing lat or lon\"}", 400); return;
  }
  float lat = server.arg("lat").toFloat();
  float lon = server.arg("lon").toFloat();
  if (lat == 0.0f && lon == 0.0f) {
    sendJson("{\"ok\":false,\"error\":\"invalid coordinates\"}", 400); return;
  }
  saveHome(lat, lon);
  sendJson("{\"ok\":true,\"lat\":" + String(lat, 6) + ",\"lon\":" + String(lon, 6) + "}");
}

void handleHomeGet() {
  if (!homeSet) { sendJson("{\"set\":false}"); return; }
  sendJson("{\"set\":true,\"lat\":" + String(homeLat, 6) + ",\"lon\":" + String(homeLon, 6) + "}");
}

void handleRTH() {
  if (!homeSet) { sendJson("{\"ok\":false,\"error\":\"No home set\"}", 400); return; }
  if (rthActive) { sendJson("{\"ok\":true,\"msg\":\"RTH already active\"}"); return; }
  startRTH();
  sendJson("{\"ok\":true,\"msg\":\"RTH launched\",\"home_lat\":" + String(homeLat,6) +
           ",\"home_lon\":" + String(homeLon,6) + "}");
}

void handleRTHCancel() {
  cancelRTH();
  sendJson("{\"ok\":true,\"msg\":\"RTH cancelled\"}");
}

void handleOptions() { addCors(); server.send(204, "text/plain", ""); }
void handleNotFound() {
  if (server.method() == HTTP_OPTIONS) { handleOptions(); return; }
  sendJson("{\"ok\":false,\"error\":\"not found\"}", 404);
}

// ─────────────────────────────────────────────────────────────
//  WiFi + Routes setup
// ─────────────────────────────────────────────────────────────
void connectWifi() {
  WiFi.mode(WIFI_STA);
  WiFi.setHostname(DEVICE_HOSTNAME);
  WiFi.setAutoReconnect(true);   // driver-level auto-reconnect
  WiFi.persistent(false);        // don't re-save creds to flash every time
  esp_wifi_set_max_tx_power(80); // 20 dBm -- max TX power for maximum range
  WiFi.config(
    IPAddress(192, 168, 4, 101),   // static IP for Motor ESP32
    IPAddress(192, 168, 4, 1),
    IPAddress(255, 255, 255, 0)
  );
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.print("Connecting to Wi-Fi");
  uint32_t t = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t < WIFI_CONNECT_TIMEOUT_MS) {
    delay(500); Serial.print(".");
  }
  Serial.println();
  if (WiFi.status() == WL_CONNECTED)
    Serial.printf("Motor ESP32 v2.0 ready at http://%s\n", WiFi.localIP().toString().c_str());
  else
    Serial.println("Wi-Fi failed on boot -- reconnect watchdog will retry every 5 s.");
}

// Called every loop() -- silently reconnects if the Wi-Fi link dropped.
// Does not block loop() for more than 3 s.
void checkWifi() {
  if (WiFi.status() == WL_CONNECTED) return;
  uint32_t now = millis();
  if (now - lastReconnectAttemptMs < WIFI_RECONNECT_MS) return;
  lastReconnectAttemptMs = now;
  Serial.println("[WiFi] Connection lost -- attempting reconnect...");
  WiFi.disconnect();
  delay(100);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  uint32_t t = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t < 3000) delay(100);
  if (WiFi.status() == WL_CONNECTED)
    Serial.printf("[WiFi] Reconnected -> http://%s\n", WiFi.localIP().toString().c_str());
  else
    Serial.println("[WiFi] Reconnect failed -- will retry in 5 s.");
}


void setupRoutes() {
  server.on("/",            HTTP_GET,     handleRoot);
  server.on("/drive",       HTTP_GET,     handleDrive);
  server.on("/drive",       HTTP_OPTIONS, handleOptions);
  server.on("/stop",        HTTP_GET,     handleStop);
  server.on("/status",      HTTP_GET,     handleStatus);
  server.on("/ping",        HTTP_GET,     handleStatus);
  server.on("/home/set",    HTTP_GET,     handleHomeSet);
  server.on("/home/get",    HTTP_GET,     handleHomeGet);
  server.on("/rth",         HTTP_GET,     handleRTH);
  server.on("/rth/cancel",  HTTP_GET,     handleRTHCancel);
  server.onNotFound(handleNotFound);
  server.begin();
}

// ─────────────────────────────────────────────────────────────
//  Watchdog — runs every loop() cycle
// ─────────────────────────────────────────────────────────────
void updateWatchdog() {
  if (rthActive) {
    // RTH is managing the motors — reset the clock so watchdog doesn't fight it
    lastDriveCommandMs = millis();
    return;
  }
  uint32_t silent = millis() - lastDriveCommandMs;
  // 5 s: stop motors if they were running
  if (silent > COMMAND_STOP_MS && (currentLeft != 0 || currentRight != 0)) {
    stopMotors();
    Serial.println("Watchdog: motors stopped (5 s timeout).");
  }
  // 60 s: launch RTH if home is set
  if (silent > COMMAND_RTH_MS && homeSet) {
    Serial.println("Watchdog: PC silent 60 s — launching RTH.");
    startRTH();
  }
}

// ─────────────────────────────────────────────────────────────
//  Setup / Loop
// ─────────────────────────────────────────────────────────────
void setup() {
  Serial.begin(SERIAL_BAUD);
  Serial.println("\n╔══════════════════════════════╗");
  Serial.println("║  SWAMN Motor ESP32  v2.0    ║");
  Serial.println("╚══════════════════════════════╝\n");

  configureMotor(L); configureMotor(R); stopMotors();
  loadHome();
  connectWifi();
  setupRoutes();
  lastDriveCommandMs = millis();  // start watchdog clock after boot
}

void loop() {
  checkWifi();            // reconnect silently if dropped
  server.handleClient();
  updateWatchdog();
}
