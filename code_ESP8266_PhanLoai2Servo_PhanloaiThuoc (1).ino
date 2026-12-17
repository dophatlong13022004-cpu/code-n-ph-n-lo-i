#include <Servo.h>
#include <ctype.h>
#include <string.h>

#define BANGTAI 4
#define BUZZ 5
#define SENSOR2 16
#define SENSOR1 14
#define SWSTOP 15

Servo sv1;
Servo sv2;
Servo svCapPhoi;

enum State {
  STOPPED, FEED_OUT, FEED_RETURN, WAIT_RESULT,
  WAIT_SENSOR, TRAVEL, PUSH, RETRACT
};
State state = STOPPED;
unsigned long stateSince = 0;
int route = 0;

bool buzzerOn = false;
unsigned long buzzerSince = 0;
unsigned long buzzerDuration = 0;
bool stopButtonLatched = false;
bool releaseTiming = false;
unsigned long releaseSince = 0;
bool stopThisLoop = false;
char rx[32];
size_t rxLength = 0;
bool rxOverflow = false;

void enterState(State next) {
  state = next;
  stateSince = millis();
}

bool elapsed(unsigned long duration) {
  return (unsigned long)(millis() - stateSince) >= duration;
}

void beep(unsigned long duration = 80) {
  digitalWrite(BUZZ, HIGH);
  buzzerOn = true;
  buzzerSince = millis();
  buzzerDuration = duration;
}

void updateBuzzer() {
  if (buzzerOn && (unsigned long)(millis() - buzzerSince) >= buzzerDuration) {
    digitalWrite(BUZZ, LOW);
    buzzerOn = false;
  }
}

void stopMachine() {
  analogWrite(BANGTAI, 0);
  sv1.write(115);
  sv2.write(105);
  svCapPhoi.writeMicroseconds(200);
  route = 0;
  enterState(STOPPED);
  stopThisLoop = true;
  Serial.println("STOP");
  beep(500);
}

void checkStopButton() {
  // Dung ngay khi HIGH; chi chong doi khi nha nut.
  if (digitalRead(SWSTOP) == HIGH) {
    releaseTiming = false;
    if (!stopButtonLatched) {
      stopButtonLatched = true;
      stopMachine();
    }
  } else if (stopButtonLatched) {
    if (!releaseTiming) {
      releaseTiming = true;
      releaseSince = millis();
    } else if ((unsigned long)(millis() - releaseSince) >= 20) {
      stopButtonLatched = false;
      releaseTiming = false;
    }
  }
}

void capPhoi() {
  analogWrite(BANGTAI, 0);
  svCapPhoi.writeMicroseconds(2680);
  enterState(FEED_OUT);
}

void handleCommand(const char *command) {
  if (strcmp(command, "STOP") == 0) {
    stopMachine();
    return;
  }
  if (stopButtonLatched || stopThisLoop) return;

  if (strcmp(command, "START") == 0) {
    // WAIT_RESULT cho phep Python yeu cau cap lai neu khong thay thuoc.
    if (state == STOPPED || state == WAIT_RESULT) {
      beep();
      capPhoi();
    }
    return;
  }
  // Khong nhan ket qua cu sau STOP, hoac khi dang van chuyen/cap phoi.
  if (state != WAIT_RESULT) return;
  if (strcmp(command, "VAT1") == 0) route = 1;
  else if (strcmp(command, "VAT2") == 0) route = 2;
  else if (strcmp(command, "VAT3") == 0) route = 3;
  else return;
  analogWrite(BANGTAI, 160);
  enterState(WAIT_SENSOR);
}

void readSerial() {
  // Xu ly toi da 64 byte moi luot, khong cho dong serial/ky tu newline.
  for (int i = 0; i < 64 && Serial.available() > 0; ++i) {
    checkStopButton();
    char c = (char)Serial.read();
    if (c == '\n') {
      rx[rxLength] = '\0';
      if (!rxOverflow) handleCommand(rx);
      rxLength = 0;
      rxOverflow = false;
    } else if (c != '\r') {
      if (rxLength < sizeof(rx) - 1) {
        rx[rxLength++] = (char)toupper((unsigned char)c);
      } else {
        rxOverflow = true;
      }
    }
  }
}

void updateMachine() {
  if (stopButtonLatched || stopThisLoop) return;
  switch (state) {
    case FEED_OUT:
      if (elapsed(1500)) {
        svCapPhoi.writeMicroseconds(200);
        enterState(FEED_RETURN);
      }
      break;
    case FEED_RETURN:
      if (elapsed(1500)) {
        enterState(WAIT_RESULT);
        Serial.println("CAPPHOI");
      }
      break;
    case WAIT_SENSOR:
      if (digitalRead(route == 1 ? SENSOR1 : SENSOR2) == LOW) {
        enterState(TRAVEL);
      }
      break;
    case TRAVEL:
      if (elapsed(route == 1 ? 60 : (route == 2 ? 10 : 1800))) {
        if (route == 3) {
          capPhoi();
        } else {
          if (route == 1) sv1.write(55);
          else sv2.write(55);
          enterState(PUSH);
        }
      }
      break;
    case PUSH:
      if (elapsed(1500)) {
        if (route == 1) sv1.write(115);
        else sv2.write(105);
        enterState(RETRACT);
      }
      break;
    case RETRACT:
      if (elapsed(400)) capPhoi();
      break;
    case STOPPED:
    case WAIT_RESULT:
      break;
  }
}

void setup() {
  Serial.begin(9600);
  pinMode(SWSTOP, INPUT);
  pinMode(SENSOR1, INPUT_PULLUP);
  pinMode(SENSOR2, INPUT_PULLUP);
  pinMode(BUZZ, OUTPUT);
  pinMode(BANGTAI, OUTPUT);
  analogWrite(BANGTAI, 0);
  sv1.attach(13, 500, 2500);
  sv2.attach(12, 500, 2500);
  sv1.write(115);
  sv2.write(105);
  // Khoang xung phai bao gom ca 200 va 2600 micro giay.
  svCapPhoi.attach(2, 500, 2500);
  svCapPhoi.writeMicroseconds(200);
  beep();
}

void loop() {
  stopThisLoop = false;
  checkStopButton();
  readSerial();
  checkStopButton();
  updateMachine();
  updateBuzzer();
}
