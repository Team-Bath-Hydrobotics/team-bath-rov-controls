import math
import time
# --- 6-DOF state vector for control software ---

class StateVector:
    """
    6-DOF state [vx,vy,vz,p,q,r] for the thruster allocator.
    vx/vy drift since we've got no horizontal reference, vz blended with depth.
    """

    def __init__(self, config):
        self.GRAVITY    = config.get("GRAVITY", 9.81)
        self.LEAK       = config.get("LEAK", 0.995)
        self.ACCEL_DEAD = config.get("ACCEL_DEAD", 0.05)
        self.DEPTH_BLEND= config.get("DEPTH_BLEND", 0.95) # 0=accel only, 1=depth only
        self.vx = 0.0
        self.vy = 0.0
        self.vz = 0.0
        self._last_t = None

    def reset(self):
        self.vx = self.vy = self.vz = 0.0

    def update(self, ax_b, ay_b, az_b,
               roll_deg, pitch_deg, yaw_deg,
               omega_x, omega_y, omega_z,
               vz_depth=None):
        now = time.monotonic()
        if self._last_t is None:
            self._last_t = now
            return self._sv(0.0, 0.0, 0.0, omega_x, omega_y, omega_z)

        dt = now - self._last_t
        self._last_t = now
        if dt <= 0 or dt > 0.5:
            return self._sv(self.vx, self.vy, self.vz, omega_x, omega_y, omega_z)

        r = math.radians(roll_deg)
        p = math.radians(pitch_deg)
        y = math.radians(yaw_deg)
        cr, sr = math.cos(r), math.sin(r)
        cp, sp = math.cos(p), math.sin(p)
        cy, sy = math.cos(y), math.sin(y)

        # subtract gravity projection
        g_bx = -sp        * self.GRAVITY
        g_by =  cp * sr   * self.GRAVITY
        g_bz =  cp * cr   * self.GRAVITY

        ax_lin = ax_b - g_bx
        ay_lin = ay_b - g_by
        az_lin = az_b - g_bz

        if abs(ax_lin) < self.ACCEL_DEAD: ax_lin = 0.0
        if abs(ay_lin) < self.ACCEL_DEAD: ay_lin = 0.0
        if abs(az_lin) < self.ACCEL_DEAD: az_lin = 0.0

        # body -> world
        ax_w = cy*cp*ax_lin + (cy*sp*sr - sy*cr)*ay_lin + (cy*sp*cr + sy*sr)*az_lin
        ay_w = sy*cp*ax_lin + (sy*sp*sr + cy*cr)*ay_lin + (sy*sp*cr - cy*sr)*az_lin
        az_w = -sp   *ax_lin + (cp*sr)          *ay_lin + (cp*cr)          *az_lin

        self.vx = self.LEAK * self.vx + ax_w * dt
        self.vy = self.LEAK * self.vy + ay_w * dt
        self.vz = self.LEAK * self.vz + az_w * dt

        if vz_depth is not None:
            self.vz = (1 - self.DEPTH_BLEND) * self.vz + self.DEPTH_BLEND * vz_depth

        return self._sv(self.vx, self.vy, self.vz, omega_x, omega_y, omega_z)

    @staticmethod
    def _sv(vx, vy, vz, p, q, r):
        return {"vx": vx, "vy": vy, "vz": vz, "p": p, "q": q, "r": r}
