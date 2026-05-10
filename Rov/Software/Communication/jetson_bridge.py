import errno
import json
from pathlib import Path
import socket
import struct
import threading
import serial  # pyserial
import time
import struct

from .utils import read_expected_keys, validate_serial_packet

LENGTH_STRUCT = struct.Struct("!Q")
VECTOR_STRUCT = struct.Struct("!8f")
VEC_SIZE = VECTOR_STRUCT.size
LENGTH_SIZE = LENGTH_STRUCT.size
EXPECTED_SENSOR_KEYS = read_expected_keys()
LED_PATH = "/sys/class/leds/ACT"
# Protocol constants
MAGIC = b'\xAB\xCD'
TYPE_ACK = 0x01
HEADER_SIZE = 5   # 2 magic + 1 type + 2 length
CRC_SIZE = 2
ACK_NUM_FLOATS = 16
ACK_PAYLOAD_SIZE = ACK_NUM_FLOATS * 4  # 64 bytes

ACK_STRUCT = struct.Struct('<16f')  # little-endian floats from Arduino

def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = (crc << 1) ^ 0x1021 if crc & 0x8000 else crc << 1
        crc &= 0xFFFF
    return crc

def parse_ack(payload: bytes) -> dict:
    floats = ACK_STRUCT.unpack(payload)
    return {
        "control":   list(floats[0:8]),
        "thrusters": list(floats[8:14]),
        "grippers":  list(floats[14:16]),
    }

class JetsonBridge:
    """
    Connects to laptop server, forwards control vectors to serial, and forwards telemetry from serial to laptop.
    """
    def __init__(self, logger):
        self.logger = logger
        communication_path = Path(__file__).resolve().parent / "communication.json"
        with communication_path.open("r") as f:
            communication_config = json.load(f)
        self.host = communication_config["network"]["host"]
        self.port = communication_config["network"]["port"]
        self.serial_device = communication_config["serial"]["device"]
        self.baud_rate = communication_config["serial"]["baud_rate"]
        self.reconnect_delay = communication_config["network"].get("client_reconnect_delay", 5)
        self.state = False
        self.last_cpu_check = 0
        self.cpu_temp = -1
        self.use_serial = False
        self._serial_lock = threading.Lock()
        self._sock_lock = threading.Lock()
        self._serial = None
        self._sock = None
        self.last_serial_state = None
        self.last_socket_state = None
        self.session_dead = threading.Event()
        self.serial_rx_bytes = 0
        self.serial_last_rx_time = time.time()
        self.serial_frame_count = 0
        self.serial_crc_failures = 0
        self.serial_resync_count = 0
        self.serial_empty_reads = 0
        self.serial_last_magic_offset = -1
        
    def _serial_diag(self, msg):
        self.logger.warning(f"[SERIAL-DIAG] {msg} "
                            f"bytes={self.serial_rx_bytes} "
                            f"frames={self.serial_frame_count} "
                            f"crc_fail={self.serial_crc_failures} "
                            f"resync={self.serial_resync_count}")
                        
    def _check_serial_alive(self, ser):
        try:
            if ser is None:
                return False

            if not ser.is_open:
                return False

            # Force actual ioctl against kernel driver
            ser.in_waiting

            return True

        except (OSError, serial.SerialException):
            return False
            
    def _invalidate_serial(self):
        with self._serial_lock:
            old = self._serial
            self._serial = None

        if old:
            try:
                old.close()
            except Exception:
                pass
        
    def _check_socket_alive(self, sock):
        """Returns True if socket appears usable."""
        try:
            if sock is None:
                return False
            sock.send(b"")  # zero-byte test write; will raise if socket is closed
            return True
        except OSError as e:
            if e.errno in (errno.EPIPE, errno.ENOTCONN, errno.EBADF):
                return False
            raise

    def get_cpu_temp(self):
        try:
            with open("/sys/class/thermal/thermal_zone0/temp", "r") as f:
                return int(f.read().strip()) / 1000.0
        except Exception:
            return -1

    def set_led(self, on):
        try:
            with open(f"{LED_PATH}/brightness", "w") as f:
                f.write("1" if on else "0")
        except Exception as e:
            self.logger.warning(f"LED write failed: {e}")
            pass

    def init_led_control(self):
        try:
            with open("/sys/class/leds/ACT/trigger", "w") as f:
                f.write("none")
        except Exception as e:
            self.logger.warning(f"LED control failed: {e}")

    def led_loop(self, stop_event):
        while not stop_event.is_set():
            self.state = not self.state
            self.set_led(self.state)
            time.sleep(5.0)

    def cpu_temp_loop(self, stop_event):
        while not stop_event.is_set():
            time.sleep(10.0)
            self.cpu_temp = self.get_cpu_temp()
            self.logger.info(f"CPU temp: {self.cpu_temp}")

    def recv_exact(self, sock: socket.socket, n: int, stop_event: threading.Event) -> bytes:
        buf = b""
        while len(buf) < n and not stop_event.is_set():
            try:
                chunk = sock.recv(n - len(buf))
            except socket.timeout:
                continue
            except OSError as e:
                if e.errno == errno.EBADF:
                    raise ConnectionError("Socket closed")
                raise
            if not chunk:
                raise ConnectionError("Socket closed by peer")
            buf += chunk
        if stop_event.is_set():
            raise ConnectionError("Stopping")
        return buf

    def serial_to_laptop(self, stop_event):
        rx_buf = bytearray()
        last_log_time = time.time()

        while not stop_event.is_set():
            try:
                ser = self.ensure_serial()
                if not ser:
                    time.sleep(1)
                    continue

                sock = self.ensure_socket()
                if not sock:
                    time.sleep(1)
                    continue

                chunk = ser.read(ser.in_waiting or 1)
                if chunk:
                    rx_buf.extend(chunk)
                    self.serial_rx_bytes += len(chunk)
                    self.serial_last_rx_time = time.time()
                else:
                    self.serial_empty_reads += 1
                    time.sleep(0.001)

                    # periodic visibility
                    if self.serial_empty_reads % 500 == 0:
                        self._serial_diag("empty_reads spike")
                    continue

                # ---- FRAME PARSING ----
                while True:
                    idx = rx_buf.find(MAGIC)

                    if idx == -1:
                        if len(rx_buf) > 2:
                            self.serial_resync_count += 1
                            self._serial_diag("no MAGIC, discarding tail")
                        rx_buf = rx_buf[-1:]
                        break

                    if idx > 0:
                        self.serial_resync_count += 1
                        self.serial_last_magic_offset = idx
                        self._serial_diag(f"desync detected, skipped {idx} bytes")
                        rx_buf = rx_buf[idx:]

                    if len(rx_buf) < HEADER_SIZE:
                        break

                    pkt_type = rx_buf[2]
                    payload_len = (rx_buf[3] << 8) | rx_buf[4]

                    if payload_len > 512:
                        self.serial_crc_failures += 1
                        self._serial_diag(f"invalid length={payload_len}")
                        rx_buf = rx_buf[2:]
                        continue

                    total_frame = HEADER_SIZE + payload_len + CRC_SIZE

                    if len(rx_buf) < total_frame:
                        break

                    payload = bytes(rx_buf[HEADER_SIZE:HEADER_SIZE + payload_len])

                    crc_received = (rx_buf[HEADER_SIZE + payload_len] << 8) | \
                                   rx_buf[HEADER_SIZE + payload_len + 1]

                    crc_computed = crc16(payload)

                    if crc_received != crc_computed:
                        self.serial_crc_failures += 1
                        self._serial_diag(f"CRC FAIL recv={crc_received:#06x} calc={crc_computed:#06x}")
                        rx_buf = rx_buf[2:]
                        continue

                    # ---- VALID FRAME ----
                    self.serial_frame_count += 1
                    rx_buf = rx_buf[total_frame:]

                    if pkt_type == TYPE_ACK and payload_len == ACK_PAYLOAD_SIZE:
                        obj = parse_ack(payload)
                        self.send_packet(sock, obj)
                        self.logger.info(f"{obj}")
                    else:
                        self._serial_diag(f"unknown pkt type={pkt_type:#04x} len={payload_len}")

                # ---- STALL DETECTION ----
                if time.time() - self.serial_last_rx_time > 2.0:
                    self._serial_diag("STALL (>2s no RX)")
                    self.serial_last_rx_time = time.time()

            except serial.SerialException as e:
                self._serial_diag(f"Serial exception: {e}")
                self._close_serial()
                rx_buf.clear()
                time.sleep(1.0)

            except OSError as e:
                self._serial_diag(f"OS error: {e}")
                self._close_serial()
                rx_buf.clear()
                time.sleep(1.0)

            except ConnectionError as e:
                self.logger.warning(f"Socket lost: {e}")
                self._close_socket()
                time.sleep(0.5)

            except Exception as e:
                self.logger.error(f"FATAL serial_to_laptop crash: {e}", exc_info=True)
                self.session_dead.set()
                return

    def send_packet(self, sock: socket.socket, obj:dict):
        try:
            if not obj:
                return
            sock.sendall((json.dumps(obj) + '\n').encode('utf-8'))
        except (BrokenPipeError, ConnectionResetError, OSError) as e:
            raise ConnectionError(f"socket failed: {e}")
        except Exception as e:
            raise ConnectionError(f"socket failed: {e}")

    def laptop_to_serial(self, stop_event):
        while not stop_event.is_set():
            try:
                sock = self.ensure_socket()
                if not sock:
                    time.sleep(1)
                    continue

                # Block waiting for next vector from laptop
                header = self.recv_exact(sock, LENGTH_SIZE, stop_event)
                payload_len = LENGTH_STRUCT.unpack(header)[0]
                buf = self.recv_exact(sock, payload_len, stop_event)
                vec = VECTOR_STRUCT.unpack(buf)

                ser = self.ensure_serial()
                if not ser:
                    self.logger.debug("Serial unavailable, dropping vector")
                    continue

                msg = ','.join(f"{v:.3f}" for v in vec) + '\n'
                self.logger.info(msg.strip())
                ser.write(msg.encode('utf-8'))

            except serial.SerialException as e:
                self.logger.warning(f"Serial issue (recoverable): {e}")
                self._invalidate_serial()
                time.sleep(1.0)

            except OSError as e:
                err = getattr(e, "errno", None)

                if err in (errno.EBADF, errno.EIO):
                    self.logger.warning(f"Serial OS error (recoverable): {e}")
                    self._invalidate_serial()
                    time.sleep(1.0)
                else:
                    self.logger.warning(f"Socket OS error: {e}")
                    self._close_socket()
                    time.sleep(0.5)

            except ConnectionError as e:
                self.logger.warning(f"Socket lost: {e}")
                self._close_socket()
                time.sleep(0.5)

            except Exception as e:
                self.logger.warning(f"Unhandled exception in laptop_to_serial: {e}")
                self.session_dead.set()
                return

    def laptop_to_print(self, stop_event: threading.Event):
        """For testing without serial: just print received vectors."""
        self.logger.info(f"Expecting {VEC_SIZE} bytes per vector (+ {LENGTH_SIZE} byte header)")
        try:
            while not stop_event.is_set():
                sock = self.ensure_socket()
                if sock is None:
                    time.sleep(1.0)
                    continue
                header = self.recv_exact(sock, LENGTH_SIZE, stop_event)
                payload_len = LENGTH_STRUCT.unpack(header)[0]
                buf = self.recv_exact(sock, payload_len, stop_event)
                VECTOR_STRUCT.unpack(buf)
        except (ConnectionError, KeyboardInterrupt) as e:
            if not stop_event.is_set():
                self.logger.info(f"Connection ended: {e}")

    def fake_serial_to_laptop(self, stop_event: threading.Event):
        """For testing without serial: send fake telemetry to laptop."""
        try:
            while not stop_event.is_set():
                sock = self.ensure_socket()
                if sock is None:
                    time.sleep(1.0)
                    continue
                raw = {
                    "depth_m": 0.0,
                    "pressure_mbar": 1013.25,
                    "ts": time.time(),
                    "temp1_c": 0.0,
                    "temp2_c": 0.0,
                    "temp3_c": 0.0,
                    "icm_ax_g": 0.0, "icm_ay_g": 0.0, "icm_az_g": 0.0,
                    "icm_gx_dps": 0.0, "icm_gy_dps": 0.0, "icm_gz_dps": 0.0,
                    "bno_qw": 1.0, "bno_qx": 0.0, "bno_qy": 0.0, "bno_qz": 0.0,
                    "bno_ax_ms2": 0.0, "bno_ay_ms2": 0.0, "bno_az_ms2": 0.0,
                    "cpu_temp": self.cpu_temp,
                }
                self.send_packet(sock, raw)
                time.sleep(1.0)
        except (BrokenPipeError, KeyboardInterrupt):
            if not stop_event.is_set():
                self.logger.info("Connection ended")

    def init_serial(self):
        try:
            self.logger.info(f"Opening serial port {self.serial_device} at {self.baud_rate} baud...")
            ser = serial.Serial(self.serial_device, self.baud_rate, timeout=1)
            self.logger.info(f"Opened serial {self.serial_device} at {self.baud_rate} baud")
            return ser
        except Exception as e:
            self.logger.error(f"Failed to open serial port: {e}")
            return None

    def _close_serial(self):
        """Safely close and clear the shared serial handle."""
        with self._serial_lock:
            if self._serial:
                try:
                    self._serial.close()
                except Exception:
                    pass
                self._serial = None
    
    def _close_socket(self):
        """Safely close and clear the shared socket handle."""
        with self._sock_lock:
            if self._sock:
                try:
                    self._sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    self._sock.close()
                except OSError as e:
                    self.logger.warning(f"Error closing socket: {e}")
                self._sock = None

    def ensure_serial(self):
        with self._serial_lock:
            if self._serial is not None:
                if self._check_serial_alive(self._serial):
                    return self._serial
                # Device gone — close and fall through to reconnect.
                try:
                    self._serial.close()
                except Exception:
                    pass
                self._serial = None

        # Outside the lock: attempt to open the port.
        self.logger.warning(f"Attempting reconnect to {self.serial_device}")
        try:
            ser = serial.Serial(self.serial_device, self.baud_rate, timeout=1)
            time.sleep(0.1) # let port settle after enumeration
            ser.reset_input_buffer()
            ser.reset_output_buffer()
            with self._serial_lock:
                self._serial = ser
            self._log_serial_state(True)
            return ser
        except Exception as e:
            self.logger.warning(f"Serial reconnect failed: {e}")
            self._log_serial_state(False)
            return None

    def ensure_socket(self):
        with self._sock_lock:
            if self._sock and self._check_socket_alive(self._sock):
                return self._sock

            try:
                if self._sock:
                    self._sock.close()
            except Exception:
                pass

            self._sock = None

        try:
            return self.connect_to_server()
        except Exception:
            self._log_socket_state(False)
            self.logger.warning("Socket reconnect failed")
            return None
        
    def connect_to_server(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(5.0)
        s.connect((self.host, self.port))
        s.settimeout(1.0)
        self.logger.info("Connected to laptop")
        with self._sock_lock:
            self._sock = s
        self._log_socket_state(True)
        return s

    def shutdown(self):
        self.session_dead.clear()
        try:
            self._close_socket()
        except OSError as e:
            self.logger.warning(f"Error closing socket: {e}")
        try:
            self._invalidate_serial()
        except OSError as e:
            self.logger.warning(f"Error closing serial: {e}")

    def event_loop(self, t1, t2, stop_event):
        try:
            while not stop_event.is_set() and not self.session_dead.is_set() and t1.is_alive() and t2.is_alive():
                time.sleep(0.1)
        except KeyboardInterrupt:
            self.logger.info("Shutdown requested (Ctrl+C)")
            stop_event.set()

    def _log_serial_state(self, alive, extra=None):
        if self.last_serial_state is alive:
            return
        if alive:
            self.logger.info("Serial device RECOVERED")
        else:
            msg = "Serial device LOST"
            if extra:
                msg += f" ({extra})"
            self.logger.warning(msg)
        with self._serial_lock:
            self.last_serial_state = alive
    
    def _log_socket_state(self, alive, extra=None):
        if self.last_socket_state is alive:
            return
        if alive:
            self.logger.info("Socket connection RECOVERED")
        else:
            msg = "Socket connection LOST"
            if extra:
                msg += f" ({extra})"
            self.logger.warning(msg)
        self.last_socket_state = alive

    def run(self, stop_event: threading.Event, fake_serial=False):
        self.init_led_control()
        threading.Thread(target=self.led_loop, args=(stop_event,), daemon=True).start()
        threading.Thread(target=self.cpu_temp_loop, args=(stop_event,), daemon=True).start()
        self.session_dead = threading.Event()

        delay = self.reconnect_delay
        self.use_serial = not fake_serial

        if self.use_serial:
            self.logger.info("Serial mode: REAL (hardware expected)")
        else:
            self.logger.info("Serial mode: FAKE (no hardware, simulation only)")

        while not stop_event.is_set():
            try:
                self.logger.info(f"Connecting to laptop at {self.host}:{self.port}...")
                s = self.connect_to_server()
                delay = self.reconnect_delay
            except OSError as e:
                self.logger.warning(f"Connection failed: {e}, retrying in {delay:.1f}s")
                time.sleep(delay)
                delay = min(delay * 2, 20.0)
                continue

            ser = None
            if self.use_serial:
                ser = self.init_serial()
                with self._serial_lock:
                    self._serial = ser

                if ser is None:
                    self.logger.warning("Serial not available at startup — will retry in background")

            if self.use_serial:
                t1 = threading.Thread(target=self.serial_to_laptop, args=(stop_event,), daemon=True)
                t2 = threading.Thread(target=self.laptop_to_serial, args=(stop_event,), daemon=True)
            else:
                t1 = threading.Thread(target=self.laptop_to_print, args=(stop_event,), daemon=True)
                t2 = threading.Thread(target=self.fake_serial_to_laptop, args=(stop_event,), daemon=True)

            t1.start()
            t2.start()

            self.event_loop(t1, t2, stop_event)

            self.shutdown()
            t1.join(timeout=1.0)
            t2.join(timeout=1.0)

        self.logger.info("Bridge stopped.")
