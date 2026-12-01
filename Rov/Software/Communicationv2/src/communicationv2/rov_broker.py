import json
import pickle
import socket
import struct
import threading
import time
from pathlib import Path
from typing import Type

from .handler_base_classes.input_handler import InputHandler
from .handler_base_classes.sensor_handler import SensorHandler
from .handler_base_classes.video_handler import VideoHandler

# Control input from laptop_server.py: X, Y, LT, RT, RX, RY, RZ, gripper, wrist
LENGTH_STRUCT = struct.Struct("!Q")
VECTOR_STRUCT = struct.Struct("!9f")
# Telemetry to the telemetry processor: 8-byte length + pickled ROVData, which is
# what its TelemetryReceiver reads (the packet simulator sends the same)
TELEMETRY_LENGTH_STRUCT = struct.Struct("Q")
TELEMETRY_RATE_HZ = 20.0  # same rate as the packet simulator
MAX_RECONNECT_DELAY_S = 20.0
INPUT_ERROR_LOG_INTERVAL_S = 5.0
class RovBroker:
    """
    Passes data between the surface and supplied handler implementations.

    - Control input: laptop server (until there is an input processor) -> input handler
    - Telemetry: sensor handler -> telemetry processor
    - Video: creates, starts, and closes the selected video handler

    communication.json: "network" is the laptop server, as before. The telemetry
    processor connects to the ROV on "telemetry_processor" (optional, defaults to
    {"host": "0.0.0.0", "port": 52525}).
    """

    def __init__(
        self,
        logger,
        sensor_handler_cls: Type[SensorHandler],
        input_handler_cls: Type[InputHandler],
        video_handler_cls: Type[VideoHandler],
        config_path: str | Path | None = None,
    ):
        self.logger = logger
        communication_path = (
            Path(config_path)
            if config_path is not None
            else Path(__file__).resolve().parent / "communication.json"
        )
        with communication_path.open("r") as f:
            communication_config = json.load(f)
        self.host = communication_config["network"]["host"]
        self.port = communication_config["network"]["port"]
        self.reconnect_delay = communication_config["network"].get(
            "client_reconnect_delay", 5
        )
        telemetry_config = communication_config.get("telemetry_processor", {})
        self.telemetry_host = telemetry_config.get("host", "0.0.0.0")
        self.telemetry_port = telemetry_config.get("port", 52525)
        self.sensor_handler = sensor_handler_cls(logger)
        self.input_handler = input_handler_cls(logger)
        self.video_handler_cls = video_handler_cls
        self.video_handler = None
        self._last_input_error_log = float("-inf")

    def run(self, stop_event: threading.Event):
        """Run until stop_event is set or Ctrl+C."""
        # Created and started once when the broker starts.
        self.video_handler = self.video_handler_cls(self.logger)
        self.video_handler.start(stop_event)
        self.logger.info(
            f"Handlers: sensor={type(self.sensor_handler).__name__}, "
            f"input={type(self.input_handler).__name__}, "
            f"video={type(self.video_handler).__name__}"
        )

        workers = [
            threading.Thread(
                target=self._keep_running,
                args=(self._laptop_loop, stop_event),
                name="laptop",
                daemon=True,
            ),
            threading.Thread(
                target=self._keep_running,
                args=(self._telemetry_loop, stop_event),
                name="telemetry",
                daemon=True,
            ),
        ]
        for worker in workers:
            worker.start()

        try:
            while not stop_event.wait(0.5):
                pass
        except KeyboardInterrupt:
            self.logger.info("Shutdown requested (Ctrl+C)")
            stop_event.set()

        for worker in workers:
            worker.join(timeout=2.0)
        for handler in (self.video_handler, self.input_handler, self.sensor_handler):
            try:
                handler.close()
            except Exception as e:
                self.logger.warning(f"Error closing {type(handler).__name__}: {e}")
        self.logger.info("Broker stopped.")

    def _keep_running(self, loop, stop_event):
        """Run a loop; if it crashes, log it and restart it in this same thread."""
        while not stop_event.is_set():
            try:
                loop(stop_event)
            except Exception:
                self.logger.exception(f"{loop.__name__} crashed, restarting in 1s")
                stop_event.wait(1.0)

    # ---- Control input: laptop server -> input handler ----

    def _laptop_loop(self, stop_event):
        """The only code that connects to the laptop server or reads from it."""
        delay = self.reconnect_delay
        while not stop_event.is_set():
            self.logger.info(f"Connecting to laptop at {self.host}:{self.port}...")
            try:
                sock = socket.create_connection((self.host, self.port), timeout=5.0)
            except OSError as e:
                self.logger.warning(f"Connection failed: {e}, retrying in {delay:.1f}s")
                stop_event.wait(delay)
                delay = min(delay * 2, MAX_RECONNECT_DELAY_S)
                continue

            delay = self.reconnect_delay
            sock.settimeout(1.0)
            self.logger.info("Connected to laptop")
            try:
                self._receive_inputs(sock, stop_event)
            except OSError as e:  # includes ConnectionError
                if not stop_event.is_set():
                    self.logger.warning(f"Laptop connection lost: {e}")
            finally:
                sock.close()
            stop_event.wait(0.5)

    def _receive_inputs(self, sock, stop_event):
        while not stop_event.is_set():
            header = self._recv_exact(sock, LENGTH_STRUCT.size, stop_event)
            (payload_len,) = LENGTH_STRUCT.unpack(header)
            if payload_len != VECTOR_STRUCT.size:
                # Out of sync or a different protocol: don't guess, reconnect.
                raise ConnectionError(
                    f"bad payload length {payload_len}, expected {VECTOR_STRUCT.size}"
                )
            vector = VECTOR_STRUCT.unpack(
                self._recv_exact(sock, payload_len, stop_event)
            )
            self.logger.debug(",".join(f"{v:.3f}" for v in vector))
            try:
                self.input_handler.handle_input(vector)
            except Exception as e:
                now = time.monotonic()
                if now - self._last_input_error_log >= INPUT_ERROR_LOG_INTERVAL_S:
                    self._last_input_error_log = now
                    self.logger.warning(f"Input handler error, vector dropped: {e}")

    @staticmethod
    def _recv_exact(sock, n, stop_event):
        buf = bytearray()
        while len(buf) < n:
            if stop_event.is_set():
                raise ConnectionError("stopping")
            try:
                chunk = sock.recv(n - len(buf))
            except socket.timeout:
                continue
            if not chunk:
                raise ConnectionError("closed by laptop")
            buf += chunk
        return bytes(buf)

    # ---- Telemetry: sensor handler -> telemetry processor ----

    def _telemetry_loop(self, stop_event):
        """
        At TELEMETRY_RATE_HZ: accept the telemetry processor if it is connecting,
        read the sensor handler and send the reading. The telemetry processor
        connects to the ROV, so the broker listens.
        """
        interval = 1.0 / TELEMETRY_RATE_HZ
        server = client = None
        next_listen_attempt = 0.0
        try:
            while not stop_event.is_set():
                if server is None and time.monotonic() >= next_listen_attempt:
                    server = self._listen_for_telemetry_processor()
                    next_listen_attempt = time.monotonic() + 5.0
                if server is not None:
                    client = self._accept_telemetry_processor(server, client)

                try:
                    rov_data = self.sensor_handler.get_sensor_data()
                except Exception as e:
                    self.logger.warning(f"Sensor handler error (recoverable): {e}")
                    stop_event.wait(1.0)
                    continue

                if rov_data is not None and client is not None:
                    client = self._send_telemetry(client, rov_data)
                stop_event.wait(interval)
        finally:
            for sock in (client, server):
                if sock is not None:
                    sock.close()

    def _listen_for_telemetry_processor(self):
        address = (self.telemetry_host, self.telemetry_port)
        try:
            server = socket.create_server(address)
        except OSError as e:
            self.logger.error(
                f"Can't listen on {address[0]}:{address[1]} for the telemetry "
                f"processor: {e}"
            )
            return None
        server.setblocking(False)
        self.logger.info(
            f"Waiting for the telemetry processor on {address[0]}:{address[1]}"
        )
        return server

    def _accept_telemetry_processor(self, server, client):
        """Return the newest telemetry processor connection, replacing any old one."""
        try:
            conn, addr = server.accept()
        except BlockingIOError:
            return client
        conn.settimeout(1.0)
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if client is not None:
            client.close()
        self.logger.info(f"Telemetry processor connected from {addr[0]}:{addr[1]}")
        return conn

    def _send_telemetry(self, client, rov_data):
        """Send one reading. Returns the connection, or None if it was lost."""
        payload = pickle.dumps(rov_data)
        try:
            client.sendall(TELEMETRY_LENGTH_STRUCT.pack(len(payload)) + payload)
            return client
        except OSError as e:
            self.logger.warning(f"Telemetry processor disconnected: {e}")
            client.close()
            return None
