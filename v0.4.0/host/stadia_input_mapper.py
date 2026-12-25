#!/usr/bin/env python3
"""
VEXBridge Phase 3B — Google Stadia Controller Input Mapper & Normalizer

Empirically verified hardware mapping (Phase 3A):
  Controller : Google LLC — Stadia Controller rev. A (USB wired)
  VID / PID  : 0x18D1 / 0x9400
  SDL2 GUID  : 030068bad11800000094000000016800
  Axes (6)   : 0=LX (+R), 1=LY (-Up), 2=RX (+R), 3=RY (-Up),
               4=L2 (-1 rest, +1 pressed), 5=R2 (-1 rest, +1 pressed)
  Buttons(17): 0=A, 1=B, 2=X, 3=Y, 4=Options, 5=Stadia, 6=Menu,
               7=L3, 8=R3, 9=L1, 10=R1, 11-14=D-pad, 15=Capture, 16=Assistant

Split-Arcade Mixing Equations:
  forward    = normalize_stick_axis(raw_axis_1, invert=True,  deadband=0.08)   # [-1.0, +1.0]
  turn       = normalize_stick_axis(raw_axis_2, invert=False, deadband=0.08)   # [-1.0, +1.0]
  left_norm  = clamp(forward + turn, -1.0, +1.0)
  right_norm = clamp(forward - turn, -1.0, +1.0)
  left_pct   = clamp_int(round(left_norm  * 100), -100, +100)
  right_pct  = clamp_int(round(right_norm * 100), -100, +100)

Triggers (L2/R2) are NOT mapped to drive commands in Phase 3B. An explicit
TriggerInitGuard treats SDL2's synthetic pre-HID 0.0 reading as invalid (None)
until a real HID report establishes resting state near -1.0.
"""

import os
from dataclasses import dataclass, field
from typing import Optional

os.environ.setdefault("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

# Verified Phase 3A constants
STADIA_EXPECTED_GUID = "030068bad11800000094000000016800"

AXIS_LEFT_X = 0
AXIS_LEFT_Y = 1
AXIS_RIGHT_X = 2
AXIS_RIGHT_Y = 3
AXIS_L2 = 4
AXIS_R2 = 5

BTN_A = 0
BTN_B = 1
BTN_X = 2
BTN_Y = 3
BTN_OPTIONS = 4
BTN_STADIA = 5
BTN_MENU = 6
BTN_L3 = 7
BTN_R3 = 8
BTN_L1 = 9
BTN_R1 = 10
BTN_DPAD_UP = 11
BTN_DPAD_DOWN = 12
BTN_DPAD_LEFT = 13
BTN_DPAD_RIGHT = 14
BTN_CAPTURE = 15
BTN_ASSISTANT = 16


@dataclass(frozen=True)
class StadiaMapperConfig:
    expected_guid: str = STADIA_EXPECTED_GUID
    deadband: float = 0.08
    rearm_center_threshold: float = 0.08
    trigger_rest_threshold: float = -0.80
    forward_axis: int = AXIS_LEFT_Y
    forward_invert: bool = True
    turn_axis: int = AXIS_RIGHT_X
    turn_invert: bool = False
    estop_primary_button: int = BTN_B
    estop_backup_button: int = BTN_STADIA
    rearm_button: int = BTN_MENU


# ---------------------------------------------------------------------------
# Pure Normalization, Deadband, Mixing & Trigger-Init Math
# ---------------------------------------------------------------------------

def clamp(value: float, lo: float = -1.0, hi: float = 1.0) -> float:
    if value < lo:
        return lo
    if value > hi:
        return hi
    return float(value)


def apply_deadband(value: float, deadband: float = 0.08) -> float:
    """
    Clamp to [-1.0, 1.0], zero values with |v| <= deadband, and linearly rescale
    the remaining [deadband, 1.0] range to [0.0, 1.0] for smooth control.
    """
    v = clamp(value, -1.0, 1.0)
    if deadband < 0.0 or deadband >= 1.0:
        raise ValueError(f"deadband must be in [0.0, 1.0), got {deadband}")
    mag = abs(v)
    if mag <= deadband:
        return 0.0
    scaled = (mag - deadband) / (1.0 - deadband)
    return scaled if v > 0.0 else -scaled


def normalize_stick_axis(raw: float, invert: bool = False, deadband: float = 0.08) -> float:
    """Invert (if requested), clamp to [-1.0, 1.0], and apply deadband."""
    v = -float(raw) if invert else float(raw)
    return apply_deadband(v, deadband=deadband)


def mix_arcade_drive(forward: float, turn: float) -> tuple[int, int]:
    """
    Split-arcade drive mixer with proportional saturation scaling:
      left_raw  = forward + turn
      right_raw = forward - turn
    If either output exceeds [-1.0, +1.0], both outputs are scaled down
    proportionally to preserve their left:right ratio within [-100, 100].
    """
    fwd = clamp(forward, -1.0, 1.0)
    trn = clamp(turn, -1.0, 1.0)
    left_raw = fwd + trn
    right_raw = fwd - trn
    max_mag = max(abs(left_raw), abs(right_raw))
    if max_mag > 1.0:
        left_raw /= max_mag
        right_raw /= max_mag
    left_pct = max(-100, min(100, int(round(left_raw * 100.0))))
    right_pct = max(-100, min(100, int(round(right_raw * 100.0))))
    return left_pct, right_pct


def are_sticks_centered(
    raw_lx: float,
    raw_ly: float,
    raw_rx: float,
    raw_ry: float,
    threshold: float = 0.08,
) -> bool:
    """True only if ALL 4 analog stick axes are within +/-threshold of 0.0."""
    return (
        abs(raw_lx) <= threshold
        and abs(raw_ly) <= threshold
        and abs(raw_rx) <= threshold
        and abs(raw_ry) <= threshold
    )


class TriggerInitGuard:
    """
    Guards against SDL2's macOS pre-HID quirk where triggers report 0.0
    (which would decode as 50% pressed) until the first physical HID packet
    establishes their real resting state near -1.0.
    """

    def __init__(self, rest_threshold: float = -0.80):
        self.rest_threshold = rest_threshold
        self.initialized = False

    def reset(self) -> None:
        self.initialized = False

    def update(self, raw_value: float) -> Optional[float]:
        """
        Return normalized trigger value in [0.0, 1.0] once resting state near -1.0
        has been observed; otherwise return None (invalid / uninitialized).
        """
        v = clamp(raw_value, -1.0, 1.0)
        if not self.initialized:
            if v <= self.rest_threshold:
                self.initialized = True
            else:
                return None
        return clamp((v + 1.0) / 2.0, 0.0, 1.0)


@dataclass
class ControllerSnapshot:
    connected: bool
    instance_id: Optional[int] = None
    guid: Optional[str] = None
    name: Optional[str] = None
    disconnected_event: bool = False
    reconnected_event: bool = False

    raw_left_x: float = 0.0
    raw_left_y: float = 0.0
    raw_right_x: float = 0.0
    raw_right_y: float = 0.0
    raw_l2: float = 0.0
    raw_r2: float = 0.0

    forward: float = 0.0
    turn: float = 0.0
    left_pct: int = 0
    right_pct: int = 0

    l2_norm: Optional[float] = None
    r2_norm: Optional[float] = None
    triggers_initialized: bool = False
    sticks_centered: bool = True

    btn_b_pressed: bool = False
    btn_stadia_pressed: bool = False
    btn_menu_pressed: bool = False

    btn_b_rising: bool = False
    btn_stadia_rising: bool = False
    btn_menu_rising: bool = False

    rejected_devices: list[dict] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Live pygame Controller Manager (GUID-verified, instance_id-tracked)
# ---------------------------------------------------------------------------

class StadiaInputMapper:
    """
    Manages a GUID-verified Google Stadia Controller via pygame 2.6.1.
    - Identifies controller strictly by SDL2 GUID (rejects unexpected GUIDs).
    - Tracks the active joystick by SDL `instance_id` (not device index 0).
    - Handles JOYDEVICEREMOVED and JOYDEVICEADDED hot-plug events cleanly.
    """

    def __init__(self, config: Optional[StadiaMapperConfig] = None, pygame_module=None):
        self.config = config or StadiaMapperConfig()
        self._pg = pygame_module
        self._initialized = False
        self._active_joy = None
        self.active_instance_id: Optional[int] = None
        self.active_guid: Optional[str] = None
        self.active_name: Optional[str] = None
        self.rejected_devices: list[dict] = []

        self._l2_guard = TriggerInitGuard(self.config.trigger_rest_threshold)
        self._r2_guard = TriggerInitGuard(self.config.trigger_rest_threshold)
        self._prev_b = False
        self._prev_stadia = False
        self._prev_menu = False

    def start(self) -> None:
        if self._pg is None:
            import pygame
            self._pg = pygame
        self._pg.init()
        self._pg.joystick.init()
        self._initialized = True
        self._scan_existing()

    def stop(self) -> None:
        if self._active_joy is not None:
            try:
                self._active_joy.quit()
            except Exception:
                pass
            self._active_joy = None
        self.active_instance_id = None
        self.active_guid = None
        self.active_name = None
        self._reset_input_state()
        if self._initialized and self._pg is not None:
            try:
                self._pg.joystick.quit()
                self._pg.quit()
            except Exception:
                pass
        self._initialized = False

    def _reset_input_state(self) -> None:
        self._l2_guard.reset()
        self._r2_guard.reset()
        self._prev_b = False
        self._prev_stadia = False
        self._prev_menu = False

    def _is_expected_guid(self, guid: str) -> bool:
        return guid.strip().lower() == self.config.expected_guid.strip().lower()

    def _try_attach(self, device_index: int) -> bool:
        joy = self._pg.joystick.Joystick(device_index)
        joy.init()
        guid = joy.get_guid()
        name = joy.get_name()
        iid = joy.get_instance_id()

        if not self._is_expected_guid(guid):
            self.rejected_devices.append({
                "device_index": device_index,
                "instance_id": iid,
                "name": name,
                "guid": guid,
                "reason": f"Unexpected GUID (expected {self.config.expected_guid})",
            })
            try:
                joy.quit()
            except Exception:
                pass
            return False

        if self._active_joy is not None and self.active_instance_id == iid:
            return False

        # Attach recognized Stadia controller by instance_id
        self._active_joy = joy
        self.active_instance_id = iid
        self.active_guid = guid
        self.active_name = name
        self._reset_input_state()
        return True

    def _detach(self) -> None:
        if self._active_joy is not None:
            try:
                self._active_joy.quit()
            except Exception:
                pass
        self._active_joy = None
        self.active_instance_id = None
        self.active_guid = None
        self.active_name = None
        self._reset_input_state()

    def _scan_existing(self) -> None:
        count = self._pg.joystick.get_count()
        for idx in range(count):
            if self._active_joy is None:
                self._try_attach(idx)
            else:
                # Still inspect extra devices to record rejected unexpected GUIDs if needed
                joy = self._pg.joystick.Joystick(idx)
                joy.init()
                guid = joy.get_guid()
                if not self._is_expected_guid(guid):
                    self.rejected_devices.append({
                        "device_index": idx,
                        "instance_id": joy.get_instance_id(),
                        "name": joy.get_name(),
                        "guid": guid,
                        "reason": f"Unexpected GUID (expected {self.config.expected_guid})",
                    })
                    try:
                        joy.quit()
                    except Exception:
                        pass

    def poll(self) -> ControllerSnapshot:
        """Pump pygame events, handle hot-plug, and return normalized ControllerSnapshot."""
        if not self._initialized:
            raise RuntimeError("StadiaInputMapper.start() must be called before poll().")

        disconnected_event = False
        reconnected_event = False
        saw_b_down = False
        saw_stadia_down = False
        saw_menu_down = False

        for ev in self._pg.event.get():
            if ev.type == self._pg.JOYDEVICEREMOVED:
                if self.active_instance_id is not None and ev.instance_id == self.active_instance_id:
                    self._detach()
                    disconnected_event = True
            elif ev.type == self._pg.JOYDEVICEADDED:
                if self._active_joy is None:
                    if self._try_attach(ev.device_index):
                        reconnected_event = True
            elif ev.type == self._pg.JOYBUTTONDOWN:
                if self.active_instance_id is not None and ev.instance_id == self.active_instance_id:
                    if ev.button == self.config.estop_primary_button:
                        saw_b_down = True
                    elif ev.button == self.config.estop_backup_button:
                        saw_stadia_down = True
                    elif ev.button == self.config.rearm_button:
                        saw_menu_down = True

        if self._active_joy is None:
            return ControllerSnapshot(
                connected=False,
                disconnected_event=disconnected_event,
                reconnected_event=False,
                sticks_centered=False,
                rejected_devices=list(self.rejected_devices),
            )

        try:
            raw_lx = float(self._active_joy.get_axis(AXIS_LEFT_X))
            raw_ly = float(self._active_joy.get_axis(AXIS_LEFT_Y))
            raw_rx = float(self._active_joy.get_axis(AXIS_RIGHT_X))
            raw_ry = float(self._active_joy.get_axis(AXIS_RIGHT_Y))
            raw_l2 = float(self._active_joy.get_axis(AXIS_L2))
            raw_r2 = float(self._active_joy.get_axis(AXIS_R2))

            btn_b = bool(self._active_joy.get_button(self.config.estop_primary_button))
            btn_stadia = bool(self._active_joy.get_button(self.config.estop_backup_button))
            btn_menu = bool(self._active_joy.get_button(self.config.rearm_button))
        except Exception:
            # Treat read failure as immediate disconnect for safety
            self._detach()
            return ControllerSnapshot(
                connected=False,
                disconnected_event=True,
                reconnected_event=False,
                sticks_centered=False,
                rejected_devices=list(self.rejected_devices),
            )

        # Rising edge detection (catches both fast taps via JOYBUTTONDOWN and held edges)
        btn_b_rising = (btn_b and not self._prev_b) or (saw_b_down and not self._prev_b)
        btn_stadia_rising = (btn_stadia and not self._prev_stadia) or (saw_stadia_down and not self._prev_stadia)
        btn_menu_rising = (btn_menu and not self._prev_menu) or (saw_menu_down and not self._prev_menu)

        self._prev_b = btn_b
        self._prev_stadia = btn_stadia
        self._prev_menu = btn_menu

        # Normalize sticks & mix split-arcade drive (triggers are NEVER mapped to drive)
        raw_axes = (raw_lx, raw_ly, raw_rx, raw_ry, raw_l2, raw_r2)
        forward = normalize_stick_axis(
            raw_axes[self.config.forward_axis],
            invert=self.config.forward_invert,
            deadband=self.config.deadband,
        )
        turn = normalize_stick_axis(
            raw_axes[self.config.turn_axis],
            invert=self.config.turn_invert,
            deadband=self.config.deadband,
        )
        left_pct, right_pct = mix_arcade_drive(forward, turn)

        # Safe trigger initialization telemetry only
        l2_norm = self._l2_guard.update(raw_l2)
        r2_norm = self._r2_guard.update(raw_r2)

        centered = are_sticks_centered(
            raw_lx, raw_ly, raw_rx, raw_ry, threshold=self.config.rearm_center_threshold
        )

        return ControllerSnapshot(
            connected=True,
            instance_id=self.active_instance_id,
            guid=self.active_guid,
            name=self.active_name,
            disconnected_event=disconnected_event,
            reconnected_event=reconnected_event,
            raw_left_x=raw_lx,
            raw_left_y=raw_ly,
            raw_right_x=raw_rx,
            raw_right_y=raw_ry,
            raw_l2=raw_l2,
            raw_r2=raw_r2,
            forward=forward,
            turn=turn,
            left_pct=left_pct,
            right_pct=right_pct,
            l2_norm=l2_norm,
            r2_norm=r2_norm,
            triggers_initialized=(self._l2_guard.initialized and self._r2_guard.initialized),
            sticks_centered=centered,
            btn_b_pressed=btn_b or saw_b_down,
            btn_stadia_pressed=btn_stadia or saw_stadia_down,
            btn_menu_pressed=btn_menu,
            btn_b_rising=btn_b_rising,
            btn_stadia_rising=btn_stadia_rising,
            btn_menu_rising=btn_menu_rising,
            rejected_devices=list(self.rejected_devices),
        )
