#pragma once
/*
  SWAMN_E220.h — Shared EBYTE E220-900T22D Mode / AUX / Register Helper
  =====================================================================
  Matches E220-900T22D User Manual v1.0:
    - Wait for AUX rising edge + >=2ms stabilization on power-on / mode exit (Sec 5.5, 5.6.4, 6.5)
    - Mode 3 (M0=1, M1=1) register configuration at fixed 9600 8N1 (Sec 7.1, 7.2)
    - Frequency formula: 850.125 + CH * 1 MHz (CH = 0..80, factory default 0x17 = 873.125 MHz)
  Keep byte-identical in both SWAMN_Boat_ESP32/ and SWAMN_Remote_ESP32/.
*/

#include <Arduino.h>

static bool swamnLoraAuxSeenHigh = false;

struct SwamnE220Diag {
  bool    auxHigh;
  bool    uartOk;
  uint8_t addh;
  uint8_t addl;
  uint8_t reg0;
  uint8_t reg1;
  uint8_t reg2;
  uint8_t reg3;
  uint8_t rawBytes;
};

static SwamnE220Diag swamnE220LastDiag     = {};
static bool          swamnE220LastInitOk   = true;
static bool          swamnE220LastConfigOk = true;
static bool          swamnE220LastTxFailed = false;

static inline bool swamnE220HwOk() {
  return swamnE220LastDiag.auxHigh && swamnE220LastDiag.uartOk &&
         swamnE220LastConfigOk && swamnE220LastInitOk;
}

static inline bool swamnWaitLoraAuxHigh(uint8_t auxPin, uint32_t timeoutMs) {
  uint32_t t0 = millis();
  while (digitalRead(auxPin) == LOW) {
    if (millis() - t0 >= timeoutMs) return false;
    delay(1);
  }
  swamnLoraAuxSeenHigh = true;
  delay(3); // Datasheet Table 5-1 #3: new mode requires >=2ms after AUX rising edge
  return true;
}

static inline void swamnInitE220Module(uint8_t rxPin, uint8_t txPin, uint8_t auxPin,
                                       uint8_t m0Pin, uint8_t m1Pin, uint32_t baud,
                                       bool autoConfig, uint8_t channel,
                                       uint8_t airRateBits, uint8_t powerBits) {
  pinMode(auxPin, INPUT);
  pinMode(rxPin, INPUT_PULLUP);
  pinMode(m0Pin, OUTPUT);
  pinMode(m1Pin, OUTPUT);

  Serial2.setRxBufferSize(512);
  Serial2.begin(baud, SERIAL_8N1, rxPin, txPin);

  if (autoConfig) {
    // Section 7.1: Mode 3 (M1=1, M0=1) only supports 9600 8N1
    if (baud != 9600) {
      Serial2.updateBaudRate(9600);
    }
    digitalWrite(m0Pin, HIGH);
    digitalWrite(m1Pin, HIGH);
    swamnWaitLoraAuxHigh(auxPin, 500);
    delay(15);
    while (Serial2.available() > 0) Serial2.read();

    uint8_t safeCh = (channel <= 80) ? channel : 18;
    uint8_t cmd[9] = {
      0xC0, 0x00, 0x06,                            // Write permanent registers 00H..05H
      0x00, 0x00,                                  // ADDH=0x00, ADDL=0x00
      (uint8_t)(0x60 | (airRateBits & 0x07)),      // REG0: 9600 8N1 + chosen air rate
      (uint8_t)(powerBits & 0x03),                 // REG1: 200B sub-packet, TX power bits
      safeCh,                                      // REG2: CH (850.125 + CH * 1 MHz)
      0x00                                         // REG3: Transparent mode, RSSI/LBT off
    };
    Serial2.write(cmd, sizeof(cmd));
    Serial2.flush();

    uint8_t resp[9] = {0};
    uint8_t rIdx = 0;
    uint32_t t0 = millis();
    while ((millis() - t0) < 300 && rIdx < sizeof(resp)) {
      if (Serial2.available() > 0) resp[rIdx++] = (uint8_t)Serial2.read();
      else delay(1);
    }
    if (rIdx >= 9 && resp[0] == 0xC1 && resp[1] == 0x00 && resp[2] == 0x06) {
      swamnE220LastConfigOk = true;
      Serial.printf("[RADIO] E220 configured -> CH=%u (%.3f MHz), REG0=0x%02X, REG1=0x%02X\n",
                    safeCh, 850.125f + (float)safeCh, resp[5], resp[6]);
    } else {
      swamnE220LastConfigOk = false;
      Serial.printf("[RADIO] WARN: E220 Mode 3 config got %u bytes (check wiring/power).\n", rIdx);
    }
    if (baud != 9600) {
      Serial2.updateBaudRate(baud);
    }
  } else {
    swamnE220LastConfigOk = true;
  }

  // Enter Normal Transmission Mode 0 (M0=0, M1=0) and wait for AUX rising edge (Sec 5.5 & 6.5)
  digitalWrite(m0Pin, LOW);
  digitalWrite(m1Pin, LOW);
  bool auxReady = swamnWaitLoraAuxHigh(auxPin, 600);
  swamnE220LastInitOk = auxReady;
  if (!auxReady) {
    Serial.println("[RADIO] WARN: E220 AUX stayed LOW (normal if module not wired yet).");
  }
  while (Serial2.available() > 0) Serial2.read();
  Serial.printf("[RADIO] EBYTE E220-900T22D ready on Serial2 (%lu baud).\n", (unsigned long)baud);
}

static inline bool swamnLoraSendRaw(uint8_t auxPin, const uint8_t *buf, size_t len) {
  if (digitalRead(auxPin) == HIGH) {
    swamnLoraAuxSeenHigh = true;
  } else if (swamnLoraAuxSeenHigh) {
    uint32_t t0 = millis();
    while (digitalRead(auxPin) == LOW && (millis() - t0) < 60) {
      delay(1);
    }
    if (digitalRead(auxPin) == LOW) {
      swamnE220LastTxFailed = true;
      return false;
    }
    swamnLoraAuxSeenHigh = true;
    delay(2);
  }
  bool ok = (Serial2.write(buf, len) == len);
  swamnE220LastTxFailed = !ok;
  return ok;
}

static inline SwamnE220Diag swamnTestE220Module(uint8_t rxPin, uint8_t txPin, uint8_t auxPin,
                                                uint8_t m0Pin, uint8_t m1Pin, uint32_t baud) {
  SwamnE220Diag d = {};
  pinMode(auxPin, INPUT);
  pinMode(rxPin, INPUT_PULLUP);
  pinMode(m0Pin, OUTPUT);
  pinMode(m1Pin, OUTPUT);

  Serial2.setRxBufferSize(512);
  Serial2.begin(9600, SERIAL_8N1, rxPin, txPin);

  digitalWrite(m0Pin, HIGH);
  digitalWrite(m1Pin, HIGH);
  d.auxHigh = swamnWaitLoraAuxHigh(auxPin, 500);
  delay(20);
  while (Serial2.available() > 0) Serial2.read();

  const uint8_t readCmd[3] = { 0xC1, 0x00, 0x06 };
  Serial2.write(readCmd, sizeof(readCmd));
  Serial2.flush();

  uint8_t resp[9] = {0};
  uint8_t rIdx = 0;
  uint32_t t0 = millis();
  while ((millis() - t0) < 350 && rIdx < sizeof(resp)) {
    if (Serial2.available() > 0) resp[rIdx++] = (uint8_t)Serial2.read();
    else delay(1);
  }
  d.rawBytes = rIdx;
  if (rIdx >= 9 && resp[0] == 0xC1 && resp[1] == 0x00 && resp[2] == 0x06) {
    d.uartOk = true;
    d.addh   = resp[3];
    d.addl   = resp[4];
    d.reg0   = resp[5];
    d.reg1   = resp[6];
    d.reg2   = resp[7];
    d.reg3   = resp[8];
    Serial.printf("[LORA TEST] PASS: AUX=%s, UART=OK, CH=%u (%.3f MHz), REG0=0x%02X, REG1=0x%02X, REG3=0x%02X\n",
                  d.auxHigh ? "HIGH" : "LOW",
                  d.reg2, 850.125f + (float)d.reg2, d.reg0, d.reg1, d.reg3);
  } else {
    d.uartOk = false;
    Serial.printf("[LORA TEST] FAIL: AUX=%s, UART got %u/9 bytes (check VCC=5V, GND, TXD->%u, RXD->%u, M0->%u, M1->%u, AUX->%u)\n",
                  d.auxHigh ? "HIGH" : "LOW", rIdx, rxPin, txPin, m0Pin, m1Pin, auxPin);
  }

  digitalWrite(m0Pin, LOW);
  digitalWrite(m1Pin, LOW);
  bool mode0Aux = swamnWaitLoraAuxHigh(auxPin, 500);
  if (baud != 9600) {
    Serial2.updateBaudRate(baud);
  }
  while (Serial2.available() > 0) Serial2.read();
  swamnE220LastDiag = d;
  swamnE220LastInitOk = mode0Aux;
  if (d.auxHigh && d.uartOk && mode0Aux) {
    swamnE220LastConfigOk = true;
  }
  return d;
}
