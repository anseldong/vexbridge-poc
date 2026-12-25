"""
Hardware-independent mock of the VEX IQ Gen 2 Python `vex` module
matching verified symbols in SDK IQ2_1_0_0_21/vexiq2/stubs/vex.py.
Used strictly for host-side simulation tests — zero hardware access.
"""

import sys
import types


class Ports:
    PORT1 = 0
    PORT2 = 1
    PORT3 = 2
    PORT4 = 3
    PORT5 = 4
    PORT6 = 5
    PORT7 = 6
    PORT8 = 7
    PORT9 = 8
    PORT10 = 9
    PORT11 = 10
    PORT12 = 11


class DirectionType:
    FORWARD = "FORWARD"
    REVERSE = "REVERSE"


class VelocityUnits:
    RPM = "RPM"
    PERCENT = "PERCENT"
    DPS = "DPS"


class BrakeType:
    COAST = "COAST"
    BRAKE = "BRAKE"
    HOLD = "HOLD"


class FontType:
    MONO12 = "MONO12"


PERCENT = "PERCENT"
MSEC = "MSEC"


class MockMotor:
    """Simulated VEX IQ Smart Motor recording every API call and configuration state."""

    instances: list["MockMotor"] = []

    def __init__(self, port: int, reversed_flag: bool = False):
        self.port = port
        self.reversed = bool(reversed_flag)
        self._installed = True
        self.max_torque_pct = 100
        self._velocity = 50
        self.stopping_mode = BrakeType.COAST
        self.is_spinning = False
        self.spin_dir = None
        self.spin_vel = 0
        self.spin_units = None
        self.last_stop_mode = None
        self.raise_on_stop = False
        self.calls: list[tuple] = []
        MockMotor.instances.append(self)

    def simulate_power_cycle(self) -> None:
        """Simulate unplug/replug resetting volatile motor RAM to 100% torque / COAST."""
        self.max_torque_pct = 100
        self._velocity = 50
        self.stopping_mode = BrakeType.COAST
        self.is_spinning = False
        self.spin_vel = 0

    def installed(self) -> bool:
        return self._installed

    def set_max_torque(self, value, units) -> None:
        self.calls.append(("set_max_torque", value, units))
        if units != PERCENT:
            raise AssertionError(f"Expected PERCENT units for set_max_torque, got {units!r}")
        self.max_torque_pct = value

    def set_stopping(self, mode) -> None:
        self.calls.append(("set_stopping", mode))
        if mode not in (BrakeType.COAST, BrakeType.BRAKE, BrakeType.HOLD):
            raise AssertionError(f"Invalid BrakeType for set_stopping: {mode!r}")
        self.stopping_mode = mode

    def spin(self, direction, velocity=None, units=VelocityUnits.RPM) -> None:
        if direction not in (DirectionType.FORWARD, DirectionType.REVERSE):
            raise AssertionError(f"Invalid DirectionType for spin: {direction!r}")
        if units not in (VelocityUnits.RPM, VelocityUnits.PERCENT, VelocityUnits.DPS):
            raise AssertionError(f"Invalid VelocityUnits for spin: {units!r}")
        actual_vel = self._velocity if velocity is None else velocity
        self.calls.append(("spin", direction, actual_vel, units))
        self.is_spinning = True
        self.spin_dir = direction
        self.spin_vel = actual_vel
        self.spin_units = units

    def stop(self, mode=None) -> None:
        self.calls.append(("stop", mode))
        if mode is not None and mode not in (BrakeType.COAST, BrakeType.BRAKE, BrakeType.HOLD):
            raise AssertionError(f"Invalid BrakeType for stop: {mode!r}")
        if self.raise_on_stop:
            raise RuntimeError("Simulated motor stop bus error")
        self.is_spinning = False
        self.spin_vel = 0
        if mode is not None:
            self.stopping_mode = mode
        self.last_stop_mode = self.stopping_mode


class MockTimer:
    def __init__(self):
        self.now_ms = 1000
        self.now_us = 1_000_000

    def system(self) -> int:
        return self.now_ms

    def system_high_res(self) -> int:
        return self.now_us

    def advance_ms(self, delta_ms: int) -> None:
        self.now_ms += delta_ms
        self.now_us += delta_ms * 1000


class MockScreen:
    def __init__(self):
        self.lines: list[str] = []

    def clear_screen(self) -> None:
        self.lines.clear()

    def set_font(self, _font) -> None:
        pass

    def set_cursor(self, _row: int, _col: int) -> None:
        pass

    def print(self, *args) -> None:
        self.lines.append(" ".join(str(a) for a in args))


class MockBrain:
    def __init__(self):
        self.timer = MockTimer()
        self.screen = MockScreen()


class MockThread:
    def __init__(self, target):
        self.target = target


def mock_wait(_ms, _units=MSEC) -> None:
    pass


def install_mock_vex() -> types.ModuleType:
    """Install a clean mock `vex` module in sys.modules for importing brain_drivetrain."""
    MockMotor.instances.clear()
    mod = types.ModuleType("vex")
    mod.Ports = Ports
    mod.DirectionType = DirectionType
    mod.VelocityUnits = VelocityUnits
    mod.BrakeType = BrakeType
    mod.FontType = FontType
    mod.PERCENT = PERCENT
    mod.MSEC = MSEC
    mod.Motor = MockMotor
    mod.Brain = MockBrain
    mod.Thread = MockThread
    mod.wait = mock_wait
    sys.modules["vex"] = mod
    return mod
