#pragma once
/*
  SWAMN_E220_Nano.h — EBYTE E220-900T22D Helper for Nano 33 BLE Sense Rev2 (Serial1)
  ===================================================================================
*/

#include <Arduino.h>

static bool swamnLoraAuxSeenHigh = false;

static inline bool swamnWaitLoraAuxHigh(uint8_t auxPin, uint32_t timeoutMs) {
  uint32_t t0 = millis();
  while (digitalRead(auxPin) == LOW) {
    if (millis() - t0 >= timeoutMs) return false;
    delay(1);
  }
  swamnLoraAuxSeenHigh = true;
  delay(3);
  return true;
}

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
static bool          swamnE220ConfigOk     = true;
static bool          swamnE220AuxReady     = true;
static bool          swamnE220LastTxFailed = false;

static inline bool swamnE220HwOk() {
  return swamnE220LastDiag.auxHigh && swamnE220LastDiag.uartOk &&
         swamnE220ConfigOk && swamnE220AuxReady;
}

static inline SwamnE220Diag swamnTestE220Module(uint8_t auxPin, uint8_t m0Pin, uint8_t m1Pin, uint32_t baud) {
  SwamnE220Diag d = {};
  pinMode(auxPin, INPUT);
  pinMode(m0Pin, OUTPUT);
  pinMode(m1Pin, OUTPUT);

  Serial1.begin(9600);

  digitalWrite(m0Pin, HIGH);
  digitalWrite(m1Pin, HIGH);
  d.auxHigh = swamnWaitLoraAuxHigh(auxPin, 500);
  delay(20);
  while (Serial1.available() > 0) Serial1.read();

  const uint8_t readCmd[3] = { 0xC1, 0x00, 0x06 };
  Serial1.write(readCmd, sizeof(readCmd));
  Serial1.flush();

  uint8_t resp[9] = {0};
  uint8_t rIdx = 0;
  uint32_t t0 = millis();
  while ((millis() - t0) < 350 && rIdx < sizeof(resp)) {
    if (Serial1.available() > 0) resp[rIdx++] = (uint8_t)Serial1.read();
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
    Serial.print("[LORA TEST] PASS: AUX=");
    Serial.print(d.auxHigh ? "HIGH" : "LOW");
    Serial.print(", UART=OK, ADDH=0x");
    Serial.print(d.addh, HEX);
    Serial.print(", ADDL=0x");
    Serial.print(d.addl, HEX);
    Serial.print(", CH=");
    Serial.print(d.reg2);
    Serial.print(" (");
    Serial.print(850.125f + (float)d.reg2, 3);
    Serial.print(" MHz), REG0=0x");
    Serial.print(d.reg0, HEX);
    Serial.print(", REG1=0x");
    Serial.print(d.reg1, HEX);
    Serial.print(", REG3=0x");
    Serial.println(d.reg3, HEX);
  } else {
    d.uartOk = false;
    Serial.print("[LORA TEST] FAIL: AUX=");
    Serial.print(d.auxHigh ? "HIGH" : "LOW");
    Serial.print(", UART got ");
    Serial.print(rIdx);
    Serial.println("/9 bytes (check 5V, GND, TXD->D0, RXD->D1, M0->D2, M1->D3, AUX->D4)");
  }

  digitalWrite(m0Pin, LOW);
  digitalWrite(m1Pin, LOW);
  bool mode0Aux = swamnWaitLoraAuxHigh(auxPin, 500);
  if (baud != 9600) {
    Serial1.end();
    Serial1.begin(baud);
  }
  while (Serial1.available() > 0) Serial1.read();
  swamnE220LastDiag = d;
  swamnE220AuxReady = mode0Aux;
  if (d.auxHigh && d.uartOk && mode0Aux) {
    swamnE220ConfigOk = true;
  }
  return d;
}

static inline void swamnInitE220Module(uint8_t auxPin, uint8_t m0Pin, uint8_t m1Pin,
                                       uint32_t baud, bool autoConfig, uint8_t channel,
                                       uint8_t airRateBits, uint8_t powerBits) {
  pinMode(auxPin, INPUT);
  pinMode(m0Pin, OUTPUT);
  pinMode(m1Pin, OUTPUT);

  Serial1.begin(baud);

  if (autoConfig) {
    if (baud != 9600) {
      Serial1.end();
      Serial1.begin(9600);
    }
    digitalWrite(m0Pin, HIGH);
    digitalWrite(m1Pin, HIGH);
    swamnWaitLoraAuxHigh(auxPin, 500);
    delay(15);
    while (Serial1.available() > 0) Serial1.read();

    uint8_t safeCh = (channel <= 80) ? channel : 18;
    uint8_t cmd[9] = {
      0xC0, 0x00, 0x06,
      0x00, 0x00,
      (uint8_t)(0x60 | (airRateBits & 0x07)),
      (uint8_t)(powerBits & 0x03),
      safeCh,
      0x00
    };
    Serial1.write(cmd, sizeof(cmd));
    Serial1.flush();

    uint8_t resp[9] = {0};
    uint8_t rIdx = 0;
    uint32_t t0 = millis();
    while ((millis() - t0) < 300 && rIdx < sizeof(resp)) {
      if (Serial1.available() > 0) resp[rIdx++] = (uint8_t)Serial1.read();
      else delay(1);
    }
    if (rIdx >= 9 && resp[0] == 0xC1 && resp[1] == 0x00 && resp[2] == 0x06) {
      swamnE220ConfigOk = true;
      Serial.print("[RADIO] E220 configured -> CH=");
      Serial.println(safeCh);
    } else {
      swamnE220ConfigOk = false;
      Serial.println("[RADIO] WARN: E220 Mode 3 config failed (check wiring/power).");
    }
    if (baud != 9600) {
      Serial1.end();
      Serial1.begin(baud);
    }
  } else {
    swamnE220ConfigOk = true;
  }

  digitalWrite(m0Pin, LOW);
  digitalWrite(m1Pin, LOW);
  swamnE220AuxReady = swamnWaitLoraAuxHigh(auxPin, 600);
  if (!swamnE220AuxReady) {
    Serial.println("[RADIO] WARN: E220 AUX stayed LOW.");
  }
  while (Serial1.available() > 0) Serial1.read();
  Serial.println("[RADIO] EBYTE E220-900T22D ready on Serial1.");
}

static inline bool swamnLoraSendRaw(uint8_t auxPin, const uint8_t *buf, size_t len) {
  if (digitalRead(auxPin) == HIGH) {
    swamnLoraAuxSeenHigh = true;
  } else if (swamnLoraAuxSeenHigh) {
    if (!swamnWaitLoraAuxHigh(auxPin, 60)) {
      swamnE220LastTxFailed = true;
      return false;
    }
  }
  bool ok = (Serial1.write(buf, len) == len);
  swamnE220LastTxFailed = !ok;
  return ok;
}
