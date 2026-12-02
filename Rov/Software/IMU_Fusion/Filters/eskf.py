import numpy as np
import threading
from utils import to_euler, from_euler
# --- Error-State Kalman Filter ---

class ESKF:
    """
    ESKF for attitude. State = quaternion + gyro bias.
    predict from ICM gyro, correct from BNO quaternion.
    """

    def __init__(self, noise_config, mag_cal_min):
        self.P0_ROT  = noise_config.get("P0_ROT", 0.1)   # initial rotation error variance (deg^2)
        self.P0_BIAS = noise_config.get("P0_BIAS", 1.0)   # initial bias error variance (deg^2/s^2)
        self.Q_GYRO  = noise_config.get("Q_GYRO", 1e-5)   # process noise for gyro (rad^2/s^2)
        self.Q_BIAS  = noise_config.get("Q_BIAS", 1e-6)   # process noise for bias (rad^2/s^4)
        self.R_MEAS  = noise_config.get("R_MEAS", 1e-3)   # measurement noise (rad^2)

        self.MAG_CAL_MIN = mag_cal_min

        self.q  = np.array([1., 0., 0., 0.])
        self.b  = np.zeros(3)   # rad/s
        self.P  = np.diag([self.P0_ROT]*3 + [self.P0_BIAS]*3).astype(float)
        self._lock = threading.Lock()
        self._last_t = None
        self._ready  = False

    @staticmethod
    def _qmul(a, b):
        aw,ax,ay,az = a; bw,bx,by,bz = b
        return np.array([aw*bw-ax*bx-ay*by-az*bz, aw*bx+ax*bw+ay*bz-az*by,
                         aw*by-ax*bz+ay*bw+az*bx, aw*bz+ax*by-ay*bx+az*bw])

    @staticmethod
    def _qconj(q):
        return np.array([q[0], -q[1], -q[2], -q[3]])

    @staticmethod
    def _qnorm(q):
        n = np.linalg.norm(q)
        return q/n if n > 1e-10 else np.array([1.,0.,0.,0.])

    def predict(self, gx_dps, gy_dps, gz_dps, t):
        with self._lock:
            if not self._ready:
                self._last_t = t
                return
            dt = t - self._last_t
            self._last_t = t
            if dt <= 0 or dt > 0.5:
                return

            w = np.radians([gx_dps, gy_dps, gz_dps]) - self.b
            wx, wy, wz = w

            qw,qx,qy,qz = self.q
            self.q = self._qnorm(self.q + 0.5*dt*np.array([
                -qx*wx - qy*wy - qz*wz,
                 qw*wx + qy*wz - qz*wy,
                 qw*wy - qx*wz + qz*wx,
                 qw*wz + qx*wy - qy*wx,
            ]))

            Wx = np.array([[ 0, -wz,  wy],
                           [wz,   0, -wx],
                           [-wy, wx,   0]])
            F = np.eye(6)
            F[:3, :3] = np.eye(3) - dt*Wx
            F[:3, 3:]  = -dt*np.eye(3)

            Q = np.zeros((6,6))
            Q[:3,:3] = np.eye(3) * self.Q_GYRO * dt**2
            Q[3:,3:] = np.eye(3) * self.Q_BIAS  * dt
            self.P = F @ self.P @ F.T + Q

    def correct(self, bno_q_in, mag_cal, t):
        bno_q = np.array(bno_q_in, dtype=float)
        with self._lock:
            if not self._ready:
                self.q     = bno_q.copy()
                self._last_t = t
                self._ready  = True
                return

            # same hemisphere
            if np.dot(self.q, bno_q) < 0:
                bno_q = -bno_q

            # skip yaw correction while mag is warming up
            if mag_cal < self.MAG_CAL_MIN:
                b_r, b_p, _ = to_euler(bno_q.tolist())
                _, _, c_y   = to_euler(self.q.tolist())
                bno_q = np.array(from_euler(b_r, b_p, c_y))
                if np.dot(self.q, bno_q) < 0:
                    bno_q = -bno_q

            q_err = self._qnorm(self._qmul(self._qconj(self.q), bno_q))
            innov = 2.0 * q_err[1:]

            H = np.zeros((3,6)); H[:,:3] = np.eye(3)
            R = np.eye(3) * self.R_MEAS
            S = H @ self.P @ H.T + R
            K = self.P @ H.T @ np.linalg.inv(S)

            dx = K @ innov
            dφ, db = dx[:3], dx[3:]

            dq = np.array([1., dφ[0]/2, dφ[1]/2, dφ[2]/2])
            self.q = self._qnorm(self._qmul(self.q, dq))
            self.b += db

            # joseph form
            IKH = np.eye(6) - K @ H
            self.P = IKH @ self.P @ IKH.T + K @ R @ K.T

    def snapshot(self):
        with self._lock:
            return (
                [float(x) for x in self.q],
                [float(x) for x in np.degrees(self.b)],
                float(np.trace(self.P)),
            )

    def get_bias_rad(self):
        with self._lock:
            return self.b.copy()

    def load_bias(self, bias_rad):
        with self._lock:
            self.b = np.array(bias_rad, dtype=float)
            print(f"[INFO] bias pre-loaded: {np.degrees(self.b).round(3)} deg/s")
