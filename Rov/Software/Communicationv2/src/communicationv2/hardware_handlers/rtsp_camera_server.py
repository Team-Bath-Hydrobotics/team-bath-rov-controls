"""
RTSP server for the ROV's cameras. HardwareVideoHandler runs it as a separate
process under the Pi's system Python, which has GStreamer's bindings from apt
(installed by Laptop_Communication/Setup/provision_pi_camera.sh).

Each camera is one path: rtsp://<Pi IP>:<port>/<camera name>.

- A camera is opened when the first client connects and closed when the last
  one leaves. All clients of a camera share it, because a V4L2 camera can only
  be opened once.
- If a camera fails (unplugged, error), its stream ends, which disconnects its
  clients, so they reconnect and the camera is opened again. A camera that
  stops sending frames without an error is ended the same way after
  stall_timeout_s. Without that, a client with no read timeout (like the
  video processor's) would wait forever for frames that never come. If a
  stream won't end, the server exits and the handler restarts it.
- A camera that can't be opened is answered with "503 Service Unavailable";
  the other cameras carry on.

Log lines go to stdout as LEVEL|message; the handler forwards them to the
broker's logger. With --watch-stdin the server stops when its stdin closes,
which happens when the handler stops it and also when the broker dies.

Needs only the standard library and PyGObject, and runs on Python 3.8 or newer,
since it uses whatever Python the ROV computer's OS comes with.
"""

import argparse
import json
import os
import re
import signal
import sys
import threading
import time

try:
    import gi

    gi.require_version("Gst", "1.0")
    gi.require_version("GstRtsp", "1.0")
    gi.require_version("GstRtspServer", "1.0")
    from gi.repository import GLib, Gst, GstRtsp, GstRtspServer
except (ImportError, ValueError) as e:
    GST_IMPORT_ERROR = e
else:
    GST_IMPORT_ERROR = None

PROVISIONING = (
    "Laptop_Communication/Setup/provision_pi_camera.sh installs them on the Pi "
    "(or: sudo apt install python3-gi gir1.2-gst-rtsp-server-1.0 "
    "gstreamer1.0-plugins-good gstreamer1.0-plugins-bad)"
)
# GStreamer element: the apt package it comes in.
REQUIRED_ELEMENTS = {
    "v4l2src": "gstreamer1.0-plugins-good",
    "h264parse": "gstreamer1.0-plugins-bad",
    "rtph264pay": "gstreamer1.0-plugins-good",
}
CHECK_INTERVAL_MS = 500
# A camera that was told to stop but is still open after this long means
# something is stuck; the server then exits so the handler restarts it.
STOP_TIMEOUT_S = 5.0
EXIT_STUCK = 5
# The error the server posts itself when it ends a stalled camera's stream.
STALL_ERROR = "camera stalled"
# A message about a camera that repeats the previous one (a missing camera, as
# the processor keeps retrying) is logged again only after a minute.
REPEAT_LOG_AFTER_S = 60.0


def log(level, message):
    print(f"{level}|{message}", flush=True)


def explain(error_message, debug):
    """A hint for the camera errors people actually hit, or None."""
    text = f"{error_message} {debug or ''}"
    if "Cannot identify device" in text or "No such file or directory" in text:
        return "camera not plugged in, or the wrong device_id in cameras.json"
    if "Device or resource busy" in text:
        return (
            "another program has the camera open, such as a second broker "
            "(run-software while rov.service is running)"
        )
    if "not-negotiated" in text or "not negotiated" in text:
        return (
            "the camera doesn't offer H.264 at this size and frame rate on this "
            "device; check with v4l2-ctl --list-formats-ext -d <device>"
        )
    if "No space left on device" in text:
        return (
            "not enough USB bandwidth; put the cameras on different USB "
            "controllers or lower the resolution"
        )
    return None


class CameraStream:
    """One opening of a camera, shared by its clients (one GstRTSPMedia)."""

    def __init__(self, name, media):
        self.name = name
        self.media = media
        self.pipeline = media.get_element().get_parent()
        self.opened = time.monotonic()
        self.last_frame = None
        self.frames = 0
        self.frames_at_last_play = None
        self.announced = False
        self.stopped_at = None  # when the server ended this stream itself


class CameraServer:
    def __init__(self, config):
        self.port = config["port"]
        self.stall_timeout_s = config["stall_timeout_s"]
        self.streams = config["streams"]
        self.loop = GLib.MainLoop()
        self.lock = threading.Lock()
        self.active = {}  # GstRTSPMedia -> CameraStream
        self.last_logged = {}  # stream name -> (message, monotonic time)
        self.server = GstRtspServer.RTSPServer()
        self.server.set_service(str(self.port))
        self.server.connect("client-connected", self._on_client_connected)
        self.exit_code = 0
        mounts = self.server.get_mount_points()
        for stream in self.streams:
            mounts.add_factory("/" + stream["name"], self._factory(stream))

    def run(self, watch_stdin):
        if self.server.attach(None) == 0:
            try:
                self.server.create_socket(None)
                reason = "unknown error"
            except GLib.Error as e:
                reason = e.message
            log(
                "ERROR",
                f"can't listen on RTSP port {self.port}: {reason}. Is another "
                "RTSP server running, such as a second broker (run-software "
                "while rov.service is running)?",
            )
            return 2
        for stream in self.streams:
            log(
                "INFO",
                f"serving rtsp://<Pi IP>:{self.port}/{stream['name']} "
                f"({stream['label']})",
            )
        GLib.timeout_add(CHECK_INTERVAL_MS, self._check_streams)
        for signum in (signal.SIGTERM, signal.SIGINT):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signum, self._quit)
        if watch_stdin:
            GLib.io_add_watch(
                GLib.IOChannel.unix_new(sys.stdin.fileno()),
                GLib.PRIORITY_DEFAULT,
                GLib.IOCondition.IN | GLib.IOCondition.HUP | GLib.IOCondition.ERR,
                self._on_stdin,
            )
        self.loop.run()
        log("INFO", "RTSP server stopped")
        return self.exit_code

    def _quit(self, *_args):
        self.loop.quit()
        return False

    def _on_stdin(self, _channel, condition):
        data = b""
        if condition & GLib.IOCondition.IN:
            try:
                data = os.read(sys.stdin.fileno(), 4096)
            except OSError:
                pass
        if data:
            return True  # nothing is ever sent on it; ignore
        self.loop.quit()  # the handler closed the pipe, or the broker is gone
        return False

    def _factory(self, stream):
        factory = GstRtspServer.RTSPMediaFactory()
        factory.set_launch(stream["launch"])
        factory.set_shared(True)
        factory.connect("media-constructed", self._on_media_constructed, stream)
        return factory

    def _on_client_connected(self, _server, client):
        ip = client.get_connection().get_ip()
        log("DEBUG", f"client {ip} connected")
        client.connect("closed", lambda _client: log("DEBUG", f"client {ip} left"))
        client.connect("pre-play-request", self._on_play_request)

    def _on_play_request(self, _client, context):
        """Works around a gst-rtsp-server bug, fixed in GStreamer 1.24.9: a
        second client starting to play a camera that a first client has only
        just started can crash the whole server ("gst_rtsp_media_get_rates:
        assertion failed"). So a play request is refused with 503, and the
        client retries, until frames have flowed since the previous one."""
        with self.lock:
            state = self.active.get(context.media)
        if state is None:
            return GstRtsp.RTSPStatusCode.OK
        previous = state.frames_at_last_play
        if previous is not None and state.frames < previous + 2:
            log(
                "DEBUG",
                f"{state.name}: camera still starting, asking a client to retry",
            )
            return GstRtsp.RTSPStatusCode.SERVICE_UNAVAILABLE
        state.frames_at_last_play = state.frames
        return GstRtsp.RTSPStatusCode.OK

    def _on_media_constructed(self, _factory, media, stream):
        state = CameraStream(stream["name"], media)
        with self.lock:
            self.active[media] = state
        payloader = media.get_element().get_by_name("pay0")
        payloader.get_static_pad("sink").add_probe(
            Gst.PadProbeType.BUFFER, self._on_frame, state
        )
        # Errors are caught as they're posted, in whichever thread posts them:
        # when a camera fails to open, gst-rtsp-server can remove its own bus
        # watch before that watch sees the error.
        bus = state.pipeline.get_bus()
        bus.enable_sync_message_emission()
        bus.connect("sync-message::error", self._on_error_message, state.name)
        media.connect("unprepared", self._on_media_unprepared)
        log("DEBUG", f"{state.name}: opening the camera")

    @staticmethod
    def _on_frame(_pad, _info, state):
        # Runs in GStreamer's streaming thread for every frame: keep it tiny.
        state.last_frame = time.monotonic()
        state.frames += 1
        return Gst.PadProbeReturn.OK

    def _on_media_unprepared(self, media):
        with self.lock:
            state = self.active.pop(media, None)
        if state is not None:
            log("DEBUG", f"{state.name}: camera closed after {state.frames} frames")

    def _on_error_message(self, _bus, message, name):
        # Runs in a GStreamer thread. gst-rtsp-server reacts to the error by
        # itself (the camera's stream ends and its clients are disconnected);
        # this only logs it, from the main loop.
        error, debug = message.parse_error()
        if error.message == STALL_ERROR:
            return  # posted by _end_stream, which has logged it already
        reason = re.search(r"reason (\S+)", debug or "")
        if error.message == "Internal data stream error." and (
            reason is None or reason.group(1) == "error"
        ):
            return  # the follow-up to an error that has already been posted
        GLib.idle_add(self._on_camera_error, name, error.message, debug)

    def _on_camera_error(self, name, message, debug):
        hint = explain(message, debug)
        self._say("WARNING", name, message + (f" ({hint})" if hint else ""))
        return False

    def _check_streams(self):
        now = time.monotonic()
        with self.lock:
            states = list(self.active.values())
        for state in states:
            if state.stopped_at is not None:
                if now - state.stopped_at > STOP_TIMEOUT_S:
                    log(
                        "ERROR",
                        f"{state.name}: the camera's stream didn't end; restarting "
                        "the RTSP server",
                    )
                    self.exit_code = EXIT_STUCK
                    self.loop.quit()
                    return False
                continue
            if state.last_frame is not None and not state.announced:
                state.announced = True
                self._announce(state)
            if now - (state.last_frame or state.opened) > self.stall_timeout_s:
                what = "stopped sending frames" if state.frames else "sent no frames"
                self._say(
                    "WARNING",
                    state.name,
                    f"camera {what} for {self.stall_timeout_s:g} s; disconnecting "
                    "its clients so they reconnect",
                )
                self._end_stream(state)
        return True

    def _announce(self, state):
        pad = state.media.get_element().get_by_name("pay0").get_static_pad("sink")
        caps = pad.get_current_caps()
        size = ""
        if caps is not None and caps.get_size():
            structure = caps.get_structure(0)
            has_width, width = structure.get_int("width")
            has_height, height = structure.get_int("height")
            has_rate, num, den = structure.get_fraction("framerate")
            if has_width and has_height:
                size = f" {width}x{height}"
            if has_rate and den:
                size += f" at {num / den:g} fps"
        self._say("INFO", state.name, f"streaming{size}")

    def _say(self, level, name, message):
        """Log a message about a camera, unless it just repeats the last one."""
        now = time.monotonic()
        last = self.last_logged.get(name)
        if last and last[0] == message and now - last[1] < REPEAT_LOG_AFTER_S:
            return
        log(level, f"{name}: {message}")
        self.last_logged[name] = (message, now)

    def _end_stream(self, state):
        """End a stalled camera's stream the way a camera error ends it, so
        gst-rtsp-server disconnects its clients and closes the camera, and the
        next client gets a freshly opened one. The error fails a client that's
        still waiting for the stream to start; the end-of-stream disconnects
        the ones already watching. (Disconnecting clients directly from here
        can deadlock gst-rtsp-server.)"""
        state.stopped_at = time.monotonic()
        error = GLib.Error.new_literal(
            Gst.ResourceError.quark(), STALL_ERROR, Gst.ResourceError.READ
        )
        state.pipeline.get_bus().post(
            Gst.Message.new_error(state.pipeline, error, "no frames from the camera")
        )
        state.pipeline.send_event(Gst.Event.new_eos())


def check_gstreamer():
    """Return what's missing for the server to run, or None."""
    if GST_IMPORT_ERROR is not None:
        return (
            f"GStreamer's Python bindings aren't available to {sys.executable} "
            f"({GST_IMPORT_ERROR}). {PROVISIONING}. Or set streaming.python in "
            "cameras.json to the Python that has them."
        )
    Gst.init(None)
    missing = sorted(
        f"{element} ({package})"
        for element, package in REQUIRED_ELEMENTS.items()
        if Gst.ElementFactory.find(element) is None
    )
    if missing:
        return f"GStreamer elements missing: {', '.join(missing)}. {PROVISIONING}."
    return None


def check_launch_lines(streams):
    """Return what's wrong with the first launch line that won't parse, or None."""
    for stream in streams:
        try:
            pipeline = Gst.parse_launch(stream["launch"])
        except GLib.Error as e:
            return f"{stream['name']}: bad pipeline {stream['launch']!r}: {e.message}"
        if pipeline.get_by_name("pay0") is None:
            return f"{stream['name']}: the pipeline has no payloader named pay0"
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description="RTSP server for the ROV cameras")
    parser.add_argument("--config-json", required=True)
    parser.add_argument("--watch-stdin", action="store_true")
    args = parser.parse_args(argv)
    try:
        config = json.loads(args.config_json)
    except ValueError as e:
        log("ERROR", f"bad --config-json: {e}")
        return 4
    required = {"port", "stall_timeout_s", "streams"}
    if not isinstance(config, dict) or required - set(config):
        log("ERROR", f"bad --config-json: needs {', '.join(sorted(required))}")
        return 4
    problem = check_gstreamer()
    if problem:
        log("ERROR", problem)
        return 3
    problem = check_launch_lines(config["streams"])
    if problem:
        log("ERROR", problem)
        return 4
    return CameraServer(config).run(args.watch_stdin)


if __name__ == "__main__":
    sys.exit(main())
