import json
import threading
import time
from pathlib import Path
from Communication.jetson_bridge import JetsonBridge
from logger import setup_logger
from argparse import ArgumentParser

def main():
    args = ArgumentParser(description="ROV System Launcher")
    args.add_argument("--camera", action="store_true", help="Enable camera streaming")
    args.add_argument("--bridge", action="store_true", help="Enable telemtry/control bridge")

    parsed_args = args.parse_args()

    logger = setup_logger("main")
    logger.info("Starting system launcher...")
    
    bridge = None
    camera_streamer = None

    if parsed_args.camera:
        from Cameras.camera_streamer import CameraStreamer
        camera_streamer = CameraStreamer(logger)
    
    if parsed_args.bridge:
        bridge = JetsonBridge(logger)

    logger.info("Starting threads...")
    stop_event = threading.Event()
    if bridge is None:
        logger.info("Telemetry/control bridge disabled.")
        bridge_thread = None
    else:
        bridge_thread = threading.Thread(target=bridge.run, args=(stop_event,), daemon=False)
        
    if camera_streamer is None:
        camera_thread = None
        logger.info("Camera streaming disabled.")
    else:
        camera_thread = threading.Thread(target=camera_streamer.run, args=(stop_event,), daemon=False)

    if bridge_thread:
        bridge_thread.start()
    if camera_thread:
        camera_thread.start()
    logger.info("Threads started.")

    try:
        while True:
            bridge_alive = bridge_thread.is_alive() if bridge_thread else False
            camera_alive = camera_thread.is_alive() if camera_thread else False

            if not bridge_alive and not camera_alive:
                logger.error("Both threads have exited. Stopping launcher.")
                break
            if not bridge_alive:
                logger.error("Bridge thread exited. Stopping launcher.")
                break
            if not camera_alive:
                logger.error("Camera thread exited. Stopping launcher.")
                break

            time.sleep(0.5)
    except KeyboardInterrupt:
        logger.info("Shutdown requested (Ctrl+C).")
    finally:
        stop_event.set()
        if bridge_thread:
            bridge_thread.join(timeout=3.0)
        if camera_thread:
            camera_thread.join(timeout=3.0)
        logger.info("System launcher stopped.")

if __name__ == '__main__':
    main()