from typing import Sequence


class InputHandler():
    """
    Where the ROV broker sends control input. The broker calls handle_input()
    for every control vector it receives (about 50 times a second), so it must
    not block for long.

    Subclasses send the input somewhere. On its own this drops it.
    """

    def __init__(self, logger):
        self.logger = logger
        if type(self) is InputHandler:
            self.logger.warning(
                "No input handler yet: control input is dropped, "
                "not sent to the thrusters"
            )

    def handle_input(self, control_vector: Sequence[float]) -> None:
        """One control vector: 8 floats, in the order laptop_server.py packs them."""

    def close(self) -> None:
        """Called once when the broker stops."""
