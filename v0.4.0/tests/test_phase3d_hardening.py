#!/usr/bin/env python3
"""
VEXBridge Phase 3D — Hardening & Release Candidate Regression Suite (20 Tests)

Exercises AUD-1, AUD-2/3, AUD-5, AUD-6, and bounded in-flight ACK guarantees
completely on the host using simulated pygame and serial transports.
Zero physical hardware or motors are accessed.
"""

import argparse
import json
import os
import tempfile
from types import SimpleNamespace
from typing import Optional

import _path_setup  # noqa: F401
from stadia_input_mapper import (
    STADIA_EXPECTED_GUID,
    StadiaInputMapper,
    StadiaMapperConfig,
)
from stadia_safety import SAFETY_ACTIVE, SAFETY_READY, SAFETY_SAFE_STOP, SafetyController
from stadia_vexbridge import (
    MAX_PENDING_ACKS,
    StadiaVEXBridge,
    make_run_metadata,
    resolve_capture_path,
)
from vexbridge_client import BrainStat


class SimJoy:
    def __init__(self, device_index: int, instance_id: int, guid: str, name: str):
        self.device_index = device_index
        self._iid = instance_id
        self._guid = guid
        self._name = name
        self.axes = [0.0, 0.0, 0.0, 0.0, -1.0, -1.0]
        self.buttons = [0] * 17

    def init(self): pass
    def quit(self): pass
    def get_instance_id(self): return self._iid
    def get_guid(self): return self._guid
    def get_name(self): return self._name
    def get_axis(self, i: int): return self.axes[i]
    def get_button(self, i: int): return self.buttons[i]


class SimPG:
    JOYDEVICEADDED = 1001
    JOYDEVICEREMOVED = 1002
    JOYBUTTONDOWN = 1003

    def __init__(self, joys: list[SimJoy]):
        self._joys = list(joys)
        self._events: list = []
        self.joystick = SimpleNamespace(
            init=lambda: None,
            quit=lambda: None,
            get_count=lambda: len(self._joys),
            Joystick=lambda idx: self._joys[idx],
        )
        self.event = SimpleNamespace(get=self._pop)

    def init(self): pass
    def quit(self): pass
    def push(self, ev): self._events.append(ev)

    def _pop(self):
        out = list(self._events)
        self._events.clear()
        return out


class SimSerial:
    def __init__(self, initial_brain_state: str = "READY", initial_brain_seq: int = 0):
        self.port_path = "/dev/cu.sim_user"
        self.fd: Optional[int] = 7
        self.seq = 0
        self.brain_state = initial_brain_state
        self.brain_left = 0
        self.brain_right = 0
        self.brain_last_seq = initial_brain_seq
        self.tx_log: list[str] = []
        self._rx: list[str] = []

        self.fail_next_write: Optional[Exception] = None
        self.fail_next_read: Optional[Exception] = None
        self.fail_estop: Optional[Exception] = None
        self.drop_drive_acks: bool = False

    def connect(self):
        self.fd = 7

    def close(self, send_estop: bool = True):
        if send_estop and self.fd is not None:
            self.send_raw("S\n")
        self.fd = None

    def ping(self, timeout: float = 0.5):
        stat = BrainStat(
            state=self.brain_state,
            left=self.brain_left,
            right=self.brain_right,
            last_seq=self.brain_last_seq,
            accepted=0,
            rejected=0,
            dropped=0,
            wd_trips=0,
            estops=0,
            stop_reason="NONE",
            last_wd_ms=0,
            bg_tick=1,
            brain_ms=1000,
            raw=f"STAT {self.brain_state} {self.brain_left} {self.brain_right} {self.brain_last_seq}",
        )
        if stat.last_seq > self.seq:
            self.seq = stat.last_seq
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
            _, lv, rv, sq = s.split()
            lv_i, rv_i, sq_i = int(lv), int(rv), int(sq)
            if self.brain_state == "SAFE_STOP":
                self._rx.append(f"ERR NOT_ARMED SAFE_STOP {sq_i} 2000 1005")
            elif sq_i <= self.brain_last_seq:
                self._rx.append(f"ERR STALE_SEQ {self.brain_state} {sq_i} 2000 1005")
            else:
                self.brain_state = "ACTIVE"
                self.brain_left = lv_i
                self.brain_right = rv_i
                self.brain_last_seq = sq_i
                if not self.drop_drive_acks:
                    self._rx.append(f"OK D {sq_i} ACTIVE {lv_i} {rv_i} 5000 1010")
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
        out = list(self._rx)
        self._rx.clear()
        return out

    def estop(self, timeout: float = 0.5):
        if self.fail_estop is not None:
            exc = self.fail_estop
            self.fail_estop = None
            raise exc
        self.send_raw("S\n")
        return "OK S SAFE_STOP 0 0 2500 1020", 0.05, 2.0

    def arm(self, seq=None, timeout: float = 0.5):
        sq = seq if seq is not None else self.next_seq()
        self.send_raw(f"A {sq}\n")
        if sq <= self.brain_last_seq:
            return f"ERR STALE_SEQ {self.brain_state} {sq} 2500 1030", 0.05, 2.0
        self.brain_last_seq = sq
        self.brain_state = "READY"
        self.brain_left = 0
        self.brain_right = 0
        return f"OK A {sq} READY 2500 1030", 0.05, 2.0


def explicit_arm_and_activate(joy: SimJoy, bridge: StadiaVEXBridge, t: float, activate: bool = True) -> float:
    """Explicitly press & release Menu with centered sticks, then optionally move stick."""
    joy.axes[0] = joy.axes[1] = joy.axes[2] = joy.axes[3] = 0.0
    joy.buttons[6] = 1
    t += 0.03
    bridge.step(now=t)
    joy.buttons[6] = 0
    t += 0.03
    bridge.step(now=t)
    assert bridge.safety.state == SAFETY_READY
    if activate:
        joy.axes[1] = -0.6
        t += 0.03
        bridge.step(now=t)
        assert bridge.safety.state == SAFETY_ACTIVE
    return t


def make_rig(brain_state: str = "READY", brain_seq: int = 0, arm_active: bool = False):
    joy = SimJoy(0, 10, STADIA_EXPECTED_GUID, "Google Stadia Controller")
    pg = SimPG([joy])
    mapper = StadiaInputMapper(StadiaMapperConfig(), pygame_module=pg)
    safety = SafetyController(initial_state=SAFETY_SAFE_STOP)
    client = SimSerial(initial_brain_state=brain_state, initial_brain_seq=brain_seq)
    bridge = StadiaVEXBridge(mapper, safety, client, rate_hz=40.0)
    bridge.initialize_session()
    t = 100.0
    if arm_active:
        t = explicit_arm_and_activate(joy, bridge, t, activate=True)
    return joy, pg, mapper, safety, client, bridge, t


DEFAULT_OUTPUT_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "phase3d_host_tests_capture.json",
)


def run_all_20_tests(output_path: Optional[str] = DEFAULT_OUTPUT_PATH) -> list[dict]:
    results: list[dict] = []

    def rec(num: int, name: str, ok: bool, detail: str = ""):
        results.append({"id": num, "name": name, "status": "PASS" if ok else "FAIL", "detail": detail})
        print(f"[{num:2d}] {'PASS' if ok else 'FAIL'} | {name} | {detail}")
        if not ok:
            raise AssertionError(f"Test {num} ({name}) FAILED: {detail}")

    # 1. Serial write failure forces host SAFE_STOP (AUD-1)
    joy, pg, mapper, safety, client, bridge, t = make_rig(arm_active=True)
    estops_before = bridge.metrics.estops_sent
    client.fail_next_write = OSError(6, "Device not configured")
    raised = False
    try:
        t += 0.03
        bridge.step(now=t)
    except OSError:
        raised = True
    ok1 = (
        raised
        and safety.state == SAFETY_SAFE_STOP
        and safety.last_reason == "SERIAL_ERROR"
        and client.fd is None
        and bridge.metrics.estops_sent == estops_before  # Did NOT pretend E-stop delivered!
    )
    rec(1, "Serial write failure forces host SAFE_STOP", ok1, f"state={safety.state} reason={safety.last_reason} fd={client.fd}")

    # 2. Serial read failure forces host SAFE_STOP (AUD-1)
    joy, pg, mapper, safety, client, bridge, t = make_rig(arm_active=True)
    client.fail_next_read = ConnectionError("Serial port EOF")
    raised = False
    try:
        t += 0.03
        bridge.step(now=t)
    except ConnectionError:
        raised = True
    ok2 = raised and safety.state == SAFETY_SAFE_STOP and safety.last_reason == "SERIAL_ERROR" and client.fd is None
    rec(2, "Serial read failure forces host SAFE_STOP", ok2, f"state={safety.state} reason={safety.last_reason} fd={client.fd}")

    # 3. No D frames after serial failure (even if caller continues stepping with stick deflected)
    mark = len(client.tx_log)
    joy.axes[1] = -1.0
    for _ in range(5):
        t += 0.03
        bridge.step(now=t)
    post_cmds = client.tx_log[mark:]
    rec(3, "No D frames after serial failure", len(post_cmds) == 0 and safety.state == SAFETY_SAFE_STOP, f"post_cmds={post_cmds}")

    # 4. Shutdown from ACTIVE (AUD-2: host state transitions to SAFE_STOP BEFORE logging)
    joy, pg, mapper, safety, client, bridge, t = make_rig(arm_active=True)
    mark = len(client.tx_log)
    s4 = bridge.shutdown()
    last_tr = s4["transitions"][-1]
    ok4 = (
        safety.state == SAFETY_SAFE_STOP
        and last_tr["event"] == "SHUTDOWN_ESTOP"
        and last_tr["host_state"] == SAFETY_SAFE_STOP
        and last_tr["brain_state"] == SAFETY_SAFE_STOP
        and s4["shutdown_estop_ok"] is True
        and client.fd is None
    )
    rec(4, "Shutdown from ACTIVE", ok4, f"host={last_tr['host_state']} brain={last_tr['brain_state']} cmds={client.tx_log[mark:]}")

    # 5. Shutdown from SAFE_STOP
    joy, pg, mapper, safety, client, bridge, t = make_rig(brain_state="SAFE_STOP", arm_active=False)
    mark = len(client.tx_log)
    s5 = bridge.shutdown()
    ok5 = safety.state == SAFETY_SAFE_STOP and client.brain_state == "SAFE_STOP" and s5["shutdown_estop_ok"] is True and client.fd is None
    rec(5, "Shutdown from SAFE_STOP", ok5, f"cmds={client.tx_log[mark:]}")

    # 6. Repeated shutdown is safe (idempotent; zero extra transmissions)
    tx_before = len(client.tx_log)
    s5_again = bridge.shutdown()
    s5_third = bridge.shutdown()
    ok6 = (len(client.tx_log) == tx_before and s5_again is s5 and s5_third is s5)
    rec(6, "Repeated shutdown is safe (idempotent)", ok6, f"extra_tx={len(client.tx_log) - tx_before}")

    # 7. Exactly ONE intended E-stop transmission during successful shutdown (AUD-3)
    joy, pg, mapper, safety, client, bridge, t = make_rig(arm_active=True)
    mark = len(client.tx_log)
    bridge.shutdown()
    sh_cmds = client.tx_log[mark:]
    # Also verify no D frame can be sent if step() called after shutdown
    joy.axes[1] = -1.0
    t += 0.03
    bridge.step(now=t)
    ok7 = (sh_cmds == ["S"] and client.tx_log[mark:] == ["S"])
    rec(7, "Exactly ONE E-stop transmitted during successful shutdown", ok7, f"shutdown_cmds={sh_cmds}")

    # 8. Failed E-stop transmission during shutdown is correctly reported
    joy, pg, mapper, safety, client, bridge, t = make_rig(arm_active=True)
    client.fail_estop = OSError(5, "Input/output error")
    s8 = bridge.shutdown()
    ok8 = (
        s8["shutdown_estop_ok"] is False
        and "OSError" in (s8["shutdown_estop_error"] or "")
        and s8["estops_failed"] == 1
        and safety.state == SAFETY_SAFE_STOP
        and client.fd is None
    )
    rec(8, "Failed E-stop transmission reported honestly", ok8, f"err={s8['shutdown_estop_error']}")

    # 9. Timestamped captures are unique (AUD-5)
    with tempfile.TemporaryDirectory() as tmpd:
        r1, ts1 = make_run_metadata()
        r2, ts2 = make_run_metadata()
        p1 = resolve_capture_path(None, r1, overwrite=False, default_dir=tmpd)
        p2 = resolve_capture_path(None, r2, overwrite=False, default_dir=tmpd)
        ok9 = (r1 != r2 and p1 != p2 and ts1.endswith("Z") and r1 in p1 and r2 in p2)
        rec(9, "Timestamped captures are unique with run_id/UTC", ok9, f"{os.path.basename(p1)} vs {os.path.basename(p2)}")

        # 10. Existing captures are never overwritten by default (AUD-5)
        existing = os.path.join(tmpd, "existing_capture.json")
        with open(existing, "w") as f:
            f.write("{}")
        refused = False
        try:
            resolve_capture_path(existing, r1, overwrite=False)
        except FileExistsError:
            refused = True
        allowed = resolve_capture_path(existing, r1, overwrite=True) == existing
        rec(10, "Existing captures refused without --overwrite", refused and allowed, f"refused={refused} explicit_overwrite={allowed}")

    # 11. Startup with Brain READY requires explicit re-arm (AUD-6)
    joy, pg, mapper, safety, client, bridge, t = make_rig(brain_state="READY", arm_active=False)
    init_disarmed = (safety.state == SAFETY_SAFE_STOP and bridge.metrics.brain_state == "READY")
    # Move stick immediately after startup -> MUST send 0 D frames!
    joy.axes[1] = -0.9
    t += 0.03
    bridge.step(now=t)
    no_d_before_arm = (len(client.tx_log) == 0 and safety.state == SAFETY_SAFE_STOP)
    # Center sticks and explicitly press Menu -> sends A 1 -> enters READY (0,0 hold)
    t = explicit_arm_and_activate(joy, bridge, t, activate=False)
    zero_hold_ok = (safety.state == SAFETY_READY and client.tx_log == ["A 1"])
    # Now move stick -> transitions READY -> ACTIVE and sends D
    joy.axes[1] = -0.5
    t += 0.03
    bridge.step(now=t)
    ok11 = init_disarmed and no_d_before_arm and zero_hold_ok and safety.state == SAFETY_ACTIVE and client.tx_log[-1].startswith("D ")
    rec(11, "Startup with Brain READY requires explicit re-arm", ok11, f"cmds={client.tx_log}")

    # 12. Startup with Brain SAFE_STOP requires explicit re-arm (AUD-6)
    joy, pg, mapper, safety, client, bridge, t = make_rig(brain_state="SAFE_STOP", arm_active=False)
    joy.axes[1] = -0.9
    t += 0.03
    bridge.step(now=t)
    no_d = (len(client.tx_log) == 0 and safety.state == SAFETY_SAFE_STOP)
    t = explicit_arm_and_activate(joy, bridge, t, activate=False)
    ok12 = no_d and safety.state == SAFETY_READY and client.brain_state == "READY" and client.tx_log == ["A 1"]
    rec(12, "Startup with Brain SAFE_STOP requires explicit re-arm", ok12, f"cmds={client.tx_log}")

    # 13. Re-arm rejected with disconnected controller
    joy, pg, mapper, safety, client, bridge, t = make_rig(brain_state="SAFE_STOP", arm_active=False)
    pg.push(SimpleNamespace(type=SimPG.JOYDEVICEREMOVED, instance_id=10))
    t += 0.03
    bridge.step(now=t)
    mark = len(client.tx_log)
    pg.push(SimpleNamespace(type=SimPG.JOYBUTTONDOWN, instance_id=10, button=6))
    t += 0.03
    bridge.step(now=t)
    ok13 = safety.state == SAFETY_SAFE_STOP and len(client.tx_log[mark:]) == 0
    rec(13, "Re-arm rejected with disconnected controller", ok13, f"cmds={client.tx_log[mark:]}")

    # 14. Re-arm rejected with off-center sticks (all 4 stick axes checked)
    all_4_rejected = True
    for axis_idx in (0, 1, 2, 3):
        joy, pg, mapper, safety, client, bridge, t = make_rig(brain_state="SAFE_STOP", arm_active=False)
        joy.axes[axis_idx] = 0.15
        joy.buttons[6] = 1
        t += 0.03
        bridge.step(now=t)
        if safety.state != SAFETY_SAFE_STOP or len(client.tx_log) != 0 or safety.last_rearm_rejection != "STICKS_NOT_CENTERED":
            all_4_rejected = False
    rec(14, "Re-arm rejected with off-center sticks (all 4 axes)", all_4_rejected, "axes 0,1,2,3 >0.08 rejected")

    # 15. Re-arm requires a fresh Menu press (holding Menu does not repeat)
    joy, pg, mapper, safety, client, bridge, t = make_rig(brain_state="SAFE_STOP", arm_active=False)
    joy.buttons[6] = 1
    t += 0.03
    bridge.step(now=t)  # First rising edge -> sends A 1 -> READY
    # Trigger B E-stop while STILL holding Menu!
    joy.buttons[1] = 1
    t += 0.03
    bridge.step(now=t)  # SAFE_STOP
    joy.buttons[1] = 0
    mark = len(client.tx_log)
    # Keep holding Menu for 4 ticks -> MUST NOT re-arm!
    for _ in range(4):
        t += 0.03
        bridge.step(now=t)
    held_did_not_arm = (safety.state == SAFETY_SAFE_STOP and len(client.tx_log[mark:]) == 0)
    # Release Menu, then fresh press -> re-arms!
    joy.buttons[6] = 0
    t += 0.03
    bridge.step(now=t)
    joy.buttons[6] = 1
    t += 0.03
    bridge.step(now=t)
    ok15 = held_did_not_arm and safety.state == SAFETY_READY
    rec(15, "Re-arm requires fresh Menu rising edge", ok15, f"held_no_arm={held_did_not_arm} fresh_arm={safety.state}")

    # 16. No automatic re-arm after controller reconnect OR serial reconnect
    joy, pg, mapper, safety, client, bridge, t = make_rig(arm_active=True)
    pg.push(SimpleNamespace(type=SimPG.JOYDEVICEREMOVED, instance_id=10))
    t += 0.03
    bridge.step(now=t)
    joy2 = SimJoy(0, 12, STADIA_EXPECTED_GUID, "Google Stadia Controller")
    joy2.axes[1] = -0.8
    pg._joys = [joy2]
    pg.push(SimpleNamespace(type=SimPG.JOYDEVICEADDED, device_index=0))
    t += 0.03
    bridge.step(now=t)
    ctrl_rec_safe = (safety.state == SAFETY_SAFE_STOP and client.brain_state == "SAFE_STOP")
    # Serial reconnect with fresh bridge against Brain (READY or SAFE_STOP) -> starts SAFE_STOP
    joy3, pg3, m3, s3, c3, b3, t3 = make_rig(brain_state="SAFE_STOP", brain_seq=50, arm_active=False)
    ser_rec_safe = (s3.state == SAFETY_SAFE_STOP)
    rec(16, "No auto-rearm after controller or serial reconnect", ctrl_rec_safe and ser_rec_safe, f"ctrl={ctrl_rec_safe} serial={ser_rec_safe}")

    # 17. No stale D frame after E-stop (even if late OK D arrives after S)
    joy, pg, mapper, safety, client, bridge, t = make_rig(arm_active=True)
    joy.buttons[1] = 1
    t += 0.03
    bridge.step(now=t)  # Sends S -> SAFE_STOP
    joy.buttons[1] = 0
    mark = len(client.tx_log)
    # Inject late/stray OK D from before E-stop while stick is still pushed
    client._rx.append("OK D 2 ACTIVE 57 57 5000 1099")
    for _ in range(5):
        t += 0.03
        bridge.step(now=t)
    ok17 = (
        safety.state == SAFETY_SAFE_STOP
        and bridge.metrics.brain_state == SAFETY_SAFE_STOP
        and len(client.tx_log[mark:]) == 0
    )
    rec(17, "No stale D frame or state flip after E-stop", ok17, f"host={safety.state} brain={bridge.metrics.brain_state} cmds={client.tx_log[mark:]}")

    # 18. Pending acknowledgments cannot cause old drive frames to be replayed
    joy, pg, mapper, safety, client, bridge, t = make_rig(arm_active=True)
    client.drop_drive_acks = True
    mark = len(client.tx_log)
    # Send 4 escalating stick positions with zero ACKs returning
    for stick_y in (-0.25, -0.50, -0.75, -1.00):
        joy.axes[1] = stick_y
        t += 0.03
        bridge.step(now=t)
    sent_ds = client.tx_log[mark:]
    lefts = [int(cmd.split()[1]) for cmd in sent_ds]
    seqs = [int(cmd.split()[3]) for cmd in sent_ds]
    # Now inject late ACK for first seq -> MUST NOT replay any old command!
    client._rx.append(f"OK D {seqs[0]} ACTIVE {lefts[0]} {lefts[0]} 5000 1200")
    joy.axes[1] = -1.00
    t += 0.03
    bridge.step(now=t)
    newest_left = int(client.tx_log[-1].split()[1])
    ok18 = (lefts == sorted(lefts) and seqs == sorted(seqs) and newest_left == 100 and len(set(seqs)) == len(seqs))
    rec(18, "Pending ACKs never replay old drive frames", ok18, f"lefts={lefts} newest={newest_left}")

    # 19. Maximum in-flight depth remains strictly bounded (<= MAX_PENDING_ACKS)
    joy, pg, mapper, safety, client, bridge, t = make_rig(arm_active=True)
    bridge.ack_timeout_s = None  # Disable 300 ms ACK_TIMEOUT to exercise pending-map eviction bound
    client.drop_drive_acks = True
    for i in range(30):
        joy.axes[1] = -0.5
        t += 0.03
        bridge.step(now=t)
    ok19 = (
        len(bridge._pending_drives) <= MAX_PENDING_ACKS
        and bridge.metrics.max_inflight_depth <= MAX_PENDING_ACKS
        and bridge.metrics.drives_evicted_pending > 0
    )
    rec(19, "Maximum in-flight depth remains strictly bounded", ok19, f"cur={len(bridge._pending_drives)} max={bridge.metrics.max_inflight_depth} limit={MAX_PENDING_ACKS} evicted={bridge.metrics.drives_evicted_pending}")

    # 20. Sequence synchronization remains correct after simulated transport failure + reconnect
    joy, pg, mapper, safety, client, bridge, t = make_rig(brain_state="READY", brain_seq=100, arm_active=True)
    # Drive to seq=102, then simulate transport drop (Brain goes SAFE_STOP via WD at seq=102)
    client.fail_next_write = OSError(6, "Device not configured")
    try:
        t += 0.03
        bridge.step(now=t)
    except OSError:
        pass
    assert safety.state == SAFETY_SAFE_STOP
    # Simulate Brain watchdog -> SAFE_STOP at brain_last_seq=102; reconnect with brand-new host client (seq=0)
    saved_brain_seq = client.brain_last_seq
    joy_r, pg_r, m_r, s_r, c_r, b_r, t_r = make_rig(brain_state="SAFE_STOP", brain_seq=saved_brain_seq, arm_active=False)
    assert c_r.seq == saved_brain_seq
    t_r = explicit_arm_and_activate(joy_r, b_r, t_r, activate=True)
    ok20 = (
        s_r.state == SAFETY_ACTIVE
        and c_r.brain_state == "ACTIVE"
        and c_r.brain_last_seq == saved_brain_seq + 2
        and c_r.tx_log[0] == f"A {saved_brain_seq + 1}"
        and c_r.tx_log[1].endswith(f" {saved_brain_seq + 2}")
    )
    rec(20, "Sequence synchronization recovers cleanly after transport failure", ok20, f"resumed_from={saved_brain_seq} cmds={c_r.tx_log}")

    print(f"\n=== ALL {len(results)}/20 PHASE 3D HARDENING TESTS PASSED ===")
    if output_path:
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump({"total": len(results), "passed": len(results), "failed": 0, "tests": results}, f, indent=2)
        print(f"Saved Phase 3D host test results to: {output_path}")
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="VEXBridge Phase 3D Hardening Test Suite")
    parser.add_argument(
        "--output",
        default=DEFAULT_OUTPUT_PATH,
        help="Output JSON path (default: phase3d_host_tests_capture.json next to script)",
    )
    parser.add_argument("--no-save", action="store_true", help="Do not write capture JSON file")
    args = parser.parse_args()
    run_all_20_tests(output_path=None if args.no_save else args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
