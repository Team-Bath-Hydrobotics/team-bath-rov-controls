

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

void loop() {
  //finding dt
  double now = millis();
  dt = (now - last_time)/1000 ;
  last_time = now;  

  //PID for each thruster
  for (int i = 0; i < 6; i++) {
    PID(thrusters[i],1,0.1);
  }
}

void PID(thruster &t, double k_p, double k_i){
  t.error = t.desired - t.actual;
  t.integral += t.error * dt;
  t.output = (k_p * t.error) + (k_i * t.integral);
}
