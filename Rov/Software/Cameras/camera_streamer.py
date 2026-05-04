import json
from pathlib import Path
import time
import subprocess
import re
import gi
gi.require_version('Gst', '1.0')
gi.require_version('GstRtspServer', '1.0')
from gi.repository import Gst, GLib, GstRtspServer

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
        
        self.server = GstRtspServer.RTSPServer()
        self.mounts = self.server.get_mount_points()
        self.server.set_service(f"{self.port}")

    def run(self, stop_event):
        self.stop_event = stop_event
        sources = self.discover_sources()

        if not sources:
            self.logger.error("No valid cameras found")
            return
        for name, cfg in sources:
            self.add_rtsp_stream(name, cfg)

        self.server.attach(None)

        self.logger.info("RTSP server running")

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
            
    def add_rtsp_stream(self, name, cfg):
        width = cfg["width"]
        height = cfg["height"]
        framerate = cfg["framerate"]
        src_type = name.split("_")[0]
        device = cfg.get("device_id")
        fmt = cfg.get("format", "mjpeg")

        pipeline = self.build_pipeline(src_type, device, width, height, framerate, fmt)

        factory = GstRtspServer.RTSPMediaFactory()
        factory.set_shared(True)              # KEY: single pipeline instance
        factory.set_eos_shutdown(False)       # prevent restart loops
        factory.set_latency(100)              # stabilises jitter buffer
        factory.set_buffer_size(4096)

        mount_path = f"/{name}"
        self.mounts.add_factory(mount_path, factory)

        self.logger.info(f"RTSP stream added: rtsp://<pi-ip>:{self.port}{mount_path}")


    def stop(self):
        self.logger.info("Stopping RTSP server")
        self.loop.quit()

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
            
    def build_pipeline(self, src_type, src_id, width, height, framerate, fmt):
        fr = f"{framerate}/1"

        if src_type == "csi":
            return f"""
            ( libcamerasrc !
            video/x-raw,format=NV12,width={width},height={height},framerate={fr} !
            v4l2convert !
            v4l2h264enc bitrate=4000000 control-rate=1 iframe-period=30 !
            h264parse config-interval=1 !
            rtph264pay name=pay0 pt=96 config-interval=1 )
            """

        elif src_type == "usb":

            if fmt == "h264":
                return f"""
                ( v4l2src device={src_id} is-live=true do-timestamp=true !
                video/x-h264,stream-format=byte-stream,width={width},height={height},framerate={fr} !
                h264parse config-interval=1 !
                rtph264pay name=pay0 pt=96 config-interval=1 )
                """

            elif fmt == "mjpeg":
                return f"""
                ( v4l2src device={src_id} is-live=true do-timestamp=true !
                image/jpeg,width={width},height={height},framerate={fr} !
                jpegdec !
                videoconvert !
                v4l2h264enc bitrate=2000000 control-rate=1 iframe-period=30 !
                h264parse config-interval=1 !
                rtph264pay name=pay0 pt=96 config-interval=1 )
                """

            else:
                raise ValueError(f"Unsupported format: {fmt}")

        else:
            raise ValueError(f"Unknown source type: {src_type}")
    
    def get_device_format(self, dev):
        try:
            out = subprocess.check_output(
                ["v4l2-ctl", "-d", dev, "--all"],
                stderr=subprocess.DEVNULL
            ).decode()

            if "Pixel Format      : 'H264'" in out:
                return "h264"
            elif "Pixel Format      : 'MJPG'" in out:
                return "mjpeg"
        except:
            pass

        return "unknown"
    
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
                "name": name,
                "format": self.get_device_format(dev)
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
            return caps_ok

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
        usb_devices.sort(key=lambda d: 0 if d["format"] == "h264" else 1)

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
            cfg["format"] = dev["format"]

            sources.append((name, cfg))

            self.logger.info(f"[DISCOVERY] USB matched: {dev['device_id']} -> {name}")

        return sources
        """
        
                        ( v4l2src device={src_id} is-live=true do-timestamp=true !
                        video/x-h264,stream-format=byte-stream,width={width},height={height},framerate={fr} !
                        h264parse config-interval=1 !
                        rtph264pay name=pay0 pt=96 config-interval=1 )
                        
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
