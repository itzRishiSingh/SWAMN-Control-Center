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
#include <stdint.h>
#include <string.h>

typedef void (*SwamnWsMsgCallback)(uint8_t clientIdx, const char *msg);

class SwamnWsServer {
public:
  static constexpr uint8_t MAX_CLIENTS = 4;

  bool errConnDrop         = false;
  bool errHandshakeOrFrame = false;
  bool errBroadcastLen     = false;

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
        if (!placed) {
          incoming.stop();
          errConnDrop = true;
        }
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
    if (!msg) {
      errBroadcastLen = true;
      return;
    }
    size_t len = strlen(msg);
    if (len == 0 || len > 2048) {
      errBroadcastLen = true;
      return;
    }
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
      errHandshakeOrFrame = true;
      return;
    }
    int lineEnd = req.indexOf("\r\n", kPos);
    if (lineEnd < 0) {
      clients[idx].stop();
      errHandshakeOrFrame = true;
      return;
    }
    String key  = req.substring(kPos + 18, lineEnd);
    key.trim();

    String concat = key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11";
    uint8_t sha[20];
    sha1((const uint8_t *)concat.c_str(), concat.length(), sha);
    char b64[48] = {0};
    base64Encode(sha, sizeof(sha), b64, sizeof(b64));

    clients[idx].printf(
      "HTTP/1.1 101 Switching Protocols\r\n"
      "Upgrade: websocket\r\n"
      "Connection: Upgrade\r\n"
      "Sec-WebSocket-Accept: %s\r\n\r\n",
      b64
    );
    handshaked[idx] = true;
  }

  static inline uint32_t rotl32(uint32_t v, uint8_t n) {
    return (v << n) | (v >> (32 - n));
  }

  static void sha1(const uint8_t *data, size_t len, uint8_t out[20]) {
    uint32_t h0 = 0x67452301UL;
    uint32_t h1 = 0xEFCDAB89UL;
    uint32_t h2 = 0x98BADCFEUL;
    uint32_t h3 = 0x10325476UL;
    uint32_t h4 = 0xC3D2E1F0UL;

    uint64_t bitLen = (uint64_t)len * 8ULL;
    size_t paddedLen = ((len + 9 + 63) / 64) * 64;
    uint8_t block[64];
    uint32_t w[80];

    for (size_t off = 0; off < paddedLen; off += 64) {
      memset(block, 0, 64);
      for (size_t i = 0; i < 64; i++) {
        size_t pos = off + i;
        if (pos < len) block[i] = data[pos];
        else if (pos == len) block[i] = 0x80;
        else if (pos >= paddedLen - 8) {
          uint8_t shift = (uint8_t)((paddedLen - 1 - pos) * 8);
          block[i] = (uint8_t)((bitLen >> shift) & 0xFF);
        }
      }
      for (int i = 0; i < 16; i++) {
        w[i] = ((uint32_t)block[i * 4] << 24) | ((uint32_t)block[i * 4 + 1] << 16) |
               ((uint32_t)block[i * 4 + 2] << 8) | (uint32_t)block[i * 4 + 3];
      }
      for (int i = 16; i < 80; i++) {
        w[i] = rotl32(w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16], 1);
      }
      uint32_t a = h0, b = h1, c = h2, d = h3, e = h4;
      for (int i = 0; i < 80; i++) {
        uint32_t f, k;
        if (i < 20)      { f = (b & c) | ((~b) & d);           k = 0x5A827999UL; }
        else if (i < 40) { f = b ^ c ^ d;                      k = 0x6ED9EBA1UL; }
        else if (i < 60) { f = (b & c) | (b & d) | (c & d);    k = 0x8F1BBCDCUL; }
        else             { f = b ^ c ^ d;                      k = 0xCA62C1D6UL; }
        uint32_t temp = rotl32(a, 5) + f + e + k + w[i];
        e = d; d = c; c = rotl32(b, 30); b = a; a = temp;
      }
      h0 += a; h1 += b; h2 += c; h3 += d; h4 += e;
    }

    uint32_t hs[5] = { h0, h1, h2, h3, h4 };
    for (int i = 0; i < 5; i++) {
      out[i * 4]     = (uint8_t)((hs[i] >> 24) & 0xFF);
      out[i * 4 + 1] = (uint8_t)((hs[i] >> 16) & 0xFF);
      out[i * 4 + 2] = (uint8_t)((hs[i] >> 8) & 0xFF);
      out[i * 4 + 3] = (uint8_t)(hs[i] & 0xFF);
    }
  }

  static void base64Encode(const uint8_t *in, size_t len, char *out, size_t outMax) {
    static const char tbl[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    size_t o = 0;
    for (size_t i = 0; i < len && (o + 4) < outMax; i += 3) {
      uint32_t v = ((uint32_t)in[i] << 16);
      if (i + 1 < len) v |= ((uint32_t)in[i + 1] << 8);
      if (i + 2 < len) v |= (uint32_t)in[i + 2];
      out[o++] = tbl[(v >> 18) & 0x3F];
      out[o++] = tbl[(v >> 12) & 0x3F];
      out[o++] = (i + 1 < len) ? tbl[(v >> 6) & 0x3F] : '=';
      out[o++] = (i + 2 < len) ? tbl[v & 0x3F] : '=';
    }
    if (outMax > 0) out[o < outMax ? o : outMax - 1] = '\0';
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
        if (!readExact(c, ext, 2)) { c.stop(); handshaked[idx] = false; errHandshakeOrFrame = true; return; }
        plen = ((uint16_t)ext[0] << 8) | ext[1];
      } else if (plen == 127) {
        c.stop();
        handshaked[idx] = false;
        errHandshakeOrFrame = true;
        return;
      }
      if ((opcode & 0x08) && plen > 125) {  // RFC 6455 Sec 5.5 control frames <= 125B
        c.stop();
        handshaked[idx] = false;
        errHandshakeOrFrame = true;
        return;
      }
      if (plen > 4096) {
        c.stop();
        handshaked[idx] = false;
        errHandshakeOrFrame = true;
        return;
      }

      uint8_t mask[4] = {0, 0, 0, 0};
      if (masked && !readExact(c, mask, 4)) {
        c.stop(); handshaked[idx] = false; errHandshakeOrFrame = true; return;
      }

      static char payload[4097];
      if (plen > 0 && !readExact(c, (uint8_t *)payload, plen)) {
        c.stop(); handshaked[idx] = false; errHandshakeOrFrame = true; return;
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
