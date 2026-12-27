/*
  SWAMN_Motor_Debug_ESP32.ino — Spare ESP32 BTS7960 Bench Test
  ============================================================
  Uses pure digitalWrite (compatible with BOTH ESP32 Arduino Core v2.x & v3.x).
  Props OFF / boat secured!

  Wiring (matches SWAMN_Boat_ESP32/SWAMN_Config.h):
    LEFT  BTS7960: RPWM=GPIO25, LPWM=GPIO26, R_EN=GPIO27, L_EN=GPIO14
    RIGHT BTS7960: RPWM=GPIO32, LPWM=GPIO33, R_EN=GPIO23, L_EN=GPIO13
    POWER:         ESP32 GND MUST be connected to BTS7960 logic GND & 5V supply GND!
                   BTS7960 VCC -> 5V supply (NOT ESP32 3V3 pin).

  Serial Monitor: 115200 baud
  Commands:
    L = Left  FWD (100% digital, 2s)
    K = Left  REV (100% digital, 2s)
    R = Right FWD (100% digital, 2s)
    E = Right REV (100% digital, 2s)
    B = BOTH  FWD (100% digital, 2s)
    1-8 = Toggle individual GPIO pins (multimeter check)
    A = ALL motor pins HIGH (~3.3V check, motors braked)
    S = Print pin states
    0 = ALL LOW (STOP)
*/

#include <Arduino.h>

const int PIN_LEFT_RPWM  = 25;
const int PIN_LEFT_LPWM  = 26;
const int PIN_LEFT_REN   = 27;
const int PIN_LEFT_LEN   = 14;

const int PIN_RIGHT_RPWM = 32;
const int PIN_RIGHT_LPWM = 33;
const int PIN_RIGHT_REN  = 23;
const int PIN_RIGHT_LEN  = 13;

const int LED_PIN = 2;

const int ALL_PINS[8] = {
  PIN_LEFT_RPWM, PIN_LEFT_LPWM, PIN_LEFT_REN, PIN_LEFT_LEN,
  PIN_RIGHT_RPWM, PIN_RIGHT_LPWM, PIN_RIGHT_REN, PIN_RIGHT_LEN
};

const char* ALL_NAMES[8] = {
  "GPIO25 LEFT_RPWM ",
  "GPIO26 LEFT_LPWM ",
  "GPIO27 LEFT_REN  ",
  "GPIO14 LEFT_LEN  ",
  "GPIO32 RIGHT_RPWM",
  "GPIO33 RIGHT_LPWM",
  "GPIO23 RIGHT_REN ",
  "GPIO13 RIGHT_LEN "
};

bool pinState[8] = {false, false, false, false, false, false, false, false};

void allLow() {
  for (int i = 0; i < 8; i++) {
    pinState[i] = false;
    pinMode(ALL_PINS[i], OUTPUT);
    digitalWrite(ALL_PINS[i], LOW);
  }
  digitalWrite(LED_PIN, LOW);
  Serial.println("[SAFE] All motor pins LOW.");
}

void printStates() {
  Serial.println("--- ESP32 Pin States (measure vs GND: ~3.3V when HIGH) ---");
  for (int i = 0; i < 8; i++) {
    Serial.print("  ");
    Serial.print(i + 1);
    Serial.print(": ");
    Serial.print(ALL_NAMES[i]);
    Serial.print(" = ");
    Serial.println(pinState[i] ? "HIGH (~3.3V)" : "LOW (0V)");
  }
}

void pulseSide(const char* label, int en1, int en2, int activePwm, int zeroPwm, uint32_t ms) {
  allLow();
  Serial.print("[TEST] ");
  Serial.print(label);
  Serial.print(" for ");
  Serial.print(ms);
  Serial.println(" ms...");
  digitalWrite(LED_PIN, HIGH);
  digitalWrite(en1, HIGH);
  digitalWrite(en2, HIGH);
  digitalWrite(zeroPwm, LOW);
  digitalWrite(activePwm, HIGH);
  delay(ms);
  allLow();
  Serial.println("[TEST] Done.");
}

void pulseBothFwd(uint32_t ms) {
  allLow();
  Serial.print("[TEST] BOTH FWD for ");
  Serial.print(ms);
  Serial.println(" ms...");
  digitalWrite(LED_PIN, HIGH);
  digitalWrite(PIN_LEFT_REN, HIGH);
  digitalWrite(PIN_LEFT_LEN, HIGH);
  digitalWrite(PIN_LEFT_LPWM, LOW);
  digitalWrite(PIN_LEFT_RPWM, HIGH);
  digitalWrite(PIN_RIGHT_REN, HIGH);
  digitalWrite(PIN_RIGHT_LEN, HIGH);
  digitalWrite(PIN_RIGHT_LPWM, LOW);
  digitalWrite(PIN_RIGHT_RPWM, HIGH);
  delay(ms);
  allLow();
  Serial.println("[TEST] Done.");
}

void printHelp() {
  Serial.println("\n=== SWAMN Spare ESP32 BTS7960 Test ===");
  Serial.println("L: Left FWD (2s)    K: Left REV (2s)");
  Serial.println("R: Right FWD (2s)   E: Right REV (2s)");
  Serial.println("B: BOTH FWD (2s)");
  Serial.println("1-8: Toggle GPIO pins individually");
  Serial.println("A: ALL pins HIGH (multimeter check, motors braked)");
  Serial.println("S: Print states     0: ALL LOW (STOP)   H: Help\n");
}

void setup() {
  pinMode(LED_PIN, OUTPUT);
  allLow();

  Serial.begin(115200);
  delay(300);
  printHelp();
}

void loop() {
  if (!Serial.available()) return;
  char c = (char)Serial.read();
  if (c == '\r' || c == '\n' || c == ' ') return;
  if (c >= 'a' && c <= 'z') c -= 32;

  if (c >= '1' && c <= '8') {
    int idx = c - '1';
    pinState[idx] = !pinState[idx];
    digitalWrite(ALL_PINS[idx], pinState[idx] ? HIGH : LOW);
    Serial.print("[PIN] ");
    Serial.print(ALL_NAMES[idx]);
    Serial.print(" -> ");
    Serial.println(pinState[idx] ? "HIGH (~3.3V)" : "LOW (0V)");
    return;
  }

  switch (c) {
    case 'L': pulseSide("LEFT FWD",  PIN_LEFT_REN,  PIN_LEFT_LEN,  PIN_LEFT_RPWM,  PIN_LEFT_LPWM,  2000); break;
    case 'K': pulseSide("LEFT REV",  PIN_LEFT_REN,  PIN_LEFT_LEN,  PIN_LEFT_LPWM,  PIN_LEFT_RPWM,  2000); break;
    case 'R': pulseSide("RIGHT FWD", PIN_RIGHT_REN, PIN_RIGHT_LEN, PIN_RIGHT_RPWM, PIN_RIGHT_LPWM, 2000); break;
    case 'E': pulseSide("RIGHT REV", PIN_RIGHT_REN, PIN_RIGHT_LEN, PIN_RIGHT_LPWM, PIN_RIGHT_RPWM, 2000); break;
    case 'B': pulseBothFwd(2000); break;
    case 'A':
      for (int i = 0; i < 8; i++) {
        pinState[i] = true;
        digitalWrite(ALL_PINS[i], HIGH);
      }
      digitalWrite(LED_PIN, HIGH);
      Serial.println("[TEST] ALL motor pins HIGH (~3.3V).");
      break;
    case 'S': printStates(); break;
    case '0': allLow(); break;
    case 'H':
    case '?': printHelp(); break;
    default:
      Serial.print("[?] Unknown key: ");
      Serial.println(c);
      break;
  }
}
