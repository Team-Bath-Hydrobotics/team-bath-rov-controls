# Laptop communication

`laptop_server.py` reads the first connected game controller and sends ROV
control commands to the Raspberry Pi over TCP. It listens on the laptop's
Ethernet address (`10.0.0.1:5005` by default); the communications broker on the
Pi connects to it and forwards each command to the ROV input handler.

## Running it

Complete the platform-specific network and Pi setup in
[Setup/README.md](Setup/README.md), then start the server on the laptop:

```bash
cd Laptop_Communication
python3 laptop_server.py
```

In another terminal, start the broker on the Pi:

```bash
ssh rov
run-software
```

The laptop and Pi must both use the same control packet version. Deploy the
current `Rov/Software` before using an updated laptop server.

## Command packet

The server sends one nine-float command at 50 Hz:

| Index | Name | Meaning |
| ---: | --- | --- |
| 0 | `X` | Strafe left/right |
| 1 | `Y` | Forward/back |
| 2 | `LT` | Left-trigger axis |
| 3 | `RT` | Right-trigger axis |
| 4 | `RX` | Roll |
| 5 | `RY` | Pitch |
| 6 | `RZ` | Yaw |
| 7 | `gripper` | Open/close command |
| 8 | `wrist` | Clockwise/counter-clockwise command |

Values are floats. Stick, bumper, D-pad, and gripper/wrist commands use the
range `[-1, 1]`. Xbox trigger axes commonly report `-1` when released and `+1`
when fully pressed.

## Xbox controller mapping

| Control | Packet channel | Windows | macOS |
| --- | --- | --- | --- |
| Left stick, horizontal | `X` | Analog axis 0 | Analog axis 0 |
| Left stick, vertical | `Y` | Analog axis 1 | Analog axis 1 |
| Left trigger | `LT` | Analog axis 4 | Analog axis 4 |
| Right trigger | `RT` | Analog axis 5 | Analog axis 5 |
| Right stick, horizontal | `RX` / roll | Analog axis 2 | Analog axis 2 |
| Right stick, vertical | `RY` / pitch | Analog axis 3 | Analog axis 3 |
| LB | `RZ` / yaw | Button 4, `+1` | Button 9, `+1` |
| RB | `RZ` / yaw | Button 5, `-1` | Button 10, `-1` |
| D-pad up | `gripper` | Hat 0, `+1` | Button 11, `+1` (open) |
| D-pad down | `gripper` | Hat 0, `-1` | Button 12, `-1` (close) |
| D-pad right | `wrist` | Hat 0, `+1` | Button 14, `+1` (clockwise) |
| D-pad left | `wrist` | Hat 0, `-1` | Button 13, `-1` (counter-clockwise) |

The server selects the mapping using the operating system. Different controller
revisions and drivers can still expose different indices; update
`WINDOWS_MAPPING` or `MACOS_MAPPING` in
[`controller_processor.py`](controller_processor.py) if needed.
