import math
import time
try:
    import icm20948
    ICM_AVAILABLE = True
except ImportError:
    print("[WARN] icm20948 not found, ICM-20948 will use mock")
    ICM_AVAILABLE = False

class ICM20948:
    def __init__(self, config):
        self.ICM20948_ADDR = config.get("ICM_ADDR", 0x68)
        self.dev    = icm20948.ICM20948(i2c_addr=self.ICM20948_ADDR)
        self._scale = None   # set on first read
        print(f"[OK] ICM-20948 @ 0x{self.ICM20948_ADDR:02X}")

    def read(self):
        try:
            ax, ay, az, gx, gy, gz = self.dev.read_accelerometer_gyro_data()

            # some versions of the lib return rad/s, some deg/s. stationary gyro
            # should be tiny either way so just look at the magnitude
            if self._scale is None:
                mag = math.sqrt(gx*gx + gy*gy + gz*gz)
                if mag > 1e-6:
                    if mag < 0.5:
                        self._scale = math.degrees(1.0)
                        print(f"[INFO] ICM gyro in rad/s, converting")
                    else:
                        self._scale = 1.0
                        print(f"[INFO] ICM gyro in deg/s")
                else:
                    return None

            return ax, ay, az, gx*self._scale, gy*self._scale, gz*self._scale
        except Exception as e:
            print(f"[WARN] ICM-20948 read error: {e}")
            return None


# --- mock sensors ---

class MockICM20948:
    _BIAS = [0.8, -0.5, 0.4]

    def __init__(self, config):
        self._t0 = time.monotonic()
        print(f"[MOCK] ICM-20948, hidden bias {self._BIAS}")

    def read(self):
        import random
        t = time.monotonic() - self._t0

        # match BNO mock so gravity projects correctly
        roll  = 15*math.sin(0.3*t)
        pitch = 10*math.sin(0.2*t+0.5)
        r, p = math.radians(roll), math.radians(pitch)

        g = 9.81
        ax = -math.sin(p)              * g + random.gauss(0, 0.05)
        ay =  math.cos(p) * math.sin(r) * g + random.gauss(0, 0.05)
        az =  math.cos(p) * math.cos(r) * g + random.gauss(0, 0.05)

        gx = 0.3*15*math.cos(0.3*t)      + self._BIAS[0] + random.gauss(0, 0.3)
        gy = 0.2*10*math.cos(0.2*t+0.5)  + self._BIAS[1] + random.gauss(0, 0.3)
        gz = 0.1*30*math.cos(0.1*t)      + self._BIAS[2] + random.gauss(0, 0.3)

        return ax, ay, az, gx, gy, gz
