#!/usr/bin/env python3
"""
VEXBridge 0.4.0 (Stage A) — Simple Split-Arcade Drivetrain Tests

Straightforward, hardware-independent tests exercising:
  1. Forward input
  2. Reverse input
  3. Left and right turns
  4. Combined forward-and-turn input
  5. Proportional output scaling (host mixer saturation + Brain speed cap)
  6. Neutral sticks (within 0.08 deadband -> drivetrain stop)
  7. E-stop and watchdog behavior during active split-arcade driving

NOTE: Simulation only — does NOT claim physical drivetrain behavior is verified.
"""

import _path_setup  # noqa: F401
import mock_vex

mock_vex.install_mock_vex()
import brain_drivetrain as bd  # noqa: E402
from stadia_input_mapper import (  # noqa: E402
    BTN_B,
    BTN_MENU,
    StadiaInputMapper,
    StadiaMapperConfig,
    mix_arcade_drive,
)
from stadia_safety import SAFETY_ACTIVE, SAFETY_READY, SAFETY_SAFE_STOP, SafetyController  # noqa: E402
from stadia_vexbridge import StadiaVEXBridge  # noqa: E402
from test_stage_a_host import FakeJoystick, FakePygame, InProcessBrainSerialAdapter  # noqa: E402


def make_arcade_rig(max_speed_pct: int = 30):
    """Build an armed Host<->Brain<->MockMotor(PORT8/PORT5) split-arcade test rig."""
    joy = FakeJoystick()
    pg = FakePygame([joy])
    mapper = StadiaInputMapper(config=StadiaMapperConfig(), pygame_module=pg)
    safety = SafetyController(initial_state=SAFETY_SAFE_STOP)
    adapter = InProcessBrainSerialAdapter(
        max_speed_pct=max_speed_pct,
        slew_accel=bd.DRIVETRAIN_CONFIG["slew_accel_pct_per_sec"],
    )
    bridge = StadiaVEXBridge(mapper=mapper, safety=safety, client=adapter, rate_hz=30.0)
    bridge.initialize_session()
    t = 1.0
    # Explicit centered Menu re-arm -> READY
    joy.buttons[BTN_MENU] = 1
    bridge.step(now=t)
    joy.buttons[BTN_MENU] = 0
    assert safety.state == SAFETY_READY and adapter.ctrl.state == bd.STATE_READY
    return joy, safety, adapter, bridge, t


def run_all() -> dict:
    results = []

    def rec(tid: int, name: str, passed: bool, detail: str = "") -> None:
        results.append({"id": tid, "name": name, "passed": bool(passed), "detail": detail})
        status = "PASS" if passed else "FAIL"
        print(f"  [{status}] A{tid:02d} {name}: {detail}")

    # 1. Forward input (Left Stick Y up = -1.0 -> inverted +1.0 -> PORT8/PORT5 FORWARD)
    joy, safety, adapter, bridge, t = make_arcade_rig(max_speed_pct=30)
    joy.axes[1] = -1.0  # Left Stick Up
    joy.axes[2] = 0.0
    t += 0.05
    bridge.step(now=t)
    lm, rm = adapter.drivetrain.left_motor, adapter.drivetrain.right_motor
    ok1 = (
        lm.port == mock_vex.Ports.PORT8 and lm.reversed is False
        and rm.port == mock_vex.Ports.PORT5 and rm.reversed is True
        and lm.is_spinning and lm.spin_dir == mock_vex.DirectionType.FORWARD and lm.spin_vel == 30
        and rm.is_spinning and rm.spin_dir == mock_vex.DirectionType.FORWARD and rm.spin_vel == 30
        and lm.spin_units == mock_vex.VelocityUnits.PERCENT and rm.spin_units == mock_vex.VelocityUnits.PERCENT
    )
    rec(1, "Forward input drives PORT8 & PORT5 FORWARD at scaled speed", ok1,
        f"L=({lm.spin_dir},{lm.spin_vel}) R=({rm.spin_dir},{rm.spin_vel})")

    # 2. Reverse input (Left Stick Y down = +1.0 -> inverted -1.0 -> PORT8/PORT5 REVERSE)
    joy, safety, adapter, bridge, t = make_arcade_rig(max_speed_pct=30)
    joy.axes[1] = +1.0  # Left Stick Down
    joy.axes[2] = 0.0
    t += 0.05
    bridge.step(now=t)
    lm, rm = adapter.drivetrain.left_motor, adapter.drivetrain.right_motor
    ok2 = (
        lm.is_spinning and lm.spin_dir == mock_vex.DirectionType.REVERSE and lm.spin_vel == 30
        and rm.is_spinning and rm.spin_dir == mock_vex.DirectionType.REVERSE and rm.spin_vel == 30
    )
    rec(2, "Reverse input drives PORT8 & PORT5 REVERSE at scaled speed", ok2,
        f"L=({lm.spin_dir},{lm.spin_vel}) R=({rm.spin_dir},{rm.spin_vel})")

    # 3. Left and right point turns
    joy, safety, adapter, bridge, t = make_arcade_rig(max_speed_pct=30)
    lm, rm = adapter.drivetrain.left_motor, adapter.drivetrain.right_motor
    # Turn right: RX = +1.0 -> left FORWARD, right REVERSE
    joy.axes[1] = 0.0
    joy.axes[2] = +1.0
    t += 0.05
    bridge.step(now=t)
    right_turn_ok = (
        lm.is_spinning and lm.spin_dir == mock_vex.DirectionType.FORWARD and lm.spin_vel == 30
        and rm.is_spinning and rm.spin_dir == mock_vex.DirectionType.REVERSE and rm.spin_vel == 30
    )
    # Turn left: RX = -1.0 -> left REVERSE, right FORWARD
    joy.axes[2] = -1.0
    t += 0.05
    bridge.step(now=t)
    left_turn_ok = (
        lm.is_spinning and lm.spin_dir == mock_vex.DirectionType.REVERSE and lm.spin_vel == 30
        and rm.is_spinning and rm.spin_dir == mock_vex.DirectionType.FORWARD and rm.spin_vel == 30
    )
    rec(3, "Left and right turns drive PORT8 & PORT5 in opposing directions",
        right_turn_ok and left_turn_ok, f"right={right_turn_ok} left={left_turn_ok}")

    # 4. Combined forward-and-turn input (smooth curve + single-wheel pivot)
    joy, safety, adapter, bridge, t = make_arcade_rig(max_speed_pct=100)
    lm, rm = adapter.drivetrain.left_motor, adapter.drivetrain.right_motor
    # Forward + half right (LY=-1.0 -> fwd=+1.0, RX=+0.54 -> turn=+0.50): raw (1.5, 0.5) -> scaled (100, 33)
    joy.axes[1] = -1.0
    joy.axes[2] = +0.54
    t += 0.05
    bridge.step(now=t)
    arc_ok = (
        lm.spin_dir == mock_vex.DirectionType.FORWARD and lm.spin_vel == 100
        and rm.spin_dir == mock_vex.DirectionType.FORWARD and rm.spin_vel == 33
    )
    # Full forward + full right (fwd=+1.0, turn=+1.0): raw (2.0, 0.0) -> scaled (100, 0) -> right stops (BRAKE)
    joy.axes[2] = +1.0
    t += 0.05
    bridge.step(now=t)
    pivot_ok = (
        lm.is_spinning and lm.spin_dir == mock_vex.DirectionType.FORWARD and lm.spin_vel == 100
        and not rm.is_spinning and rm.last_stop_mode == mock_vex.BrakeType.BRAKE
    )
    rec(4, "Combined forward+turn preserves arc ratio & brakes zeroed pivot side",
        arc_ok and pivot_ok, f"arc={arc_ok} pivot={pivot_ok}")

    # 5. Proportional output scaling (host saturation & Brain speed-cap preservation)
    scale_cases = [
        ((1.0, 0.5), (100, 33)),       # 1.5 : 0.5 = 3:1 -> 100 : 33
        ((1.0, -0.5), (33, 100)),      # 0.5 : 1.5 = 1:3 -> 33 : 100
        ((-1.0, -0.5), (-100, -33)),   # -1.5 : -0.5 = 3:1 -> -100 : -33
        ((0.8, 0.6), (100, 14)),       # 1.4 : 0.2 = 7:1 -> 100 : 14
        ((0.5, 0.25), (75, 25)),       # Within [-1, 1] -> unscaled exact 75 : 25
        ((1.0, 1.0), (100, 0)),        # 2.0 : 0.0 -> 100 : 0
    ]
    host_scale_ok = all(mix_arcade_drive(f, r) == exp for (f, r), exp in scale_cases)
    # Verify Brain 30% cap preserves 3:1 ratio on (100, 33) -> (30, 10)
    brain_scale_ok = (
        bd.scale_speed_pct(100, 30) == 30
        and bd.scale_speed_pct(33, 30) == 10
        and bd.scale_speed_pct(-100, 50) == -50
        and bd.scale_speed_pct(-33, 50) == -17
    )
    rec(5, "Proportional output scaling preserves ratios on host saturation & Brain speed cap",
        host_scale_ok and brain_scale_ok, f"host={host_scale_ok} brain={brain_scale_ok}")

    # 6. Neutral sticks (within 0.08 deadband) stop drivetrain cleanly
    joy, safety, adapter, bridge, t = make_arcade_rig(max_speed_pct=30)
    lm, rm = adapter.drivetrain.left_motor, adapter.drivetrain.right_motor
    joy.axes[1] = -0.8
    t += 0.05
    bridge.step(now=t)
    assert lm.is_spinning and rm.is_spinning
    # Release sticks to slight off-zero within deadband (<= 0.08)
    joy.axes[1] = -0.05
    joy.axes[2] = +0.06
    t += 0.05
    bridge.step(now=t)
    neutral_ok = (
        not lm.is_spinning and not rm.is_spinning
        and lm.last_stop_mode == mock_vex.BrakeType.BRAKE
        and rm.last_stop_mode == mock_vex.BrakeType.BRAKE
        and adapter.ctrl.target_left == 0 and adapter.ctrl.target_right == 0
    )
    rec(6, "Neutral sticks within 0.08 deadband stop PORT8 & PORT5 with BRAKE", neutral_ok,
        f"l_spin={lm.is_spinning} r_spin={rm.is_spinning} mode={lm.last_stop_mode}")

    # 7. E-stop & 250 ms Brain watchdog during active split-arcade driving
    joy, safety, adapter, bridge, t = make_arcade_rig(max_speed_pct=30)
    lm, rm = adapter.drivetrain.left_motor, adapter.drivetrain.right_motor
    joy.axes[1] = -1.0
    joy.axes[2] = +0.54
    t += 0.05
    bridge.step(now=t)
    assert safety.state == SAFETY_ACTIVE and lm.is_spinning and rm.is_spinning
    # E-stop via B button
    joy.buttons[BTN_B] = 1
    t += 0.01
    bridge.step(now=t)
    joy.buttons[BTN_B] = 0
    estop_ok = (
        safety.state == SAFETY_SAFE_STOP
        and adapter.ctrl.state == bd.STATE_SAFE_STOP
        and adapter.ctrl.stop_reason == "ESTOP"
        and not lm.is_spinning and not rm.is_spinning
        and lm.last_stop_mode == mock_vex.BrakeType.BRAKE
    )
    # Re-arm with centered sticks, resume driving, then simulate silent host -> 250 ms Brain watchdog
    joy.axes[1] = 0.0
    joy.axes[2] = 0.0
    t += 0.05
    bridge.step(now=t)
    joy.buttons[BTN_MENU] = 1
    t += 0.05
    bridge.step(now=t)
    joy.buttons[BTN_MENU] = 0
    joy.axes[1] = -0.8
    t += 0.05
    bridge.step(now=t)
    assert adapter.ctrl.state == bd.STATE_ACTIVE and lm.is_spinning
    adapter.timer.advance_ms(250)
    adapter.ctrl.tick()
    wd_ok = (
        adapter.ctrl.state == bd.STATE_SAFE_STOP
        and adapter.ctrl.stop_reason == "WATCHDOG"
        and not lm.is_spinning and not rm.is_spinning
        and lm.last_stop_mode == mock_vex.BrakeType.BRAKE
    )
    rec(7, "Active split-arcade E-stop & 250 ms Brain watchdog halt PORT8 & PORT5",
        estop_ok and wd_ok, f"estop={estop_ok} watchdog={wd_ok}")

    passed = sum(1 for r in results if r["passed"])
    failed = len(results) - passed
    return {"suite": "test_stage_a_arcade", "total": len(results), "passed": passed, "failed": failed, "tests": results}


if __name__ == "__main__":
    print("=== VEXBridge 0.4.0 Stage A Simple Split-Arcade Drivetrain Tests ===")
    summary = run_all()
    print(f"Result: {summary['passed']}/{summary['total']} PASS (failed={summary['failed']})")
    raise SystemExit(0 if summary["failed"] == 0 else 1)
