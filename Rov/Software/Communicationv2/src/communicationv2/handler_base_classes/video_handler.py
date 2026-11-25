class VideoHandler:
    """
    Video from the ROV cameras or a simulator. The ROV broker creates it when it
    starts, closes it when it stops, and does nothing else with it.

    Subclasses do the streaming. On its own this does nothing; camera_streamer.py
    still streams the video for now.
    """

    def __init__(self, logger):
        self.logger = logger

    def start(self, stop_event) -> None:
        """Start video work. Base handlers have no video source."""

    def close(self) -> None:
        """Called once when the broker stops."""
