1. Sensor Availability Detection (top of file)
try: import adafruit_bno08x  → BNO_AVAILABLE
try: import icm20948         → ICM_AVAILABLE
try: import ms5837           → DEPTH_AVAILABLE
If the real libraries aren't installed (e.g. on your Mac), it falls back to mock classes automatically.


2. Mock Sensors (testing without hardware)
MockBNO085 — generates fake sinusoidal roll/pitch/yaw quaternions
MockICM20948 — generates fake accel/gyro with a hidden bias baked in (to test the filter finds it)
MockBar10 — simulates a dive/hover/ascend depth profile
These exist so you can run --mock on any machine without an ROV attached.

3. Real Hardware Readers
BNO085 — reads quaternion + calibration over I²C via adafruit_bno08x
ICM20948 — reads accel + gyro over I²C via icm20948
Bar10 — reads pressure/depth over I²C via ms5837
STM32Reader — alternative: instead of direct I²C, reads a UART serial stream from an STM32 microcontroller that does the I²C itself and forwards CSV packets


4. Error-State Kalman Filter (ESKF)
The core of the file. Two-step filter:

Step	Source	Rate	Purpose
predict()	ICM-20948 gyro	200 Hz	propagates quaternion forward, grows uncertainty
correct()	BNO085 quaternion	50 Hz	pulls estimate back toward BNO, estimates gyro bias
State is [quaternion (4), gyro_bias (3)]. The bias estimate is what makes it useful — it learns and removes the ICM's constant drift.

5. Supporting Filters/Classes
DepthFilter — 1D Kalman filter on Bar10 pressure → gives smoothed depth + vertical velocity Vz
StateVector — integrates accel (gravity-subtracted, rotated to world frame) → [vx, vy, vz, p, q, r] for the thruster allocator. Blends Vz from depth sensor to stop vertical drift
Alignment — applies a rotation matrix to correct for ICM being physically mounted at an angle relative to BNO
Watchdog — alerts if ESKF and BNO diverge by >15° for >3s (sensor failure indicator)

6. Threading Model
Main thread (50 Hz)       ← BNO085 read + ekf.correct() + logging
PredictThread (200 Hz)    ← ICM20948 read + ekf.predict()
DepthThread (20 Hz)       ← Bar10 read + DepthFilter.update()
The high-rate ICM thread runs 4× faster than BNO to keep attitude prediction smooth between corrections.


7. Logging & Plotting
Every loop iteration writes a row to CSV (imu_log.csv) with all raw + fused values
--plot post-processes the CSV with matplotlib into a multi-panel PNG — useful for offline tuning of the Kalman noise parameters (Q_GYRO, R_MEAS, etc.)

Data Flow Summary
ICM gyro (200Hz) ──→ ESKF.predict() ──┐
                                       ├──→ fused quaternion → StateVector → [vx,vy,vz,p,q,r]
BNO085 quat (50Hz) → ESKF.correct() ──┘
Bar10 depth (20Hz) → DepthFilter ──────→ depth_m, Vz → blended into StateVector.vz



[I²C Bus MCU] ──UART──► [ESC/Thruster MCU] ──PWM──► [Thrusters]
   (sensors)              (motor control)
      │
      └──UART──► [Jetson] ──► imu_fusion.py (ESKF)


      File	Runs on	Does
i2C_bus.ino	STM32	Reads sensors, sends IMU,...\n packets
jetson_bridge.py	Jetson	Owns UART, fills RAW_SENSOR_QUEUE, drains CONTROL_QUEUE
imu_fusion.py	Jetson	ESKF only, reads queue, writes control output
thruster_hydrorobotics_pid.ino	ESC MCU	PID per thruster, receives X,Y,Z,RX,RY,RZ\n

i2C_bus.ino
  └─ sends raw sensor packets over UART
        ↓
jetson_bridge.py
  └─ transport only
        ↓
imu_fusion.py
  └─ outputs estimated state: attitude, rates, depth, vz, etc.
        ↓
controller.py
  └─ computes desired forces/moments or X,Y,Z,RX,RY,RZ
        ↓
jetson_bridge.py
  └─ sends serial command to thruster MCU
        ↓
thruster_hydrorobotics_pid.ino
  └─ low-level thruster PID / PWM

  The StateVector in imu_fusion.py is not a control output.
It is an estimate of vehicle motion, for example:

vx, vy, vz
p, q, r
That should be input to a controller, not sent straight to thrusters.


In words
#### i2c_bus.ino
reads BNO, ICM, depth
sends raw packets over UART

#### jetson_bridge.py
reads those UART packets
parses and forwards them internally to the estimator

#### imu_fusion.py
runs the ESKF
outputs estimated state, not motor commands

#### controller.py
takes:
desired setpoint
estimated state
computes control demand, e.g. X,Y,Z,RX,RY,RZ

#### jetson_bridge.py
sends that control packet over UART/serial

#### thruster_hydrorobotics_pid.ino
receives the command
applies low-level PID / PWM / ESC output


the vector components aren't per-thruster commands, they're body-frame velocity demands. The mixing from [X, Y, Z, RX, RY, RZ] to individual thruster outputs happens in the PID/thruster code, not at the communication layer.

you have one UART bus (/dev/ttyTHS0), so all 6 thrusters must share it. Separate baud rates per thruster is not feasible on a single bus. The standard approach for this is a single microcontroller receives the full vector and does the mixing internally — which is exactly what your PID sketch is already set up to do with thrusters[6].

If you have two MCUs (microcontroller unit):

sensor MCU: owns I²C sensors, sends telemetry up
thruster MCU: owns ESC/PWM output, receives commands down

how many mcus exist and what are they for and how are they connected to the jetson and i^c bus

Why I²C is weaker for thruster commands
Using the same I²C bus for actuation is usually a bad tradeoff because:

motor systems are noisy
I²C is not very robust over distance
a stuck device can hang the whole bus
it is master/slave, so message flow is less flexible
it is not ideal for critical command delivery
debugging bus contention is unpleasant
For thrusters, people usually prefer:

UART
CAN
sometimes PWM directly
sometimes USB serial if the controller supports it

I²C bus MCU
talks to sensors over I²C
maybe talks to PCA9685 locally over I²C
Jetson
runs fusion and control
thruster MCU
receives commands over UART/CAN
drives ESC/PWM locally

Role of the I²C board
The I²C-side MCU should:

read the local sensors on the I²C bus
collect them into one packet
send that packet over UART/CAN to the Jetson
So the Jetson does not need to talk to each sensor directly.

[BNO085] \
[ICM20948] --I²C--> [sensor MCU] --UART/CAN--> [Jetson]
[BAR10]  /


Jetson  --[single UART]--> thruster MCU --> mixing logic --> 6x PWM/ESC outputs

Jetson  --[single UART]--> actuator MCU --> --> servo outputs


keeps I²C local and short
reduces Jetson hardware complexity
gives the Jetson one clean telemetry stream
avoids the Jetson having to manage multiple sensor drivers and bus timing
makes wiring and debugging simpler



imu_fusion.py
    → state_estimate (x)

joystick_input.py
    → desired_setpoint (x_target)

controller.py   ← THIS IS YOUR NEXT STEP
    inputs: x, x_target
    output: u = [X,Y,Z,Rx,Ry,Rz]

jetson_bridge.py
    → sends u over UART

thruster MCU (.ino)
    → mixer (allocation matrix)
    → PID / scaling
    → PWM to ESCs