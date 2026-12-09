  // Motor Pins
  const int in1 = 8;
  const int in2 = 9;
  const int in3 = 10;
  const int in4 = 11;
  const int ena = 5;
  const int enb = 6;

  char command;

  void setup() {
    // Motor pins as output
    pinMode(in1, OUTPUT);
    pinMode(in2, OUTPUT);
    pinMode(in3, OUTPUT);
    pinMode(in4, OUTPUT);
    pinMode(ena, OUTPUT);
    pinMode(enb, OUTPUT);

    // Start serial for HC-05 and Serial Monitor
    Serial.begin(9600); // HC-05 default baud rate
    Serial.println("Bluetooth Controlled Car Ready");
  }

  void loop() {
    if (Serial.available()) {
      command = Serial.read();
      Serial.print("Received Command: ");
      Serial.println(command);

      switch (command) {
        case 'F': // Forward
          forward();
          break;
        case 'B': // Backward
          backward();
          break;
        case 'R': // Left
          left();
          break;
        case 'L': // Right
          right();
          break;
        case 'S': // Stop
          stopMotors();
          break;
        default:
          Serial.println("Invalid Command");
          break;
      }
    }
  }

  // Motor control functions
  void forward() {
    digitalWrite(in1, HIGH);
    digitalWrite(in2, LOW);
    digitalWrite(in3, HIGH);
    digitalWrite(in4, LOW);
    analogWrite(ena, 200); // Speed: 0-255
    analogWrite(enb, 200);
    Serial.println("Moving Forward");
  }

  void backward() {
    digitalWrite(in1, LOW);
    digitalWrite(in2, HIGH);
    digitalWrite(in3, LOW);
    digitalWrite(in4, HIGH);
    analogWrite(ena, 200);
    analogWrite(enb, 200);
    Serial.println("Moving Backward");
  }

  void left() {
    digitalWrite(in1, LOW);
    digitalWrite(in2, HIGH);
    digitalWrite(in3, HIGH);
    digitalWrite(in4, LOW);
    analogWrite(ena, 200);
    analogWrite(enb, 200);
    Serial.println("Turning Left");
  }

  void right() {
    digitalWrite(in1, HIGH);
    digitalWrite(in2, LOW);
    digitalWrite(in3, LOW);
    digitalWrite(in4, HIGH);
    analogWrite(ena, 200);
    analogWrite(enb, 200);
    Serial.println("Turning Right");
  }

  void stopMotors() {
    digitalWrite(in1, LOW);
    digitalWrite(in2, LOW);
    digitalWrite(in3, LOW);
    digitalWrite(in4, LOW);
    analogWrite(ena, 0);
    analogWrite(enb, 0);
    Serial.println("Stopped");
  }

  /*
  | L298N Pin              | Connect To Arduino        |
  | ---------------------- | ------------------------- |
  | IN1                    | D8                        |
  | IN2                    | D9                        |
  | IN3                    | D10                       |
  | IN4                    | D11                       |
  | ENA (jumpered or PWM)  | D5                        |
  | ENB (jumpered or PWM)  | D6                        |
  | VCC (12V)              | Battery (e.g. 12V)        |
  | GND                    | Arduino GND + Battery GND |
  | 5V (if jumper present) | Not connected to Arduino  |

  | HC-05 Pin | Connect To Arduino            |
  | --------- | ----------------------------- |
  | VCC       | 5V                            |
  | GND       | GND                           |
  | TXD       | RX (D0) (Use voltage divider) |
  | RXD       | TX (D1) (Direct)              |


  */