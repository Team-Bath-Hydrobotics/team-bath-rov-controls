import time
import math
from utils import from_euler
try:
    import board, busio
    from adafruit_bno08x import (
        BNO_REPORT_ROTATION_VECTOR,
        BNO_REPORT_GYROSCOPE,
        BNO_REPORT_CALIBRATION_STATUS,
    )
    from adafruit_bno08x.i2c import BNO08X_I2C
    BNO_AVAILABLE = True
except ImportError:
    print("[WARN] adafruit-circuitpython-bno08x not found, BNO085 will use mock")
    BNO_AVAILABLE = False

class BNO085:
    def __init__(self, config):
        i2c = busio.I2C(board.SCL, board.SDA)
        self.BNO085_ADDR = config.get("BNO_ADDR", 0x4A)
        self.hz = config.get("BNO_RATE_HZ", 50)

        self.dev = BNO08X_I2C(i2c, address=self.BNO085_ADDR)
        interval = int(1_000_000 / self.hz)
        self.dev.enable_feature(BNO_REPORT_ROTATION_VECTOR, report_interval=interval)
        self.dev.enable_feature(BNO_REPORT_GYROSCOPE,       report_interval=interval)
        self.dev.enable_feature(BNO_REPORT_CALIBRATION_STATUS)
        self._warned = False
        print(f"[OK] BNO085 @ 0x{self.BNO085_ADDR:02X}, {self.hz}Hz")

    def read(self):
        try:
            q = self.dev.quaternion
            if q is None:
                return None, None
            qx, qy, qz, qw = q
            try:
                cal = self.dev.calibration_status
                cs  = {"accel": cal[0] if cal else 0,
                       "gyro":  cal[1] if cal else 0,
                       "mag":   cal[2] if cal else 0}
            except Exception:
                cs = {"accel": 0, "gyro": 0, "mag": 0}
            return [qw, qx, qy, qz], cs
        except Exception as e:
            if not self._warned:
                print(f"[WARN] BNO085 read error: {e}")
                self._warned = True
            return None, None

class MockBNO085:
    def __init__(self, config):
        self._t0 = time.monotonic()
        print("[MOCK] BNO085")

    def read(self):
        t = time.monotonic() - self._t0
        q = from_euler(15*math.sin(0.3*t), 10*math.sin(0.2*t+0.5), 30*math.sin(0.1*t))
        return q, {"accel": 3, "gyro": 3, "mag": min(3, int(t/2))}
