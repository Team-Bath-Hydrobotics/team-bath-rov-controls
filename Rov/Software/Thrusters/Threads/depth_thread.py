import threading
import time

class DepthThread(threading.Thread):
    def __init__(self, reader, depth_filter, DEPTH_RATE_HZ):
        super().__init__(daemon=True, name="Depth")
        self._reader = reader
        self._filter = depth_filter
        self._dt     = 1.0 / DEPTH_RATE_HZ
        self._halt   = threading.Event()
        self._last_raw = 0.0
        self._rlock  = threading.Lock()

    def last_raw_depth(self):
        with self._rlock:
            return self._last_raw

    def stop(self):
        self._halt.set()

    def run(self):
        while not self._halt.is_set():
            t0 = time.monotonic()
            d = self._reader.read()
            if d is not None:
                with self._rlock:
                    self._last_raw = d
                self._filter.update(d, time.monotonic())
            sleep = self._dt - (time.monotonic() - t0)
            if sleep > 0:
                time.sleep(sleep)
