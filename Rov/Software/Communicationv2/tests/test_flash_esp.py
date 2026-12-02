from pathlib import Path
import unittest

from communicationv2.flash_esp import reenumerated_bootloader_port


class ReenumeratedBootloaderPortTests(unittest.TestCase):
    def test_selects_the_single_new_usb_jtag_bootloader_port(self) -> None:
        previous = Path("/dev/serial/by-id/usb-Arduino_Nano_ESP32_206EF1322380-if01")
        bootloader = Path("/dev/serial/by-id/usb-Espressif_USB_JTAG_serial_debug_unit_20:6E:F1:32:23:80-if00")

        self.assertEqual(reenumerated_bootloader_port(previous, [previous, bootloader]), bootloader)

    def test_does_not_guess_when_multiple_bootloader_ports_are_available(self) -> None:
        previous = Path("/dev/serial/by-id/usb-Arduino_Nano_ESP32_206EF1322380-if01")
        bootloader_a = Path("/dev/serial/by-id/usb-Espressif_USB_JTAG_serial_debug_unit_A-if00")
        bootloader_b = Path("/dev/serial/by-id/usb-Espressif_USB_JTAG_serial_debug_unit_B-if00")

        self.assertIsNone(reenumerated_bootloader_port(previous, [bootloader_a, bootloader_b]))
