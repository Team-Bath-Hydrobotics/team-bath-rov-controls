import numpy as np
import threading
# --- depth filter ---

class DepthFilter:
    """1D KF on Bar10. State [depth, Vz]."""

    def __init__(self, config):
        self.DEPTH_Q_POS  = config.get("DEPTH_Q_POS", 1e-4)
        self.DEPTH_Q_VEL  = config.get("DEPTH_Q_VEL", 1e-2)
        self.DEPTH_R_MEAS = config.get("DEPTH_R_MEAS", 1e-3)

        self.x = np.array([0., 0.])
        self.P = np.diag([1.0, 1.0]).astype(float)
        self._lock   = threading.Lock()
        self._last_t = None
        self._ready  = False

    def update(self, depth_meas, t):
        with self._lock:
            if not self._ready:
                self.x = np.array([depth_meas, 0.])
                self._last_t = t
                self._ready  = True
                return

            dt = t - self._last_t
            self._last_t = t
            if dt <= 0 or dt > 1.0:
                return

            F = np.array([[1., dt],
                          [0., 1.]])
            Q = np.array([[self.DEPTH_Q_POS,            0.],
                          [          0., self.DEPTH_Q_VEL]]) * dt
            self.x = F @ self.x
            self.P = F @ self.P @ F.T + Q

            H = np.array([[1., 0.]])
            R = np.array([[self.DEPTH_R_MEAS]])
            y = depth_meas - (H @ self.x)[0]
            S = (H @ self.P @ H.T)[0, 0] + R[0, 0]
            K = (self.P @ H.T).flatten() / S
            self.x = self.x + K * y

            IKH = np.eye(2) - np.outer(K, H[0])
            self.P = IKH @ self.P @ IKH.T + np.outer(K, K) * R[0, 0]

    def get_state(self):
        with self._lock:
            return float(self.x[0]), float(self.x[1])