"""Command-line entry point for the ROV communications broker."""

import logging
import threading

from .rov_broker import RovBroker


def main() -> None:
    from .hardware_handlers.hardware_input_handler import HardwareInputHandler
    from .hardware_handlers.hardware_sensor_handler import HardwareSensorHandler
    from .hardware_handlers.hardware_video_handler import HardwareVideoHandler

    logging.basicConfig(level=logging.INFO)
    logger = logging.getLogger("communicationv2")
    logger.info("Starting ROV broker...")
    stop_event = threading.Event()
    broker = RovBroker(
        logger,
        HardwareSensorHandler,
        HardwareInputHandler,
        HardwareVideoHandler,
    )

    try:
        broker.run(stop_event)
    except KeyboardInterrupt:
        logger.info("Shutdown requested (Ctrl+C).")
    finally:
        stop_event.set()
        logger.info("ROV broker stopped.")
