import math
import json
# --- quaternion helpers ---

def to_euler(q):
    qw,qx,qy,qz = q
    roll  = math.degrees(math.atan2(2*(qw*qx+qy*qz), 1-2*(qx**2+qy**2)))
    sinp  = max(-1., min(1., 2*(qw*qy-qz*qx)))
    pitch = math.degrees(math.asin(sinp))
    yaw   = math.degrees(math.atan2(2*(qw*qz+qx*qy), 1-2*(qy**2+qz**2)))
    return roll, pitch, yaw

def from_euler(roll_deg, pitch_deg, yaw_deg):
    r = math.radians(roll_deg/2)
    p = math.radians(pitch_deg/2)
    y = math.radians(yaw_deg/2)
    cr,sr = math.cos(r),math.sin(r)
    cp,sp = math.cos(p),math.sin(p)
    cy,sy = math.cos(y),math.sin(y)
    return [cr*cp*cy+sr*sp*sy, sr*cp*cy-cr*sp*sy,
            cr*sp*cy+sr*cp*sy, cr*cp*sy-sr*sp*cy]

def angle_between(q1, q2):
    dot = abs(sum(a*b for a,b in zip(q1, q2)))
    return math.degrees(2.0 * math.acos(min(1.0, dot)))

def parse_config():
    with open("config.json", "r") as f:
        config = json.load(f)
        depth_config = config.get("DEPTH", {})
        icm_config   = config.get("ICM", {})
        bno_config   = config.get("BNO", {})
        file_config  = config.get("FILES", {})
        noise_config = config.get("NOISE", {})
        state_vector_config = config.get("STATE_VECTOR", {})
        watchdog_config = config.get("WATCHDOG", {})
        stm32_config = config.get("STM32", {})
        mag_cal_min = config.get("MAG_CAL_MIN", 1.0)
    return depth_config,\
            icm_config, bno_config, file_config,\
            noise_config, state_vector_config,\
            watchdog_config, stm32_config, mag_cal_min