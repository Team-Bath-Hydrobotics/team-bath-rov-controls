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

| Control | Packet channel | Value when activated |
| --- | --- | --- |
| Left stick, horizontal | `X` | Analog |
| Left stick, vertical | `Y` | Analog |
| Left trigger | `LT` | Analog |
| Right trigger | `RT` | Analog |
| Right stick, horizontal | `RX` / roll | Analog |
| Right stick, vertical | `RY` / pitch | Analog |
| LB | `RZ` / yaw | `+1` |
| RB | `RZ` / yaw | `-1` |
| D-pad up | `gripper` | `+1` (open) |
| D-pad down | `gripper` | `-1` (close) |
| D-pad right | `wrist` | `+1` (clockwise) |
| D-pad left | `wrist` | `-1` (counter-clockwise) |

The defaults target an Xbox controller through Pygame: axes `0`–`5`, LB/RB
buttons `4`/`5`, and D-pad hat `0`. Controller drivers can expose different
indices; adjust `AXIS`, `BUTTON_YAW_LEFT`, `BUTTON_YAW_RIGHT`, or `DPAD_HAT` in
[`controller_processor.py`](controller_processor.py) if necessary.
