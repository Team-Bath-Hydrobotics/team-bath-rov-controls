"""
Controller -> 6x1 velocity vector -> Ethernet (TCP server)

This version maps controls in a way that matches typical ROV pilot feedback:

- Joystick 1 (left stick):  left/right + forward/back   -> linear X/Y
- Joystick 2 (right stick): pitch + yaw                 -> angular pitch/yaw
- Separate control:          up/down                     -> linear Z
- Separate control:          roll                        -> angular roll

Vector order is kept as:
    [X, Y, Z, RX, RY, RZ]
where:
    X, Y, Z   = linear velocities (body frame) in [-1, 1]
    RX, RY, RZ = angular velocities (roll, pitch, yaw) in [-1, 1]

Packet format (per message):
    [uint64 length][6 x float32 values]
"""

import socket
import struct
import sys
import pygame
from pathlib import Path
import time
import json
import traceback
import threading
import struct
# Support both package execution (`python -m communication.laptop_server`) and
# direct execution from the repository root (`python communication/laptop_server.py`).
if __package__:
    from .controller_processor import ControllerProcessor
    from .utils import read_expected_keys, validate_serial_packet
else:
    from controller_processor import ControllerProcessor
    from utils import read_expected_keys, validate_serial_packet
# --------------------- configuration ---------------------
communication_path = Path(__file__).resolve().parent / "communication.json"
with communication_path.open("r") as f:
    communication_config = json.load(f)

UPDATE_RATE_HZ = 50.0        # how often to send commands this is not hz its the value to divide by
TELEMETRY_PRINT_INTERVAL_S = 0.05
# Network packing: 8 float32 values
VECTOR_STRUCT = struct.Struct("!8f")   # network byte order, 8 floats
LENGTH_STRUCT = struct.Struct("!Q")    # uint64 length prefix

EXPECTED_SENSOR_KEYS = read_expected_keys()  # set of expected keys in telemetry JSON packets
# ---------------------------------------------------------
last_print = 0.0

def start_server(host: str, port: int) -> socket.socket:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # quick restart after closing
    try:
        print(f"attempting to bind to {host}, {port}")

        srv.bind((host, port))
    except OSError as exc:
        if exc.errno == 49:
            print(
                f"Cannot bind to {host}:{port}. Use 0.0.0.0, localhost, or an IP assigned to this machine.",
                file=sys.stderr,
            )
        raise
    srv.listen(1)
    print(f"Controller server listening on {host}:{port}")
    return srv

def send_vector(conn, vector):
    try:
        payload = VECTOR_STRUCT.pack(*vector)
        header = LENGTH_STRUCT.pack(len(payload))
        conn.sendall(header + payload)
    except BrokenPipeError:
        print("SEND FAILED: BrokenPipe (client gone)")
        raise
    except Exception as e:
        print(f"SEND FAILED: {repr(e)}")
        raise

def receive_telemetry(conn: socket.socket, stop_event: threading.Event):
    """Receive JSON sensor data from Jetson and print it"""
    global last_print
    buffer = ""
    conn.settimeout(1.0)  # allow stop_event to be checked
    
    while not stop_event.is_set():
        try:
            chunk = conn.recv(4096).decode('utf-8', errors='ignore')  # larger recv
            if not chunk:
                print("RECEIVE: connection closed by peer")
                stop_event.set()
                break
            buffer += chunk

            while '\n' in buffer:
                line, buffer = buffer.split('\n', 1)
                line = line.strip()
                if not line:
                    continue
                now = time.perf_counter()
                #if now - last_print >= TELEMETRY_PRINT_INTERVAL_S:
                validate_telemetry(line)
                    #last_print = now

        except socket.timeout:
            continue  # check stop_event and loop
        except Exception as exc:
            print("RECEIVE ERROR:", repr(exc))
            stop_event.set()
            break

def validate_telemetry(line: str):
    try:
        data = json.loads(line)
        is_valid = validate_serial_packet(line, EXPECTED_SENSOR_KEYS)
        if is_valid:
            print_telemetry(data)
            pass
        else:
            print(f"[INVALID] {data}")
    except json.JSONDecodeError as exc:
        print(f"[JSON DECODE ERROR] {repr(exc)}, line: {line[:100]}")

def print_telemetry(data: dict):
    print_strings = []
    for key in EXPECTED_SENSOR_KEYS:
        string = f"{key}: {data.get(key, '?')}"
        print_strings.append(string)
    print(",".join(print_strings))

def send_control(
    conn: socket.socket,
    controller_processor: ControllerProcessor,
    stop_event: threading.Event,
    is_debug: bool = False,
):
    DEBUG_PRINT_HZ = 1
    _dbg_counter = 0

    interval = 1.0 / UPDATE_RATE_HZ
    next_send = time.perf_counter()

    while not stop_event.is_set():
        now = time.perf_counter()
        if now < next_send:
            time.sleep(next_send - now)
        next_send += interval
        vector = controller_processor.read_full_command()

        if is_debug:
            _dbg_counter += 1
            if _dbg_counter >= (UPDATE_RATE_HZ // DEBUG_PRINT_HZ):
                _dbg_counter = 0
                controller_processor.debug_joystick_details(vector)

        try:
            send_vector(conn, vector)
        except (BrokenPipeError, ConnectionResetError) as exc:
            print("=== CLIENT DISCONNECTED ===")
            print(f"Exception: {repr(exc)}")
            traceback.print_exc()
            stop_event.set()
            break

def enable_keepalive(sock: socket.socket):
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)

    if sys.platform == "linux":
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 10)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 3)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 3)

    elif sys.platform == "darwin":
        # macOS (limited control)
        # only basic keepalive is reliably supported
        TCP_KEEPALIVE = 0x10  # seconds idle before sending probes
        sock.setsockopt(socket.IPPROTO_TCP, TCP_KEEPALIVE, 10)

def run_server():
    # IMPORTANT: pygame init / event pump must stay on main thread on macOS
    controller_processor = ControllerProcessor()
    stop_event = threading.Event()

    host = communication_config["network"]["host"]
    port = communication_config["network"]["port"]
    is_debug = communication_config["debug"]
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((host, port))
            s.listen(1)
            print(f"Server listening on {host}:{port}...")

            while True:
                stop_event = threading.Event()

                print("Waiting for client...")
                conn, addr = s.accept()

                print(f"Client connected from {addr}")

                enable_keepalive(conn)

                with conn:
                    t_rx = threading.Thread(
                        target=receive_telemetry,
                        args=(conn, stop_event),
                        daemon=False,
                    )
                    t_rx.start()
                    
                    try:
                        # Run control loop on main thread
                        send_control(conn, controller_processor, stop_event, is_debug=is_debug)
                    except Exception as exc:
                        print(f"Exception: {repr(exc)}")
                        traceback.print_exc()
                    finally:
                        try:
                            conn.shutdown(socket.SHUT_RDWR)
                        except OSError:
                            pass
                        t_rx.join(timeout=2.0)

    except KeyboardInterrupt:
        print("Shutting down (Ctrl+C).")
        stop_event.set()
    finally:
        pygame.quit()

if __name__ == "__main__":
    run_server()
