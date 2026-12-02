# --- STM32 UART reader (alternative to direct I2C) ---
try:
    import serial
    SERIAL_AVAILABLE = True
except ImportError:
    SERIAL_AVAILABLE = False

class STM32Reader:
    """
    Alternative to direct I2C. STM32 bridges the sensors to the Jetson over UART.
    Packet: IMU,qw,qx,qy,qz,ax,ay,az,gx,gy,gz[,depth_m]\\n
    """

    def __init__(self, port, state_config, stm32_config, baud=115200, timeout=0.1):
        if not SERIAL_AVAILABLE:
            raise RuntimeError("pyserial not installed - pip3 install pyserial")
        self._ser = serial.Serial(port, baudrate=baud, timeout=timeout)
        self._qw = 1.0; self._qx = self._qy = self._qz = 0.0
        self._ax = 0.0; self._ay = 0.0; self._az = state_config.get("GRAVITY", 9.81)
        self._gx = self._gy = self._gz = 0.0
        self._depth_m = 0.0
        self._has_depth = False
        self._good_packets = 0
        self._bad_packets  = 0
        self.HEADER = stm32_config.get("HEADER", "IMU")
        self.FIELDS = stm32_config.get("FIELDS", 11)
        self.FIELDS_DEPTH = stm32_config.get("FIELDS_DEPTH", 12)
        self._ser.reset_input_buffer()
        print(f"[OK] STM32 on {port} @ {baud} baud")

    def _poll(self):
        try:
            raw = self._ser.readline()
            if not raw:
                return False
            parts = raw.decode("ascii", errors="replace").strip().split(",")
            if parts[0] != self.HEADER or len(parts) not in (self.FIELDS, self.FIELDS_DEPTH):
                self._bad_packets += 1
                return False
            vals = [float(p) for p in parts[1:]]
            self._qw, self._qx, self._qy, self._qz = vals[0:4]
            self._ax, self._ay, self._az           = vals[4:7]
            self._gx, self._gy, self._gz           = vals[7:10]
            if len(parts) == self.FIELDS_DEPTH:
                self._depth_m   = vals[10]
                self._has_depth = True
            self._good_packets += 1
            return True
        except (ValueError, UnicodeDecodeError):
            self._bad_packets += 1
            return False

    def read_bno(self):
        self._poll()
        # no real cal status from stm32, just assume all good
        cal = {"accel": 3, "gyro": 3, "mag": 3}
        return [self._qw, self._qx, self._qy, self._qz], cal

    def read_icm(self):
        self._poll()
        return self._ax, self._ay, self._az, self._gx, self._gy, self._gz

    def read_depth(self):
        if not self._has_depth:
            return None
        return self._depth_m
