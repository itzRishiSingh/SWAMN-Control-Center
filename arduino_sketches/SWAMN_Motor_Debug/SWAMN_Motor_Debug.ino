/*
  SWAMN_Motor_Debug.ino — Standalone BTS7960 & Nano 33 BLE Pin Diagnostic
  ========================================================================
  Use this ONLY for bench testing (props removed / boat secured!).
  Leaves SWAMN_Boat_Nano33BLE untouched.

  What it isolates:
    1. Pure digitalWrite HIGH/LOW on D5-D12 (bypasses analogWrite/PWM issues)
    2. Individual pin testing (D5..D12) to spot a dead Nano pin after a spark
    3. Left vs Right BTS7960 forward/reverse independently
    4. Auto-loops if no Serial Monitor is open? No — starts SAFE (all LOW).

  Serial Monitor: 115200 baud
  Commands:
    L = Left  FWD 100% digital (D7+D8+D5 HIGH, D6 LOW) for 2s
    K = Left  REV 100% digital (D7+D8+D6 HIGH, D5 LOW) for 2s
    R = Right FWD 100% digital (D11+D12+D9 HIGH, D10 LOW) for 2s
    E = Right REV 100% digital (D11+D12+D10 HIGH, D9 LOW) for 2s
    P = PWM 50% test (Left then Right, 2s each)
    1 = Toggle D5  (LEFT_RPWM)
    2 = Toggle D6  (LEFT_LPWM)
    3 = Toggle D7  (LEFT_REN)
    4 = Toggle D8  (LEFT_LEN)
    5 = Toggle D9  (RIGHT_RPWM)
    6 = Toggle D10 (RIGHT_LPWM)
    7 = Toggle D11 (RIGHT_REN)
    8 = Toggle D12 (RIGHT_LEN)
    A = ALL motor pins HIGH (CAUTION: shorts both H-bridge inputs high? NO,
        sets RPWM & LPWM both HIGH -> brake, NOT shoot-through on BTS7960,
        useful ONLY for checking 3.3V on every Nano pin with a multimeter!)
    S = Show pin states
    0 = ALL LOW (STOP)
*/

#include <Arduino.h>

// Match SWAMN_Boat_Nano33BLE/SWAMN_Config.h exactly
const int PIN_LEFT_RPWM  = 5;
const int PIN_LEFT_LPWM  = 6;
const int PIN_LEFT_REN   = 7;
const int PIN_LEFT_LEN   = 8;

const int PIN_RIGHT_RPWM = 9;
const int PIN_RIGHT_LPWM = 10;
const int PIN_RIGHT_REN  = 11;
const int PIN_RIGHT_LEN  = 12;

const int ALL_PINS[8] = {
  PIN_LEFT_RPWM, PIN_LEFT_LPWM, PIN_LEFT_REN, PIN_LEFT_LEN,
  PIN_RIGHT_RPWM, PIN_RIGHT_LPWM, PIN_RIGHT_REN, PIN_RIGHT_LEN
};

const char* ALL_NAMES[8] = {
  "D5  LEFT_RPWM ",
  "D6  LEFT_LPWM ",
  "D7  LEFT_REN  ",
  "D8  LEFT_LEN  ",
  "D9  RIGHT_RPWM",
  "D10 RIGHT_LPWM",
  "D11 RIGHT_REN ",
  "D12 RIGHT_LEN "
};

bool pinState[8] = {false, false, false, false, false, false, false, false};

void allLow() {
  for (int i = 0; i < 8; i++) {
    pinState[i] = false;
    pinMode(ALL_PINS[i], OUTPUT);
    digitalWrite(ALL_PINS[i], LOW);
  }
  digitalWrite(LED_BUILTIN, LOW);
  Serial.println("[SAFE] All motor pins D5-D12 set LOW.");
}

void printStates() {
  Serial.println("--- Pin States (measure vs GND: expect ~3.3V when HIGH) ---");
  for (int i = 0; i < 8; i++) {
    Serial.print("  ");
    Serial.print(i + 1);
    Serial.print(": ");
    Serial.print(ALL_NAMES[i]);
    Serial.print(" = ");
    Serial.println(pinState[i] ? "HIGH (~3.3V)" : "LOW (0V)");
  }
}

void runDigitalPulse(const char* label, int en1, int en2, int activePwm, int zeroPwm, uint32_t ms) {
  allLow();
  Serial.print("[TEST] ");
  Serial.print(label);
  Serial.print(" for ");
  Serial.print(ms);
  Serial.println(" ms (pure digitalWrite HIGH, no PWM)...");
  digitalWrite(LED_BUILTIN, HIGH);
  digitalWrite(en1, HIGH);
  digitalWrite(en2, HIGH);
  digitalWrite(zeroPwm, LOW);
  digitalWrite(activePwm, HIGH);
  delay(ms);
  allLow();
  Serial.println("[TEST] Done.");
}

void runPwmPulse(const char* label, int en1, int en2, int activePwm, int zeroPwm, uint32_t ms) {
  allLow();
  Serial.print("[PWM] ");
  Serial.print(label);
  Serial.print(" 50% duty for ");
  Serial.print(ms);
  Serial.println(" ms...");
  digitalWrite(LED_BUILTIN, HIGH);
  digitalWrite(en1, HIGH);
  digitalWrite(en2, HIGH);
  digitalWrite(zeroPwm, LOW);
  analogWrite(activePwm, 128);
  delay(ms);
  analogWrite(activePwm, 0);
  allLow();
  Serial.println("[PWM] Done.");
}

void printHelp() {
  Serial.println("\n=== SWAMN Motor & Pin Debug (Nano 33 BLE) ===");
  Serial.println("L: Left FWD (100% digital)   K: Left REV (100% digital)");
  Serial.println("R: Right FWD (100% digital)  E: Right REV (100% digital)");
  Serial.println("P: PWM 50% test (Left then Right)");
  Serial.println("1-8: Toggle D5-D12 individually (for multimeter)");
  Serial.println("A: Set D5-D12 ALL HIGH (multimeter check, motor braked)");
  Serial.println("S: Print pin states   0: ALL LOW (STOP)   H: Help\n");
}

void setup() {
  pinMode(LED_BUILTIN, OUTPUT);
  digitalWrite(LED_BUILTIN, LOW);
  allLow();

  Serial.begin(115200);
  uint32_t t0 = millis();
  while (!Serial && (millis() - t0 < 3000)) { delay(10); }
  printHelp();
}

void loop() {
  if (!Serial.available()) return;
  char c = (char)Serial.read();
  if (c == '\r' || c == '\n' || c == ' ') return;
  if (c >= 'a' && c <= 'z') c -= 32; // uppercase

  if (c >= '1' && c <= '8') {
    int idx = c - '1';
    pinState[idx] = !pinState[idx];
    pinMode(ALL_PINS[idx], OUTPUT);
    digitalWrite(ALL_PINS[idx], pinState[idx] ? HIGH : LOW);
    Serial.print("[PIN] ");
    Serial.print(ALL_NAMES[idx]);
    Serial.print(" -> ");
    Serial.println(pinState[idx] ? "HIGH (~3.3V)" : "LOW (0V)");
    return;
  }

  switch (c) {
    case 'L':
      runDigitalPulse("LEFT FWD (D7,D8,D5 HIGH)", PIN_LEFT_REN, PIN_LEFT_LEN, PIN_LEFT_RPWM, PIN_LEFT_LPWM, 2000);
      break;
    case 'K':
      runDigitalPulse("LEFT REV (D7,D8,D6 HIGH)", PIN_LEFT_REN, PIN_LEFT_LEN, PIN_LEFT_LPWM, PIN_LEFT_RPWM, 2000);
      break;
    case 'R':
      runDigitalPulse("RIGHT FWD (D11,D12,D9 HIGH)", PIN_RIGHT_REN, PIN_RIGHT_LEN, PIN_RIGHT_RPWM, PIN_RIGHT_LPWM, 2000);
      break;
    case 'E':
      runDigitalPulse("RIGHT REV (D11,D12,D10 HIGH)", PIN_RIGHT_REN, PIN_RIGHT_LEN, PIN_RIGHT_LPWM, PIN_RIGHT_RPWM, 2000);
      break;
    case 'P':
      runPwmPulse("LEFT FWD",  PIN_LEFT_REN,  PIN_LEFT_LEN,  PIN_LEFT_RPWM,  PIN_LEFT_LPWM,  2000);
      delay(500);
      runPwmPulse("RIGHT FWD", PIN_RIGHT_REN, PIN_RIGHT_LEN, PIN_RIGHT_RPWM, PIN_RIGHT_LPWM, 2000);
      break;
    case 'A':
      for (int i = 0; i < 8; i++) {
        pinState[i] = true;
        pinMode(ALL_PINS[i], OUTPUT);
        digitalWrite(ALL_PINS[i], HIGH);
      }
      digitalWrite(LED_BUILTIN, HIGH);
      Serial.println("[TEST] ALL pins D5-D12 set HIGH (~3.3V). Check each with multimeter vs GND.");
      break;
    case 'S':
      printStates();
      break;
    case '0':
      allLow();
      break;
    case 'H':
    case '?':
      printHelp();
      break;
    default:
      Serial.print("[?] Unknown key: ");
      Serial.println(c);
      break;
  }
}
