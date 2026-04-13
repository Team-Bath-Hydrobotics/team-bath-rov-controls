# Purpose
This code runs the float (vertical profiling device)

## Running
You will need both the physical board and software in order to test.

*Note* when uploading code to the board make sure the board is placed on a non metallic surface and is unplugged/switched off from any power sources eg batteries, so as to not short circuit the board.

First upload any software onto the board via the relevant IDE eg for arduino the arduinio (IDE)[https://docs.arduino.cc/software/ide/]. Select the appropriate board and connect via a usb-c capable of data transfer. 

Once the software is installed on the board it will run.
The float uses a client server design, the float acting as a wifi server. 

To communicate with the float, e.g to send it commands or recieve data you will need to join it's wifi network (as you would any other wifi). This should start once the board is turned on.

Once connected to the wifi, from this folder run `python3 client.py` this will start a client that connects to the server. Once connected you can send the server a message. 

### Messages
starttest: - Starts the PID control sequence at 20hz updates
stoptest: - Stops all running sequences
pumpin: - Starts the pump and runs it for 10 seconds inward
pumpout: - Starts the pump and runs it for 10 seconds outward
readPressure: - Reads pressure readings at 20hz with no control
stopPressure - Stops reading pressure readings

### Client
The client when connected and running the control sequence or read pressure will recieve data packets containg pressure depth and time. If the connection fails, the board will buffer up to 5 minutes worth of data at 1hz, if connected normally this will instead be 20hz.