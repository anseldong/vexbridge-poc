#!/usr/bin/env python3
"""
VEXBridge Phase 3B — Dedicated Host-Side Safety Control Layer

Enforces all Phase 3B controller safety invariants independently of serial I/O
and pygame, preserving the Brain's SAFE_STOP state machine:

  1. E-Stop Priority:
     Button 1 (B), Button 5 (Stadia), or Keyboard E-stop ALWAYS override all
     drive inputs and re-arm attempts, immediately requesting `S\\n` -> SAFE_STOP.
  2. Disconnect Safety:
     Controller disconnect immediately transitions to SAFE_STOP, requests `S\\n`,
     and halts all drive command publishing (never sends stale stick values).
  3. No Auto-Rearm on Reconnect:
     Reconnecting the controller keeps the system strictly in SAFE_STOP until
     the operator executes an explicit, valid Menu re-arm.
  4. Explicit Deliberate Re-Arm (Button 6 / Menu):
     - Requires a fresh rising edge (`btn_menu_rising`); holding Menu NEVER
       repeatedly re-arms.
     - Requires the recognized controller to be connected.
     - Requires BOTH sticks centered within `rearm_center_threshold`.
     - Transitions SAFE_STOP -> READY only after Brain acknowledges `A <seq>\\n`.
  5. Zero-Output Hold After Re-Arm:
     In READY, output remains strictly (0, 0) and no drive frames are published
     until the user intentionally moves a stick outside the deadband, at which
     point state transitions READY -> ACTIVE.
"""

from dataclasses import dataclass
from typing import Optional

from stadia_input_mapper import ControllerSnapshot

SAFETY_SAFE_STOP = "SAFE_STOP"
SAFETY_READY = "READY"
SAFETY_ACTIVE = "ACTIVE"


@dataclass(frozen=True)
class SafetyDecision:
    state: str
    send_estop: bool = False
    send_arm: bool = False
    publish_drive: bool = False
    left_pct: int = 0
    right_pct: int = 0
    reason: str = ""
    rearm_rejected_reason: Optional[str] = None


class SafetyController:
    """Host-side safety state machine coordinating Stadia inputs with Brain states."""

    def __init__(self, initial_state: str = SAFETY_SAFE_STOP):
        if initial_state not in (SAFETY_SAFE_STOP, SAFETY_READY):
            raise ValueError(f"Unsafe initial_state: {initial_state!r}")
        self.state: str = initial_state
        self.last_reason: str = "INIT_SAFE_STOP" if initial_state == SAFETY_SAFE_STOP else "INIT_READY"
        self.last_rearm_rejection: Optional[str] = None
        self.estop_count: int = 0
        self.rearm_request_count: int = 0
        self.rearm_reject_count: int = 0
        self.disconnect_count: int = 0
        self._estop_sent_for_current_stop: bool = False

    def sync_from_brain_state(self, brain_state: str) -> None:
        """Synchronize host safety state to match Brain's authoritative STAT response."""
        if brain_state == SAFETY_SAFE_STOP:
            self.state = SAFETY_SAFE_STOP
            self.last_reason = "BRAIN_SAFE_STOP"
            self._estop_sent_for_current_stop = True
        elif brain_state == SAFETY_READY:
            if self.state != SAFETY_SAFE_STOP:
                self.state = SAFETY_READY
                self.last_reason = "BRAIN_READY"
        elif brain_state == SAFETY_ACTIVE:
            # Never silently jump from SAFE_STOP to ACTIVE
            if self.state == SAFETY_ACTIVE:
                self.last_reason = "BRAIN_ACTIVE"

    def confirm_armed(self) -> None:
        """Called ONLY after the Brain acknowledges `A <seq>\\n` with `OK A ... READY`."""
        self.state = SAFETY_READY
        self.last_reason = "EXPLICIT_REARM_READY"
        self.last_rearm_rejection = None
        self._estop_sent_for_current_stop = False

    def force_safe_stop(self, reason: str) -> None:
        """Force local safety state into SAFE_STOP (e.g., Brain watchdog/error)."""
        self.state = SAFETY_SAFE_STOP
        self.last_reason = reason
        self._estop_sent_for_current_stop = False

    def update(self, snap: ControllerSnapshot, keyboard_estop: bool = False) -> SafetyDecision:
        """Evaluate current controller snapshot + keyboard E-stop in strict safety priority order."""

        # 1. Explicit E-Stop buttons or keyboard E-stop (HIGHEST PRIORITY over everything)
        if keyboard_estop or snap.btn_b_pressed or snap.btn_stadia_pressed:
            if keyboard_estop:
                reason = "ESTOP_KEYBOARD"
            elif snap.btn_b_pressed:
                reason = "ESTOP_BTN_B"
            else:
                reason = "ESTOP_BTN_STADIA"

            need_estop = (
                self.state != SAFETY_SAFE_STOP
                or not self._estop_sent_for_current_stop
                or keyboard_estop
                or snap.btn_b_rising
                or snap.btn_stadia_rising
            )
            self.state = SAFETY_SAFE_STOP
            self.last_reason = reason
            if need_estop:
                self.estop_count += 1
                self._estop_sent_for_current_stop = True
            return SafetyDecision(
                state=self.state,
                send_estop=need_estop,
                send_arm=False,
                publish_drive=False,
                left_pct=0,
                right_pct=0,
                reason=reason,
            )

        # 2. Controller Disconnected (immediate E-stop, halt drive publishing, no stale values)
        if snap.disconnected_event or not snap.connected:
            need_estop = (self.state != SAFETY_SAFE_STOP) or snap.disconnected_event
            if snap.disconnected_event:
                self.disconnect_count += 1
            self.state = SAFETY_SAFE_STOP
            self.last_reason = "CONTROLLER_DISCONNECTED"
            if need_estop:
                self.estop_count += 1
                self._estop_sent_for_current_stop = True
            return SafetyDecision(
                state=self.state,
                send_estop=need_estop,
                send_arm=False,
                publish_drive=False,
                left_pct=0,
                right_pct=0,
                reason="CONTROLLER_DISCONNECTED",
            )

        # 3. Controller Reconnected -> NEVER auto-rearm; remain strictly in SAFE_STOP
        if snap.reconnected_event:
            self.state = SAFETY_SAFE_STOP
            self.last_reason = "CONTROLLER_RECONNECTED_UNARMED"
            self._estop_sent_for_current_stop = True
            return SafetyDecision(
                state=self.state,
                send_estop=False,
                send_arm=False,
                publish_drive=False,
                left_pct=0,
                right_pct=0,
                reason="CONTROLLER_RECONNECTED_UNARMED",
            )

        # 4. In SAFE_STOP -> only a deliberate fresh Menu rising edge with centered sticks can request re-arm
        if self.state == SAFETY_SAFE_STOP:
            if snap.btn_menu_rising:
                if not snap.sticks_centered:
                    self.rearm_reject_count += 1
                    self.last_rearm_rejection = "STICKS_NOT_CENTERED"
                    self.last_reason = "REARM_REJECTED_STICKS_NOT_CENTERED"
                    return SafetyDecision(
                        state=self.state,
                        send_estop=False,
                        send_arm=False,
                        publish_drive=False,
                        left_pct=0,
                        right_pct=0,
                        reason=self.last_reason,
                        rearm_rejected_reason="STICKS_NOT_CENTERED",
                    )
                self.rearm_request_count += 1
                self.last_rearm_rejection = None
                self.last_reason = "REARM_REQUESTED"
                return SafetyDecision(
                    state=self.state,
                    send_estop=False,
                    send_arm=True,
                    publish_drive=False,
                    left_pct=0,
                    right_pct=0,
                    reason="REARM_REQUESTED",
                )

            return SafetyDecision(
                state=self.state,
                send_estop=False,
                send_arm=False,
                publish_drive=False,
                left_pct=0,
                right_pct=0,
                reason=self.last_reason,
            )

        # 5. In READY -> hold strictly at zero output until user intentionally moves a stick
        if self.state == SAFETY_READY:
            if snap.left_pct != 0 or snap.right_pct != 0:
                self.state = SAFETY_ACTIVE
                self.last_reason = "STICK_ACTIVATED"
                return SafetyDecision(
                    state=self.state,
                    send_estop=False,
                    send_arm=False,
                    publish_drive=True,
                    left_pct=snap.left_pct,
                    right_pct=snap.right_pct,
                    reason="STICK_ACTIVATED",
                )
            return SafetyDecision(
                state=self.state,
                send_estop=False,
                send_arm=False,
                publish_drive=False,
                left_pct=0,
                right_pct=0,
                reason="READY_ZERO_HOLD",
            )

        # 6. In ACTIVE -> publish latest-state drive values at 40 Hz (even if sticks return to 0,0)
        return SafetyDecision(
            state=self.state,
            send_estop=False,
            send_arm=False,
            publish_drive=True,
            left_pct=snap.left_pct,
            right_pct=snap.right_pct,
            reason="ACTIVE_DRIVE",
        )
