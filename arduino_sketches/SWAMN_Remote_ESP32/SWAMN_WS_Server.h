#pragma once
/*
  SWAMN_WS_Server.h — Minimal Zero-Dependency RFC 6455 WebSocket Server (Port 81)
  ===============================================================================
  Uses only ESP32 built-in WiFiServer + mbedtls SHA1/Base64 (no third-party libs).
  Supports up to 4 concurrent clients, masked browser text frames, Ping/Pong,
  and non-blocking text broadcasts.
*/

#include <Arduino.h>
#include <WiFi.h>
#include <mbedtls/sha1.h>
#include <mbedtls/base64.h>
#include <string.h>

typedef void (*SwamnWsMsgCallback)(uint8_t clientIdx, const char *msg);

class SwamnWsServer {
public:
  static constexpr uint8_t MAX_CLIENTS = 4;

  SwamnWsServer(uint16_t port = 81) : srv(port) {}

  void begin(SwamnWsMsgCallback cb) {
    onMsg = cb;
    for (uint8_t i = 0; i < MAX_CLIENTS; i++) handshaked[i] = false;
    srv.begin();
    srv.setNoDelay(true);
  }

  void loop() {
    // 1. Accept pending TCP client
    if (srv.hasClient()) {
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
      WiFiClient incoming = srv.accept();
#else
      WiFiClient incoming = srv.available();
#endif
      if (incoming) {
        incoming.setNoDelay(true);
        bool placed = false;
        for (uint8_t i = 0; i < MAX_CLIENTS; i++) {
          if (!clients[i] || !clients[i].connected()) {
            clients[i].stop();
            clients[i] = incoming;
            handshaked[i] = false;
            placed = true;
            break;
          }
        }
        if (!placed) incoming.stop();
      }
    }

    // 2. Service each active slot
    for (uint8_t i = 0; i < MAX_CLIENTS; i++) {
      if (!clients[i]) continue;
      if (!clients[i].connected()) {
        clients[i].stop();
        handshaked[i] = false;
        continue;
      }
      if (!handshaked[i]) {
        tryHandshake(i);
      } else {
        pollFrames(i);
      }
    }
  }

  void broadcastText(const char *msg) {
    if (!msg) return;
    size_t len = strlen(msg);
    if (len == 0 || len > 2048) return;
    uint8_t hdr[4];
    size_t hLen = 0;
    hdr[0] = 0x81;  // FIN + text
    if (len <= 125) {
      hdr[1] = (uint8_t)len;
      hLen = 2;
    } else {
      hdr[1] = 126;
      hdr[2] = (uint8_t)(len >> 8);
      hdr[3] = (uint8_t)(len & 0xFF);
      hLen = 4;
    }
    for (uint8_t i = 0; i < MAX_CLIENTS; i++) {
      if (clients[i] && clients[i].connected() && handshaked[i]) {
        clients[i].write(hdr, hLen);
        clients[i].write((const uint8_t *)msg, len);
      }
    }
  }

  uint8_t connectedCount() {
    uint8_t n = 0;
    for (uint8_t i = 0; i < MAX_CLIENTS; i++) {
      if (clients[i] && clients[i].connected() && handshaked[i]) n++;
    }
    return n;
  }

private:
  WiFiServer         srv;
  WiFiClient         clients[MAX_CLIENTS];
  bool               handshaked[MAX_CLIENTS];
  SwamnWsMsgCallback onMsg = nullptr;

  void tryHandshake(uint8_t idx) {
    if (!clients[idx].available()) return;
    String req;
    req.reserve(512);
    uint32_t t0 = millis();
    while (clients[idx].connected() && (millis() - t0) < 120) {
      while (clients[idx].available()) {
        char c = (char)clients[idx].read();
        req += c;
        if (req.endsWith("\r\n\r\n")) break;
        if (req.length() > 1024) break;
      }
      if (req.endsWith("\r\n\r\n")) break;
      delay(1);
    }
    String reqLower = req;
    reqLower.toLowerCase();
    int kPos = reqLower.indexOf("sec-websocket-key:");
    if (kPos < 0) {
      clients[idx].stop();
      return;
    }
    int lineEnd = req.indexOf("\r\n", kPos);
    if (lineEnd < 0) {
      clients[idx].stop();
      return;
    }
    String key  = req.substring(kPos + 18, lineEnd);
    key.trim();

    String concat = key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11";
    uint8_t sha[20];
#if ESP_ARDUINO_VERSION_MAJOR >= 3
    mbedtls_sha1((const unsigned char *)concat.c_str(), concat.length(), sha);
#else
    mbedtls_sha1_ret((const unsigned char *)concat.c_str(), concat.length(), sha);
#endif
    unsigned char b64[48] = {0};
    size_t b64Len = 0;
    mbedtls_base64_encode(b64, sizeof(b64) - 1, &b64Len, sha, sizeof(sha));
    b64[b64Len] = '\0';

    clients[idx].printf(
      "HTTP/1.1 101 Switching Protocols\r\n"
      "Upgrade: websocket\r\n"
      "Connection: Upgrade\r\n"
      "Sec-WebSocket-Accept: %s\r\n\r\n",
      (const char *)b64
    );
    handshaked[idx] = true;
  }

  bool readExact(WiFiClient &c, uint8_t *dst, size_t n) {
    uint32_t t0 = millis();
    size_t got = 0;
    while (got < n && c.connected() && (millis() - t0) < 60) {
      if (c.available()) {
        int r = c.read(dst + got, n - got);
        if (r > 0) got += (size_t)r;
      } else {
        delay(1);
      }
    }
    return got == n;
  }

  void pollFrames(uint8_t idx) {
    WiFiClient &c = clients[idx];
    int safety = 0;
    while (c.available() >= 2 && safety++ < 6) {
      uint8_t b0 = (uint8_t)c.read();
      uint8_t b1 = (uint8_t)c.read();
      uint8_t opcode = b0 & 0x0F;
      bool    masked = (b1 & 0x80) != 0;
      uint16_t plen  = b1 & 0x7F;

      if (plen == 126) {
        uint8_t ext[2];
        if (!readExact(c, ext, 2)) { c.stop(); handshaked[idx] = false; return; }
        plen = ((uint16_t)ext[0] << 8) | ext[1];
      } else if (plen == 127) {
        c.stop();
        handshaked[idx] = false;
        return;
      }
      if ((opcode & 0x08) && plen > 125) {  // RFC 6455 Sec 5.5 control frames <= 125B
        c.stop();
        handshaked[idx] = false;
        return;
      }
      if (plen > 4096) {
        c.stop();
        handshaked[idx] = false;
        return;
      }

      uint8_t mask[4] = {0, 0, 0, 0};
      if (masked && !readExact(c, mask, 4)) {
        c.stop(); handshaked[idx] = false; return;
      }

      static char payload[4097];
      if (plen > 0 && !readExact(c, (uint8_t *)payload, plen)) {
        c.stop(); handshaked[idx] = false; return;
      }
      if (masked) {
        for (uint16_t k = 0; k < plen; k++) {
          payload[k] ^= mask[k & 3];
        }
      }
      payload[plen] = '\0';

      if (opcode == 0x8) {  // Close
        uint8_t closeFrm[2] = {0x88, 0x00};
        c.write(closeFrm, 2);
        c.stop();
        handshaked[idx] = false;
        return;
      } else if (opcode == 0x9) {  // Ping -> Pong
        uint8_t pong[2] = {0x8A, (uint8_t)(plen & 0x7F)};
        c.write(pong, 2);
        if (plen > 0) c.write((const uint8_t *)payload, plen & 0x7F);
      } else if (opcode == 0x1 || opcode == 0x2) {  // Text / Binary
        if (onMsg) onMsg(idx, payload);
      }
    }
  }
};
