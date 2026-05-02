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
    threads = []

    if parsed_args.camera:
        from Cameras.camera_streamer import CameraStreamer
        camera_streamer = CameraStreamer(logger)
    
    if parsed_args.bridge:
        bridge = JetsonBridge(logger)

    logger.info("Starting threads...")
    stop_event = threading.Event()
    if bridge:
        threads.append(threading.Thread(target=bridge.run, args=(stop_event,), daemon=False))
        
    if camera_streamer:
        threads.append(threading.Thread(target=camera_streamer.run, args=(stop_event,), daemon=False))

    for t in threads:
        t.start()
    logger.info("Threads started.")

    try:
        while True:
            for t in threads:
                if not t.is_alive():
                    logger.error("Critical thread exited. Stopping launcher.")
                    stop_event.set()
                    break

            if stop_event.is_set():
                break

            time.sleep(0.5)

    except KeyboardInterrupt:
        logger.info("Shutdown requested (Ctrl+C).")

    finally:
        stop_event.set()

        for t in threads:
            t.join(timeout=5)
            
        logger.info("System launcher stopped.")

if __name__ == '__main__':
    main()
