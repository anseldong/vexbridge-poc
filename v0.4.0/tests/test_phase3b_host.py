#!/usr/bin/env python3
"""
VEXBridge Phase 3B — Host-Only Automated Unit & Integration Test Suite (12 Tests)

Runs completely on the host with zero hardware or motor access, validating all
12 required Phase 3B host-only test cases against the real `StadiaInputMapper`,
`SafetyController`, and `StadiaVEXBridge` classes.
"""

import json
import sys
import time
from types import SimpleNamespace

import _path_setup  # noqa: F401
from stadia_input_mapper import (
    STADIA_EXPECTED_GUID,
    ControllerSnapshot,
    StadiaInputMapper,
    StadiaMapperConfig,
    TriggerInitGuard,
    apply_deadband,
    are_sticks_centered,
    mix_arcade_drive,
    normalize_stick_axis,
)
from stadia_safety import SAFETY_ACTIVE, SAFETY_READY, SAFETY_SAFE_STOP, SafetyController
from stadia_vexbridge import StadiaVEXBridge
from vexbridge_client import BrainStat


# ---------------------------------------------------------------------------
# Minimal Mock pygame + Mock VEXBridgeSerialClient for deterministic host tests
# ---------------------------------------------------------------------------

class FakeJoystick:
    def __init__(self, device_index: int, instance_id: int, guid: str, name: str):
        self.device_index = device_index
        self._iid = instance_id
        self._guid = guid
        self._name = name
        self.axes = [0.0] * 6
        self.buttons = [0] * 17
        self.quit_called = False

    def init(self):
        pass

    def quit(self):
        self.quit_called = True

    def get_instance_id(self):
        return self._iid

    def get_guid(self):
        return self._guid

    def get_name(self):
        return self._name

    def get_axis(self, idx: int):
        return self.axes[idx]

    def get_button(self, idx: int):
        return self.buttons[idx]


class FakePygame:
    JOYDEVICEADDED = 1001
    JOYDEVICEREMOVED = 1002
    JOYBUTTONDOWN = 1003

    def __init__(self, joysticks: list[FakeJoystick]):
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


class FakeSerialClient:
    """Drop-in mock for VEXBridgeSerialClient recording every raw write & timing."""

    def __init__(self, initial_brain_state: str = "READY"):
        self.port_path = "/dev/cu.mock_user"
        self.fd = 99
        self.seq = 0
        self.brain_state = initial_brain_state
        self.brain_left = 0
        self.brain_right = 0
        self.raw_writes: list[tuple[float, str]] = []
        self.estops: int = 0
        self.arms: int = 0
        self.closed = False
        self._pending_replies: list[str] = []

    def connect(self):
        self.fd = 99

    def close(self, send_estop: bool = True):
        if send_estop and self.fd is not None:
            self.send_raw("S\n")
            self.estops += 1
        self.fd = None
        self.closed = True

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
            estops=self.estops,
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
        self.raw_writes.append((time.perf_counter(), text))
        # Simulate Brain response for single-line drive frames
        stripped = text.strip()
        if stripped.startswith("D "):
            parts = stripped.split()
            l_val, r_val, sq = int(parts[1]), int(parts[2]), int(parts[3])
            self.brain_state = "ACTIVE"
            self.brain_left = l_val
            self.brain_right = r_val
            self._pending_replies.append(f"OK D {sq} ACTIVE {l_val} {r_val} 5000 1010")
        return 0.05

    def read_lines(self, timeout: float = 0.0) -> list[str]:
        out = list(self._pending_replies)
        self._pending_replies.clear()
        return out

    def estop(self, timeout: float = 0.5):
        self.raw_writes.append((time.perf_counter(), "S\n"))
        self.estops += 1
        self.brain_state = "SAFE_STOP"
        self.brain_left = 0
        self.brain_right = 0
        return "OK S SAFE_STOP 0 0 3000 1020", 0.05, 2.0

    def arm(self, seq=None, timeout: float = 0.5):
        sq = seq if seq is not None else self.next_seq()
        self.raw_writes.append((time.perf_counter(), f"A {sq}\n"))
        self.arms += 1
        self.brain_state = "READY"
        self.brain_left = 0
        self.brain_right = 0
        return f"OK A {sq} READY 3000 1030", 0.05, 2.0


def make_snap(**kwargs) -> ControllerSnapshot:
    defaults = dict(
        connected=True,
        instance_id=0,
        guid=STADIA_EXPECTED_GUID,
        name="Google Stadia Controller",
        sticks_centered=True,
    )
    defaults.update(kwargs)
    return ControllerSnapshot(**defaults)


# ---------------------------------------------------------------------------
# 12 Required Host-Only Tests
# ---------------------------------------------------------------------------

def run_all_tests() -> dict:
    results = {}

    # 1. Axis normalization and Y inversion
    assert normalize_stick_axis(-1.0, invert=True, deadband=0.08) == 1.0   # Stick UP -> +1.0
    assert normalize_stick_axis(+1.0, invert=True, deadband=0.08) == -1.0  # Stick DOWN -> -1.0
    assert normalize_stick_axis(+1.0, invert=False, deadband=0.08) == 1.0  # Stick RIGHT -> +1.0
    assert normalize_stick_axis(-1.0, invert=False, deadband=0.08) == -1.0 # Stick LEFT -> -1.0
    assert normalize_stick_axis(-1.5, invert=True, deadband=0.08) == 1.0   # Clamped
    results["1_axis_normalization_and_y_inversion"] = "PASS"

    # 2. Deadband behavior
    assert apply_deadband(0.0, 0.08) == 0.0
    assert apply_deadband(0.079, 0.08) == 0.0
    assert apply_deadband(-0.08, 0.08) == 0.0
    assert abs(apply_deadband(0.54, 0.08) - 0.5) < 1e-6
    assert abs(apply_deadband(-0.54, 0.08) + 0.5) < 1e-6
    assert apply_deadband(1.0, 0.08) == 1.0
    results["2_deadband_behavior"] = "PASS"

    # 3. Mixing at cardinal and diagonal stick positions
    mix_cases = {
        "neutral": ((0.0, 0.0), (0, 0)),
        "forward": ((1.0, 0.0), (100, 100)),
        "reverse": ((-1.0, 0.0), (-100, -100)),
        "turn_right": ((0.0, 1.0), (100, -100)),
        "turn_left": ((0.0, -1.0), (-100, 100)),
        "diag_fwd_right": ((1.0, 1.0), (100, 0)),
        "diag_fwd_left": ((1.0, -1.0), (0, 100)),
        "diag_rev_right": ((-1.0, 1.0), (0, -100)),
        "diag_rev_left": ((-1.0, -1.0), (-100, 0)),
        "half_fwd_quarter_right": ((0.5, 0.25), (75, 25)),
    }
    for name, ((fwd, trn), expected) in mix_cases.items():
        got = mix_arcade_drive(fwd, trn)
        assert got == expected, f"Mix case {name}: expected {expected}, got {got}"
    results["3_cardinal_and_diagonal_mixing"] = "PASS"

    # 4. Trigger initialization safety (0.0 pre-HID treated as invalid None until near -1.0)
    guard = TriggerInitGuard(rest_threshold=-0.80)
    assert guard.update(0.0) is None and not guard.initialized
    assert guard.update(0.5) is None and not guard.initialized
    assert guard.update(-0.5) is None and not guard.initialized
    assert guard.update(-1.0) == 0.0 and guard.initialized
    assert abs(guard.update(0.0) - 0.5) < 1e-6
    assert abs(guard.update(1.0) - 1.0) < 1e-6
    # Verify mapper never maps triggers to drive percentages
    fake_stadia = FakeJoystick(0, 10, STADIA_EXPECTED_GUID, "Google Stadia Controller")
    fake_stadia.axes = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]  # pre-HID synthetic 0.0 triggers
    pg = FakePygame([fake_stadia])
    mapper = StadiaInputMapper(StadiaMapperConfig(), pygame_module=pg)
    mapper.start()
    s_pre = mapper.poll()
    assert s_pre.l2_norm is None and s_pre.r2_norm is None and not s_pre.triggers_initialized
    assert s_pre.left_pct == 0 and s_pre.right_pct == 0
    fake_stadia.axes[4] = -1.0
    fake_stadia.axes[5] = -1.0
    s_rest = mapper.poll()
    assert s_rest.l2_norm == 0.0 and s_rest.r2_norm == 0.0 and s_rest.triggers_initialized
    fake_stadia.axes[4] = 1.0
    fake_stadia.axes[5] = 1.0
    s_trig = mapper.poll()
    assert s_trig.l2_norm == 1.0 and s_trig.r2_norm == 1.0
    assert s_trig.left_pct == 0 and s_trig.right_pct == 0  # triggers NEVER drive robot
    mapper.stop()
    results["4_trigger_initialization_safety"] = "PASS"

    # 5. E-stop priority over drive input (B, Stadia, Keyboard — even with sticks + Menu active)
    sc = SafetyController(initial_state=SAFETY_READY)
    d_act = sc.update(make_snap(left_pct=80, right_pct=80, sticks_centered=False))
    assert d_act.state == SAFETY_ACTIVE and d_act.publish_drive and d_act.left_pct == 80
    # Button B while full stick + Menu rising
    d_b = sc.update(make_snap(left_pct=100, right_pct=100, btn_b_pressed=True, btn_b_rising=True, btn_menu_rising=True))
    assert d_b.state == SAFETY_SAFE_STOP and d_b.send_estop and not d_b.publish_drive and not d_b.send_arm and d_b.left_pct == 0
    # Re-arm and test Stadia button E-stop
    sc.confirm_armed()
    sc.update(make_snap(left_pct=60, right_pct=-60, sticks_centered=False))
    d_st = sc.update(make_snap(left_pct=60, right_pct=-60, btn_stadia_pressed=True, btn_stadia_rising=True))
    assert d_st.state == SAFETY_SAFE_STOP and d_st.send_estop and not d_st.publish_drive and d_st.reason == "ESTOP_BTN_STADIA"
    # Re-arm and test Keyboard E-stop
    sc.confirm_armed()
    sc.update(make_snap(left_pct=50, right_pct=50, sticks_centered=False))
    d_kb = sc.update(make_snap(left_pct=50, right_pct=50), keyboard_estop=True)
    assert d_kb.state == SAFETY_SAFE_STOP and d_kb.send_estop and not d_kb.publish_drive and d_kb.reason == "ESTOP_KEYBOARD"
    results["5_estop_priority_over_drive"] = "PASS"

    # 6. Re-arm rejection when either stick is outside centered threshold
    assert not are_sticks_centered(0.09, 0.0, 0.0, 0.0, 0.08)
    assert not are_sticks_centered(0.0, -0.09, 0.0, 0.0, 0.08)
    assert not are_sticks_centered(0.0, 0.0, 0.12, 0.0, 0.08)
    assert not are_sticks_centered(0.0, 0.0, 0.0, -0.10, 0.08)
    assert are_sticks_centered(0.08, -0.08, 0.05, -0.05, 0.08)
    sc6 = SafetyController(initial_state=SAFETY_SAFE_STOP)
    d_rej = sc6.update(make_snap(sticks_centered=False, btn_menu_pressed=True, btn_menu_rising=True))
    assert d_rej.state == SAFETY_SAFE_STOP and not d_rej.send_arm and d_rej.rearm_rejected_reason == "STICKS_NOT_CENTERED"
    results["6_rearm_rejected_when_sticks_not_centered"] = "PASS"

    # 7. Successful explicit re-arm with both sticks centered + zero hold until stick moves
    d_ok = sc6.update(make_snap(sticks_centered=True, btn_menu_pressed=True, btn_menu_rising=True))
    assert d_ok.send_arm and not d_ok.publish_drive and d_ok.left_pct == 0 and d_ok.right_pct == 0
    sc6.confirm_armed()
    assert sc6.state == SAFETY_READY
    d_hold = sc6.update(make_snap(sticks_centered=True, left_pct=0, right_pct=0))
    assert d_hold.state == SAFETY_READY and not d_hold.publish_drive and d_hold.left_pct == 0 and d_hold.right_pct == 0
    d_go = sc6.update(make_snap(sticks_centered=False, left_pct=40, right_pct=40))
    assert d_go.state == SAFETY_ACTIVE and d_go.publish_drive and d_go.left_pct == 40
    results["7_explicit_rearm_centered_and_zero_hold"] = "PASS"

    # 8. Holding Menu does NOT repeatedly re-arm
    fake_j8 = FakeJoystick(0, 20, STADIA_EXPECTED_GUID, "Google Stadia Controller")
    pg8 = FakePygame([fake_j8])
    m8 = StadiaInputMapper(StadiaMapperConfig(), pygame_module=pg8)
    m8.start()
    sc8 = SafetyController(initial_state=SAFETY_SAFE_STOP)
    fake_j8.buttons[6] = 1  # Press Menu
    s1 = m8.poll()
    assert s1.btn_menu_pressed and s1.btn_menu_rising
    d1 = sc8.update(s1)
    assert d1.send_arm
    # Keep holding Menu for 5 subsequent polls WITHOUT confirming or after E-stop
    for _ in range(5):
        sn = m8.poll()
        assert sn.btn_menu_pressed and not sn.btn_menu_rising
        dn = sc8.update(sn)
        assert not dn.send_arm, "Holding Menu must NOT repeatedly request re-arm!"
    # Release Menu, then fresh press works again
    fake_j8.buttons[6] = 0
    m8.poll()
    fake_j8.buttons[6] = 1
    s_fresh = m8.poll()
    assert s_fresh.btn_menu_rising
    assert sc8.update(s_fresh).send_arm
    m8.stop()
    results["8_holding_menu_does_not_repeat_rearm"] = "PASS"

    # 9 & 10. Disconnect triggers E-stop immediately; reconnect does NOT auto-rearm; unexpected GUID rejected
    fake_wrong = FakeJoystick(0, 99, "030000005e040000fd02000000010000", "Xbox Wireless Controller")
    fake_good = FakeJoystick(1, 30, STADIA_EXPECTED_GUID, "Google Stadia Controller")
    pg9 = FakePygame([fake_wrong, fake_good])
    m9 = StadiaInputMapper(StadiaMapperConfig(), pygame_module=pg9)
    m9.start()
    assert m9.active_instance_id == 30  # Ignored Xbox at index 0, picked Stadia at index 1!
    assert len(m9.rejected_devices) == 1 and m9.rejected_devices[0]["guid"] == "030000005e040000fd02000000010000"

    sc9 = SafetyController(initial_state=SAFETY_READY)
    fake_good.axes[1] = -0.8  # forward
    s_drv = m9.poll()
    d_drv = sc9.update(s_drv)
    assert d_drv.state == SAFETY_ACTIVE and d_drv.publish_drive and d_drv.left_pct > 0

    # Disconnect Stadia (JOYDEVICEREMOVED instance_id=30)
    pg9.push_event(SimpleNamespace(type=FakePygame.JOYDEVICEREMOVED, instance_id=30))
    s_disc = m9.poll()
    assert not s_disc.connected and s_disc.disconnected_event and s_disc.left_pct == 0
    d_disc = sc9.update(s_disc)
    assert d_disc.state == SAFETY_SAFE_STOP and d_disc.send_estop and not d_disc.publish_drive and d_disc.left_pct == 0

    # Reconnect Stadia with NEW instance_id=32
    fake_reconn = FakeJoystick(0, 32, STADIA_EXPECTED_GUID, "Google Stadia Controller")
    pg9._joysticks = [fake_reconn]
    pg9.push_event(SimpleNamespace(type=FakePygame.JOYDEVICEADDED, device_index=0))
    s_rec = m9.poll()
    assert s_rec.connected and s_rec.reconnected_event and s_rec.instance_id == 32
    d_rec = sc9.update(s_rec)
    assert d_rec.state == SAFETY_SAFE_STOP and not d_rec.send_arm and not d_rec.publish_drive
    # Moving stick after reconnect without Menu MUST NOT drive
    fake_reconn.axes[1] = -1.0
    d_rec_move = sc9.update(m9.poll())
    assert d_rec_move.state == SAFETY_SAFE_STOP and not d_rec_move.publish_drive and d_rec_move.left_pct == 0
    m9.stop()
    results["9_disconnect_triggers_estop_no_stale"] = "PASS"
    results["10_reconnect_no_auto_rearm_and_guid_reject"] = "PASS"

    # 11 & 12. 40 Hz publishing without bursts + graceful shutdown sends E-stop
    fake_j11 = FakeJoystick(0, 40, STADIA_EXPECTED_GUID, "Google Stadia Controller")
    pg11 = FakePygame([fake_j11])
    m11 = StadiaInputMapper(StadiaMapperConfig(), pygame_module=pg11)
    sc11 = SafetyController(initial_state=SAFETY_SAFE_STOP)
    cl11 = FakeSerialClient(initial_brain_state="READY")

    # Verify >40 Hz is rejected
    try:
        StadiaVEXBridge(m11, sc11, cl11, rate_hz=50.0)
        raise AssertionError("Should reject rate_hz > 40.0")
    except ValueError:
        pass

    bridge = StadiaVEXBridge(m11, sc11, cl11, rate_hz=40.0)
    bridge.initialize_session()
    # AUD-6: Host always starts disarmed (SAFE_STOP) even if Brain reports READY
    assert sc11.state == SAFETY_SAFE_STOP
    t_sim = 100.0
    fake_j11.buttons[6] = 1  # Explicit deliberate Menu press with centered sticks
    bridge.step(now=t_sim)
    fake_j11.buttons[6] = 0
    t_sim += 0.025
    bridge.step(now=t_sim)
    assert sc11.state == SAFETY_READY

    # Push forward stick and step at 200 Hz simulated clock for 1.0 s -> must publish <= 40 single-line frames!
    fake_j11.axes[1] = -0.6
    t_sim += 0.025
    for i in range(200):
        bridge.step(now=t_sim + i * 0.005)

    drive_writes = [txt for _, txt in cl11.raw_writes if txt.startswith("D ")]
    assert 39 <= len(drive_writes) <= 41, f"Expected ~40 writes at 40 Hz over 1s, got {len(drive_writes)}"
    for w in drive_writes:
        assert w.count("\n") == 1, f"Burst detected in single write: {w!r}"
    # Verify monotonic seqs
    seqs = [int(w.split()[3]) for w in drive_writes]
    assert seqs == list(range(seqs[0], seqs[0] + len(seqs))), f"Non-monotonic seqs: {seqs[:5]}"
    results["11_40hz_publishing_without_bursts"] = {
        "status": "PASS",
        "drive_writes_in_1s": len(drive_writes),
        "max_lines_per_write": max(w.count("\n") for w in drive_writes),
    }

    # 12. Graceful shutdown sends S\n
    estops_before = cl11.estops
    summary = bridge.shutdown()
    assert cl11.estops > estops_before
    assert any(txt == "S\n" for _, txt in cl11.raw_writes[-2:])
    assert cl11.closed
    results["12_graceful_shutdown_sends_estop"] = {
        "status": "PASS",
        "estops_sent": summary["estops_sent"],
        "closed": cl11.closed,
    }

    print("=== ALL 12 PHASE 3B HOST-ONLY TESTS PASSED ===")
    print("HOST_TESTS_JSON=" + json.dumps(results, indent=2))
    return results


if __name__ == "__main__":
    run_all_tests()
