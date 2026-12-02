import time
import math
try:
    import ms5837
    DEPTH_AVAILABLE = True
except ImportError:
    print("[WARN] ms5837 not found, Bar10 will use mock")
    DEPTH_AVAILABLE = False
# --- depth sensor readers ---

class Bar10:
    """Bar10 via ms5837."""
    def __init__(self):
        self.dev = ms5837.MS5837_30BA()
        if not self.dev.init():
            raise RuntimeError("Bar10 init failed - check I2C wiring")
        # freshwater for pool, switch to DENSITY_SALTWATER for sea
        self.dev.setFluidDensity(ms5837.DENSITY_FRESHWATER)
        print("[OK] Bar10 depth sensor")

    def read(self):
        try:
            if self.dev.read():
                return float(self.dev.depth())
            return None
        except Exception as e:
            print(f"[WARN] Bar10 read error: {e}")
            return None


class MockBar10:
    """Descend, hover, ascend."""
    def __init__(self):
        self._t0 = time.monotonic()
        print("[MOCK] Bar10 - simulating descent/hover/ascent profile")

    def read(self):
        import random
        t = time.monotonic() - self._t0
        if t < 10:
            true_depth = 0.2 * t
        elif t < 20:
            true_depth = 2.0 + 0.05*math.sin(0.5*t)
        else:
            true_depth = 2.0 - 0.15 * (t - 20)
        return max(0.0, true_depth + random.gauss(0, 0.002))
