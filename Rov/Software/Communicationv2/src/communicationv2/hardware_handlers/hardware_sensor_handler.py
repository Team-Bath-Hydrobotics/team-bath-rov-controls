from typing import Optional

from common.data_interface.rov_data import ROVData

from ..handler_base_classes.sensor_handler import SensorHandler


class HardwareSensorHandler(SensorHandler):
    """
    Where the ROV broker gets real sensor data. The broker calls get_sensor_data()
    """

    def __init__(self, logger):
        super().__init__(logger)
        self.logger = logger

    def get_sensor_data(self) -> Optional[ROVData]:
        """Return the latest reading, or None when there is nothing to send."""
        return ROVData()
