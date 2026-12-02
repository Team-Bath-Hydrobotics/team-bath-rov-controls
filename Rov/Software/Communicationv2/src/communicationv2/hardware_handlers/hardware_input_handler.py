"""Serial adapter between the laptop command and the ESP32 thruster firmware."""

import json
import math
import time
from pathlib import Path
from typing import Sequence

import serial

from ..handler_base_classes.input_handler import InputHandler


SERIAL_RECONNECT_DELAY_S = 5.0
SERIAL_BY_ID_DIR = Path("/dev/serial/by-id")
ESP32_DEVICE_GLOB = "usb-Arduino_Nano_ESP32_*"


def _clamp(value: float) -> float:
    return max(-1.0, min(1.0, value))


def discover_esp32_devices(serial_by_id_dir: Path = SERIAL_BY_ID_DIR) -> list[Path]:
    """Return connected Arduino Nano ESP32 serial links, sorted by name."""
    if not serial_by_id_dir.is_dir():
        return []
    return sorted(
        (device for device in serial_by_id_dir.glob(ESP32_DEVICE_GLOB) if device.exists()),
        key=lambda device: device.name,
    )


def to_firmware_vector(control_vector: Sequence[float]) -> tuple[float, ...]:
    """Map the laptop's 9-value command to the ESP32's 8-value protocol.

    Laptop: [X, Y, LT, RT, right-stick-X, right-stick-Y, LB/RB, D-pad-Y, D-pad-X]
    ESP32:  [X, Y, Z,  roll,          pitch,         yaw,   gripper, wrist]

    This mapping deliberately lives at the hardware seam, rather than in the
    laptop controller reader:

    - left stick -> X/Y translation
    - D-pad left/right -> roll
    - right stick -> pitch/yaw
    - LT/RT -> gripper open/close
    - LB/RB -> wrist rotation

    The current control layout has no vertical-thrust control, so Z is zero.
    D-pad up/down is intentionally unused by the current hardware mapping.
    """
    if len(control_vector) != 9:
        raise ValueError(f"expected 9 laptop control values, got {len(control_vector)}")

    values = tuple(float(value) for value in control_vector)
    if not all(math.isfinite(value) for value in values):
        raise ValueError("control vector contains a non-finite value")

    x, y, left_trigger, right_trigger, right_stick_x, right_stick_y, bumpers, _, dpad_x = values

    z = 0.0
    roll = dpad_x
    pitch = right_stick_y
    yaw = right_stick_x
    gripper = right_trigger - left_trigger
    wrist = bumpers
    return tuple(_clamp(value) for value in (x, y, z, roll, pitch, yaw, gripper, wrist))


class HardwareInputHandler(InputHandler):
    """Send control input to the ESP32, which owns the ESC PWM output pins.

    The handler writes newline-delimited CSV at 115200 baud. The current ESP32
    firmware parses eight values, mixes them across six thrusters, and drives
    its own GPIO PWM pins; this Pi process never drives ESC pins directly.
    """

    def __init__(self, logger):
        super().__init__(logger)
        config_path = Path(__file__).resolve().parents[1] / "communication.json"
        with config_path.open("r") as config_file:
            serial_config = json.load(config_file)["serial"]

        self.configured_serial_device = serial_config.get("device")
        self.baud_rate = serial_config["baud_rate"]
        self._serial = None
        self._next_connect_attempt = 0.0

    def handle_input(self, control_vector: Sequence[float]) -> None:
        """Translate and forward one laptop control command to the ESP32."""

        print(control_vector)

        firmware_vector = to_firmware_vector(control_vector)
        connection = self._ensure_serial()
        if connection is None:
            return

        message = ",".join(f"{value:.3f}" for value in firmware_vector) + "\n"
        try:
            connection.write(message.encode("ascii"))
        except (OSError, serial.SerialException) as error:
            self.logger.warning(f"ESP32 serial write failed: {error}")
            self._close_serial()

    def _ensure_serial(self):
        if self._serial is not None and self._serial.is_open:
            return self._serial
        if time.monotonic() < self._next_connect_attempt:
            return None

        self._next_connect_attempt = time.monotonic() + SERIAL_RECONNECT_DELAY_S
        serial_device = self._resolve_serial_device()
        if serial_device is None:
            return None

        try:
            self._serial = serial.Serial(
                serial_device,
                self.baud_rate,
                timeout=1,
                write_timeout=0.1,
            )
            self.logger.info(
                f"Connected to ESP32 thruster controller at {serial_device} "
                f"({self.baud_rate} baud)"
            )
            return self._serial
        except (OSError, serial.SerialException) as error:
            self.logger.warning(
                f"Cannot open ESP32 serial device {self.serial_device}: {error}; "
                f"retrying in {SERIAL_RECONNECT_DELAY_S:.0f}s"
            )
            self._serial = None
            return None

    def _resolve_serial_device(self) -> str | None:
        """Use the configured link or safely recover after USB re-enumeration."""
        if self.configured_serial_device and Path(self.configured_serial_device).exists():
            return self.configured_serial_device

        devices = discover_esp32_devices()
        if len(devices) == 1:
            device = str(devices[0])
            if self.configured_serial_device:
                self.logger.info(
                    f"Configured ESP32 serial device {self.configured_serial_device} is unavailable; "
                    f"using discovered device {device}"
                )
            else:
                self.logger.info(f"Using discovered ESP32 serial device {device}")
            return device

        if not devices:
            expected = self.configured_serial_device or f"{SERIAL_BY_ID_DIR}/{ESP32_DEVICE_GLOB}"
            self.logger.warning(
                f"No ESP32 serial device is available (expected {expected}); "
                f"retrying in {SERIAL_RECONNECT_DELAY_S:.0f}s"
            )
            return None

        self.logger.warning(
            "Multiple Arduino Nano ESP32 serial devices are connected: "
            f"{', '.join(str(device) for device in devices)}. Set serial.device in communication.json "
            "to the intended device; retrying in "
            f"{SERIAL_RECONNECT_DELAY_S:.0f}s"
        )
        return None

    def _close_serial(self) -> None:
        if self._serial is not None:
            try:
                self._serial.close()
            except (OSError, serial.SerialException):
                pass
        self._serial = None
        self._next_connect_attempt = time.monotonic() + SERIAL_RECONNECT_DELAY_S

    def close(self) -> None:
        """Command neutral thrust once, then close the serial connection."""
        if self._serial is not None and self._serial.is_open:
            try:
                self._serial.write(b"0.000,0.000,0.000,0.000,0.000,0.000,0.000,0.000\n")
            except (OSError, serial.SerialException):
                pass
        self._close_serial()
