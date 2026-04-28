import errno
import json
import socket
import struct
import threading
import serial  # pyserial
import time

from .utils import read_expected_keys, validate_serial_packet

# Configuration
LAPTOP_IP = '172.26.40.208'  # change to your laptop's IP on the same network
LAPTOP_PORT = 5005

# Serial settings
SERIAL_DEVICE = '/dev/ttyTHS0'  # or whichever UART you’re using
BAUD_RATE = 115200  # you can choose appropriate baud

# Must match controller_server.py: network byte order, 6 x float32 + uint64 length prefix
LENGTH_STRUCT = struct.Struct("!Q")
VECTOR_STRUCT = struct.Struct("!6f")
VEC_SIZE = VECTOR_STRUCT.size
LENGTH_SIZE = LENGTH_STRUCT.size
EXPECTED_SENSOR_KEYS = read_expected_keys()  # set of expected keys in telemetry JSON packets

class JetsonBridge:
    """
    Connects to laptop server, forwards control vectors to serial, and forwards telemetry from serial to laptop.
    """
    def __init__(self, logger):
        self.logger = logger

    def recv_exact(self, sock: socket.socket, n: int, stop_event: threading.Event) -> bytes:
        buf = b""
        while len(buf) < n and not stop_event.is_set():
            try:
                chunk = sock.recv(n - len(buf))
            except OSError as e:
                # socket closed during shutdown
                if e.errno == errno.EBADF:
                    raise ConnectionError("Socket closed")
                raise
            if not chunk:
                raise ConnectionError("Socket closed by peer")
            buf += chunk
        if stop_event.is_set():
            raise ConnectionError("Stopping")
        return buf


    def serial_to_laptop(self, sock: socket.socket, ser, ser_lock, stop_event: threading.Event):
        """Read sensor JSON from Arduino, forward to laptop"""
        while not stop_event.is_set():
            try:
                with ser_lock:
                    if not ser.in_waiting:
                        continue

                    raw = ser.readline().decode('utf-8', errors='ignore').strip()
                    self.send_packet(sock, raw)
            except (BrokenPipeError, OSError):
                break

    def send_packet(self, sock: socket.socket, raw: bytes):
        if not raw:
            return
        if not validate_serial_packet(raw, EXPECTED_SENSOR_KEYS):
            return
        sock.sendall((raw + '\n').encode('utf-8'))

    def laptop_to_serial(self, sock: socket.socket, ser, ser_lock, stop_event: threading.Event):
        """Receive control vectors from laptop, forward to Arduino"""
        self.logger.info(f"Expecting {VEC_SIZE} bytes per vector (+ {LENGTH_SIZE} byte header)")
        try:
            while not stop_event.is_set():
                header = self.recv_exact(sock, LENGTH_SIZE, stop_event)
                payload_len = LENGTH_STRUCT.unpack(header)[0]
                buf = self.recv_exact(sock, payload_len, stop_event)
                vec = VECTOR_STRUCT.unpack(buf)
                self.logger.info(f"Received vector: {vec}")

                # Convert vector to some serial format, e.g., as comma-separated string
                msg = ','.join(f"{v:.6f}" for v in vec) + '\n'
                with ser_lock:
                    ser.write(msg.encode('utf-8'))
                self.logger.info(f"Sent over serial: {msg.strip()}")

                # Optional: read response from microcontroller
                time.sleep(0.01)  # wait a bit
                with ser_lock:
                    if ser.in_waiting:
                        resp = ser.readline().decode('utf-8', errors='ignore').strip()
                        self.logger.info(f"Response from MCU: {resp}")

        except (ConnectionError, KeyboardInterrupt) as e:
            if not stop_event.is_set():
                self.logger.info(f"Connection ended: {e}")
        finally:
            ser.close()
            self.logger.info("Serial closed")

    def laptop_to_print(self, sock: socket.socket, stop_event: threading.Event):
        """For testing without serial: just print received vectors"""
        self.logger.info(f"Expecting {VEC_SIZE} bytes per vector (+ {LENGTH_SIZE} byte header)")
        try:
            while not stop_event.is_set():
                header = self.recv_exact(sock, LENGTH_SIZE, stop_event)
                payload_len = LENGTH_STRUCT.unpack(header)[0]
                buf = self.recv_exact(sock, payload_len, stop_event)
                vec = VECTOR_STRUCT.unpack(buf)
                self.logger.info(f"Received vector from laptop: {vec}")

        except (ConnectionError, KeyboardInterrupt) as e:
            if not stop_event.is_set():
                self.logger.info(f"Connection ended: {e}")

    def fake_serial_to_laptop(self, sock: socket.socket, stop_event: threading.Event):
        """For testing without serial: send fake telemetry to laptop"""
        try:
            while not stop_event.is_set():
                raw = {
                    "depth_m": None,
                    "pressure_mbar": None,
                    "ts": time.time(),
                    "temp1_c": None,
                    "temp2_c": None,
                    "temp3_c": None,
                    "icm_ax_g": None, "icm_ay_g": None, "icm_az_g": None,
                    "icm_gx_dps": None, "icm_gy_dps": None, "icm_gz_dps": None,
                    "bno_qw": None, "bno_qx": None, "bno_qy": None, "bno_qz": None,
                    "bno_ax_ms2": None, "bno_ay_ms2": None, "bno_az_ms2": None
                }
                if isinstance(raw, dict):
                    raw = json.dumps(raw)
                self.send_packet(sock, raw)
                time.sleep(1.0)
        except (BrokenPipeError, KeyboardInterrupt):
            if not stop_event.is_set():
                self.logger.info("Connection ended")

    def init_serial(self):
        try:
            self.logger.info(f"Opening serial port {SERIAL_DEVICE} at {BAUD_RATE} baud...")
            ser = serial.Serial(SERIAL_DEVICE, BAUD_RATE, timeout=1)
            self.logger.info(f"Opened serial {SERIAL_DEVICE} at {BAUD_RATE} baud")
            ser_lock = threading.Lock()  # to synchronize access to serial port
            return ser, ser_lock, True
        except Exception as e:
            self.logger.error(f"Failed to open serial port: {e}")
            return None, None, False

    def run(self, stop_event):
        self.logger.info(f"Connecting to laptop at {LAPTOP_IP}:{LAPTOP_PORT}...")
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.logger.info("Waiting for laptop to connect...")
            s.connect((LAPTOP_IP, LAPTOP_PORT))
            self.logger.info("Connected to laptop")
        except OSError as e:
            self.logger.error(f"Failed to connect to laptop: {e}")
            return
        
        ser, ser_lock, serial_enabled = self.init_serial()
        if not serial_enabled:
            t1 = threading.Thread(target=self.laptop_to_print, args=(s, stop_event), daemon=False)
            t2 = threading.Thread(target=self.fake_serial_to_laptop, args=(s, stop_event), daemon=False)
        else:
            t1 = threading.Thread(target=self.serial_to_laptop, args=(s, ser, ser_lock, stop_event), daemon=False)
            t2 = threading.Thread(target=self.laptop_to_serial, args=(s, ser, ser_lock, stop_event), daemon=False)
        
        t1.start()
        t2.start()
    
        try:
            t1.join()
            t2.join()
        except KeyboardInterrupt:
            self.logger.info("Shutting down bridge (Ctrl+C).")
            stop_event.set()
            try:
                s.shutdown(socket.SHUT_RDWR)  # unblock recv/send
            except OSError:
                pass
            s.close()
            t1.join(timeout=2.0)
            t2.join(timeout=2.0)
        finally:
            stop_event.set()
            try:
                s.close()
            except OSError:
                pass