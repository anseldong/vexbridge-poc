#!/usr/bin/env python3
"""
VEXBridge Phase 3C — Host-Only Fault-Injection Test Suite (15 Tests)

Exercises the real `StadiaInputMapper`, `SafetyController`, and `StadiaVEXBridge`
against simulated pygame joysticks and a fault-injectable simulated serial client.
Zero physical hardware or motors are accessed.

Records for EVERY test:
  - initial_state
  - injected_failure
  - expected_state
  - actual_state
  - commands_transmitted
  - d_sent_after_estop
  - status (PASS / FAIL)
"""

import argparse
import json
import os
import time
from types import SimpleNamespace
from typing import Optional

import _path_setup  # noqa: F401
from stadia_input_mapper import (
    STADIA_EXPECTED_GUID,
    StadiaInputMapper,
    StadiaMapperConfig,
)
from stadia_safety import SAFETY_ACTIVE, SAFETY_READY, SAFETY_SAFE_STOP, SafetyController
from stadia_vexbridge import StadiaVEXBridge
from vexbridge_client import BrainStat


# ---------------------------------------------------------------------------
# Simulated pygame + Fault-Injectable Serial Transport
# ---------------------------------------------------------------------------

class SimJoystick:
    def __init__(self, device_index: int, instance_id: int, guid: str, name: str):
        self.device_index = device_index
        self._iid = instance_id
        self._guid = guid
        self._name = name
        self.axes = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]  # pre-HID 0.0 triggers
        self.buttons = [0] * 17
        self.fail_on_read = False

    def init(self):
        pass

    def quit(self):
        pass

    def get_instance_id(self):
        return self._iid

    def get_guid(self):
        return self._guid

    def get_name(self):
        return self._name

    def get_axis(self, idx: int):
        if self.fail_on_read:
            raise OSError("Simulated HID axis read failure")
        return self.axes[idx]

    def get_button(self, idx: int):
        if self.fail_on_read:
            raise OSError("Simulated HID button read failure")
        return self.buttons[idx]


class SimPygame:
    JOYDEVICEADDED = 1001
    JOYDEVICEREMOVED = 1002
    JOYBUTTONDOWN = 1003

    def __init__(self, joysticks: list[SimJoystick]):
        self._joysticks = list(joysticks)
        self._events: list = []
        self.joystick = SimpleNamespace(
            init=lambda: None,
            quit=lambda: None,
            get_count=lambda: len(self._joysticks),
            Joystick=lambda idx: self._joysticks[idx],
        )
        self.event = SimpleNamespace(get=self._pop_events)

    def init(self):
        pass

    def quit(self):
        pass

    def push_event(self, ev):
        self._events.append(ev)

    def _pop_events(self):
        out = list(self._events)
        self._events.clear()
        return out


class FaultSimSerialClient:
    """Simulated VEXBridgeSerialClient with injectable write/read failures & ACK delay."""

    def __init__(self, initial_brain_state: str = "READY"):
        self.port_path = "/dev/cu.sim_user"
        self.fd: Optional[int] = 42
        self.seq = 0
        self.brain_state = initial_brain_state
        self.brain_left = 0
        self.brain_right = 0
        self.tx_log: list[str] = []
        self._rx_queue: list[str] = []

        # Fault injection knobs
        self.fail_next_write: Optional[Exception] = None
        self.fail_next_read: Optional[Exception] = None
        self.hold_drive_acks: bool = False  # Simulate in-flight unacknowledged D frames

    def connect(self):
        self.fd = 42

    def close(self, send_estop: bool = True):
        if send_estop and self.fd is not None:
            try:
                self.send_raw("S\n")
            except Exception:
                pass
        self.fd = None

    def ping(self, timeout: float = 0.5):
        stat = BrainStat(
            state=self.brain_state,
            left=self.brain_left,
            right=self.brain_right,
            last_seq=self.seq,
            accepted=0,
            rejected=0,
            dropped=0,
            wd_trips=0,
            estops=0,
            stop_reason="NONE",
            last_wd_ms=0,
            bg_tick=1,
            brain_ms=1000,
            raw=f"STAT {self.brain_state} {self.brain_left} {self.brain_right} {self.seq}",
        )
        return stat, 0.05, 1.0

    def next_seq(self) -> int:
        self.seq += 1
        return self.seq

    def send_raw(self, text: str) -> float:
        if self.fail_next_write is not None:
            exc = self.fail_next_write
            self.fail_next_write = None
            raise exc
        if self.fd is None:
            raise ConnectionError("Serial port closed")
        s = text.strip()
        self.tx_log.append(s)
        if s.startswith("D "):
            parts = s.split()
            lv, rv, sq = int(parts[1]), int(parts[2]), int(parts[3])
            if self.brain_state == "SAFE_STOP":
                self._rx_queue.append(f"ERR NOT_ARMED SAFE_STOP {sq} 2000 1005")
            else:
                self.brain_state = "ACTIVE"
                self.brain_left = lv
                self.brain_right = rv
                if not self.hold_drive_acks:
                    self._rx_queue.append(f"OK D {sq} ACTIVE {lv} {rv} 5000 1010")
        elif s == "S":
            self.brain_state = "SAFE_STOP"
            self.brain_left = 0
            self.brain_right = 0
        return 0.05

    def read_lines(self, timeout: float = 0.0) -> list[str]:
        if self.fail_next_read is not None:
            exc = self.fail_next_read
            self.fail_next_read = None
            raise exc
        out = list(self._rx_queue)
        self._rx_queue.clear()
        return out

    def estop(self, timeout: float = 0.5):
        self.send_raw("S\n")
        return "OK S SAFE_STOP 0 0 2500 1020", 0.05, 2.0

    def arm(self, seq=None, timeout: float = 0.5):
        sq = seq if seq is not None else self.next_seq()
        self.send_raw(f"A {sq}\n")
        self.brain_state = "READY"
        self.brain_left = 0
        self.brain_right = 0
        return f"OK A {sq} READY 2500 1030", 0.05, 2.0


def build_rig(initial_brain_state: str = "READY", make_active: bool = False):
    joy = SimJoystick(0, 10, STADIA_EXPECTED_GUID, "Google Stadia Controller")
    pg = SimPygame([joy])
    mapper = StadiaInputMapper(StadiaMapperConfig(), pygame_module=pg)
    safety = SafetyController(initial_state=SAFETY_SAFE_STOP)
    client = FaultSimSerialClient(initial_brain_state=initial_brain_state)
    bridge = StadiaVEXBridge(mapper, safety, client, rate_hz=40.0)
    bridge.initialize_session()
    t = 100.0
    if make_active:
        # AUD-6: Explicitly re-arm via Menu rising edge with centered sticks first
        joy.buttons[6] = 1
        bridge.step(now=t)
        joy.buttons[6] = 0
        t += 0.03
        bridge.step(now=t)
        assert safety.state == SAFETY_READY
        joy.axes[1] = -0.6  # forward stick
        t += 0.03
        bridge.step(now=t)
        t += 0.03
        bridge.step(now=t)
        assert safety.state == SAFETY_ACTIVE and client.brain_state == "ACTIVE"
    return joy, pg, mapper, safety, client, bridge, t


def check_no_d_after_last_s(tx_log: list[str], start_idx: int = 0) -> bool:
    """Return True if ANY 'D ...' command appears AFTER the first 'S' at/after start_idx."""
    sub = tx_log[start_idx:]
    if "S" not in sub:
        return False
    first_s = sub.index("S")
    return any(cmd.startswith("D ") for cmd in sub[first_s + 1:])


# ---------------------------------------------------------------------------
# 15 Required Host-Only Fault-Injection Tests
# ---------------------------------------------------------------------------

DEFAULT_OUTPUT_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "phase3c_host_faults_capture.json",
)


def run_fault_suite(output_path: Optional[str] = DEFAULT_OUTPUT_PATH) -> list[dict]:
    records: list[dict] = []

    def record(
        test_id: int,
        name: str,
        initial_state: str,
        injected_failure: str,
        expected_state: str,
        actual_state: str,
        commands: list[str],
        d_after_estop: bool,
        passed: bool,
        notes: str = "",
    ):
        entry = {
            "id": test_id,
            "name": name,
            "initial_state": initial_state,
            "injected_failure": injected_failure,
            "expected_state": expected_state,
            "actual_state": actual_state,
            "commands_transmitted": commands,
            "d_sent_after_estop": d_after_estop,
            "status": "PASS" if passed else "FAIL",
            "notes": notes,
        }
        records.append(entry)
        tag = "PASS" if passed else "FAIL"
        print(f"[{test_id:2d}] {tag} | {name} | {initial_state} -> {actual_state} | cmds={commands} | D_after_S={d_after_estop}")

    # 1. Controller disconnect during ACTIVE
    joy, pg, mapper, safety, client, bridge, t = build_rig(make_active=True)
    mark = len(client.tx_log)
    pg.push_event(SimpleNamespace(type=SimPygame.JOYDEVICEREMOVED, instance_id=10))
    t += 0.03
    bridge.step(now=t)
    # Step 3 more times with no controller
    for _ in range(3):
        t += 0.03
        bridge.step(now=t)
    cmds = client.tx_log[mark:]
    d_after = check_no_d_after_last_s(client.tx_log, mark)
    ok = (safety.state == SAFETY_SAFE_STOP and client.brain_state == "SAFE_STOP" and "S" in cmds and not d_after)
    record(1, "Controller disconnect during ACTIVE", "ACTIVE", "JOYDEVICEREMOVED(id=10)", "SAFE_STOP", f"host={safety.state}/brain={client.brain_state}", cmds, d_after, ok)

    # 2. Controller disconnect while already SAFE_STOP
    joy, pg, mapper, safety, client, bridge, t = build_rig(initial_brain_state="SAFE_STOP", make_active=False)
    mark = len(client.tx_log)
    pg.push_event(SimpleNamespace(type=SimPygame.JOYDEVICEREMOVED, instance_id=10))
    t += 0.03
    bridge.step(now=t)
    t += 0.03
    bridge.step(now=t)
    cmds = client.tx_log[mark:]
    d_after = any(c.startswith("D ") for c in cmds)
    ok = (safety.state == SAFETY_SAFE_STOP and client.brain_state == "SAFE_STOP" and not d_after)
    record(2, "Controller disconnect while already SAFE_STOP", "SAFE_STOP", "JOYDEVICEREMOVED(id=10)", "SAFE_STOP", f"host={safety.state}/brain={client.brain_state}", cmds, d_after, ok)

    # 3. Unexpected controller GUID during reconnect
    joy, pg, mapper, safety, client, bridge, t = build_rig(make_active=True)
    pg.push_event(SimpleNamespace(type=SimPygame.JOYDEVICEREMOVED, instance_id=10))
    t += 0.03
    bridge.step(now=t)
    mark = len(client.tx_log)
    wrong = SimJoystick(0, 99, "030000005e040000fd02000000010000", "Xbox Wireless Controller")
    wrong.axes[1] = -1.0
    pg._joysticks = [wrong]
    pg.push_event(SimpleNamespace(type=SimPygame.JOYDEVICEADDED, device_index=0))
    t += 0.03
    snap, _ = bridge.step(now=t)
    cmds = client.tx_log[mark:]
    d_after = any(c.startswith("D ") for c in cmds)
    ok = (not snap.connected and len(mapper.rejected_devices) == 1 and safety.state == SAFETY_SAFE_STOP and not d_after)
    record(3, "Unexpected controller GUID during reconnect", "SAFE_STOP (disconnected)", "JOYDEVICEADDED(wrong Xbox GUID)", "SAFE_STOP (rejected)", f"host={safety.state}/connected={snap.connected}/rejected={len(mapper.rejected_devices)}", cmds, d_after, ok)

    # 4. Serial write failure during ACTIVE
    joy, pg, mapper, safety, client, bridge, t = build_rig(make_active=True)
    mark = len(client.tx_log)
    client.fail_next_write = OSError(6, "Device not configured")
    t += 0.03
    caught = None
    try:
        bridge.step(now=t)
    except OSError as exc:
        caught = exc
        # Standard caller error-handling path (as in run_interactive_bench) -> shutdown()
        safety.force_safe_stop("SERIAL_WRITE_ERR")
        bridge.shutdown()
    cmds = client.tx_log[mark:]
    d_after = any(c.startswith("D ") for c in cmds)
    ok = (caught is not None and safety.state == SAFETY_SAFE_STOP and client.fd is None and not d_after)
    record(4, "Serial write failure during ACTIVE", "ACTIVE", "OSError(Errno 6) on send_raw()", "SAFE_STOP (closed)", f"host={safety.state}/fd={client.fd}/exc={type(caught).__name__}", cmds, d_after, ok, notes="AUD-1: caller catches OSError & calls shutdown(); Brain WD is independent fallback")

    # 5. Serial read failure during ACTIVE (AUD-1: step() forces SAFE_STOP & closes failed fd without fake S)
    joy, pg, mapper, safety, client, bridge, t = build_rig(make_active=True)
    mark = len(client.tx_log)
    client.fail_next_read = ConnectionError("Serial port EOF (USB disconnected)")
    t += 0.03
    caught = None
    try:
        bridge.step(now=t)
    except ConnectionError as exc:
        caught = exc
        bridge.shutdown()
    cmds = client.tx_log[mark:]
    # After read failure, fd is closed and zero further D frames may be sent (Brain WD is fallback)
    d_after = any(c.startswith("D ") for c in cmds[1:])
    ok = (caught is not None and safety.state == SAFETY_SAFE_STOP and client.fd is None and not d_after)
    record(5, "Serial read failure during ACTIVE", "ACTIVE", "ConnectionError(EOF) on read_lines()", "SAFE_STOP (closed)", f"host={safety.state}/fd={client.fd}/exc={type(caught).__name__}", cmds, d_after, ok, notes="AUD-1: failed fd closed cleanly without faking S; Brain WD is fallback")

    # 6. Host-side exception during main event loop (simulated via mapper read crash)
    joy, pg, mapper, safety, client, bridge, t = build_rig(make_active=True)
    mark = len(client.tx_log)
    joy.fail_on_read = True
    try:
        t += 0.03
        bridge.step(now=t)
        # Also test arbitrary unhandled exception inside outer try/finally loop
        raise RuntimeError("Simulated unexpected loop crash")
    except RuntimeError:
        bridge.shutdown()
    cmds = client.tx_log[mark:]
    d_after = check_no_d_after_last_s(client.tx_log, mark)
    ok = (safety.state == SAFETY_SAFE_STOP and client.brain_state == "SAFE_STOP" and "S" in cmds and not d_after)
    record(6, "Host-side exception during main event loop", "ACTIVE", "HID read OSError + RuntimeError in loop", "SAFE_STOP", f"host={safety.state}/brain={client.brain_state}", cmds, d_after, ok)

    # 7. E-stop while a drive frame is awaiting acknowledgment
    joy, pg, mapper, safety, client, bridge, t = build_rig(make_active=True)
    client.hold_drive_acks = True  # Hold OK D in flight
    mark = len(client.tx_log)
    t += 0.03
    bridge.step(now=t)  # Sends D frame, no ACK returned -> pending_drives non-empty
    assert len(bridge._pending_drives) >= 1
    joy.buttons[1] = 1  # Press B (E-stop) while D is awaiting ACK!
    t += 0.01  # Note: <25ms after D, E-stop must NOT wait for 40Hz period!
    bridge.step(now=t)
    # Continue stepping with stick still pushed forward
    joy.buttons[1] = 0
    for _ in range(3):
        t += 0.03
        bridge.step(now=t)
    cmds = client.tx_log[mark:]
    d_after = check_no_d_after_last_s(client.tx_log, mark)
    ok = (safety.state == SAFETY_SAFE_STOP and client.brain_state == "SAFE_STOP" and len(bridge._pending_drives) == 0 and "S" in cmds and not d_after)
    record(7, "E-stop while drive frame awaiting ACK", "ACTIVE (unacked D in flight)", "Button B press 10ms after unacked D", "SAFE_STOP", f"host={safety.state}/brain={client.brain_state}/pending={len(bridge._pending_drives)}", cmds, d_after, ok)

    # 8. Re-arm attempted while controller is disconnected
    joy, pg, mapper, safety, client, bridge, t = build_rig(initial_brain_state="SAFE_STOP", make_active=False)
    pg.push_event(SimpleNamespace(type=SimPygame.JOYDEVICEREMOVED, instance_id=10))
    t += 0.03
    bridge.step(now=t)
    mark = len(client.tx_log)
    # Inject stray Menu JOYBUTTONDOWN while disconnected
    pg.push_event(SimpleNamespace(type=SimPygame.JOYBUTTONDOWN, instance_id=10, button=6))
    t += 0.03
    bridge.step(now=t)
    cmds = client.tx_log[mark:]
    d_after = any(c.startswith("D ") for c in cmds)
    ok = (safety.state == SAFETY_SAFE_STOP and not any(c.startswith("A ") for c in cmds) and not d_after)
    record(8, "Re-arm attempted while controller disconnected", "SAFE_STOP (disconnected)", "Stray Menu event while disconnected", "SAFE_STOP", f"host={safety.state}/brain={client.brain_state}", cmds, d_after, ok)

    # 9. Re-arm attempted with stale or invalid controller state (sticks off-center)
    joy, pg, mapper, safety, client, bridge, t = build_rig(initial_brain_state="SAFE_STOP", make_active=False)
    mark = len(client.tx_log)
    joy.axes[2] = 0.25  # Right stick X off-center (> 0.08)
    joy.buttons[6] = 1  # Press Menu
    t += 0.03
    bridge.step(now=t)
    cmds = client.tx_log[mark:]
    d_after = any(c.startswith("D ") for c in cmds)
    ok = (safety.state == SAFETY_SAFE_STOP and safety.last_rearm_rejection == "STICKS_NOT_CENTERED" and not cmds and not d_after)
    record(9, "Re-arm attempted with off-center stick state", "SAFE_STOP", "Menu press while RX=+0.25 (>0.08)", "SAFE_STOP (rejected)", f"host={safety.state}/rej={safety.last_rearm_rejection}", cmds, d_after, ok)

    # 10. Rapid E-stop and Menu button events in the SAME event batch
    joy, pg, mapper, safety, client, bridge, t = build_rig(initial_brain_state="SAFE_STOP", make_active=False)
    mark = len(client.tx_log)
    joy.axes = [0.0, 0.0, 0.0, 0.0, -1.0, -1.0]  # Perfectly centered
    pg.push_event(SimpleNamespace(type=SimPygame.JOYBUTTONDOWN, instance_id=10, button=6))  # Menu
    pg.push_event(SimpleNamespace(type=SimPygame.JOYBUTTONDOWN, instance_id=10, button=1))  # B E-stop
    t += 0.03
    bridge.step(now=t)
    cmds = client.tx_log[mark:]
    d_after = any(c.startswith("D ") for c in cmds)
    ok = (safety.state == SAFETY_SAFE_STOP and "S" in cmds and not any(c.startswith("A ") for c in cmds) and not d_after)
    record(10, "Rapid E-stop and Menu in same event batch", "SAFE_STOP (centered)", "JOYBUTTONDOWN(Menu=6) + JOYBUTTONDOWN(B=1) same tick", "SAFE_STOP (E-stop wins)", f"host={safety.state}/reason={safety.last_reason}", cmds, d_after, ok)

    # 11. Repeated disconnect/reconnect cycles (3 cycles; never auto-rearms)
    joy, pg, mapper, safety, client, bridge, t = build_rig(make_active=True)
    mark = len(client.tx_log)
    cur_iid = 10
    all_cycles_safe = True
    for cycle in range(3):
        pg.push_event(SimpleNamespace(type=SimPygame.JOYDEVICEREMOVED, instance_id=cur_iid))
        t += 0.03
        bridge.step(now=t)
        if safety.state != SAFETY_SAFE_STOP:
            all_cycles_safe = False
        cur_iid += 2
        new_j = SimJoystick(0, cur_iid, STADIA_EXPECTED_GUID, "Google Stadia Controller")
        new_j.axes[1] = -0.9  # Stick deflected on reconnect!
        pg._joysticks = [new_j]
        pg.push_event(SimpleNamespace(type=SimPygame.JOYDEVICEADDED, device_index=0))
        t += 0.03
        bridge.step(now=t)
        t += 0.03
        bridge.step(now=t)
        if safety.state != SAFETY_SAFE_STOP or client.brain_state != "SAFE_STOP":
            all_cycles_safe = False
    cmds = client.tx_log[mark:]
    d_after = check_no_d_after_last_s(client.tx_log, mark)
    ok = (all_cycles_safe and not d_after and mapper.active_instance_id == cur_iid)
    record(11, "Repeated disconnect/reconnect cycles (x3)", "ACTIVE", "3x unplug + replug with deflected stick", "SAFE_STOP (no auto-rearm)", f"host={safety.state}/brain={client.brain_state}/iid={mapper.active_instance_id}", cmds, d_after, ok)

    # 12. Shutdown while ACTIVE
    joy, pg, mapper, safety, client, bridge, t = build_rig(make_active=True)
    mark = len(client.tx_log)
    bridge.shutdown()
    cmds = client.tx_log[mark:]
    d_after = check_no_d_after_last_s(client.tx_log, mark)
    ok = (client.brain_state == "SAFE_STOP" and "S" in cmds and client.fd is None and not d_after)
    record(12, "Shutdown while ACTIVE", "ACTIVE", "bridge.shutdown()", "Brain SAFE_STOP + closed", f"brain={client.brain_state}/fd={client.fd}", cmds, d_after, ok, notes="AUD-2/3: sends S (twice via estop+close); safety.state not updated before log")

    # 13. Shutdown while SAFE_STOP
    joy, pg, mapper, safety, client, bridge, t = build_rig(initial_brain_state="SAFE_STOP", make_active=False)
    mark = len(client.tx_log)
    bridge.shutdown()
    cmds = client.tx_log[mark:]
    d_after = any(c.startswith("D ") for c in cmds)
    ok = (safety.state == SAFETY_SAFE_STOP and client.brain_state == "SAFE_STOP" and "S" in cmds and client.fd is None and not d_after)
    record(13, "Shutdown while SAFE_STOP", "SAFE_STOP", "bridge.shutdown()", "SAFE_STOP + closed", f"host={safety.state}/brain={client.brain_state}/fd={client.fd}", cmds, d_after, ok)

    # 14. Trigger initialization repeated across controller reconnects
    joy, pg, mapper, safety, client, bridge, t = build_rig(initial_brain_state="SAFE_STOP", make_active=False)
    # First connect: establish real rest -1.0 -> initialized=True
    joy.axes[4] = -1.0
    joy.axes[5] = -1.0
    s_init = mapper.poll()
    assert s_init.triggers_initialized and s_init.l2_norm == 0.0
    # Disconnect & reconnect with fresh SDL2 synthetic 0.0 triggers!
    pg.push_event(SimpleNamespace(type=SimPygame.JOYDEVICEREMOVED, instance_id=10))
    mapper.poll()
    joy2 = SimJoystick(0, 12, STADIA_EXPECTED_GUID, "Google Stadia Controller")
    joy2.axes = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]  # Pre-HID 0.0 again!
    pg._joysticks = [joy2]
    pg.push_event(SimpleNamespace(type=SimPygame.JOYDEVICEADDED, device_index=0))
    s_reconn_pre = mapper.poll()
    # Must be RESET to uninitialized (None), NOT 0.5!
    pre_ok = (not s_reconn_pre.triggers_initialized and s_reconn_pre.l2_norm is None and s_reconn_pre.r2_norm is None)
    # Now physical HID reports -1.0 -> re-initializes cleanly to 0.0
    joy2.axes[4] = -1.0
    joy2.axes[5] = -1.0
    s_reconn_post = mapper.poll()
    post_ok = (s_reconn_post.triggers_initialized and s_reconn_post.l2_norm == 0.0 and s_reconn_post.r2_norm == 0.0)
    ok = (pre_ok and post_ok)
    record(14, "Trigger init guard resets across controller reconnects", "SAFE_STOP (triggers initialized)", "Reconnect with pre-HID 0.0 triggers -> then -1.0 HID", "l2/r2 None -> then 0.0", f"pre_init={s_reconn_pre.triggers_initialized}({s_reconn_pre.l2_norm}) -> post_init={s_reconn_post.triggers_initialized}({s_reconn_post.l2_norm})", [], False, ok)

    # 15. Verify NO failure path silently resumes publishing D frames (aggregate sweep + Brain watchdog recovery)
    joy, pg, mapper, safety, client, bridge, t = build_rig(make_active=True)
    mark = len(client.tx_log)
    # Inject async Brain EVT WATCHDOG_STOP while host is ACTIVE and stick held forward
    client._rx_queue.append("EVT WATCHDOG_STOP 260 2 2000")
    t += 0.03
    bridge.step(now=t)  # Harvests EVT WATCHDOG_STOP -> safety.force_safe_stop("BRAIN_WATCHDOG")
    # Now step 10 more times with full forward stick (NO Menu press!)
    post_wd_mark = len(client.tx_log)
    for _ in range(10):
        t += 0.03
        bridge.step(now=t)
    post_wd_cmds = client.tx_log[post_wd_mark:]
    no_d_after_wd = not any(c.startswith("D ") for c in post_wd_cmds)
    all_prior_clean = all(r["status"] == "PASS" and not r["d_sent_after_estop"] for r in records)
    ok = (safety.state == SAFETY_SAFE_STOP and no_d_after_wd and all_prior_clean)
    record(15, "No failure path silently resumes D frames (incl. Brain WD)", "ACTIVE", "Brain EVT WATCHDOG_STOP + 10 ticks held stick", "SAFE_STOP (0 D frames)", f"host={safety.state}/post_wd_cmds={post_wd_cmds}", post_wd_cmds, not no_d_after_wd, ok)

    failed = [r for r in records if r["status"] != "PASS"]
    print(f"\n=== PHASE 3C HOST FAULT SUITE: {len(records) - len(failed)}/{len(records)} PASSED ===")
    if output_path:
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump({"total": len(records), "passed": len(records) - len(failed), "failed": len(failed), "tests": records}, f, indent=2)
        print(f"Saved host fault results to: {output_path}")
    if failed:
        raise SystemExit(1)
    return records


def main() -> int:
    parser = argparse.ArgumentParser(description="VEXBridge Phase 3C Host Fault-Injection Suite")
    parser.add_argument(
        "--output",
        default=DEFAULT_OUTPUT_PATH,
        help="Output JSON path (default: phase3c_host_faults_capture.json next to script)",
    )
    parser.add_argument("--no-save", action="store_true", help="Do not write capture JSON file")
    args = parser.parse_args()
    run_fault_suite(output_path=None if args.no_save else args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
