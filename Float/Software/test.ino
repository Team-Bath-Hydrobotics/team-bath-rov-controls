#include <WiFi.h>
#include "MS5837.h"
#include <Wire.h>

// ── Ring buffer for offline storage ───────────────────────
#define BUFFER_SIZE 300  // 5 minutes at 1hz
MS5837 sensor;
const float MAX_VELOCITY = 0.2; // max velocity in m/s, for clamping PID output
const float MIN_VELOCITY = -0.25; // min velocity in m/s, for clamping PID output
const float NEUTRAL_BOUYANCY_MASS = 5.25; // mass in kg that achieves neutral bouyancy, for feedforward term in water flow PID
const float MAX_MASS = 0.25; // max mass in kg the water bag can hold, for clamping PID output
const float MAX_FLOW_RATE = 0.00067; // kg/s, max flow rate of the pump, for clamping PID output
const unsigned long PURGE_DURATION = 15000; // duration to run the pump for purging in milliseconds
const unsigned long MANUAL_DURATION = 10000; // 10 seconds

float targetDepth = 0.0; // metres
bool targetDepthReceived = false; // flag to check if target depth has been received
float currentWaterMass = 0.0; // current mass of water in the bag, for feedforward term in water flow PID
unsigned long controlLastTime = 0; // last time the control loop ran, for timing the PID loop

struct DataPoint {
  uint32_t timestamp;
  float temperature;
  float pressure;
  float depth;
};

DataPoint ringBuffer[BUFFER_SIZE];
int bufferHead = 0;      // where next write goes
int bufferCount = 0;     // how many valid entries
unsigned long lastBuffered = 0;

const char* ssid = "hydroboticsDataTransmission";
const char* password = "controlfloat";

//wifi server IP:192.168.4.1, port:1234
WiFiServer server(1234);
WiFiClient client; 

//logic variables
bool sequenceRunning = false;
bool purging = false;
bool reverse = false; 
bool pumpIn = false; 
bool pumpOut = false; 
bool readPressureData = false;
unsigned long manualStartTime = 0;
unsigned long purgeStartTime = 0;
static unsigned long lastPressure = 0;

void setup() {
  //start data transmission
  Serial.begin(115200);

  pinMode(A3, OUTPUT);
  pinMode(A2, OUTPUT);

  //start WiFi as server 
  WiFi.mode(WIFI_AP);
  bool ok = WiFi.softAP(ssid, password);

  if (ok) {
    Serial.println("Network started");
    Serial.print("IP address: ");
    Serial.print("AP IP: ");
    Serial.println(WiFi.softAPIP());
  } else {
    Serial.println("failed");
  }
  // give ap time to init
  delay(1000);
  server.begin();
  server.setNoDelay(true); // prevents buffering issues on ESP32
  Serial.println("TCP server started");

  Wire.begin();
  sensor.init();
  sensor.setFluidDensity(1029); // Seawater, 997 for freshwater
}

void loop() {
  static String msgBuffer = "";
  initClient(client, msgBuffer);
  readMessages(client, msgBuffer);
  // Process message if any data is in buffer
  if (msgBuffer.length() > 0) {
    processMessages(msgBuffer);
  }
  // Control the pump continuously
  if (purging) {
    digitalWrite(A3, LOW);
    digitalWrite(A2, HIGH);
    if (millis() - purgeStartTime >= PURGE_DURATION) {
      purging = false;
      digitalWrite(A3, LOW);
      digitalWrite(A2, LOW);
      Serial.println("Purge complete, starting control sequence");
      if (client && client.connected()) client.println("Purge complete, starting control sequence");
      sequenceRunning = true;
    }
    } else if (sequenceRunning) {
      controlSequence();
  } else if (pumpIn) {
    //swap high with low and vice versa if the pump is pumping out instead of in
    digitalWrite(A3, HIGH);
    digitalWrite(A2, LOW);

  //if the time since starting the pump sequence and current time is greater than the duration of the manual control, then stop the pumps
    if (millis() - manualStartTime >= MANUAL_DURATION) {
      pumpIn = false;
      digitalWrite(A3, LOW);
      digitalWrite(A2, LOW);
      Serial.println("Pump in complete");
    }
  } else if (pumpOut) {
    //swap high with low and vice versa if the pump is pumping in instead of out
    digitalWrite(A3, LOW);
    digitalWrite(A2, HIGH);

    //if the time since starting the pump sequence and current time is greater than the duration of the manual control, then stop the pumps
    if (millis() - manualStartTime >= MANUAL_DURATION) {
      pumpOut = false;
      digitalWrite(A3, LOW);
      digitalWrite(A2, LOW);
      Serial.println("Pump out complete");
    }
  } else {
    digitalWrite(A3, LOW);
    digitalWrite(A2, LOW);
  }
  // read pressure telemetry at 20hz - only when not running test sequence to avoid interference
  if (!sequenceRunning && readPressureData && millis() - lastPressure > 50){
    lastPressure = millis();
    sensor.read();
    sendTelemetry(sensor.temperature(), sensor.pressure(), sensor.depth());
  }
}

void initClient(WiFiClient& client, String& msgBuffer){
  // Accept new client only if none is connected
  if (!client.connected()) {
    // Clean up old connection if there was one
    if (client) {
        client.stop();
        msgBuffer = ""; // clear any partial messages
        Serial.println("Client disconnected, cleaning up...");
    }
    //initiates a new client if there is no client currently connected 
    WiFiClient newClient = server.available();
    if (newClient) {
      client = newClient;
      //outputs connected to esp32 on client network
      Serial.println("Client connected!");
      client.println("Connected to ESP32");
      dumpBuffer();  // send any stored data first
    } else {
      static unsigned long lastPrint = 0;
      if (millis() - lastPrint > 2000) {
        Serial.println("Waiting for client...");
        Serial.print("Server IP: ");
        Serial.println(WiFi.softAPIP());
        lastPrint = millis();
      }
    }
  }
}

void readMessages(WiFiClient& client, String& msgBuffer){
  // Read incoming data from client (non-blocking)
  while (client && client.connected() && client.available()) {
    //read character from client and add to an array that holds the message
    char c = client.read();
    if (c != '\r') { // ignore carriage return
      msgBuffer += c;
    }
  }
}

void processMessages(String& msgBuffer){
  msgBuffer.trim();
  Serial.println("Received: " + msgBuffer);

    if (msgBuffer.equalsIgnoreCase("starttest")) {
      //starts the test sequence and takes a time variable at that time
      pumpIn = false;
      pumpOut = false;
      purging = true;
      purgeStartTime = millis();
      client.println("Purging air before test...");
    } else if (msgBuffer.equalsIgnoreCase("stoptest")) {
      //stops the test sequence 
      stopSequence();
      pumpIn = false;
      pumpOut = false;
      client.println("Test stopped");

    } else if (msgBuffer.equalsIgnoreCase("pumpin")) {

      stopSequence();
      pumpIn = true;
      pumpOut = false;
      manualStartTime = millis();
      client.println("Pumping in for 10 seconds");

    } else if (msgBuffer.equalsIgnoreCase("pumpout")) {

      stopSequence();
      pumpOut = true;
      pumpIn = false;
      manualStartTime = millis();
      client.println("Pumping out for 10 seconds");
    } else if (msgBuffer.equalsIgnoreCase("readPressure")){
      readPressureData = true;
      client.println("Measuring pressure");
    } else if (msgBuffer.equalsIgnoreCase("stopPressure")){
      readPressureData = false;
      client.println("Stopping pressure measurement");
    } else if (msgBuffer.equalsIgnoreCase("setTargetDepth")){
      parseTargetDepth(msgBuffer);
    }
    msgBuffer = "";
  }

void parseTargetDepth(String& msgBuffer){
  int commaIndex = msgBuffer.indexOf(',');
  if (commaIndex != -1) {
    String depthStr = msgBuffer.substring(commaIndex + 1);
    targetDepth = depthStr.toFloat();
    Serial.println("New target depth: " + String(targetDepth));
    client.println("New target depth set: " + String(targetDepth));
    targetDepthReceived = true;
  } else {
    Serial.println("Invalid setTargetDepth command format");
    client.println("Error: Invalid setTargetDepth command format. Use 'setTargetDepth,<value>'");
    targetDepthReceived = false;
  }
}
void sendTelemetry(float temperature, float pressure, float depth) {
  Serial.println(temperature);
  Serial.println(pressure);
  Serial.println(depth);
  Serial.println(millis());
  if (client && client.connected()) {
    client.println(
      "T:" + String(temperature, 3) +
      ",P:" + String(pressure, 3) +
      ",D:" + String(depth, 3) +
      ",TIME:" + String(millis())
    );
  }
  if (millis() - lastBuffered >= 1000) {
    lastBuffered = millis();
    saveToBuffer(temperature, pressure, depth);
  }
}

void dumpBuffer() {
  if (bufferCount == 0) return;
  client.println("BUFFER_START:" + String(bufferCount));
  // walk from oldest to newest
  int start = (bufferHead - bufferCount + BUFFER_SIZE) % BUFFER_SIZE;
  for (int i = 0; i < bufferCount; i++) {
    int idx = (start + i) % BUFFER_SIZE;
    DataPoint& p = ringBuffer[idx];
    client.println(
      "BUF,TIME:" + String(p.timestamp) +
      ",T:" + String(p.temperature, 2) +
      ",P:" + String(p.pressure, 2) +
      ",D:" + String(p.depth, 2)
    );
  }
  client.println("BUFFER_END");
  // clear after sending
  bufferCount = 0;
  bufferHead = 0;
}

//sequence to stop the test midway
void stopSequence() {
  digitalWrite(A3, LOW);
  digitalWrite(A2, LOW);
  purging = false;
  sequenceRunning = false;
  targetDepthReceived = false;
  targetDepth = 0.0;
  currentWaterMass = 0.0;
  controlLastTime = 0;
  
  // reset PID controllers
  float zero = 0.0; // dummy variable for reset
  integralDepth(0, 0, true); // reset integral term of depth PID
  derivativeDepth(0, 0, true); // reset last value for derivative term of depth PID
  velocityPID(zero, zero, 0, true); // reset integral and derivative terms of velocity PID
  waterFlowPID(zero, zero, 0, true); // reset integral term of water flow PID
}

void getDepthError(float& depth, float& targetDepth, float& depthError) {
  depthError = targetDepth - depth;
}

void controlSequence() {
  if (!targetDepthReceived) {
    static unsigned long lastWarn = 0;
    if (millis() - lastWarn > 2000) {
      Serial.println("No target depth set, cannot run control sequence");
      if (client && client.connected()) client.println("No target depth set");
      lastWarn = millis();
    }
    return;
  }

  unsigned long now = millis();
  if (now - controlLastTime < 50) return;  // rate limit to 20hz
  float dt = (now - controlLastTime) / 1000.0;
  controlLastTime = now;

  sensor.read();
  float currentDepth = sensor.depth();
  sendTelemetry(sensor.temperature(), sensor.pressure(), currentDepth);

  float depthError;
  getDepthError(currentDepth, targetDepth, depthError);

  float velocityCommand = depthPID(depthError, currentDepth, dt);
  float massCommand = velocityPID(velocityCommand, currentDepth, dt);
  float pumpCommand = waterFlowPID(massCommand, currentWaterMass, dt);

  // drive the pump — positive flow pumps water in, negative pumps out
  if (pumpCommand > 0) {
    digitalWrite(A3, HIGH);
    digitalWrite(A2, LOW);
  } else if (pumpCommand < 0) {
    digitalWrite(A3, LOW);
    digitalWrite(A2, HIGH);
  } else {
    digitalWrite(A3, LOW);
    digitalWrite(A2, LOW);
  }
}

float depthPID(float depthError, float currentDepth, float dt, bool reset = false) {
  float P = proportionalDepth(depthError);
  float I = integralDepth(depthError, dt, reset);
  float D = derivativeDepth(currentDepth, dt, reset);
  float velocityCommand = P + I - D;
  return velocityCommand;
}

float proportionalDepth(float depthError){
  int KP = 25; // proportional gain
  float P = KP * depthError;
  return P;
}

float integralDepth(float depthError, float dt, bool reset = false) {
  static float integral = 0.0;
  if (reset) {integral = 0.0; return 0.0;}
  float gain = gainScheduler(depthError);
  float signedGain = gain * depthError;
  integral += signedGain * dt;
  return integral;
}

float gainScheduler(float depthError) {
  float absError = abs(depthError);
  if (absError <= 0.2)      return 0.05;
  else if (absError <= 0.5) return 0.01;
  else                      return 0.0;
}

float derivativeDepth(float currentDepth, float dt, bool reset = false) {
  int KD = 150; // derivative gain
  static float lastDepth = 0.0;
  if (reset) {lastDepth = 0.0; return 0.0;}
  return derivative(currentDepth, lastDepth, dt, KD);
}

float velocityPID(float& velocityCommand, float currentDepth, float dt, bool reset = false){
  static float lastDepth = 0.0;
  static float integral = 0.0;
  static float lastError = 0.0;
  if (reset) {lastDepth = 0.0; integral =0.0; lastError = 0.0; return 0.0;}
  float clampedVelocityCommand = clamp(velocityCommand, MIN_VELOCITY, MAX_VELOCITY);
  float currentVelocity = derivative(currentDepth, lastDepth, dt, 1);

  // PID (P:25, I:0.05, D:125)
  float velocityError = clampedVelocityCommand - currentVelocity;
  float pidOutput = PID(velocityError, integral, lastError, dt, 25.0, 0.05, 125.0);
  return pidOutput;
}

float waterFlowPID(float& massCommand, float& currentWaterMass, float dt, bool reset = false){
  static float lastError = 0.0;
  static float integral = 0.0;
  if (reset) {integral = 0.0; lastError = 0.0; return 0.0;}
  float mass = NEUTRAL_BOUYANCY_MASS + massCommand; // feedforward term to achieve neutral bouyancy
  float clampedMass = clamp(mass, 0.0, MAX_MASS); // clamp to max mass the water bag can hold
  float massError = clampedMass - currentWaterMass;
  float pidOutput = PID(massError, integral, lastError, dt, 5.0, 0.0, 50.0);

  float clampedPumpCommand = clamp(pidOutput , -MAX_FLOW_RATE, MAX_FLOW_RATE); // clamp to max flow rate of the pump
  currentWaterMass += clampedPumpCommand * dt;
  return clampedPumpCommand;
}

float clamp(float value, float minVal, float maxVal) {
  return max(minVal, min(maxVal, value));
}

float PID(float error, float& integral, float& lastError, float dt, float KP, float KI, float KD) {
  integral += error * dt;
  float derivative = (error - lastError) / dt;
  lastError = error;
  return KP * error + KI * integral + KD * derivative;
}

float derivative(float currentValue, float& lastValue, float dt, float KD) {
  float derivative = KD * (currentValue - lastValue) / dt;
  lastValue = currentValue;
  return derivative;
}