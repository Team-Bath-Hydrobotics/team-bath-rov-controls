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

The server sends one fourteen-float raw control packet at 50 Hz:

| Index | Name | Meaning |
| ---: | --- | --- |
| 0 | Left stick X | Strafe left/right |
| 1 | Left stick Y | Forward/back |
| 2 | Right stick X | Raw right-stick horizontal value |
| 3 | Right stick Y | Raw right-stick vertical value |
| 4 | Left trigger | Independent left-trigger value |
| 5 | Right trigger | Independent right-trigger value |
| 6 | Left bumper | `0` or `1` |
| 7 | Right bumper | `0` or `1` |
| 8 | D-pad X | Left/right, `-1` to `1` |
| 9 | D-pad Y | Down/up, `-1` to `1` |
| 10 | A | `0` or `1` |
| 11 | B | `0` or `1` |
| 12 | X | `0` or `1` |
| 13 | Y | `0` or `1` |

Values are floats. Stick, trigger, and D-pad values use the range `[-1, 1]`;
buttons use `0` or `1`. Xbox trigger axes commonly report `-1` when released
and `+1` when fully pressed.

## Xbox controller mapping

| Control | Packet channel | Windows | macOS |
| --- | --- | --- | --- |
| Left stick, horizontal | Left stick X | Analog axis 0 | Analog axis 0 |
| Left stick, vertical | Left stick Y | Analog axis 1 | Analog axis 1 |
| Left trigger | `LT` | Analog axis 4 | Analog axis 2 |
| Right trigger | `RT` | Analog axis 5 | Analog axis 5 |
| Right stick, horizontal | Right stick X | Analog axis 2 | Analog axis 3 |
| Right stick, vertical | Right stick Y | Analog axis 3 | Analog axis 4 |
| LB | Left bumper | Button 4 | Button 11 |
| RB | Right bumper | Button 5 | Button 14 |
| D-pad up/down | D-pad Y | Hat 0 | Buttons 10/7 |
| D-pad left/right | D-pad X | Hat 0 | Buttons 9/8 |
| A/B/X/Y | A/B/X/Y | Buttons 0/1/2/3 | Buttons 0/1/5/6 |

The server selects the mapping using the operating system. Different controller
revisions and drivers can still expose different indices; update
`WINDOWS_MAPPING` or `MACOS_MAPPING` in
[`controller_processor.py`](controller_processor.py) if needed.

On the Pi, the hardware handler maps A to positive vertical (`Z`) thrust and B
to negative vertical thrust. The ESP32 receives that result in its third
eight-value control field.
