"""Flash a laptop-built ESP32 firmware bundle from the offline ROV Pi."""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Sequence


DEFAULT_PORT = "/dev/serial/by-id/usb-Arduino_Nano_ESP32_E8F60ABF4CA4-if01"
DEFAULT_FIRMWARE_DIR = Path(".esp32-firmware")
SERIAL_BY_ID_DIR = Path("/dev/serial/by-id")
USB_JTAG_BOOTLOADER_GLOB = "usb-Espressif_USB_JTAG_serial_debug_unit_*"
REENUMERATION_TIMEOUT_S = 5.0
REENUMERATION_POLL_INTERVAL_S = 0.1


def load_manifest(firmware_dir: Path) -> dict:
    manifest_path = firmware_dir / "manifest.json"
    if not manifest_path.is_file():
        raise RuntimeError(
            f"Firmware manifest not found: {manifest_path}. Redeploy from the laptop "
            "to build and transfer the ESP32 firmware bundle."
        )
    manifest = json.loads(manifest_path.read_text())
    images = manifest.get("images")
    if not isinstance(images, list) or not images:
        raise RuntimeError(f"Firmware manifest has no flash images: {manifest_path}")
    for image in images:
        if not isinstance(image, dict) or not isinstance(image.get("offset"), str) or not isinstance(image.get("file"), str):
            raise RuntimeError(f"Firmware manifest has an invalid image entry: {manifest_path}")
        image_path = firmware_dir / image["file"]
        if not image_path.is_file():
            raise RuntimeError(f"Firmware image missing: {image_path}")
    return manifest


def esptool_command(port: str, firmware_dir: Path, manifest: dict) -> list[str]:
    """Build the esptool command from the deployment-generated manifest."""
    command = [
        sys.executable,
        "-m",
        "esptool",
        "--port",
        port,
        "--baud",
        "460800",
        "--before",
        "default-reset",
        "--after",
        "hard-reset",
        "write-flash",
        "--flash-size",
        "detect",
    ]
    for image in manifest["images"]:
        command.extend((image["offset"], str(firmware_dir / image["file"])))
    return command


def available_serial_devices(directory: Path | None = None) -> list[Path]:
    """Return usable stable serial-device links, sorted by name."""
    if directory is None:
        directory = SERIAL_BY_ID_DIR
    if not directory.is_dir():
        return []
    return sorted((device for device in directory.iterdir() if device.exists()), key=lambda device: device.name)


def reenumerated_bootloader_port(previous_port: Path, devices: Sequence[Path]) -> Path | None:
    """Return the single ESP32-S3 USB-JTAG device that replaced a serial port."""
    bootloader_ports = [
        device
        for device in devices
        if device != previous_port and device.match(USB_JTAG_BOOTLOADER_GLOB)
    ]
    return bootloader_ports[0] if len(bootloader_ports) == 1 else None


def wait_for_reenumerated_bootloader_port(previous_port: str) -> Path | None:
    """Wait briefly for the Nano ESP32's USB-JTAG bootloader interface."""
    deadline = time.monotonic() + REENUMERATION_TIMEOUT_S
    previous = Path(previous_port)
    while time.monotonic() < deadline:
        port = reenumerated_bootloader_port(previous, available_serial_devices())
        if port is not None:
            return port
        time.sleep(REENUMERATION_POLL_INTERVAL_S)
    return None


def choose_serial_device(devices: list[Path]) -> Path:
    """Choose a device interactively when more than one serial device is present."""
    if len(devices) == 1:
        print(f"Using discovered serial device: {devices[0]}")
        return devices[0]

    print("Available serial devices:")
    for index, device in enumerate(devices, start=1):
        print(f"  {index}. {device}")

    while True:
        answer = input(f"Choose the ESP32 to flash [1-{len(devices)}], or q to cancel: ").strip().lower()
        if answer in {"q", "quit"}:
            raise SystemExit("Flash cancelled.")
        try:
            choice = int(answer)
        except ValueError:
            choice = 0
        if 1 <= choice <= len(devices):
            return devices[choice - 1]
        print("Please enter one of the listed numbers or q.")


def resolve_serial_port(requested_port: str | None) -> str:
    """Use a requested/default port when present, otherwise discover by-id devices."""
    for port, description in (
        (requested_port, "requested"),
        (DEFAULT_PORT, "configured default"),
    ):
        if port and Path(port).exists():
            return port
        if port and port == requested_port:
            print(f"{description.capitalize()} ESP32 serial device is not available: {port}")

    devices = available_serial_devices()
    if not devices:
        raise SystemExit(
            f"No serial devices found in {SERIAL_BY_ID_DIR}. Connect the ESP32, then run flash-esp again "
            "or pass --port /path/to/device."
        )
    return str(choose_serial_device(devices))


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Flash the ESP32 firmware bundle prepared by deploy_to_pi."
    )
    parser.add_argument(
        "--firmware-dir",
        type=Path,
        default=DEFAULT_FIRMWARE_DIR,
        help="Directory containing manifest.json and ESP32 flash images.",
    )
    parser.add_argument(
        "--port",
        default=os.environ.get("ESP32_PORT"),
        help=(
            "ESP32 serial device. If omitted, uses the configured device when present "
            f"({DEFAULT_PORT}), otherwise discovers /dev/serial/by-id devices."
        ),
    )
    parser.add_argument("--dry-run", action="store_true", help="Print the flash command without writing.")
    parser.add_argument("--yes", action="store_true", help="Flash without an interactive confirmation.")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    firmware_dir = args.firmware_dir.resolve()
    manifest = load_manifest(firmware_dir)
    port = resolve_serial_port(args.port)

    command = esptool_command(port, firmware_dir, manifest)
    print(f"Flashing laptop-built firmware for {manifest.get('sketch', 'unknown sketch')}")
    print("Flash command:")
    print(" ".join(command))

    if args.dry_run:
        return
    if not args.yes:
        answer = input("Flash the connected ESP32? Type FLASH to continue: ")
        if answer != "FLASH":
            print("Flash cancelled.")
            return

    try:
        subprocess.run(command, check=True)
    except subprocess.CalledProcessError:
        # The Arduino Nano ESP32 presents its normal USB serial interface first,
        # then replaces it with a USB-JTAG interface when esptool resets it into
        # download mode. The first process has an invalid file handle at that
        # point, so repeat the flash on the newly enumerated bootloader port.
        retry_port = wait_for_reenumerated_bootloader_port(port)
        if retry_port is None:
            raise
        print(f"ESP32 re-enumerated as {retry_port}; retrying flash once.")
        retry_command = esptool_command(str(retry_port), firmware_dir, manifest)
        print("Retry flash command:")
        print(" ".join(retry_command))
        subprocess.run(retry_command, check=True)
    print("ESP32 flash completed successfully.")


if __name__ == "__main__":
    main()
