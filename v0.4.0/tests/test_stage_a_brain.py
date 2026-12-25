#!/usr/bin/env python3
"""
VEXBridge 0.4.0 (Stage A) — Mocked Brain Protocol & Motor-Control Tests

Exercises `brain/brain_drivetrain.py` completely hardware-independently using
simulated `vex` Motor/Brain/Timer objects (`mock_vex.py`).
"""

import importlib
import io

import _path_setup  # noqa: F401
import mock_vex

# Install mock vex module before importing brain_drivetrain
mock_vex.install_mock_vex()
import brain_drivetrain as bd  # noqa: E402


def make_brain_rig(
    max_speed_pct: int = 30,
    max_torque_pct: int = 40,
    slew_accel: int = 200,
    slew_decel: int = 800,
):
    mock_vex.MockMotor.instances.clear()
    timer = mock_vex.MockTimer()
    out_lines: list[str] = []

    cfg = dict(bd.DRIVETRAIN_CONFIG)
    cfg["max_speed_pct"] = max_speed_pct
    cfg["max_torque_pct"] = max_torque_pct
    cfg["slew_accel_pct_per_sec"] = slew_accel
    cfg["slew_decel_pct_per_sec"] = slew_decel

    drv = bd.DrivetrainInterface(config=cfg, motor_cls=mock_vex.MockMotor)
    ring = bd.SpscLineRing()
    ctrl = bd.BrainController(
        drivetrain=drv,
        ring=ring,
        timer_ms_fn=timer.system,
        timer_us_fn=timer.system_high_res,
        stdout_write_fn=out_lines.append,
    )
    return ctrl, drv, ring, timer, out_lines


def send_and_tick(ctrl, ring, timer, lines, step_ms=10, rx_fault=False):
    for item in lines:
        if isinstance(item, tuple):
            ring.push(item[0], item[1])
        else:
            ring.push(item, False)
    timer.advance_ms(step_ms)
    ctrl.tick(rx_fault=rx_fault)


def run_all() -> dict:
    results = []

    def rec(tid: int, name: str, passed: bool, detail: str = "") -> None:
        results.append({"id": tid, "name": name, "passed": bool(passed), "detail": detail})
        status = "PASS" if passed else "FAIL"
        print(f"  [{status}] B{tid:02d} {name}: {detail}")

    # 1. Boot strictly disarmed in SAFE_STOP("BOOT") on PORT8/PORT5, zero spin, rejects D
    ctrl, drv, ring, timer, out = make_brain_rig()
    boot_ok = (
        ctrl.state == bd.STATE_SAFE_STOP
        and ctrl.stop_reason == "BOOT"
        and drv.left_motor.port == mock_vex.Ports.PORT8
        and drv.left_motor.reversed is False
        and drv.right_motor.port == mock_vex.Ports.PORT5
        and drv.right_motor.reversed is True
        and drv.left_motor.max_torque_pct == 40
        and drv.right_motor.max_torque_pct == 40
        and not drv.left_motor.is_spinning
        and not drv.right_motor.is_spinning
        and any(ln.startswith("EVT READY SAFE_STOP ") for ln in out)
    )
    out.clear()
    send_and_tick(ctrl, ring, timer, ["D 50 50 1\n"])
    reject_ok = (
        any(ln.startswith("ERR NOT_ARMED SAFE_STOP 1 ") for ln in out)
        and not drv.left_motor.is_spinning
        and not drv.right_motor.is_spinning
    )
    rec(1, "Boot disarmed SAFE_STOP(BOOT) on PORT8/PORT5, torque=40%, rejects D",
        boot_ok and reject_ok, f"state={ctrl.state} reason={ctrl.stop_reason} out={out}")

    # 2. Port validation rejects duplicate ports and non-drivetrain ports (PORT1, PORT6, PORT9, PORT10)
    rejected_bad_ports = []
    for bad_l, bad_r in [
        (mock_vex.Ports.PORT1, mock_vex.Ports.PORT6),
        (mock_vex.Ports.PORT8, mock_vex.Ports.PORT8),
        (mock_vex.Ports.PORT9, mock_vex.Ports.PORT5),
        (mock_vex.Ports.PORT8, mock_vex.Ports.PORT10),
    ]:
        bad_cfg = dict(bd.DRIVETRAIN_CONFIG)
        bad_cfg["left_port"] = bad_l
        bad_cfg["right_port"] = bad_r
        try:
            bd.DrivetrainInterface(config=bad_cfg, motor_cls=mock_vex.MockMotor)
            rejected_bad_ports.append(False)
        except ValueError:
            rejected_bad_ports.append(True)
    rec(2, "DrivetrainInterface rejects catapult/conveyor/lift/duplicate ports",
        all(rejected_bad_ports), f"checks={rejected_bad_ports}")

    # 3. Explicit re-arm A <seq> re-applies configure_all() after simulated motor power-cycle
    ctrl, drv, ring, timer, out = make_brain_rig()
    drv.left_motor.simulate_power_cycle()
    assert drv.left_motor.max_torque_pct == 100
    out.clear()
    send_and_tick(ctrl, ring, timer, ["A 1\n"])
    ok3 = (
        ctrl.state == bd.STATE_READY
        and any(ln.startswith("OK A 1 READY ") for ln in out)
        and drv.left_motor.max_torque_pct == 40
        and drv.right_motor.max_torque_pct == 40
        and drv.left_motor.stopping_mode == mock_vex.BrakeType.BRAKE
        and drv.right_motor.stopping_mode == mock_vex.BrakeType.BRAKE
    )
    rec(3, "Explicit re-arm A <seq> re-applies torque cap & BRAKE after replug",
        ok3, f"state={ctrl.state} l_torque={drv.left_motor.max_torque_pct} out={out}")

    # 4. Symmetric proportional speed scaling math + OK D scaled echo
    cases = [
        ((100, 100), (30, 30)),
        ((-100, -100), (-30, -30)),
        ((100, -100), (30, -30)),
        ((-50, 50), (-15, 15)),
        ((100, 40), (30, 12)),
        ((-80, -40), (-24, -12)),
        ((100, 0), (30, 0)),
        ((0, 0), (0, 0)),
    ]
    math_ok = all(
        (bd.scale_speed_pct(l, 30), bd.scale_speed_pct(r, 30)) == exp
        for (l, r), exp in cases
    )
    ctrl, drv, ring, timer, out = make_brain_rig(max_speed_pct=30, slew_accel=0)
    send_and_tick(ctrl, ring, timer, ["A 1\n"])
    out.clear()
    send_and_tick(ctrl, ring, timer, ["D 100 40 2\n"])
    echo_ok = (
        any(ln.startswith("OK D 2 ACTIVE 30 12 ") for ln in out)
        and drv.left_motor.spin_dir == mock_vex.DirectionType.FORWARD
        and drv.left_motor.spin_vel == 30
        and drv.left_motor.spin_units == mock_vex.VelocityUnits.PERCENT
        and drv.right_motor.spin_dir == mock_vex.DirectionType.FORWARD
        and drv.right_motor.spin_vel == 12
        and drv.right_motor.spin_units == mock_vex.VelocityUnits.PERCENT
    )
    rec(4, "Proportional speed scaling preserves L:R ratios & echoes scaled targets",
        math_ok and echo_ok, f"math_ok={math_ok} out={out}")

    # 5. Per-side zero stopping: single-wheel pivot (+100, 0) stops right with BRAKE, never spin(0)
    ctrl, drv, ring, timer, out = make_brain_rig(max_speed_pct=30, slew_accel=0)
    send_and_tick(ctrl, ring, timer, ["A 1\n"])
    send_and_tick(ctrl, ring, timer, ["D 100 100 2\n"])
    drv.left_motor.calls.clear()
    drv.right_motor.calls.clear()
    send_and_tick(ctrl, ring, timer, ["D 100 0 3\n"])
    pivot_ok = (
        drv.left_motor.is_spinning
        and drv.left_motor.spin_vel == 30
        and not drv.right_motor.is_spinning
        and drv.right_motor.last_stop_mode == mock_vex.BrakeType.BRAKE
        and not any(c[0] == "spin" and c[2] == 0 for c in drv.right_motor.calls)
    )
    # Full neutral D 0 0 -> immediate stop_all(BRAKE)
    send_and_tick(ctrl, ring, timer, ["D 0 0 4\n"])
    neutral_ok = (
        not drv.left_motor.is_spinning
        and not drv.right_motor.is_spinning
        and drv.left_motor.last_stop_mode == mock_vex.BrakeType.BRAKE
        and drv.right_motor.last_stop_mode == mock_vex.BrakeType.BRAKE
    )
    # Steady-state spin refresh fires every SPIN_REFRESH_MS (100 ms) during constant hold
    send_and_tick(ctrl, ring, timer, ["D 100 100 5\n"], step_ms=10)
    drv.left_motor.calls.clear()
    for i in range(11):
        send_and_tick(ctrl, ring, timer, [f"D 100 100 {6 + i}\n"], step_ms=10)
    refresh_ok = any(c[0] == "spin" for c in drv.left_motor.calls)
    rec(5, "Per-side zero stop(BRAKE), neutral stop, & 10 Hz steady-state spin refresh",
        pivot_ok and neutral_ok and refresh_ok,
        f"pivot_ok={pivot_ok} neutral_ok={neutral_ok} refresh_ok={refresh_ok}")

    # 6. Asymmetric dt_ms slew: 200%/s accel, >=800%/s decel & 0-crossing clamp, 0-tick stop bypass
    ctrl, drv, ring, timer, out = make_brain_rig(max_speed_pct=100, slew_accel=200, slew_decel=800)
    send_and_tick(ctrl, ring, timer, ["A 1\n"])
    # 10 ms tick at 200%/s -> step = 2%
    send_and_tick(ctrl, ring, timer, ["D 100 100 2\n"], step_ms=10)
    accel_step_ok = (ctrl.slew_left == 2 and drv.left_motor.spin_vel == 2)
    # Ramp up via 50 ms ticks to 100%
    seq = 3
    for _ in range(10):
        send_and_tick(ctrl, ring, timer, [f"D 100 100 {seq}\n"], step_ms=50)
        seq += 1
    at_full = (ctrl.slew_left == 100)
    # Reverse command D -100 -100 -> 50 ms tick at 800%/s decels by 40% -> 60%
    send_and_tick(ctrl, ring, timer, [f"D -100 -100 {seq}\n"], step_ms=50)
    decel_fast_ok = (ctrl.slew_left == 60)
    # Neutral D 0 0 bypasses slew in 0 ticks
    send_and_tick(ctrl, ring, timer, [f"D 0 0 {seq + 1}\n"], step_ms=10)
    bypass_ok = (ctrl.slew_left == 0 and ctrl.slew_right == 0 and not drv.left_motor.is_spinning)
    rec(6, "Asymmetric dt_ms slew (200%/s accel, 800%/s decel) & 0-tick neutral bypass",
        accel_step_ok and at_full and decel_fast_ok and bypass_ok,
        f"accel2={accel_step_ok} full={at_full} decel60={decel_fast_ok} bypass={bypass_ok}")

    # 7. Same-batch E-stop rule: [D, S] -> 0 spin & 0 spurious ERR; [A, S] -> SAFE_STOP; [S, A] -> ESTOP_PREEMPT
    ctrl, drv, ring, timer, out = make_brain_rig(slew_accel=0)
    send_and_tick(ctrl, ring, timer, ["A 1\n"])
    out.clear()
    drv.left_motor.calls.clear()
    send_and_tick(ctrl, ring, timer, ["D 80 80 2\n", "S\n"])
    ds_ok = (
        ctrl.state == bd.STATE_SAFE_STOP
        and ctrl.stop_reason == "ESTOP"
        and not drv.left_motor.is_spinning
        and not any(c[0] == "spin" for c in drv.left_motor.calls)
        and not any(ln.startswith("ERR ") for ln in out)
        and any(ln.startswith("OK D 2 ") for ln in out)
        and any(ln.startswith("OK S SAFE_STOP ") for ln in out)
    )
    out.clear()
    send_and_tick(ctrl, ring, timer, ["A 3\n", "S\n"])
    as_ok = (ctrl.state == bd.STATE_SAFE_STOP and any(ln.startswith("OK S SAFE_STOP ") for ln in out))
    out.clear()
    send_and_tick(ctrl, ring, timer, ["S\n", "A 4\n", "D 50 50 5\n"])
    sa_ok = (
        ctrl.state == bd.STATE_SAFE_STOP
        and any(ln.startswith("ERR ESTOP_PREEMPT SAFE_STOP 4 ") for ln in out)
        and any(ln.startswith("ERR NOT_ARMED SAFE_STOP 5 ") for ln in out)
    )
    rec(7, "Same-batch E-stop: [D,S] 0 spin/0 ERR, [A,S]->SAFE_STOP, [S,A]->ERR ESTOP_PREEMPT",
        ds_ok and as_ok and sa_ok, f"ds={ds_ok} as={as_ok} sa={sa_ok}")

    # 8. Partial frame + "\nS\n" recovery via rx_loop
    ctrl, drv, ring, timer, out = make_brain_rig(slew_accel=0)
    send_and_tick(ctrl, ring, timer, ["A 1\n"])
    send_and_tick(ctrl, ring, timer, ["D 60 60 2\n"])
    out.clear()
    # Simulate dangling partial "D 80 " followed by host sending "\nS\n"
    send_and_tick(ctrl, ring, timer, ["D 80 \n", "S\n"])
    partial_ok = (
        ctrl.state == bd.STATE_SAFE_STOP
        and not drv.left_motor.is_spinning
        and any(ln.startswith("ERR MALFORMED ") for ln in out)
        and any(ln.startswith("OK S SAFE_STOP ") for ln in out)
    )
    rec(8, "Partial frame followed by '\\nS\\n' immediately halts motors & replies OK S",
        partial_ok, f"state={ctrl.state} out={out}")

    # 9. Independent 250 ms watchdog: 249 ms stays ACTIVE, 250 ms stops motors BEFORE stdout; P never refreshes WD
    ctrl, drv, ring, timer, out = make_brain_rig(slew_accel=0)
    send_and_tick(ctrl, ring, timer, ["A 1\n"])
    send_and_tick(ctrl, ring, timer, ["D 50 50 2\n"], step_ms=10)
    # Ping at +150 ms must NOT refresh watchdog
    send_and_tick(ctrl, ring, timer, ["P\n"], step_ms=150)
    stat_line = [ln for ln in out if ln.startswith("STAT ")][-1]
    stat_tokens_ok = (len(stat_line.split()) == 14)
    send_and_tick(ctrl, ring, timer, [], step_ms=99)  # +249 ms total
    still_active = (ctrl.state == bd.STATE_ACTIVE and drv.left_motor.is_spinning)
    out.clear()
    # Verify stop happens BEFORE EVT WATCHDOG_STOP is written
    motor_stopped_before_evt = []
    orig_write = ctrl._write

    def spy_write(msg):
        if msg.startswith("EVT WATCHDOG_STOP "):
            motor_stopped_before_evt.append((not drv.left_motor.is_spinning) and (not drv.right_motor.is_spinning))
        orig_write(msg)

    ctrl._write = spy_write
    send_and_tick(ctrl, ring, timer, [], step_ms=1)  # +250 ms total
    wd_ok = (
        ctrl.state == bd.STATE_SAFE_STOP
        and ctrl.stop_reason == "WATCHDOG"
        and ctrl.watchdog_trips == 1
        and ctrl.last_wd_elapsed_ms == 250
        and motor_stopped_before_evt == [True]
    )
    rec(9, "Watchdog: 14-token STAT, P never refreshes WD, stops BEFORE EVT at 250 ms",
        stat_tokens_ok and still_active and wd_ok,
        f"stat14={stat_tokens_ok} active249={still_active} wd250={wd_ok}")

    # 10. Wrap-safe timer & backward-jump TIMER_FAULT protection
    wrap_elapsed, wrap_valid = bd.elapsed_ms_safe(10, bd.TIMER_MOD_MS - 16)
    wrap_ok = (wrap_valid is True and wrap_elapsed == 26)
    neg_cases = [
        bd.elapsed_ms_safe(1000, 1001),
        bd.elapsed_ms_safe(1000, 1272),
        bd.elapsed_ms_safe(1000, 11000),
    ]
    neg_ok = all((not valid and el == bd.WATCHDOG_MS) for el, valid in neg_cases)
    ctrl, drv, ring, timer, out = make_brain_rig(slew_accel=0)
    send_and_tick(ctrl, ring, timer, ["A 1\n"])
    send_and_tick(ctrl, ring, timer, ["D 40 40 2\n"], step_ms=10)
    # Inject sudden backward clock jump (-272 ms)
    timer.now_ms -= 272
    ctrl.tick()
    timer_fault_ok = (
        ctrl.state == bd.STATE_SAFE_STOP
        and ctrl.stop_reason == "TIMER_FAULT"
        and not drv.left_motor.is_spinning
    )
    rec(10, "Wrap-safe timer rollover succeeds; backward jump trips SAFE_STOP(TIMER_FAULT)",
        wrap_ok and neg_ok and timer_fault_ok,
        f"wrap26={wrap_ok} neg_all_fault={neg_ok} timer_fault={timer_fault_ok}")

    # 11. Motor disconnect (installed() == False) stops remaining wheel & blocks re-arm
    ctrl, drv, ring, timer, out = make_brain_rig(slew_accel=0)
    send_and_tick(ctrl, ring, timer, ["A 1\n"])
    send_and_tick(ctrl, ring, timer, ["D 60 60 2\n"])
    drv.right_motor._installed = False
    send_and_tick(ctrl, ring, timer, [], step_ms=10)
    unplug_ok = (
        ctrl.state == bd.STATE_SAFE_STOP
        and ctrl.stop_reason == "MOTOR_FAULT"
        and not drv.left_motor.is_spinning
        and drv.left_motor.last_stop_mode == mock_vex.BrakeType.COAST
    )
    out.clear()
    send_and_tick(ctrl, ring, timer, ["A 3\n"])
    rearm_blocked = (
        ctrl.state == bd.STATE_SAFE_STOP
        and any(ln.startswith("ERR HW_FAULT SAFE_STOP 3 ") for ln in out)
    )
    drv.right_motor._installed = True
    out.clear()
    send_and_tick(ctrl, ring, timer, ["A 4\n"])
    rearm_recovered = (ctrl.state == bd.STATE_READY and any(ln.startswith("OK A 4 READY ") for ln in out))
    rec(11, "Motor unplug halts remaining wheel (COAST), blocks A <seq> until replugged",
        unplug_ok and rearm_blocked and rearm_recovered,
        f"unplug={unplug_ok} blocked={rearm_blocked} recovered={rearm_recovered}")

    # 12. SPSC ring overflow -> RX_OVERFLOW & rx_loop exception -> RX_FAULT & oversized line -> LINE_TOO_LONG
    ctrl, drv, ring, timer, out = make_brain_rig(slew_accel=0)
    send_and_tick(ctrl, ring, timer, ["A 1\n"])
    send_and_tick(ctrl, ring, timer, ["D 50 50 2\n"])
    # Fill all usable ring slots (RING_CAP - 1, including queued A & D!) + 1 overflow drop -> MUST stay SAFE_STOP("RX_OVERFLOW")
    ring.push("A 9\n", False)
    for i in range(bd.RING_CAP - 1):
        ring.push(f"D 10 10 {10 + i}\n", False)
    timer.advance_ms(10)
    ctrl.tick()
    ovf_ok = (
        ctrl.state == bd.STATE_SAFE_STOP
        and ctrl.stop_reason == "RX_OVERFLOW"
        and ring.drops == 1
        and not drv.left_motor.is_spinning
    )
    # Test rx_loop oversized line draining + exception fault_flag
    class FaultyStream:
        def __init__(self):
            self.reads = ["X" * 65, "Y" * 10 + "\n"]
        def readline(self, _n):
            if self.reads:
                return self.reads.pop(0)
            raise RuntimeError("simulated rx crash")

    r2 = bd.SpscLineRing()
    fault_box = [False]
    bd.rx_loop(r2, fault_box, stdin_obj=FaultyStream(), wait_fn=mock_vex.mock_wait)
    batch = r2.drain_batch()
    rx_ovf_exc_ok = (batch == [("", True)] and fault_box[0] is True)
    ctrl2, drv2, ring2, timer2, out2 = make_brain_rig(slew_accel=0)
    send_and_tick(ctrl2, ring2, timer2, ["A 1\n"])
    send_and_tick(ctrl2, ring2, timer2, ["D 50 50 2\n"])
    send_and_tick(ctrl2, ring2, timer2, [("", True)], rx_fault=True)
    rx_fault_ok = (
        ctrl2.state == bd.STATE_SAFE_STOP
        and ctrl2.stop_reason == "RX_FAULT"
        and not drv2.left_motor.is_spinning
        and any(ln.startswith("ERR LINE_TOO_LONG ") for ln in out2)
    )
    rec(12, "SPSC ring overflow (RX_OVERFLOW), oversized line, and rx_loop exception (RX_FAULT)",
        ovf_ok and rx_ovf_exc_ok and rx_fault_ok,
        f"ovf={ovf_ok} rx_drain={rx_ovf_exc_ok} rx_fault={rx_fault_ok}")

    # 13. Sequence validation (DUPLICATE, STALE, OUT_OF_RANGE, MALFORMED) & per-motor stop_all() isolation
    ctrl, drv, ring, timer, out = make_brain_rig(slew_accel=0)
    send_and_tick(ctrl, ring, timer, ["A 10\n"])
    out.clear()
    send_and_tick(ctrl, ring, timer, [
        "D 20 20 10\n",     # duplicate
        "D 20 20 5\n",      # stale
        "D 101 0 11\n",     # out of range
        "D 10.5 0 12\n",    # malformed float
        "BOGUS\n",          # unknown cmd
    ])
    seq_ok = (
        any("ERR DUPLICATE_SEQ " in ln for ln in out)
        and any("ERR STALE_SEQ " in ln for ln in out)
        and any("ERR OUT_OF_RANGE " in ln for ln in out)
        and sum("ERR MALFORMED " in ln for ln in out) == 2
    )
    send_and_tick(ctrl, ring, timer, ["D 50 50 11\n"])
    drv.left_motor.raise_on_stop = True
    drv.stop_all(mock_vex.BrakeType.COAST)
    isolation_ok = (not drv.right_motor.is_spinning and drv.right_motor.last_stop_mode == mock_vex.BrakeType.COAST)
    rec(13, "Sequence/format rejection & per-motor stop_all() exception isolation",
        seq_ok and isolation_ok, f"seq_ok={seq_ok} isolation_ok={isolation_ok}")

    passed = sum(1 for r in results if r["passed"])
    failed = len(results) - passed
    return {"suite": "test_stage_a_brain", "total": len(results), "passed": passed, "failed": failed, "tests": results}


if __name__ == "__main__":
    print("=== VEXBridge 0.4.0 Stage A Mocked Brain & Motor Tests ===")
    summary = run_all()
    print(f"Result: {summary['passed']}/{summary['total']} PASS (failed={summary['failed']})")
    raise SystemExit(0 if summary["failed"] == 0 else 1)
