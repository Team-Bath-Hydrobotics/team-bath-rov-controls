#include <Wire.h>
#include <ESP32Servo.h>
#include <stdint.h>
// Pin assignments
const int ESC_PINS[6] = { 5, 6, 7, 8, 9, 10 };

// Protocol constants
const uint8_t FRAME_MAGIC_0 = 0xAB;
const uint8_t FRAME_MAGIC_1 = 0xCD;
const uint8_t TYPE_ACK      = 0x01;

// Servo pins
const int SERVO_OPEN_CLOSE_PIN = 18; 
const int SERVO_ROTATION_PIN   = 21;

// ESC signal parameters
const int    PWM_FREQ       = 50;
const int    PWM_RESOLUTION = 10;     // bits
const float  SCALED_MIN     = 0.055f; // 1100 µs → full reverse
const float  SCALED_NEUTRAL = 0.075f; // 1500 µs → stopped
const float  SCALED_MAX     = 0.095f; // 1900 µs → full forward

// Pulse limits for MG996R (microseconds)
const int SERVO_ROT_MIN_US  = 800;
const int SERVO_ROT_MAX_US  = 2200;
const int SERVO_OPEN_MIN_US  = 1100;
const int SERVO_OPEN_MAX_US  = 1900;
const int SERVO_NEUTRAL = 1500;

// PWM objects
ESP32PWM escPWM[6];

// Servo objects
Servo servoOpenClose;
Servo servoRotation;

// Servo state
int servoOpenPosUS = SERVO_NEUTRAL;
int servoRotPosUS  = SERVO_NEUTRAL;
const int SERVO_STEP_US = 20;
unsigned long lastServoStep = 0;
const int SERVO_STEP_INTERVAL_MS = 40;

// Timing
double last_time = 0;  
double dt = 0;
unsigned long last_cmd_time = 0;
const unsigned long CMD_TIMEOUT_MS = 1000;
const long BAUD_RATE = 115200;
unsigned long last_ack = 0;

// Structs
struct thruster{
  float actual;
  float desired;
  float output;
  float integral;
  float error;
};

struct gripper{
  float openDirection; // -1 for open, 1 for close
  float rotation; // -1 for rotate left, 1 for rotate right
};

struct ThrusterConfig {
  float x, y, z;     // position (meters from COM)
  float dx, dy, dz;  // direction (unit vector)
};

float max_thrust[6] = {
  1.0, 1.0, 1.0, 1.0,  // T200
  0.45, 0.45            // T100
};

// x is horizontal, y is forward/back
// +x = right
// +y = forward
// +z = up
ThrusterConfig config[6] = {
  // FRONT LEFT
  { -0.235,  0.1, 0.035,  -0.7071,  0, 0.7071},
  // FRONT RIGHT
  {  0.235,  0.1, 0.035,  0.7071, 0, 0.7071},
  // REAR LEFT
  { -0.235, -0.1, 0.035,   -0.7071, 0, -0.7071},
  // REAR RIGHT
  {  0.235, -0.1, 0.035,   0.7071, 0, -0.7071},
  // T100 LEFT
  {  0.14,  0.15, 0,   0, 1, 0},
  // T100 RIGHT
  { -0.14,  0.15, 0,   0, 1, 0}
};

thruster thrusters[6];
gripper grippers[1];

float control_vec[8]; // x, y, z, rx, ry, rz, gripper_open_close, gripper_rotation
char serialBuffer[128];
size_t serialPos = 0;

float toScaled(float val) {
  if (val >  1.0f) val =  1.0f;
  if (val < -1.0f) val = -1.0f;
  // linear map: -1 → SCALED_MIN, 0 → SCALED_NEUTRAL, 1 → SCALED_MAX
  if (val >= 0)
    return SCALED_NEUTRAL + val * (SCALED_MAX - SCALED_NEUTRAL);
  else
      return SCALED_NEUTRAL + val * (SCALED_NEUTRAL - SCALED_MIN);
}

// CRC16-CCITT
uint16_t crc16(const uint8_t *data, uint16_t len) {
    uint16_t crc = 0xFFFF;
    for (uint16_t i = 0; i < len; i++) {
        crc ^= (uint16_t)data[i] << 8;
        for (uint8_t j = 0; j < 8; j++) {
            crc = (crc & 0x8000) ? (crc << 1) ^ 0x1021 : (crc << 1);
        }
    }
    return crc;
}

void setup() {
  Serial.begin(BAUD_RATE);
  last_time = millis();
  last_cmd_time = millis();

  // Allocate all 4 timers upfront to prevent library conflicts
  ESP32PWM::allocateTimer(0);
  ESP32PWM::allocateTimer(1);
  ESP32PWM::allocateTimer(2);
  ESP32PWM::allocateTimer(3);
  
  servoOpenClose.setPeriodHertz(50);
  servoRotation.setPeriodHertz(50);
  servoOpenClose.attach(SERVO_OPEN_CLOSE_PIN, SERVO_OPEN_MIN_US, SERVO_OPEN_MAX_US);
  servoRotation.attach(SERVO_ROTATION_PIN, SERVO_ROT_MIN_US, SERVO_ROT_MAX_US);
  // arm servos at neutral on startup
  servoOpenClose.writeMicroseconds(SERVO_NEUTRAL);
  servoRotation.writeMicroseconds(SERVO_NEUTRAL);

   // attach each ESC to its pin
  for (int i = 0; i < 6; i++) {
    escPWM[i].attachPin(ESC_PINS[i], PWM_FREQ, PWM_RESOLUTION);
  }

  // arm ESCs at neutral
  for (int i = 0; i < 6; i++) {
    escPWM[i].writeScaled(SCALED_NEUTRAL);
  }
  delay(4000); // wait for ESC arming tone

  //initialise control values
  for (int i = 0; i < 8; i++) control_vec[i] = 0;

  for (int i = 0; i < 6; i++) {
    thrusters[i] = {0, 0, 0, 0, 0};
  }
  grippers[0] = {0, 0};
}

float applyDeadband(float v, float db = 0.05) {
    // simple deadband function to prevent small joystick noise from causing thruster output to jitter
    if (fabs(v) < db) return 0;
    return v;
}

// ACK payload: 8 control + 6 thruster + 2 gripper = 16 floats = 64 bytes
void sendAck(float *control_vec) {
    const uint8_t NUM_FLOATS = 16;
    uint16_t payload_len = NUM_FLOATS * sizeof(float);

    float payload_floats[NUM_FLOATS];
    for (int i = 0; i < 8; i++)  payload_floats[i]     = control_vec[i];
    for (int i = 0; i < 6; i++)  payload_floats[8 + i] = (float)thrusters[i].desired;
    payload_floats[14] = (float)grippers[0].openDirection;
    payload_floats[15] = (float)grippers[0].rotation;

    uint8_t *payload = (uint8_t *)payload_floats;
    uint16_t crc = crc16(payload, payload_len);

    // Write frame
    Serial.write(FRAME_MAGIC_0);
    Serial.write(FRAME_MAGIC_1);
    Serial.write(TYPE_ACK);
    Serial.write((uint8_t)(payload_len >> 8));
    Serial.write((uint8_t)(payload_len & 0xFF));
    Serial.write(payload, payload_len);
    Serial.write((uint8_t)(crc >> 8));
    Serial.write((uint8_t)(crc & 0xFF));
}

bool parseControlVector(char *cmd) {
    float vec[8];
    int idx = 0;

    char *ptr = strtok(cmd, ",");

    while (ptr != NULL && idx < 8) {
        vec[idx++] = atof(ptr);
        ptr = strtok(NULL, ",");
    }

    if (idx != 8) {
        return false;
    }

    for (int i = 0; i < 8; i++) {
        control_vec[i] = constrain(vec[i], -1.0f, 1.0f);
    }

    return true;
}

void readSerial() {
    while (Serial.available() > 0) {
        char c = Serial.read();

        if (c == '\n') {

            serialBuffer[serialPos] = '\0';

            if (serialPos > 0) {
                bool ok = parseControlVector(serialBuffer);

                if (ok) {
                    last_cmd_time = millis();
                }
            }

            serialPos = 0;

        } else if (c != '\r') {

            if (serialPos < sizeof(serialBuffer) - 1) {
                serialBuffer[serialPos++] = c;
            } else {
                // overflow -> reset parser
                serialPos = 0;
            }
        }
    }
}

void loop() {
  readSerial();

  //update time and derivative w.r.t time
  double now = millis();
  dt = (now - last_time)/1000.0; // convert ms to seconds
  last_time = now;  

  // safety watchdog: if we haven't received a new command in a while, stop all thrusters
  if (millis() - last_cmd_time > CMD_TIMEOUT_MS) {
    serialPos = 0;
    while (Serial.available()){
      Serial.read();
    }
    for (int i = 0; i < 8; i++) control_vec[i] = 0;
    for (int i = 0; i < 6; i++) {
        thrusters[i].desired = 0;
        thrusters[i].output  = 0;  //  zero output so PID doesn't ramp down
    }
    // write neutral directly to ESCs — bypass PID entirely
    for (int i = 0; i < 6; i++) {
        escPWM[i].writeScaled(SCALED_NEUTRAL);
    }
    for (int i = 0; i < 1; i++) {
      grippers[i].openDirection = 0;
      grippers[i].rotation = 0;
    }
    return;  // skip mixThrusters and ThrusterPID this iteration
  }
  

  // control logic
  mixThrusters();

  for (int i = 0; i < 6; i++){
    ThrusterPID(thrusters[i], 1.0, 0.1); // example Kp and Ki values
  }

  for (int i = 0; i < 1; i++){
    updateGripper(grippers[i]);
  }

  // output to ESCs and servos
  for (int i = 0; i < 6; i++){
    sendToESC(i, thrusters[i]);
  }

  for (int i = 0; i < 1; i++){
    sendToServo(grippers[i]);
  }
  if (millis() - last_ack > 200) { // 5 Hz
      if (Serial.availableForWrite() > 80) { // packet is currently 71 bytes
        sendAck(control_vec);
        last_ack = millis();
      }
  }
}

void sendToESC(int idx, thruster &t){
  // convert t.output to ESC signal range and send via PWM or serial
  float scaled = toScaled((float)t.output);
  escPWM[idx].writeScaled(scaled);
}

void ThrusterPID(thruster &t, double k_p, double k_i){
  //t.error = t.desired - t.actual;
  //t.integral += t.error * dt;

  // anti-windup
  //if (t.integral > 1) t.integral = 1;
  //if (t.integral < -1) t.integral = -1;
  //t.output = (k_p * t.error) + (k_i * t.integral);
  
  float tau = 0.02f; // time constant (seconds)

  float alpha = dt / (tau + dt);  // proper discretization

  t.output = (1.0f - alpha) * t.output + alpha * t.desired;
  // clamp output to [-1, 1]
  if (t.output > 1) t.output = 1;
  if (t.output < -1) t.output = -1;

}

void mixThrusters(){

  float wf = 0.75f, wt = 1.0f;   // force weight, torque weight

  float fx = control_vec[0], fy = control_vec[1], fz = control_vec[2];
  float tx = control_vec[3], ty = control_vec[4], tz = control_vec[5];

  float raw[6];
  float max_abs = 0.0f;

  // Compute raw thruster outputs
  for (int i = 0; i < 6; i++){
    const auto &c = config[i];

    // force projection
    float f = (fx * c.dx + fy * c.dy + fz * c.dz);

    // torque from moment arm
    float mx = c.y * c.dz - c.z * c.dy;
    float my = c.z * c.dx - c.x * c.dz;
    float mz = c.x * c.dy - c.y * c.dx;
    float tau_i = (tx * mx + ty * my + tz * mz);

    raw[i] = applyDeadband((wf * f) + (wt * tau_i));
    if (fabs(raw[i]) > max_abs) max_abs = fabs(raw[i]);
  }

  // Global saturation / normalization
  float norm = (max_abs > 1.0f) ? max_abs : 1.0f;

  for (int i = 0; i < 6; i++){
    float u = raw[i] / norm;
    // enforce physical actuator limit
    u = constrain(u, -max_thrust[i], max_thrust[i]); 
    thrusters[i].desired = u;
  }
}

void updateGripper(gripper &g){
  g.openDirection = control_vec[6];
  g.rotation = control_vec[7];
}

void writeServoState(float direction, int &state, Servo &servo, int MIN, int MAX) {
  if (direction > 0.5f) {
    state += SERVO_STEP_US;
  }
  else if (direction < -0.5f) {
    state -= SERVO_STEP_US;
  }
  state = constrain(state, MIN, MAX);
  servo.writeMicroseconds(state);
}

void sendToServo(gripper &g) {
  // control_vec values are [-1, 1] — map to microseconds
  if (millis() - lastServoStep >= SERVO_STEP_INTERVAL_MS) {
    writeServoState(g.openDirection, servoOpenPosUS, servoOpenClose, SERVO_OPEN_MIN_US, SERVO_OPEN_MAX_US);
    writeServoState(g.rotation, servoRotPosUS, servoRotation, SERVO_ROT_MIN_US, SERVO_ROT_MAX_US);
    lastServoStep = millis();
  }
}