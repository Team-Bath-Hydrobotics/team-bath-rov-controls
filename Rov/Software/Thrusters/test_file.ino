#include <ESP32PWM.h>

const int ESC_PINS[6] = { A0, A1, A2, A3, A4, A5 };
ESP32PWM escPWM[6];

const int    PWM_FREQ       = 50;
const int    PWM_RESOLUTION = 10;
const float  SCALED_NEUTRAL = 0.075f;
const float  SCALED_FWD     = 0.080f;  // small forward — ~10% throttle, safe for bench test

void setup() {
    Serial.begin(115200);
    for (int i = 0; i < 6; i++) {
        escPWM[i].attachPin(ESC_PINS[i], PWM_FREQ, PWM_RESOLUTION);
        escPWM[i].writeScaled(SCALED_NEUTRAL);
    }
    Serial.println("Arming ESCs...");
    delay(3000);
    Serial.println("Armed. Starting sequential test.");
}

void loop() {
    for (int i = 0; i < 6; i++) {
        Serial.print("Firing thruster ");
        Serial.println(i);

        escPWM[i].writeScaled(SCALED_FWD);
        delay(2000);
        escPWM[i].writeScaled(SCALED_NEUTRAL);
        delay(1000);
    }
    Serial.println("Cycle complete. Pausing 5s...");
    delay(5000);
}