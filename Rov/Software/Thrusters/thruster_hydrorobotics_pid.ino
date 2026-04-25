#include <Wire.h>
 //global variables
double last_time = 0;  
double dt = 0;   

//structure definition
struct thruster{
  double actual;
  double desired;
  double output;
  double integral;
  double error;
};

//create 6 thrusters
thruster thrusters[6];
String serialBuffer = "";

void setup() {
last_time = millis();

//initialise values
  for (int i = 0; i < 6; i++){
    thrusters[i].actual = 0;
    thrusters[i].desired = 0;
    thrusters[i].output = 0;
    thrusters[i].integral = 0;
    thrusters[i].error = 0;
    
  }
}

void parseControlVector(String cmd) {
    // Expects: "X,Y,Z,RX,RY,RZ\n"
    float vec[6];
    int idx = 0;
    int start = 0;

    for (int i = 0; i <= cmd.length() && idx < 6; i++) {
        if (i == cmd.length() || cmd[i] == ',') {
            vec[idx++] = cmd.substring(start, i).toFloat();
            start = i + 1;
        }
    }

    if (idx == 6) {
        // vec[0]=X, vec[1]=Y, vec[2]=Z, vec[3]=RX, vec[4]=RY, vec[5]=RZ
        // TODO: pass to thruster/motor control logic
        Serial.print("{\"ack\":\"ok\",\"x\":");
        Serial.print(vec[0]); Serial.println("}");
        return vec[0], vec[1], vec[2], vec[3], vec[4], vec[5];
    }
    else {
      Serial.println("{\"ack\":\"err\",\"msg\":\"bad_vector\"}");
    }
}

void checkSerial() {
    while (Serial.available()) {
        char c = Serial.read();
        if (c == '\n') {
            serialBuffer.trim();
            if (serialBuffer.length() > 0) parseControlVector(serialBuffer);
            serialBuffer = "";
        } else {
            serialBuffer += c;
        }
    }
}

void loop() {
  x, y, z, rx, ry, rz = checkSerial();
  // mix the inputs ???
  //finding dt
  double now = millis();
  dt = (now - last_time)/100
  0 ;
  last_time = now;  

  //PID for each thruster
  for (int i = 0; i < 6; i++) {
    PID(thrusters[i],1,0.1);
  }
  // send mixed signals to esc controllers
}

void PID(thruster &t, double k_p, double k_i){
  t.error = t.desired - t.actual;
  t.integral += t.error * dt;
  t.output = (k_p * t.error) + (k_i * t.integral);
}