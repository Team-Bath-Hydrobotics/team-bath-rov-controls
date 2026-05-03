import json
from pathlib import Path
import time
import subprocess
import re
import gi
gi.require_version('Gst', '1.0')
from gi.repository import Gst, GLib

Gst.init(None)

DEFAULT_CAMERA_CONFIG = {
    "width": 1920,
    "height": 1080,
    "framerate": 30
}


class CameraStreamer:
    def __init__(self, logger):
        cameras_path = Path(__file__).resolve().parent / "cameras.json"
        with cameras_path.open("r") as f:
            camera_streamer_config = json.load(f)
            
        self.source_config = camera_streamer_config["cameras"]
        self.ip = camera_streamer_config["streaming"]["ip"]
        self.port = camera_streamer_config["streaming"]["port"]
        self.pipelines = []
        self.loop = GLib.MainLoop()
        self.logger = logger

    def run(self, stop_event):
        self.stop_event = stop_event
        sources = self.discover_sources()

        if not sources:
            self.logger.error("No valid cameras found")
            return

        for i, (src_name, src_config) in enumerate(sources):
            pipeline = self.create_pipeline(src_name, src_config, i)
            self.pipelines.append(pipeline)

        self.logger.info(f"Starting {len(self.pipelines)} pipelines")
        for p in self.pipelines:
            p.set_state(Gst.State.PLAYING)
            time.sleep(0.2)

        try:
            context = self.loop.get_context()
            while not stop_event.is_set():
                context.iteration(False)
                time.sleep(0.01)
        except Exception as e:
            self.logger.error(f"CameraStreamer Exception: {e}")
        finally:
            self.logger.info("Stopping camera pipelines...")
            self.stop()
    

    def stop(self):
        # Signal GLib to stop receiving events first
        if hasattr(self, "stop_event"):
            self.stop_event.set()

        # Stop pipelines
        for i, p in enumerate(self.pipelines):
            self.logger.info(f"Stopping pipeline {i}")
            p.set_state(Gst.State.NULL)

        # Drain pending GLib events
        ctx = GLib.MainContext.default()
        while ctx.pending():
            ctx.iteration(False)

        ctx.wakeup()

        # Quit loop
        self.loop.quit()

    def create_pipeline(self, source_str, source_config, i):
        src_type = source_str.split('_')[0]

        src_id = source_config.get("device_id")

        # STRICT: config is authoritative (no silent fallback hiding bugs)
        width = source_config.get("width")
        height = source_config.get("height")
        framerate = source_config.get("framerate")

        if None in (width, height, framerate):
            raise ValueError(f"Missing camera config for {source_str}: {source_config}")

        pipeline_str = self.build_pipeline(
            src_type=src_type,
            src_id=src_id,
            width=width,
            height=height,
            framerate=framerate,
            port=self.port + i
        )

        pipeline = Gst.parse_launch(pipeline_str)

        bus = pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message", self.on_message, i)

        return pipeline

    def on_message(self, bus, message, stream_id):
        msg_type = message.type

        if msg_type == Gst.MessageType.EOS:
            self.logger.info(f"[Stream {stream_id}] EOS received")

        elif msg_type == Gst.MessageType.ERROR:
            err, debug = message.parse_error()
            self.logger.error(f"[Stream {stream_id}] ERROR: {err}, {debug}")

            if stream_id < len(self.pipelines):
                self.pipelines[stream_id].set_state(Gst.State.NULL)

            if hasattr(self, "stop_event"):
                self.stop_event.set()
            
    def build_pipeline(self, src_type, src_id, width, height, framerate, port):
        fr = f"{framerate}/1"

        if src_type == "csi":
            # stereo HAT outputs composite frame already (side-by-side)
            return f"""
            libcamerasrc !
            video/x-raw,format=NV12,width={width},height={height},framerate={fr} !
            videoconvert !
            x264enc tune=zerolatency speed-preset=ultrafast key-int-max=15 bitrate=4000 intra-refresh=true byte-stream=true option-string="keyint=15:min:keyint=1:scenecut=0"!
            h264parse config-interval=1 !
            rtph264pay config-interval=1 pt=96 aggregate-mode=zero-latency !
            udpsink host={self.ip} port={port} sync=false async=false
            """

        elif src_type == "usb":
            if not src_id:
                raise ValueError("USB camera requires device_id")

            return f"""
            v4l2src device={src_id} !
            video/x-raw,width={width},height={height},framerate={fr} !
            videoconvert !
            x264enc tune=zerolatency speed-preset=ultrafast key-int-max=15 bitrate=4000 intra-refresh=true byte-stream=true option-string="keyint=15:min:keyint=1:scenecut=0"!
            h264parse config-interval=1 !
            rtph264pay config-interval=1 pt=96 aggregate-mode=zero-latency !
            udpsink host={self.ip} port={port} sync=false async=false
            """
        else:
            raise ValueError(f"Unknown source type: {src_type}")
            
    def discover_usb_devices(self):
        base_cmd = Path("/sys/class/video4linux")

        devices = []
        seen = set()

        for node in base_cmd.glob("video*"):
            dev = f"/dev/{node.name}"

            if dev in seen:
                continue
            seen.add(dev)

            name = self.get_v4l2_name(dev)

            # HARD FILTER: ignore Pi internal pipelines
            if self.is_internal_device(name, dev):
                continue

            if not self.is_real_capture_device(dev):
                continue

            devices.append({
                "device_id": dev,
                "name": name
            })

        return devices
        
    def is_internal_device(self, name, dev):
        blacklist = [
            "rp1-cfe",
            "pispbe",
            "rpi-hevc-dec",
            "rpi-jpeg-dec",
            "bcm2835-codec",
            "encoder",
            "decoder"
        ]

        return any(x in name for x in blacklist) or any(x in dev for x in blacklist)
        
    def get_v4l2_name(self, dev):
        try:
            out = subprocess.check_output(
                ["v4l2-ctl", "-d", dev, "--info"],
                stderr=subprocess.DEVNULL
            ).decode()

            for line in out.splitlines():
                if "Card type" in line:
                    return line.split(":", 1)[1].strip()
        except:
            pass

        return "unknown"
        
    def discover_csi(self):
        try:
            out = subprocess.check_output(
                ["rpicam-hello", "--list-cameras"]
            ).decode()
            return "imx" in out  # simple heuristic
        except:
            return False
    
    def is_real_capture_device(self, dev):
        try:
            out = subprocess.check_output(
                ["v4l2-ctl", "-d", dev, "--all"],
                stderr=subprocess.DEVNULL
            ).decode()

            caps_ok = "Video Capture" in out
            no_meta = "Metadata" not in out
            not_output = "Video Output" not in out

            # extra hard filter: must expose streaming formats
            has_format = "Format Video Capture" in out

            return caps_ok and no_meta and not_output and has_format

        except:
            return False
    
    def discover_sources(self):
        sources = []

        hardware = {
            "csi": self.discover_csi(),
            "usb": self.discover_usb_devices()
        }

        # CSI (config-driven)
        if hardware["csi"]:
            if "csi_0" in self.source_config:
                cfg = dict(self.source_config["csi_0"])
                sources.append(("csi_0", cfg))
                self.logger.info("[DISCOVERY] CSI camera matched to config")
        else:
            self.logger.warning("[DISCOVERY] No CSI camera found")

        # USB (config-driven binding)
        usb_devices = hardware["usb"]

        usb_index = 0
        for name, cfg in self.source_config.items():

            if cfg["type"] != "usb":
                continue

            if usb_index >= len(usb_devices):
                self.logger.warning(f"[DISCOVERY] No USB device for {name}")
                continue

            dev = usb_devices[usb_index]
            usb_index += 1

            cfg = dict(cfg)
            cfg["device_id"] = dev["device_id"]

            sources.append((name, cfg))

            self.logger.info(f"[DISCOVERY] USB matched: {dev['device_id']} -> {name}")

        return sources
        """
        Default encoder settings are not ideal for streaming.

        Add:

        nvv4l2h265enc bitrate=4000000 insert-sps-pps=true iframeinterval=30

        This improves:

        decoder robustness
        stream recovery
        
        CameraStreamer (single process)
        ├── Pipeline 0 (CSI)
        ├── Pipeline 1 (CSI)
        ├── Pipeline 2 (USB)
        ├── Pipeline 3 (USB)
        └── GLib MainLoop (drives everything)
        """
        
        """pipeline_jetson
        "csi":
        nvarguscamerasrc sensor-id={src_id} !
        video/x-raw(memory:NVMM), width={width}, height={height}, framerate={fr} !
        nvvidconv !
        nvv4l2h265enc bitrate=4000000 insert-sps-pps=true iframeinterval=30 !
        h265parse !
        mpegtsmux !
        udpsink host={self.ip} port={port}

        "usb":
        v4l2src device={src_id} !
        video/x-raw, width={width}, height={height}, framerate={fr} !
        videoconvert !
        nvvidconv !
        video/x-raw(memory:NVMM) !
        nvv4l2h265enc bitrate=4000000 insert-sps-pps=true iframeinterval=30 !
        h265parse !
        mpegtsmux !
        udpsink host={self.ip} port={port}
        """ 
