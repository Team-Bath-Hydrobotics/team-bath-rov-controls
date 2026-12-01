import ctypes
import sys
import pygame

DEADZONE = 0.05              # ignore very small stick movements

# ---- Axis/button mapping EDIT PER CONTROLLER) ----
#
# Pygame axis indices vary by controller/OS. Use the startup printout
# to see how many axes/buttons you have, then adjust these indices.
#
# Xbox controller defaults (Pygame on Windows):
#   Left stick:   LX=0, LY=1
#   Right stick:  RX=2, RY=3
#   Triggers:     LT=4, RT=5
#   Bumpers:      LB=4, RB=5
#   D-pad:        hat 0
#
AXIS = {
    "LX": 0,   # left stick horizontal  (strafe left/right)  -> X
    "LY": 1,   # left stick vertical    (forward/back)       -> Y

    "RX": 2,   # right stick horizontal (roll)                -> RX
    "RY": 3,   # right stick vertical   (pitch)              -> RY

    "LT_AXIS": 4,
    "RT_AXIS": 5,
}

BUTTON_YAW_LEFT = 4   # Xbox LB
BUTTON_YAW_RIGHT = 5  # Xbox RB
DPAD_HAT = 0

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
    "ROLL": True,
    "PITCH": True,  # set True to make stick-up = pitch-up
    "YAW": True,
}

class ControllerProcessor:
    """
    Reads controller state and maps it to a nine-value ROV command.
    left stick x is left right, up down is y forward back
    right stick is ry and rz respectively for pitch and yaw
    r1 is roll right r2 is roll left 
    left and right triggers are sent independently.
    """
    def __init__(self):
        self.js = self.init_joystick()

    def read_triggers(self) -> tuple[float, float]:
        """Return independent left and right trigger axis values in [-1, 1]."""
        left = self.get_axis_safe(self.js, AXIS["LT_AXIS"])
        right = self.get_axis_safe(self.js, AXIS["RT_AXIS"])
        return (
            self.apply_deadzone(left, DEADZONE),
            self.apply_deadzone(right, DEADZONE),
        )

    def read_yaw(self) -> float:
        """Returns yaw command RZ in [-1, 1]."""
        left = self.get_button_safe(self.js, BUTTON_YAW_LEFT)
        right = self.get_button_safe(self.js, BUTTON_YAW_RIGHT)
        y = (right - left) * YAW_BUTTON_VALUE
        return self.inv(float(y), INVERT["YAW"])

    def read_velocity_vector(self) -> list[float]:
        """
        Read current joystick state and map to [X, Y, RX, RY, RZ] in [-1, 1].
        """
        pygame.event.pump()   # process internal events so axes update

        # Linear:
        x = self.apply_deadzone(self.get_axis_safe(self.js, AXIS["LX"]), DEADZONE)
        y = self.apply_deadzone(self.get_axis_safe(self.js, AXIS["LY"]), DEADZONE)
        x = self.inv(x, INVERT["X"])
        y = self.inv(y, INVERT["Y"])

        # Angular:
        roll = self.apply_deadzone(self.get_axis_safe(self.js, AXIS["RX"]), DEADZONE)   # right stick X
        pitch = self.apply_deadzone(self.get_axis_safe(self.js, AXIS["RY"]), DEADZONE) # right stick Y
        yaw = self.read_yaw()

        pitch = self.inv(pitch, INVERT["PITCH"])
        roll = self.inv(roll, INVERT["ROLL"])

        # [X, Y, RX, RY, RZ] = [strafe, forward, roll, pitch, yaw]
        return [x, y, roll, pitch, yaw]
    
    def read_gripper(self) -> tuple[float, float]:
        """
        Returns (grip, wrist) in [-1, 1]
        grip:  +1 open, -1 close
        wrist: +1 ClockWise,    -1 CounterClockWise
        """

        dpad_x, dpad_y = self.get_hat_safe(self.js, DPAD_HAT)
        grip = float(dpad_y)  # up=open (+1), down=close (-1)
        wrist = float(dpad_x)  # right=CW (+1), left=CCW (-1)

        return grip, wrist

    def read_full_command(self) -> list[float]:
        base = self.read_velocity_vector()  # [X, Y, RX, RY, RZ]
        left_trigger, right_trigger = self.read_triggers()
        grip, wrist = self.read_gripper()

        # [X, Y, LT, RT, RX, RY, RZ, grip, wrist]
        return base[:2] + [left_trigger, right_trigger] + base[2:] + [grip, wrist]
    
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

    def get_hat_safe(self, js: pygame.joystick.Joystick, index: int) -> tuple[int, int]:
        """Return D-pad (x, y), or (0, 0) if the controller has no such hat."""
        if 0 <= index < js.get_numhats():
            return js.get_hat(index)
        return (0, 0)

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
