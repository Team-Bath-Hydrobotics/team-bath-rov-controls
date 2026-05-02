import json
from pathlib import Path
from time import time

import gi
gi.require_version('Gst', '1.0')
from gi.repository import Gst, GLib

Gst.init(None)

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
        for i, (src_name, src_config) in enumerate(self.source_config.items()):
            pipeline = self.create_pipeline(src_name, src_config, i)
            self.pipelines.append(pipeline)

        self.logger.info("Starting all pipelines...")
        for p in self.pipelines:
            p.set_state(Gst.State.PLAYING)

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

    def create_pipeline(self, source_str, source_config, i): #encode using gst

        pipeline_str = self.build_pipeline(
            src_type=source_str.split('_')[0],
            src_id=source_config["device_id"],
            width=source_config["width"],
            height=source_config["height"],
            framerate=source_config["framerate"],
            port = self.port + i
        )
        pipeline = Gst.parse_launch(pipeline_str)

        bus = pipeline.get_bus()
        bus.add_signal_watch() # integrates gstreamer into glib main loop, letting callbacks fire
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
            return f"""
            libcamerasrc !
            video/x-raw,width={width},height={height},framerate={fr} !
            videoconvert !
            openh264enc bitrate=4000000 complexity=low !
            h264parse config-interval=1 !
            rtph264pay config-interval=1 pt=96 !
            udpsink host={self.ip} port={port} sync=false
            """

        elif src_type == "usb":
            return f"""
            v4l2src device={src_id} !
            video/x-raw,width={width},height={height},framerate={fr} !
            videoconvert !
            openh264enc bitrate=4000000 complexity=low !
            h264parse config-interval=1 !
            rtph264pay config-interval=1 pt=96 !
            udpsink host={self.ip} port={port} sync=false
            """
    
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
