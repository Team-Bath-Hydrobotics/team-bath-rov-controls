"""
IMU fusion for the ROV. BNO085 + ICM-20948 with depth.
Uses the BNO quaternion as correction, ICM gyro at high rate for predict.

  python3 imu_fusion.py --mock --duration 30 --plot
  python3 imu_fusion.py --rate 50 --icm-rate 200 --plot
"""

import argparse
import csv
import json
import os
import sys
import time
import platform
import numpy as np
from Rov.Software.Thrusters.Sensors.icm20948 import ICM20948, MockICM20948, ICM_AVAILABLE
from Rov.Software.Thrusters.Sensors.bno085 import BNO085, MockBNO085, BNO_AVAILABLE
from Rov.Software.Thrusters.Sensors.bar10 import Bar10, MockBar10, DEPTH_AVAILABLE
from Rov.Software.Thrusters.Filters.eskf import ESKF
from alignment import Alignment
from watchdog import Watchdog
from state_vector import StateVector
from stm32reader import STM32Reader
from plotter import Plotter
from Rov.Software.Thrusters.Filters.depth_filter import DepthFilter
from utils import parse_config, to_euler
from Rov.Software.Thrusters.Threads.predict_thread import PredictThread
from Rov.Software.Thrusters.Threads.depth_thread import DepthThread
# no smbus2/fcntl on windows
_FORCE_MOCK = platform.system() == "Windows"

# --- bias save/load ---

def save_bias(bias_rad, bias_file):
    try:
        json.dump({"bias_rad_per_s": [float(x) for x in bias_rad]},
                  open(bias_file, "w"), indent=2)
        print(f"[INFO] bias saved: {np.degrees(np.array(bias_rad)).round(3)} deg/s")
    except Exception as e:
        print(f"[WARN] couldn't save bias: {e}")

def load_bias_file(bias_file):
    if not os.path.exists(bias_file):
        return None
    try:
        b = np.array(json.load(open(bias_file))["bias_rad_per_s"])
        print(f"[INFO] loaded bias: {np.degrees(b).round(3)} deg/s")
        return b
    except Exception as e:
        print(f"[WARN] couldn't load bias: {e}")
        return None

# --- CSV ---

FIELDS = [
    "timestamp_s",
    "bno_roll", "bno_pitch", "bno_yaw",
    "bno_qw", "bno_qx", "bno_qy", "bno_qz",
    "cal_accel", "cal_gyro", "cal_mag",
    "icm_ax", "icm_ay", "icm_az",
    "icm_gx", "icm_gy", "icm_gz",
    "omega_x", "omega_y", "omega_z",
    "fused_roll", "fused_pitch", "fused_yaw",
    "fused_qw", "fused_qx", "fused_qy", "fused_qz",
    "bias_x", "bias_y", "bias_z",
    "err_roll", "err_pitch", "err_yaw",
    "yaw_ok", "P_trace", "divergence", "watchdog",
    "depth_raw_m", "depth_m", "vz_m_per_s",
    "sv_vx", "sv_vy", "sv_vz", "sv_p", "sv_q", "sv_r",
]

def open_log(path):
    f = open(path, "w", newline="")
    w = csv.DictWriter(f, fieldnames=FIELDS)
    w.writeheader()
    return f, w


# --- terminal output ---

def show(bno_rpy, fused_rpy, bias, cal, yaw_ok, div, wd, P, t, skipped):
    err = tuple(f-b for f,b in zip(fused_rpy, bno_rpy))
    ec  = "\033[31m" if any(abs(e) > 2 for e in err) else "\033[90m"
    wc  = "\033[31m" if wd else "\033[90m"
    yc  = "\033[32m" if yaw_ok else "\033[33m"
    sys.stdout.write("\033[10A")
    print(f"\033[1;36m{'':14} {'Roll':>9} {'Pitch':>9} {'Yaw':>9}\033[0m")
    print(f"\033[32m{'BNO085':<14} {bno_rpy[0]:>+9.2f}  {bno_rpy[1]:>+9.2f}  {bno_rpy[2]:>+9.2f}\033[0m")
    print(f"\033[36m{'ESKF':<14} {fused_rpy[0]:>+9.2f}  {fused_rpy[1]:>+9.2f}  {fused_rpy[2]:>+9.2f}\033[0m")
    print(f"{ec}{'err':<14} {err[0]:>+9.2f}  {err[1]:>+9.2f}  {err[2]:>+9.2f}\033[0m")
    print(f"\033[33m  bias [{bias[0]:+.3f}, {bias[1]:+.3f}, {bias[2]:+.3f}] deg/s\033[0m")
    print(f"\033[90m  cal a={cal['accel']} g={cal['gyro']} m={cal['mag']}  "
          f"yaw {yc}{'ok' if yaw_ok else 'warming'}\033[0m")
    print(f"{wc}  div={div:.2f}deg  watchdog={'ALERT' if wd else 'ok'}\033[0m")
    print(f"\033[90m  P={P:.2e}  t={t:.1f}s  skipped={skipped}\033[0m")
    print(); print()

# --- args ---

def get_args(BNO_RATE_HZ, ICM_RATE_HZ, DEPTH_RATE_HZ):
    p = argparse.ArgumentParser()
    p.add_argument("--log",          default="imu_log.csv")
    p.add_argument("--rate",         type=float, default=BNO_RATE_HZ,
                   dest="bno_rate",  help="BNO085 / main loop Hz")
    p.add_argument("--icm-rate",     type=float, default=ICM_RATE_HZ,
                   dest="icm_rate",  help="ICM-20948 predict Hz")
    p.add_argument("--i2c-bus",      type=int,   default=1)
    p.add_argument("--mock",         action="store_true")
    p.add_argument("--duration",     type=float, default=None)
    p.add_argument("--plot",         action="store_true")
    p.add_argument("--plot-out",     default=None)
    p.add_argument("--no-bias-load", action="store_true")
    p.add_argument("--no-bias-save", action="store_true")
    p.add_argument("--no-depth",     action="store_true", help="disable depth sensor")
    p.add_argument("--depth-rate",   type=float, default=DEPTH_RATE_HZ,
                   help=f"Bar10 depth sensor Hz (default {DEPTH_RATE_HZ})")
    p.add_argument("--stm32",        default=None, metavar="PORT",
                   help="Use STM32 UART instead of I2C (e.g. /dev/ttyUSB0 or COM3)")
    p.add_argument("--stm32-baud",   type=int, default=115200,
                   help="STM32 UART baud rate (default 115200)")
    return p.parse_args()


# --- main ---

def main():
    depth_config, icm_config, bno_config, file_config,\
        noise_config, state_vector_config, watchdog_config, stm32_config, mag_cal_min = parse_config()
    
    args = get_args(bno_config.get("RATE_HZ", 50), icm_config.get("RATE_HZ", 200),
                    depth_config.get("RATE_HZ", 20))
    
    mock = args.mock or _FORCE_MOCK
    plotter = Plotter(args.bno_rate, args.icm_rate, mag_cal_min, watchdog_config.get("DIV_THRESHOLD_DEG", 30.0))

    
    if args.stm32:
        try:
            stm = STM32Reader(args.stm32, state_vector_config, stm32_config, baud=args.stm32_baud)
            # shim wrappers so the rest of the code doesn't care where data comes from
            class _BnoShim:
                def read(self_): return stm.read_bno()
            class _IcmShim:
                def read(self_): return stm.read_icm()
            class _DepthShim:
                def read(self_):
                    return stm.read_depth()
            bno = _BnoShim()
            icm = _IcmShim()
            depth_source_override = _DepthShim() if stm._has_depth or True else None
        except Exception as e:
            print(f"[FATAL] STM32 init failed: {e}")
            sys.exit(1)
    else:
        bno = MockBNO085(bno_config)   if (mock or not BNO_AVAILABLE) else BNO085(bno_config)
        icm = MockICM20948(icm_config) if (mock or not ICM_AVAILABLE) else ICM20948(icm_config)
        depth_source_override = None

    align    = Alignment(file_config.get("ALIGNMENT_FILE", "alignment.json"))
    ekf      = ESKF(noise_config, mag_cal_min)
    watchdog = Watchdog(watchdog_config)
    sv       = StateVector(state_vector_config)

    depth_thread = None
    depth_filter = DepthFilter(depth_config)
    if not args.no_depth:
        try:
            if depth_source_override is not None:
                depth_sensor = depth_source_override
            else:
                depth_sensor = (MockBar10(depth_config) if (mock or not DEPTH_AVAILABLE) else Bar10(depth_config))
            depth_thread = DepthThread(depth_sensor, depth_filter, hz=args.depth_rate)
        except Exception as e:
            print(f"[WARN] depth sensor init failed ({e}), continuing without")

    if not args.no_bias_load:
        b = load_bias_file()
        if b is not None:
            ekf.load_bias(b)

    predict_thread = PredictThread(icm, ekf, align, hz=args.icm_rate)
    log_f, log_w   = open_log(args.log)

    print(f"\n[INFO] logging to {args.log}")
    print(f"[INFO] BNO085={args.bno_rate}Hz  ICM={args.icm_rate}Hz"
          + (f"  Depth={args.depth_rate}Hz" if depth_thread else "  Depth=disabled"))
    if args.duration:
        print(f"[INFO] running for {args.duration}s")
    print("\nctrl+c to stop\n")
    print("\n" * 10)

    predict_thread.start()
    if depth_thread:
        depth_thread.start()
    t0_global = time.monotonic()
    n = skipped = 0

    try:
        while True:
            t0 = time.monotonic()
            t  = t0 - t0_global
            if args.duration and t >= args.duration:
                break

            bno_q, cal = bno.read()
            if bno_q is None or cal is None:
                skipped += 1
                time.sleep(1.0 / args.bno_rate)
                continue

            mag_cal = cal["mag"]
            yaw_ok  = mag_cal >= mag_cal_min
            ekf.correct(bno_q, mag_cal, t0)

            fused_q, bias_dps, P_trace = ekf.snapshot()
            gx, gy, gz = predict_thread.last_gyro()
            ax, ay, az = predict_thread.last_accel()
            wx, wy, wz = predict_thread.get_angular_velocity()
            depth_m, vz = depth_filter.get_state()
            depth_raw   = depth_thread.last_raw_depth() if depth_thread else 0.0

            bno_rpy   = to_euler(bno_q)
            fused_rpy = to_euler(fused_q)
            err       = tuple(round(f-b, 4) for f,b in zip(fused_rpy, bno_rpy))
            div, wd   = watchdog.check(fused_q, bno_q, t0)

            state = sv.update(
                ax, ay, az,
                fused_rpy[0], fused_rpy[1], fused_rpy[2],
                wx, wy, wz,
                vz_depth=vz if depth_thread else None,
            )

            log_w.writerow({
                "timestamp_s":  round(t, 4),
                "bno_roll":  round(bno_rpy[0], 4),
                "bno_pitch": round(bno_rpy[1], 4),
                "bno_yaw":   round(bno_rpy[2], 4),
                "bno_qw": round(bno_q[0],6), "bno_qx": round(bno_q[1],6),
                "bno_qy": round(bno_q[2],6), "bno_qz": round(bno_q[3],6),
                "cal_accel": cal["accel"], "cal_gyro": cal["gyro"], "cal_mag": mag_cal,
                "icm_ax": round(ax,4), "icm_ay": round(ay,4), "icm_az": round(az,4),
                "icm_gx": round(gx,4), "icm_gy": round(gy,4), "icm_gz": round(gz,4),
                "omega_x": round(wx,4), "omega_y": round(wy,4), "omega_z": round(wz,4),
                "fused_roll":  round(fused_rpy[0],4),
                "fused_pitch": round(fused_rpy[1],4),
                "fused_yaw":   round(fused_rpy[2],4),
                "fused_qw": round(fused_q[0],6), "fused_qx": round(fused_q[1],6),
                "fused_qy": round(fused_q[2],6), "fused_qz": round(fused_q[3],6),
                "bias_x": round(bias_dps[0],5),
                "bias_y": round(bias_dps[1],5),
                "bias_z": round(bias_dps[2],5),
                "err_roll": err[0], "err_pitch": err[1], "err_yaw": err[2],
                "yaw_ok":    int(yaw_ok),
                "P_trace":   round(P_trace, 10),
                "divergence": round(div, 4),
                "watchdog":   int(wd),
                "depth_raw_m": round(depth_raw, 4),
                "depth_m":     round(depth_m, 4),
                "vz_m_per_s":  round(vz, 4),
                "sv_vx": round(state["vx"], 4),
                "sv_vy": round(state["vy"], 4),
                "sv_vz": round(state["vz"], 4),
                "sv_p":  round(state["p"],  4),
                "sv_q":  round(state["q"],  4),
                "sv_r":  round(state["r"],  4),
            })
            n += 1
            show(bno_rpy, fused_rpy, bias_dps, cal, yaw_ok, div, wd, P_trace, t, skipped)

            sleep = 1.0/args.bno_rate - (time.monotonic() - t0)
            if sleep > 0:
                time.sleep(sleep)

    except KeyboardInterrupt:
        pass
    finally:
        predict_thread.stop()
        predict_thread.join(timeout=2.0)
        if depth_thread:
            depth_thread.stop()
            depth_thread.join(timeout=2.0)
        log_f.close()
        dur = time.monotonic() - t0_global
        print(f"\n\n[DONE] {n} samples in {dur:.1f}s ({n/dur:.1f}Hz)  skipped={skipped}")
        if not args.no_bias_save:
            save_bias(ekf.get_bias_rad())

    if args.plot:
        out = args.plot_out or args.log.replace(".csv", ".png")
        plotter.make_plot(args.log, out)


if __name__ == "__main__":
    main()