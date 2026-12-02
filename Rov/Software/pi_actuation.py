"""PI side. Pairs with arduino_actuation.ino (flashed on the Arduino).
Reads the control vector the software sends (laptop server 10.0.0.1:5005) and sends gripper + wrist to the Arduino.
No safety, no extras.

  Run on the Pi:      python3 pi_actuation.py          (stop the broker first: the laptop only accepts one client)
  Bench test, no laptop:  python3 pi_actuation.py test
  Or from the lead's handler, one line per vector:  pi_actuation.send(vector[7], vector[8])

Arduino port is found automatically (/dev/serial/by-id, ttyACM, ttyUSB). Pi user must be in the dialout group."""
import glob, socket, struct, sys, time
import serial

HOST, PORT = "10.0.0.1", 5005
_ser = None


def send(grip, wrist):
    """grip: +1 open, -1 close.  wrist: +1 clockwise, -1 counter-clockwise.  Sends one character '0'+cmd."""
    global _ser
    if _ser is None:
        found = sorted(glob.glob("/dev/serial/by-id/*")) + sorted(glob.glob("/dev/ttyACM*")) + sorted(glob.glob("/dev/ttyUSB*"))
        port = found[0] if found else (sys.argv[2] if len(sys.argv) > 2 else None)
        if not port:
            raise RuntimeError("No Arduino found. Plugged in?")
        _ser = serial.Serial()
        _ser.port, _ser.baudrate = port, 115200
        _ser.dtr, _ser.rts = True, False        # don't reset an ESP32 on open
        _ser.open()
        time.sleep(2)                            # a Nano reboots when the port opens
        print("Arduino on", port)
    cmd = (1 if grip > 0.5 else 2 if grip < -0.5 else 0) | (4 if wrist > 0.5 else 8 if wrist < -0.5 else 0)
    _ser.write(bytes([ord("0") + cmd]))


def _read_exact(s, n):
    buf = b""
    while len(buf) < n:
        chunk = s.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("laptop closed the connection")
        buf += chunk
    return buf


def run():
    while True:
        try:
            s = socket.create_connection((HOST, PORT), timeout=5)
            s.settimeout(None)
            print("connected to", HOST, PORT)
            while True:
                (length,) = struct.unpack("!Q", _read_exact(s, 8))
                v = struct.unpack("!%df" % (length // 4), _read_exact(s, length))
                grip, wrist = (v[7], v[8]) if len(v) == 9 else (v[6], v[7])    # 9 floats now, 8 in the old layout
                send(grip, wrist)
                print("gripper %+.1f  wrist %+.1f" % (grip, wrist), end="\r")
        except (OSError, ConnectionError) as e:
            print("\n", e, "- retrying in 2 s")
            time.sleep(2)


def test():
    for name, grip, wrist in [("open", 1, 0), ("close", -1, 0), ("wrist clockwise", 0, 1), ("wrist counter-clockwise", 0, -1), ("stop", 0, 0)]:
        print(name)
        end = time.time() + 1
        while time.time() < end:
            send(grip, wrist)
            time.sleep(0.02)


if __name__ == "__main__":
    test() if len(sys.argv) > 1 and sys.argv[1] == "test" else run()
