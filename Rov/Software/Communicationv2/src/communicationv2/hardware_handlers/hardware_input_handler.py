from typing import Sequence

from ..handler_base_classes.input_handler import InputHandler

class HardwareInputHandler(InputHandler):
    """
    Where the ROV broker sends control input to interface with real hardware. The broker calls handle_input()
    for every control vector it receives (about 50 times a second), so it must
    not block for long.
    """

    def __init__(self, logger):
        super().__init__(logger)

    def handle_input(self, control_vector: Sequence[float]) -> None:
        """One control vector: 9 floats, in the order laptop_server.py packs them."""

        print("Hardware Handler", control_vector)

    def close(self) -> None:
        """Called once when the broker stops."""
