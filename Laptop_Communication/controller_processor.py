import ctypes
import sys
from typing import Optional
import pygame

DEADZONE = 0.05              # ignore very small stick movements

# ---- Axis/button mapping EDIT PER CONTROLLER) ----
#
# Pygame axis indices vary by controller/OS. Use the startup printout
# to see how many axes/buttons you have, then adjust these indices.
#
# Xbox controllers are exposed differently by Pygame's SDL backend on macOS
# and Windows. Keep the platform differences in one place rather than making
# callers know whether a control is an axis, button, or hat.
WINDOWS_MAPPING = {
    "axes": {"LX": 0, "LY": 1, "RX": 2, "RY": 3, "LT": 4, "RT": 5},
    "trigger_source": "axes",
    "bumpers": (4, 5),  # LB, RB
    "dpad_source": "hat",
    "dpad_hat": 0,
    "face_buttons": (0, 1, 2, 3),  # A, B, X, Y
}

MACOS_MAPPING = {
    # Xbox controller as exposed by the macOS SDL backend:
    # left stick 0/1, LT 2, right stick 3/4, RT 5.
    "axes": {"LX": 0, "LY": 1, "LT": 2, "RX": 3, "RY": 4, "RT": 5},
    "trigger_source": "axes",
    "bumpers": (11, 14),  # LB, RB
    "dpad_source": "buttons",
    "dpad_buttons": {
        "open": 10,
        "close": 7,
        "ccw": 8,
        "cw": 9,
    },
    "face_buttons": (0, 1, 5, 6),  # A, B, X, Y
}


def controller_mapping_for_platform(platform: Optional[str] = None) -> dict:
    """Return the Xbox/Pygame mapping for the current operating system."""
    return MACOS_MAPPING if (platform or sys.platform) == "darwin" else WINDOWS_MAPPING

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
        self.mapping = controller_mapping_for_platform()

    def read_triggers(self) -> tuple[float, float]:
        """Return independent left and right trigger axis values in [-1, 1]."""
        if self.mapping["trigger_source"] == "buttons":
            left_button, right_button = self.mapping["trigger_buttons"]
            return (
                float(self.get_button_safe(self.js, left_button)),
                float(self.get_button_safe(self.js, right_button)),
            )

        axes = self.mapping["axes"]
        left = self.get_axis_safe(self.js, axes["LT"])
        right = self.get_axis_safe(self.js, axes["RT"])
        return (
            self.apply_deadzone(left, DEADZONE),
            self.apply_deadzone(right, DEADZONE),
        )

    def read_bumpers(self) -> tuple[float, float]:
        """Return separate left and right bumper states."""
        left_button, right_button = self.mapping["bumpers"]
        return (
            float(self.get_button_safe(self.js, left_button)),
            float(self.get_button_safe(self.js, right_button)),
        )

    def read_velocity_vector(self) -> list[float]:
        """
        Read both sticks as [left-X, left-Y, right-X, right-Y].
        """
        pygame.event.pump()   # process internal events so axes update
        axes = self.mapping["axes"]

        # Linear:
        x = self.apply_deadzone(self.get_axis_safe(self.js, axes["LX"]), DEADZONE)
        y = self.apply_deadzone(self.get_axis_safe(self.js, axes["LY"]), DEADZONE)
        x = self.inv(x, INVERT["X"])
        y = self.inv(y, INVERT["Y"])

        # Angular:
        roll = self.apply_deadzone(self.get_axis_safe(self.js, axes["RX"]), DEADZONE)   # right stick X
        pitch = self.apply_deadzone(self.get_axis_safe(self.js, axes["RY"]), DEADZONE) # right stick Y
        pitch = self.inv(pitch, INVERT["PITCH"])
        roll = self.inv(roll, INVERT["ROLL"])

        return [x, y, roll, pitch]
    
    def read_dpad(self) -> tuple[float, float]:
        """Return raw D-pad X/Y values in [-1, 1]."""
        if self.mapping["dpad_source"] == "hat":
            dpad_x, dpad_y = self.get_hat_safe(self.js, self.mapping["dpad_hat"])
            return float(dpad_x), float(dpad_y)
        else:
            buttons = self.mapping["dpad_buttons"]
            dpad_x = float(
                self.get_button_safe(self.js, buttons["cw"])
                - self.get_button_safe(self.js, buttons["ccw"])
            )
            dpad_y = float(
                self.get_button_safe(self.js, buttons["open"])
                - self.get_button_safe(self.js, buttons["close"])
            )
            return dpad_x, dpad_y

    def read_face_buttons(self) -> tuple[float, float, float, float]:
        """Return the raw A, B, X, and Y face-button states."""
        return tuple(float(self.get_button_safe(self.js, button)) for button in self.mapping["face_buttons"])

    def read_full_command(self) -> list[float]:
        sticks = self.read_velocity_vector()
        left_trigger, right_trigger = self.read_triggers()
        left_bumper, right_bumper = self.read_bumpers()
        dpad_x, dpad_y = self.read_dpad()
        face_buttons = self.read_face_buttons()

        # [left-X, left-Y, right-X, right-Y, LT, RT, LB, RB,
        #  dpad-X, dpad-Y, A, B, X, Y]
        return sticks + [
            left_trigger,
            right_trigger,
            left_bumper,
            right_bumper,
            dpad_x,
            dpad_y,
            *face_buttons,
        ]
    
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
