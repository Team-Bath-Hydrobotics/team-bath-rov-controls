import unittest

from communicationv2.hardware_handlers.hardware_input_handler import to_firmware_vector


class FirmwareVectorTests(unittest.TestCase):
    def test_maps_the_raw_fourteen_value_laptop_packet(self) -> None:
        laptop_packet = (
            0.25,
            -0.5,
            0.75,
            -0.4,
            -1.0,
            1.0,
            1.0,
            0.0,
            -1.0,
            1.0,
            1.0,
            0.0,
            1.0,
            0.0,
        )

        self.assertEqual(
            to_firmware_vector(laptop_packet),
            (0.25, -0.5, 1.0, -1.0, -0.4, 0.75, 1.0, -1.0),
        )

    def test_rejects_the_old_nine_value_packet(self) -> None:
        with self.assertRaises(ValueError):
            to_firmware_vector((0.0,) * 9)
