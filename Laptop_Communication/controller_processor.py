import ctypes
import sys
import pygame

DEADZONE = 0.05              # ignore very small stick movements

# ---- Axis/button mapping EDIT PER CONTROLLER) ----
#
# Pygame axis indices vary by controller/OS. Use the startup printout
# to see how many axes/buttons you have, then adjust these indices.
#
# Common-ish defaults:
#   Left stick:   LX=0, LY=1
#   Right stick:  RX=2, RY=3
#   Triggers:     LT=4, RT=5   (sometimes a *single* trigger axis exists instead)
#
AXIS = {
    "LX": 0,   # left stick horizontal  (strafe left/right)  -> X
    "LY": 1,   # left stick vertical    (forward/back)       -> Y

    "RX": 2,   # right stick horizontal (roll)                -> RX
    "RY": 3,   # right stick vertical   (pitch)              -> RY

    # Up/down options:
    # - If separate trigger axes: set LT_AXIS and RT_AXIS and keep TRIGGERS_COMBINED=False
    # - If single combined trigger axis: set COMBINED_TRIGGER_AXIS and set TRIGGERS_COMBINED=True
    "LT_AXIS": 4,
    "RT_AXIS": 5,
    "COMBINED_TRIGGER_AXIS": 4,
}

TRIGGERS_COMBINED = False
# If TRIGGERS_COMBINED=True, choose whether pushing "down" should be positive or negative.
COMBINED_TRIGGER_INVERT = False

BUTTON_YAW_LEFT = 9   # e.g. LB
BUTTON_YAW_RIGHT = 10  # e.g. RB
BUTTON_OPEN_GRIPPER = 11 # e.g. DPAD up
BUTTON_CLOSE_GRIPPER = 12 # e.g. DPAD down
BUTTON_CCW_WRIST = 13 # e.g. DPAD left
BUTTON_CW_WRIST = 14 # e.g. DPAD right

YAW_BUTTON_VALUE = 1.0  # output when pressed


def allow_macos_controller_discovery() -> None:
    """Give macOS GameController time to publish USB controllers to SDL."""
    if sys.platform != "darwin":
        return

    core_foundation = ctypes.CDLL(
        "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
    )
    core_foundation.CFRunLoopRunInMode.argtypes = (
        ctypes.c_void_p,
        ctypes.c_double,
        ctypes.c_bool,
    )
    core_foundation.CFRunLoopRunInMode.restype = ctypes.c_int
    default_mode = ctypes.c_void_p.in_dll(core_foundation, "kCFRunLoopDefaultMode")
    core_foundation.CFRunLoopRunInMode(default_mode, 1.0, False)

# Inversions (set True if your axes feel backwards)
INVERT = {
    "X": False,
    "Y": False,    # set True to make forward positive
    "Z": False,
    "ROLL": True,
    "PITCH": True,  # set True to make stick-up = pitch-up
    "YAW": True,
}

class ControllerProcessor:
    """
    Reads joystick state and maps to velocity vector [X, Y, Z, RX, RY, RZ] in [-1, 1].
    left stick x is left right, up down is y forward back
    right stick is ry and rz respectively for pitch and yaw
    r1 is roll right r2 is roll left 
    r2 is z up, l2 is z down
    """
    def __init__(self):
        self.js = self.init_joystick()

    def read_up_down(self) -> float:
        """
        Returns Z in [-1, 1].
        """
        if TRIGGERS_COMBINED:
            z = self.get_axis_safe(self.js, AXIS["COMBINED_TRIGGER_AXIS"])
            z = self.inv(z, COMBINED_TRIGGER_INVERT)
            return self.apply_deadzone(z, DEADZONE)

        lt = self.get_axis_safe(self.js, AXIS["LT_AXIS"])
        rt = self.get_axis_safe(self.js, AXIS["RT_AXIS"])

        # Some drivers give LT/RT in [-1,1] where released is -1, pressed is +1.
        # Others give [0,1], put into [-1,1].
        z = (rt - lt) * 0.5
        z = max(-1.0, min(1.0, z))
        return self.apply_deadzone(z, DEADZONE)

    def read_yaw(self) -> float:
        """Returns yaw command RZ in [-1, 1]."""
        left = self.get_button_safe(self.js, BUTTON_YAW_LEFT)
        right = self.get_button_safe(self.js, BUTTON_YAW_RIGHT)
        y = (right - left) * YAW_BUTTON_VALUE
        return self.inv(float(y), INVERT["YAW"])

    def read_velocity_vector(self) -> list[float]:
        """
        Read current joystick state and map to [X, Y, Z, RX, RY, RZ] in [-1, 1].
        """
        pygame.event.pump()   # process internal events so axes update

        # Linear:
        x = self.apply_deadzone(self.get_axis_safe(self.js, AXIS["LX"]), DEADZONE)
        y = self.apply_deadzone(self.get_axis_safe(self.js, AXIS["LY"]), DEADZONE)
        z = self.read_up_down()
        x = self.inv(x, INVERT["X"])
        y = self.inv(y, INVERT["Y"])
        z = self.inv(z, INVERT["Z"])

        # Angular:
        roll = self.apply_deadzone(self.get_axis_safe(self.js, AXIS["RX"]), DEADZONE)   # right stick X
        pitch = self.apply_deadzone(self.get_axis_safe(self.js, AXIS["RY"]), DEADZONE) # right stick Y
        yaw = self.read_yaw()

        pitch = self.inv(pitch, INVERT["PITCH"])
        roll = self.inv(roll, INVERT["ROLL"])

        # Vector order: [X, Y, Z, RX, RY, RZ] = [strafe, forward, up, roll, pitch, yaw]
        return [x, y, z, roll, pitch, yaw]
    
    def read_gripper(self) -> tuple[float, float]:
        """
        Returns (grip, wrist) in [-1, 1]
        grip:  +1 close, -1 open
        wrist: +1 ClockWise,    -1 CounterClockWise
        """

        open_gripper = self.get_button_safe(self.js, BUTTON_OPEN_GRIPPER)
        close_gripper = self.get_button_safe(self.js, BUTTON_CLOSE_GRIPPER)
        ccw_wrist = self.get_button_safe(self.js, BUTTON_CCW_WRIST)
        cw_wrist = self.get_button_safe(self.js, BUTTON_CW_WRIST)

        grip = (open_gripper - close_gripper) * 1.0
        grip = max(-1.0, min(1.0, grip))
        wrist = (cw_wrist - ccw_wrist) * 1.0
        wrist = max(-1.0, min(1.0, wrist))

        return grip, wrist

    def read_full_command(self) -> list[float]:
        base = self.read_velocity_vector()  # [X, Y, Z, RX, RY, RZ]
        grip, wrist = self.read_gripper()

        # Extend to 8-DOF command
        return base + [grip, wrist]
    
    def apply_deadzone(self, value: float, dz: float) -> float:
        """Zero small values to remove noise."""
        return 0.0 if abs(value) < dz else value


    def get_axis_safe(self, js: pygame.joystick.Joystick, index: int) -> float:
        """Return axis value or 0.0 if index is out of range."""
        if 0 <= index < js.get_numaxes():
            return js.get_axis(index)
        return 0.0

    def get_button_safe(self, js: pygame.joystick.Joystick, index: int) -> int:
        """Return button state (0 or 1), or 0 if index is out of range."""
        if 0 <= index < js.get_numbuttons():
            return js.get_button(index)
        return 0

    def inv(self, value: float, flag: bool) -> float:
        """Return value or -value based on flag."""
        return -value if flag else value
    
    def init_joystick(self) -> pygame.joystick.Joystick:
        pygame.init()
        allow_macos_controller_discovery()
        pygame.joystick.init()

        if pygame.joystick.get_count() < 1:
            print("No joystick/gamepad detected. Please plug one in.", file=sys.stderr)
            sys.exit(1)

        js = pygame.joystick.Joystick(0)
        js.init()

        print(f"Using joystick: {js.get_name()}")
        print(f"  Axes:    {js.get_numaxes()}")
        print(f"  Buttons: {js.get_numbuttons()}")
        print(f"  Hats:    {js.get_numhats()}")
        print("Tip: move one control at a time and watch the debug print (enable below) to identify indices.")

        return js
    
    def debug_joystick_details(self, vector) -> str:
        """Return a string with joystick details for debugging."""
        axes = [f"{i}:{self.js.get_axis(i):+0.3f}" for i in range(self.js.get_numaxes())]
        buttons = [f"{i}:{self.js.get_button(i)}" for i in range(self.js.get_numbuttons())]
        hats = [f"{i}:{self.js.get_hat(i)}" for i in range(self.js.get_numhats())]
        print("axes:", " ".join(axes))
        print("btns:", " ".join(buttons))
        print("hats:", " ".join(hats))
        print("vec: ", " ".join(f"{v:+0.3f}" for v in vector))
        print("-" * 60)
