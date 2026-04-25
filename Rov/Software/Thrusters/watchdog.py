from utils import angle_between
# --- watchdog ---

class Watchdog:
    def __init__(self, config):
        self.WATCHDOG_DEG  = config.get("WATCHDOG_DEG", 15.0)
        self.WATCHDOG_TIME = config.get("WATCHDOG_TIME", 3.0)
        self._start   = None
        self.triggered = False

    def check(self, q_fused, q_bno, t):
        div = angle_between(q_fused, q_bno)
        if div > self.WATCHDOG_DEG:
            if self._start is None:
                self._start = t
            elif (t - self._start) > self.WATCHDOG_TIME and not self.triggered:
                self.triggered = True
                print(f"\n\033[1;31m[WATCHDOG] diverged {div:.1f}deg for "
                      f">{self.WATCHDOG_TIME}s - check sensor!\033[0m")
        else:
            if self.triggered:
                print(f"\n\033[32m[WATCHDOG] resolved ({div:.1f}deg)\033[0m")
                self.triggered = False
            self._start = None
        return div, self.triggered

