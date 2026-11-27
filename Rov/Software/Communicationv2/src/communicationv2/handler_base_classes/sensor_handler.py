from typing import Optional

from common.data_interface.rov_data import ROVData


class SensorHandler:
    """
    Where the ROV broker gets sensor data. The broker calls get_sensor_data()
    20 times a second and sends the result to the telemetry processor.

    Subclasses provide the data. On its own this sends nothing.
    """

    def __init__(self, logger):
        self.logger = logger
        if type(self) is SensorHandler:
            self.logger.warning("No sensor handler yet: no telemetry will be sent")

    def get_sensor_data(self) -> Optional[ROVData]:
        """Return the latest reading, or None when there is nothing to send."""
        return None

    def close(self) -> None:
        """Called once when the broker stops."""
