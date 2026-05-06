import errno
import json
from pathlib import Path
import socket
import struct
import threading
import serial  # pyserial
import time

from .utils import read_expected_keys, validate_serial_packet
# Must match controller_server.py: network byte order, 8 x float32 + uint64 length prefix
LENGTH_STRUCT = struct.Struct("!Q")
VECTOR_STRUCT = struct.Struct("!8f")
VEC_SIZE = VECTOR_STRUCT.size
LENGTH_SIZE = LENGTH_STRUCT.size
EXPECTED_SENSOR_KEYS = read_expected_keys()  # set of expected keys in telemetry JSON packets
LED_PATH = "/sys/class/leds/ACT"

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
        self.last_toggle = 0
        self.last_cpu_check = 0
        self.cpu_temp = -1
    
    def get_cpu_temp(self):
        with open("/sys/class/thermal/thermal_zone0/temp", "r") as f:
            return int(f.read().strip()) / 1000.0
            
    def set_led(self, on):
        try:
            with open(f"{LED_PATH}/brightness","w") as f:
                f.write("1" if on else "0")
        except Exception as e:
            self.logger.debug(f"LED write failed: {e}")
    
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
            time.sleep(1.0)
            now = time.time()
            if now - self.last_cpu_check> 10.0:
                self.cpu_temp = self.get_cpu_temp()
                self.logger.info(f"CPU temp: {self.cpu_temp}")
                self.last_cpu_check = now
            
            
        
    def recv_exact(self, sock: socket.socket, n: int, stop_event: threading.Event) -> bytes:
        buf = b""
        while len(buf) < n and not stop_event.is_set():
            try:
                chunk = sock.recv(n - len(buf))
            except socket.timeout:
                continue  # allow loop to check stop_event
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
                    waiting = ser.in_waiting
                
                if not waiting:
                    time.sleep(0.005) # avoid busy wait if no data
                    continue
                
                with ser_lock:
                    raw = ser.readline().decode('utf-8', errors='ignore').strip()
                    self.send_packet(sock, raw)
                    self.logger.info(f"SERIAL RX from arduino: {raw}")
            except (BrokenPipeError, OSError):
                break

    def send_packet(self, sock: socket.socket, raw: bytes):
        if not raw:
            return
        if not validate_serial_packet(raw, EXPECTED_SENSOR_KEYS):
            return
        self.logger.info(f"SERIAL RX from pi: {raw}")
        sock.sendall((raw + '\n').encode('utf-8'))

    def laptop_to_serial(self, sock: socket.socket, ser, ser_lock, stop_event: threading.Event):
        """Receive control vectors from laptop, forward to Arduino"""
        self.logger.info(f"Expecting {VEC_SIZE} bytes per vector (+ {LENGTH_SIZE} byte header)")
        try:
            while not stop_event.is_set():
                header = self.recv_exact(sock, LENGTH_SIZE, stop_event)
                payload_len = LENGTH_STRUCT.unpack(header)[0]
                if payload_len != VEC_SIZE:
                    raise ConnectionError(f"Invalid payload size: {payload_len}")
                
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
                    "bno_ax_ms2": None, "bno_ay_ms2": None, "bno_az_ms2": None,
                    "cpu_temp": self.cpu_temp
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
            self.logger.info(f"Opening serial port {self.serial_device} at {self.baud_rate} baud...")
            ser = serial.Serial(self.serial_device, self.baud_rate, timeout=1)
            self.logger.info(f"Opened serial {self.serial_device} at {self.baud_rate} baud")
            ser_lock = threading.Lock()  # to synchronize access to serial port
            return ser, ser_lock, True
        except Exception as e:
            self.logger.error(f"Failed to open serial port: {e}")
            return None, None, False

    def connect_to_server(self):
        self.logger.info(f"Connecting to laptop at {self.host}:{self.port}...")
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(5.0)  # timeout for connect, avoid infinite hang
        s.connect((self.host, self.port))
        s.settimeout(1.0)  # to allow periodic checks for stop_event
        self.logger.info("Connected to laptop")
        return s
    
    def run(self, stop_event):
        self.init_led_control()
        threading.Thread(target=self.led_loop, args=(stop_event,), daemon=True).start()
        threading.Thread(target=self.cpu_temp_loop, args=(stop_event,), daemon=True).start()
        
        delay = self.reconnect_delay
        while not stop_event.is_set():
            self.logger.info(f"Connecting to laptop at {self.host}:{self.port}...")
            try:
                s = self.connect_to_server()
                delay = self.reconnect_delay
            except OSError as e:
                self.logger.warning(f"Connection failed: {e}, retrying in {delay:.1f}s")
                time.sleep(delay)
                delay = min(delay * 2, 60)
                continue

            ser, ser_lock, serial_enabled = self.init_serial()

            if not serial_enabled:
                self.logger.info("Serial not available, running in fake mode (laptop vectors will be printed, and fake telemetry sent to laptop)")
                t1 = threading.Thread(target=self.laptop_to_print, args=(s, stop_event), daemon=True)
                t2 = threading.Thread(target=self.fake_serial_to_laptop, args=(s, stop_event), daemon=True)
            else:
                t1 = threading.Thread(target=self.serial_to_laptop, args=(s, ser, ser_lock, stop_event), daemon=True)
                t2 = threading.Thread(target=self.laptop_to_serial, args=(s, ser, ser_lock, stop_event), daemon=True)
            
            t1.start()
            t2.start()
        
            # ---- Wait for threads to exit (disconnect or error) ----
            try:
                while t1.is_alive() and t2.is_alive() and not stop_event.is_set():
                    time.sleep(0.1)

            except KeyboardInterrupt:
                self.logger.info("Shutdown requested (Ctrl+C)")
                stop_event.set()

            try:
                s.shutdown(socket.SHUT_RDWR)  # unblock recv/send
            except OSError:
                pass
            
            try:
                s.close()
            except OSError:
                pass

            if serial_enabled:
                try:
                    ser.close()
                except Exception:
                    pass

            # Allow threads to exit cleanly
            t1.join(timeout=1.0)
            t2.join(timeout=1.0)

        self.logger.info("Bridge stopped.")
