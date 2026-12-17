"""
HardwareVideoHandler: streams the ROV's USB cameras (DeepWater Exploration
exploreHD) to the video processor over RTSP.

The cameras encode H.264 themselves, so the Pi doesn't re-encode anything. An
RTSP server passes each camera's H.264 through to
rtsp://<Pi IP>:<port>/<camera name>, which is where the video processor's
RTPClient reads it.

The RTSP server (rtsp_camera_server.py, next to this file) runs as a separate
process under the system Python, which has GStreamer's bindings from apt. A
crash in the video code then can't take the broker (and the thrusters) down
with it. This class starts that process, restarts it if it dies, forwards its
log lines to the broker's logger, and stops it in close().

Settings are in cameras.json, next to this file. See hardware_video_handler.md.
"""

import argparse
import json
import logging
import os
import re
import subprocess
import threading
import time
from pathlib import Path

from ..handler_base_classes.video_handler import VideoHandler

HERE = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = HERE / "cameras.json"
SERVER_SCRIPT = HERE / "rtsp_camera_server.py"
V4L_BY_PATH_DIR = Path("/dev/v4l/by-path")

STREAMING_DEFAULTS = {"port": 8554, "stall_timeout_s": 5, "python": "/usr/bin/python3"}
CAMERA_DEFAULTS = {"type": "usb", "width": 1920, "height": 1080, "framerate": 30}
CAMERA_KEYS = {"type", "device_id", "gst_source", "width", "height", "framerate"}

# The server is restarted after 1 s, then 2, 4, ... up to 30 s. A server that
# ran for HEALTHY_RUN_S before stopping starts again from 1 s.
RESTART_DELAY_MIN_S = 1.0
RESTART_DELAY_MAX_S = 30.0
HEALTHY_RUN_S = 30.0
# close() waits this long for the server to exit before terminating it.
STOP_TIMEOUT_S = 5.0

LOG_LEVELS = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "ERROR": logging.ERROR,
}
CAMERA_NAME_RE = re.compile(r"[A-Za-z0-9_-]+")
# An absolute path with no spaces, quotes or backslashes, so it can go into a
# GStreamer launch line as it is. Real /dev/v4l paths never contain those.
DEVICE_RE = re.compile(r'/[^\s"\\]+')


def load_config(path):
    """Read and check a cameras.json file. Raises ValueError if it's wrong."""
    with open(path, encoding="utf-8") as f:
        try:
            raw = json.load(f)
        except json.JSONDecodeError as e:
            raise ValueError(f"{path}: not valid JSON: {e}") from None
    return validate_config(raw, source=str(path))


def validate_config(raw, source="cameras.json"):
    """
    Return {"streaming": {...}, "cameras": [...]} with defaults filled in, each
    camera with its "name" added. Raises ValueError if anything is wrong.
    """

    def fail(message):
        raise ValueError(f"{source}: {message}")

    def positive_int(value):
        return isinstance(value, int) and not isinstance(value, bool) and value > 0

    if not isinstance(raw, dict):
        fail("must be a JSON object")
    unknown = set(raw) - {"cameras", "streaming"}
    if unknown:
        fail(f"unknown keys {sorted(unknown)}")

    streaming = raw.get("streaming", {})
    if not isinstance(streaming, dict):
        fail('"streaming" must be a JSON object')
    if "ip" in streaming:
        fail(
            "streaming.ip isn't used: the RTSP server listens on all of the "
            "Pi's network connections. Remove it."
        )
    unknown = set(streaming) - set(STREAMING_DEFAULTS)
    if unknown:
        fail(f"streaming: unknown keys {sorted(unknown)}")
    streaming = {**STREAMING_DEFAULTS, **streaming}
    if not positive_int(streaming["port"]) or streaming["port"] > 65535:
        fail("streaming.port must be a port number (1-65535)")
    stall = streaming["stall_timeout_s"]
    if isinstance(stall, bool) or not isinstance(stall, (int, float)) or stall <= 0:
        fail("streaming.stall_timeout_s must be a number of seconds above 0")
    if not isinstance(streaming["python"], str) or not streaming["python"]:
        fail("streaming.python must be the path of a Python interpreter")

    cameras = raw.get("cameras")
    if not isinstance(cameras, dict) or not cameras:
        fail('needs "cameras", with at least one camera')
    checked_cameras = []
    for name, camera in cameras.items():
        where = f"cameras.{name}"
        if not CAMERA_NAME_RE.fullmatch(name):
            fail(
                f"{where}: a camera's name must be letters, digits, _ or -. It's "
                "the RTSP path, so it must match the video processor's "
                "stream_name."
            )
        if not isinstance(camera, dict):
            fail(f"{where} must be a JSON object")
        unknown = set(camera) - CAMERA_KEYS
        if unknown:
            fail(f"{where}: unknown keys {sorted(unknown)}")
        camera = {**CAMERA_DEFAULTS, **camera, "name": name}
        if camera["type"] != "usb":
            fail(
                f"{where}: type {camera['type']!r} isn't supported; "
                'HardwareVideoHandler only streams "usb" cameras'
            )
        if ("device_id" in camera) == ("gst_source" in camera):
            fail(f'{where}: give either "device_id" or "gst_source"')
        if "device_id" in camera and not (
            isinstance(camera["device_id"], str)
            and DEVICE_RE.fullmatch(camera["device_id"])
        ):
            fail(
                f"{where}: device_id must be an absolute path such as "
                "/dev/v4l/by-path/...-video-index2"
            )
        if "gst_source" in camera and not (
            isinstance(camera["gst_source"], str) and camera["gst_source"].strip()
        ):
            fail(f"{where}: gst_source must be a GStreamer pipeline")
        for key in ("width", "height", "framerate"):
            if not positive_int(camera[key]):
                fail(f"{where}: {key} must be a whole number above 0")
        checked_cameras.append(camera)
    return {"streaming": streaming, "cameras": checked_cameras}


def camera_launch(camera):
    """The gst-rtsp-server launch line for one camera."""
    if "gst_source" in camera:
        source = camera["gst_source"]
    else:
        # The camera's own H.264 is passed through: parsed and put in RTP
        # packets, never decoded or re-encoded.
        source = (
            f'v4l2src device="{camera["device_id"]}" '
            f'! video/x-h264,width={camera["width"]},height={camera["height"]},'
            f'framerate={camera["framerate"]}/1'
        )
    return f"( {source} ! h264parse ! rtph264pay name=pay0 pt=96 config-interval=-1 )"


def camera_label(camera):
    if "gst_source" in camera:
        return "gst_source"
    return (
        f'{camera["device_id"]}, H.264 {camera["width"]}x{camera["height"]} '
        f'at {camera["framerate"]} fps'
    )


def server_config(config):
    """What rtsp_camera_server.py is given on its command line."""
    return {
        "port": config["streaming"]["port"],
        "stall_timeout_s": config["streaming"]["stall_timeout_s"],
        "streams": [
            {
                "name": camera["name"],
                "launch": camera_launch(camera),
                "label": camera_label(camera),
            }
            for camera in config["cameras"]
        ],
    }


class HardwareVideoHandler(VideoHandler):
    """
    Streams the USB cameras listed in cameras.json over RTSP.

    The broker creates it, calls start() once, and close() when it stops.
    start() returns at once: the RTSP server starts in the background, and a
    camera that isn't plugged in yet is served once it is.
    """

    def __init__(self, logger, config_path=None):
        super().__init__(logger)
        self.config_path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
        self.config = load_config(self.config_path)
        self._stop = threading.Event()
        self._broker_stop = None
        self._lock = threading.Lock()
        self._process = None
        self._thread = None
        self._warn_about_missing_cameras()

    def start(self, stop_event):
        """Start the RTSP server in the background. Returns at once."""
        if self._thread is not None:
            return
        self._broker_stop = stop_event
        self._thread = threading.Thread(
            target=self._run, name="hardware-video", daemon=True
        )
        self._thread.start()

    def close(self):
        """Stop the RTSP server. Safe to call more than once."""
        self._stop.set()
        self._stop_server()
        if self._thread is not None:
            self._thread.join(timeout=STOP_TIMEOUT_S + 5)

    @property
    def server_pid(self):
        """PID of the RTSP server process, or None while it isn't running."""
        with self._lock:
            return self._process.pid if self._process else None

    def _stopping(self):
        broker_stopping = self._broker_stop is not None and self._broker_stop.is_set()
        return self._stop.is_set() or broker_stopping

    def _warn_about_missing_cameras(self):
        for camera in self.config["cameras"]:
            if "device_id" not in camera or os.path.exists(camera["device_id"]):
                continue
            try:
                found = sorted(p.name for p in V4L_BY_PATH_DIR.iterdir())
            except OSError:
                found = []
            self.logger.warning(
                "Video: %s: camera %s isn't plugged in (or %s has the wrong "
                "device_id). It will stream once it's there. Video devices by USB "
                "port: %s",
                camera["name"],
                camera["device_id"],
                self.config_path.name,
                ", ".join(found) or "none",
            )

    def _run(self):
        """Keep the RTSP server running until close()."""
        delay = RESTART_DELAY_MIN_S
        while not self._stopping():
            started = time.monotonic()
            exit_code = self._run_server_once()
            if self._stopping():
                break
            if time.monotonic() - started >= HEALTHY_RUN_S:
                delay = RESTART_DELAY_MIN_S
            if exit_code is not None:
                self.logger.error(
                    "Video: RTSP server stopped (exit code %s), restarting in %.0f s",
                    exit_code,
                    delay,
                )
            if self._stop.wait(delay):
                break
            delay = min(delay * 2, RESTART_DELAY_MAX_S)

    def _run_server_once(self):
        """Run the server until it exits. Returns its exit code, or None if it
        couldn't be started."""
        python = self.config["streaming"]["python"]
        command = [
            python,
            "-I",
            str(SERVER_SCRIPT),
            "--watch-stdin",
            "--config-json",
            json.dumps(server_config(self.config)),
        ]
        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                # Its own process group, so Ctrl+C in the broker's terminal
                # reaches only the broker, which then stops it with close().
                start_new_session=True,
            )
        except OSError as e:
            self.logger.error(
                "Video: can't start the RTSP server with %s: %s. Set "
                '"streaming": {"python": ...} in %s to a Python that has '
                "GStreamer's bindings.",
                python,
                e,
                self.config_path.name,
            )
            return None
        with self._lock:
            self._process = process
        if self._stop.is_set():  # close() was called while it was starting
            self._stop_server()
        try:
            for line in process.stdout:
                self._log_server_line(line)
            return process.wait()
        finally:
            with self._lock:
                self._process = None
            process.stdout.close()
            try:
                process.stdin.close()
            except (OSError, ValueError):  # already closed by close()
                pass

    def _log_server_line(self, line):
        line = line.rstrip()
        if not line:
            return
        level_name, separator, message = line.partition("|")
        level = LOG_LEVELS.get(level_name) if separator else None
        if level is None:  # not one of the server's own lines, e.g. a traceback
            level, message = logging.WARNING, line
        self.logger.log(level, "Video: %s", message)

    def _stop_server(self):
        with self._lock:
            process = self._process
        if process is None or process.poll() is not None:
            return
        # Closing its stdin tells the server to stop. It also stops on its own
        # when the broker dies, because the pipe closes then too.
        try:
            process.stdin.close()
        except (OSError, ValueError):  # already closed by the other thread
            pass
        try:
            process.wait(timeout=STOP_TIMEOUT_S)
            return
        except subprocess.TimeoutExpired:
            self.logger.warning("Video: RTSP server didn't stop, terminating it")
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def main(argv=None):
    """Run the handler on its own, without the broker: for bench tests."""
    parser = argparse.ArgumentParser(
        description="Stream the ROV's USB cameras over RTSP until Ctrl+C."
    )
    parser.add_argument(
        "--config",
        default=str(DEFAULT_CONFIG_PATH),
        help="cameras.json to use (default: the one next to this file)",
    )
    parser.add_argument("--debug", action="store_true", help="log more detail")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    handler = HardwareVideoHandler(
        logging.getLogger("hardware_video"), config_path=args.config
    )
    stop_event = threading.Event()
    handler.start(stop_event)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        handler.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
