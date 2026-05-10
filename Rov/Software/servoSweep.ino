#include <Servo.h>

Servo servoOpenClose;
Servo servoRotation;

const int OPEN_CLOSE_PIN = 9;
const int ROTATION_PIN   = 10;

const int SERVO_MIN_US = 500;
const int SERVO_MAX_US = 2500;
const int SERVO_MID_US = 1500;
const int SWEEP_STEP   = 5;
const int STEP_DELAY   = 8;

void sweep(Servo &s, Servo &s2) {
    for (int us = SERVO_MID_US; us <= SERVO_MAX_US; us += SWEEP_STEP) {
        s.writeMicroseconds(us);
        s2.writeMicroseconds(us);
        delay(STEP_DELAY);
    }
    for (int us = SERVO_MAX_US; us >= SERVO_MIN_US; us -= SWEEP_STEP) {
        s.writeMicroseconds(us);
        s2.writeMicroseconds(us);
        delay(STEP_DELAY);
    }
    for (int us = SERVO_MIN_US; us <= SERVO_MID_US; us += SWEEP_STEP) {
        s.writeMicroseconds(us);
        s2.writeMicroseconds(us);
        delay(STEP_DELAY);
    }
}

void setup() {
    servoOpenClose.attach(OPEN_CLOSE_PIN, SERVO_MIN_US, SERVO_MAX_US);
    servoRotation.attach(ROTATION_PIN,    SERVO_MIN_US, SERVO_MAX_US);

    servoOpenClose.writeMicroseconds(SERVO_MID_US);
    servoRotation.writeMicroseconds(SERVO_MID_US);
    delay(1000);

    sweep(servoOpenClose, servoRotation);
}

void loop() {
    // nothing — sweep happens once on power up
}