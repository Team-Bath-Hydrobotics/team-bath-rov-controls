ipconfig getifaddr en0
### Jetson Bridge
Client thread receives controller input from server and either forwards to serial or prints to console

Sending thread sends either read serial inputs from i^c to laptop server or fake packets to laptop server

### Controller Processor
Provides methods to read joystick inputs and map them to a velcoty vector 6dof

### Laptop Server
Starts a server which sends controller inputs to a client on the jetson nano
Whilst also receiving sensor data from the nano

### I^C bus
Collates sensor data and forwards it in a unified csv packet to over uart (serial) to the jetson nano

### IMU Fusion
Uses sensor data to estimate state and outputs estimated state vector for control
### Control Loops ???
take state estimate and controller inputs to generate desired force vector to send to mixer forward to jetson

jetson bridge forwards force vector to thruster mixer ?


### Thruster Mixer
receive controll vector over uart 
Mixes the thruster control vector (forces) across the 6 thrusters


-- what code is cesar running, what pid loops exist


