import threading
import time
import numpy as np
# --- ICM predict thread ---

class PredictThread(threading.Thread):
    """high-rate ICM reads + ekf.predict()"""

    def __init__(self, reader, ekf, alignment, ICM_RATE_HZ):
        super().__init__(daemon=True, name="ICM-predict")
        self._reader  = reader
        self._ekf     = ekf
        self._align   = alignment
        self._dt      = 1.0 / ICM_RATE_HZ
        self._halt  = threading.Event()
        self._gyro  = (0., 0., 0.)
        self._accel = (0., 0., 9.81)
        self._glock = threading.Lock()

    def last_gyro(self):
        with self._glock:
            return self._gyro

    def last_accel(self):
        with self._glock:
            return self._accel

    def get_angular_velocity(self):
        """bias-corrected (wx,wy,wz) deg/s for the control loop"""
        with self._glock:
            gx, gy, gz = self._gyro
        bias_rad = self._ekf.get_bias_rad()
        bias_dps = np.degrees(bias_rad)
        return (gx - bias_dps[0], gy - bias_dps[1], gz - bias_dps[2])

    def stop(self):
        self._halt.set()

    def run(self):
        while not self._halt.is_set():
            t0 = time.monotonic()
            reading = self._reader.read()
            if reading is not None:
                ax, ay, az, gx, gy, gz = reading
                gx, gy, gz = self._align.apply(gx, gy, gz)
                ax, ay, az = self._align.apply(ax, ay, az)
                with self._glock:
                    self._gyro  = (gx, gy, gz)
                    self._accel = (ax, ay, az)
                self._ekf.predict(gx, gy, gz, time.monotonic())
            sleep = self._dt - (time.monotonic() - t0)
            if sleep > 0:
                time.sleep(sleep)

