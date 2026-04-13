#include <Wire.h>

int pins[] = {0,1,2,3,4,5,6,7,8,9,10,18,19,20};

void setup() {
  Serial.begin(115200);
  delay(2000);

  Serial.println("Starting pin sweep...");

  for (int i = 0; i < 14; i++) {
    for (int j = 0; j < 14; j++) {

      if (pins[i] == pins[j]) continue;

      Wire.begin(pins[i], pins[j]);
      Wire.setClock(100000);

      bool found = false;

      for (uint8_t addr = 1; addr < 127; addr++) {
        Wire.beginTransmission(addr);
        if (Wire.endTransmission() == 0) {
          Serial.print("FOUND on SDA=");
          Serial.print(pins[i]);
          Serial.print(" SCL=");
          Serial.println(pins[j]);
          found = true;
          break;
        }
      }
    }
  }

  Serial.println("Done");
}

void loop() {}