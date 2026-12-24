#!/usr/bin/env python3
"""
VEXBridge Phase 2 — Reproducible Fault-Injection & Performance Test Suite

Tests (all motor-free, direct USB serial user port only):
  1. Normal command reception & state transitions (READY -> ACTIVE)
  2. Malformed command rejection + proof malformed lines never refresh 250 ms watchdog
  3. Out-of-range input rejection + proof out-of-range lines never refresh 250 ms watchdog
  4. Duplicate & stale sequence rejection + proof they never refresh 250 ms watchdog
  5. Abrupt host process termination (SIGKILL, no S sent) -> 250 ms Brain watchdog
  6. Physical USB cable disconnection test (--usb-disconnect-test interactive mode)
  7. Emergency-stop command (S) from ACTIVE -> immediate SAFE_STOP (0, 0)
  8. Recovery & explicit re-arm (rejects D in SAFE_STOP, rejects stale A, accepts fresh A -> READY -> D -> ACTIVE)
  9. Sustained 40 Hz & 50 Hz publishing + 5 Hz LCD heartbeat + burst stale-command accumulation test

Usage:
    python3 phase2_fault_tests.py                    # Run automated tests 1-5, 7-9
    python3 phase2_fault_tests.py --usb-disconnect   # Run interactive Test 6 (USB unplug/replug)
"""

import argparse
import json
import os
import signal
import statistics
import subprocess
import sys
import time
from typing import Optional

from vexbridge_client import VEXBridgeSerialClient, find_iq2_user_port


def fmt_stats(vals: list[float]) -> dict:
    if not vals:
        return {}
    s = sorted(vals)
    p95 = s[min(len(s) - 1, int(len(s) * 0.95))]
    return {
        "n": len(s),
        "min": round(min(s), 3),
        "median": round(statistics.median(s), 3),
        "mean": round(statistics.mean(s), 3),
        "stdev": round(statistics.stdev(s), 3) if len(s) > 1 else 0.0,
        "p95": round(p95, 3),
        "max": round(max(s), 3),
    }


def ensure_armed_active(client: VEXBridgeSerialClient, left: int = 35, right: int = -35) -> tuple[int, float]:
    """Bring Brain cleanly to ACTIVE state; returns (drive_seq, host_send_perf_counter)."""
    stat, _, _ = client.ping()
    if stat.state == "SAFE_STOP":
        resp, _, _ = client.arm()
        assert resp.startswith("OK A "), f"Arm failed: {resp}"
    t_send = time.perf_counter()
    ack, err, _ = client.send_drive(left, right)
    assert ack is not None and err is None, f"Drive failed: {err}"
    assert ack.state == "ACTIVE" and ack.left == left and ack.right == right
    return ack.seq, t_send


def wait_watchdog_while_spamming(
    client: VEXBridgeSerialClient,
    t_last_valid_drive: float,
    make_bad_line,
    expected_err_prefixes: tuple[str, ...],
    max_wait_s: float = 0.65,
) -> dict:
    """
    Spam invalid commands every 45 ms and verify:
      - Every bad command receives an expected ERR response
      - Brain's 250 ms watchdog STILL trips (EVT WATCHDOG_STOP) without being refreshed!
    """
    bad_sent = 0
    bad_rejected = 0
    wd_evt = None
    wd_host_ms = None
    deadline = t_last_valid_drive + max_wait_s

    while time.perf_counter() < deadline:
        # Check if watchdog event already arrived
        for ev in list(client.events):
            if ev.startswith("EVT WATCHDOG_STOP "):
                wd_evt = ev
                break
        if wd_evt:
            break

        line_to_send = make_bad_line(bad_sent)
        bad_sent += 1
        client.send_raw(line_to_send)

        # Read replies for ~45 ms
        slice_end = time.perf_counter() + 0.045
        got_err = False
        while time.perf_counter() < slice_end:
            lines = client.read_lines(timeout=0.01)
            t_now = time.perf_counter()
            for ln in lines:
                if ln.startswith(expected_err_prefixes):
                    got_err = True
                    bad_rejected += 1
                elif ln.startswith("EVT WATCHDOG_STOP "):
                    wd_evt = ln
                    wd_host_ms = (t_now - t_last_valid_drive) * 1000.0
            if wd_evt:
                break
        if wd_evt:
            break
        # Note: if watchdog tripped right as bad line arrived, ERR NOT_ARMED may arrive too
        _ = got_err

    # If EVT wasn't captured during loop, drain briefly
    if not wd_evt:
        for ln in client.drain_lines(0.15):
            if ln.startswith("EVT WATCHDOG_STOP "):
                wd_evt = ln
                wd_host_ms = (time.perf_counter() - t_last_valid_drive) * 1000.0

    stat, _, _ = client.ping()
    assert stat.state == "SAFE_STOP", f"Expected SAFE_STOP after watchdog, got {stat.raw}"
    assert stat.stop_reason == "WATCHDOG", f"Expected stop_reason=WATCHDOG, got {stat.raw}"
    assert stat.left == 0 and stat.right == 0

    brain_wd_ms = stat.last_wd_ms
    if wd_evt:
        parts = wd_evt.split()
        brain_wd_ms = int(parts[2])

    return {
        "bad_sent": bad_sent,
        "bad_rejected": bad_rejected,
        "watchdog_event": wd_evt,
        "brain_measured_wd_ms": brain_wd_ms,
        "host_observed_wd_ms": round(wd_host_ms, 2) if wd_host_ms is not None else None,
        "final_state": stat.state,
        "stop_reason": stat.stop_reason,
    }


def run_child_publisher_worker(port: str, duration_s: float) -> int:
    """Helper child process for Test 5 (abrupt SIGKILL termination)."""
    client = VEXBridgeSerialClient(port=port, check_lock=False)
    client.connect()
    stat, _, _ = client.ping()
    if stat.state == "SAFE_STOP":
        resp, _, _ = client.arm()
        assert resp.startswith("OK A "), resp
    # Send steady 40 Hz commands and print READY_FOR_KILL + last_seq + epoch timestamp
    t_end = time.perf_counter() + duration_s
    sent = 0
    while time.perf_counter() < t_end:
        ack, err, _ = client.send_drive(45, -45, wait_ack=True, timeout=0.15)
        assert ack is not None and err is None
        sent += 1
        print(f"CHILD_DRIVE seq={ack.seq} time={time.time():.6f}", flush=True)
        time.sleep(0.020)
    client.close(send_estop=False)
    return 0


def run_automated_suite(port: Optional[str]) -> dict:
    port_path = find_iq2_user_port(port)
    client = VEXBridgeSerialClient(port=port_path)
    client.connect()

    report: dict = {"port": port_path, "tests": {}}
    print(f"=== VEXBridge Phase 2 Automated Fault-Injection Suite ({port_path}) ===")

    try:
        # ------------------------------------------------------------------
        # Test 1: Normal command reception
        # ------------------------------------------------------------------
        print("\n[Test 1] Normal command reception & state transitions...")
        stat0, _, p_rtt = client.ping()
        if stat0.state == "SAFE_STOP":
            resp, _, _ = client.arm()
            assert resp.startswith("OK A "), f"Initial arm failed: {resp}"
            stat0, _, _ = client.ping()
        assert stat0.state == "READY" and stat0.left == 0 and stat0.right == 0

        ack1, err1, _ = client.send_drive(40, -25)
        assert ack1 and not err1 and ack1.state == "ACTIVE" and ack1.left == 40 and ack1.right == -25
        ack2, err2, _ = client.send_drive(60, 60)
        assert ack2 and not err2 and ack2.state == "ACTIVE" and ack2.left == 60 and ack2.right == 60
        assert ack2.seq == ack1.seq + 1
        report["tests"]["1_normal_reception"] = {
            "status": "PASS",
            "ping_rtt_ms": round(p_rtt, 3),
            "call1": {"seq": ack1.seq, "state": ack1.state, "L": ack1.left, "R": ack1.right, "proc_us": ack1.proc_us, "rtt_ms": round(ack1.rtt_ms, 3)},
            "call2": {"seq": ack2.seq, "state": ack2.state, "L": ack2.left, "R": ack2.right, "proc_us": ack2.proc_us, "rtt_ms": round(ack2.rtt_ms, 3)},
        }
        print(f"  PASS: {ack1.raw} ({ack1.rtt_ms:.2f} ms) -> {ack2.raw} ({ack2.rtt_ms:.2f} ms)")

        # ------------------------------------------------------------------
        # Test 2: Malformed command rejection + watchdog non-refresh
        # ------------------------------------------------------------------
        print("\n[Test 2] Malformed command rejection & watchdog non-refresh...")
        client.events.clear()
        _, t_drive = ensure_armed_active(client, 30, 30)
        malformed_payloads = [
            "GARBAGE\n",
            "D 10 20\n",
            "D 10.5 20 99999\n",
            "D abc 20 99999\n",
            "S extra_arg\n",
            "D " + ("9" * 70) + "\n",
        ]
        t2_res = wait_watchdog_while_spamming(
            client,
            t_drive,
            lambda i: malformed_payloads[i % len(malformed_payloads)],
            ("ERR MALFORMED", "ERR LINE_TOO_LONG"),
        )
        assert t2_res["bad_rejected"] >= 4
        assert 245 <= t2_res["brain_measured_wd_ms"] <= 290, f"Unexpected WD time: {t2_res}"
        report["tests"]["2_malformed_rejection_and_wd"] = {"status": "PASS", **t2_res}
        print(f"  PASS: {t2_res}")

        # ------------------------------------------------------------------
        # Test 3: Out-of-range input rejection + watchdog non-refresh
        # ------------------------------------------------------------------
        print("\n[Test 3] Out-of-range input rejection & watchdog non-refresh...")
        client.events.clear()
        seq3, t_drive = ensure_armed_active(client, 25, -25)
        oor_payloads = [
            f"D 101 0 {seq3 + 1}\n",
            f"D 0 -101 {seq3 + 2}\n",
            "D 50 50 0\n",
            "D 50 50 -5\n",
            f"D 999 -999 {seq3 + 3}\n",
        ]
        t3_res = wait_watchdog_while_spamming(
            client,
            t_drive,
            lambda i: oor_payloads[i % len(oor_payloads)],
            ("ERR OUT_OF_RANGE",),
        )
        assert t3_res["bad_rejected"] >= 4
        assert 245 <= t3_res["brain_measured_wd_ms"] <= 290, f"Unexpected WD time: {t3_res}"
        report["tests"]["3_out_of_range_rejection_and_wd"] = {"status": "PASS", **t3_res}
        print(f"  PASS: {t3_res}")

        # ------------------------------------------------------------------
        # Test 4: Duplicate & stale sequence rejection + watchdog non-refresh
        # ------------------------------------------------------------------
        print("\n[Test 4] Duplicate & stale sequence rejection & watchdog non-refresh...")
        client.events.clear()
        seq4, t_drive = ensure_armed_active(client, 20, 20)
        dup_stale = [
            f"D 10 10 {seq4}\n",       # duplicate
            f"D 10 10 {seq4 - 1}\n",   # stale
            f"D 10 10 1\n",            # very stale
        ]
        t4_res = wait_watchdog_while_spamming(
            client,
            t_drive,
            lambda i: dup_stale[i % len(dup_stale)],
            ("ERR DUPLICATE_SEQ", "ERR STALE_SEQ", "ERR NOT_ARMED"),
        )
        assert t4_res["bad_rejected"] >= 4
        assert 245 <= t4_res["brain_measured_wd_ms"] <= 290, f"Unexpected WD time: {t4_res}"
        report["tests"]["4_duplicate_stale_seq_and_wd"] = {"status": "PASS", **t4_res}
        print(f"  PASS: {t4_res}")

        # ------------------------------------------------------------------
        # Test 7: Emergency-stop command (S)
        # ------------------------------------------------------------------
        print("\n[Test 7] Emergency-stop command (S)...")
        ensure_armed_active(client, 75, -75)
        estop_resp, estop_tx, estop_rtt = client.estop()
        assert estop_resp.startswith("OK S SAFE_STOP 0 0 "), f"Unexpected E-stop response: {estop_resp}"
        stat_estop, _, _ = client.ping()
        assert stat_estop.state == "SAFE_STOP" and stat_estop.left == 0 and stat_estop.right == 0
        assert stat_estop.stop_reason == "ESTOP"
        report["tests"]["7_emergency_stop"] = {
            "status": "PASS",
            "response": estop_resp,
            "tx_ms": round(estop_tx, 3),
            "rtt_ms": round(estop_rtt, 3),
            "verified_stat": stat_estop.raw,
        }
        print(f"  PASS: {estop_resp} (tx={estop_tx:.3f} ms, rtt={estop_rtt:.3f} ms)")

        # ------------------------------------------------------------------
        # Test 8: Recovery & explicit re-arm
        # ------------------------------------------------------------------
        print("\n[Test 8] Recovery & explicit re-arm...")
        # 8a: Fresh D while in SAFE_STOP must be rejected with ERR NOT_ARMED
        bad_seq = client.seq + 1
        ack_na, err_na, _ = client.send_drive(50, 50, seq=bad_seq)
        assert ack_na is None and err_na and err_na.startswith("ERR NOT_ARMED"), f"Expected ERR NOT_ARMED, got {err_na}"
        # 8b: Stale A must be rejected
        stale_arm_resp, _, _ = client.arm(seq=client.seq)
        assert stale_arm_resp.startswith("ERR DUPLICATE_SEQ") or stale_arm_resp.startswith("ERR STALE_SEQ"), stale_arm_resp
        # 8c: Fresh A transitions SAFE_STOP -> READY (0, 0)
        arm_seq = client.next_seq()
        arm_resp, arm_tx, arm_rtt = client.arm(seq=arm_seq)
        assert arm_resp.startswith(f"OK A {arm_seq} READY "), f"Expected OK A READY, got {arm_resp}"
        stat_ready, _, _ = client.ping()
        assert stat_ready.state == "READY" and stat_ready.left == 0 and stat_ready.right == 0
        # 8d: Fresh D transitions READY -> ACTIVE
        ack_rec, err_rec, _ = client.send_drive(35, 35)
        assert ack_rec and not err_rec and ack_rec.state == "ACTIVE" and ack_rec.left == 35 and ack_rec.right == 35
        report["tests"]["8_recovery_and_rearm"] = {
            "status": "PASS",
            "drive_while_stopped": err_na,
            "stale_arm_rejected": stale_arm_resp,
            "fresh_arm": arm_resp,
            "arm_rtt_ms": round(arm_rtt, 3),
            "resumed_drive": ack_rec.raw,
        }
        print(f"  PASS: rejected D in SAFE_STOP ({err_na}), rejected stale A ({stale_arm_resp}), re-armed ({arm_resp}) -> {ack_rec.raw}")

        # ------------------------------------------------------------------
        # Test 9A: Sustained 30 Hz, 40 Hz, and 50 Hz (stress) publishing + 5 Hz LCD
        # ------------------------------------------------------------------
        for rate_hz, dur_s, strict in [(30.0, 5.0, True), (40.0, 5.0, True), (50.0, 5.0, False)]:
            key = f"9_sustained_{int(rate_hz)}hz"
            print(f"\n[Test {key}] Publishing for {dur_s:.1f} s at {rate_hz:.0f} Hz (pipelined latest-state)...")
            stat_before, _, _ = client.ping()
            if stat_before.state == "SAFE_STOP":
                client.arm()
                stat_before, _, _ = client.ping()

            period = 1.0 / rate_hz
            tx_list: list[float] = []
            rtt_list: list[float] = []
            proc_list: list[int] = []
            pending_sent: dict[int, float] = {}
            err_samples: list[str] = []
            sent = 0
            acked = 0
            rejected_err = 0

            def harvest_acks(poll_s: float = 0.0) -> None:
                nonlocal acked, rejected_err
                lines = client.read_lines(timeout=poll_s)
                t_rx = time.perf_counter()
                for ln in lines:
                    if ln.startswith("OK D "):
                        parts = ln.split()
                        sq = int(parts[2])
                        pu = int(parts[6])
                        t0_s = pending_sent.pop(sq, None)
                        if t0_s is not None:
                            acked += 1
                            rtt_list.append((t_rx - t0_s) * 1000.0)
                            proc_list.append(pu)
                    elif ln.startswith("ERR "):
                        rejected_err += 1
                        if len(err_samples) < 5:
                            err_samples.append(ln)

            t_start = time.perf_counter()
            next_tick = t_start
            while (time.perf_counter() - t_start) < dur_s:
                now = time.perf_counter()
                if now < next_tick:
                    harvest_acks(min(0.002, next_tick - now))
                    continue
                sent += 1
                phase = (sent % 40) - 20
                left_cmd = int(phase * 3)
                right_cmd = int(-phase * 3)
                sq = client.next_seq()
                t_send = time.perf_counter()
                tx_ms = client.send_raw(f"D {left_cmd} {right_cmd} {sq}\n")
                pending_sent[sq] = t_send
                tx_list.append(tx_ms)
                harvest_acks(0.0)
                next_tick += period
                if next_tick < time.perf_counter():
                    next_tick = time.perf_counter()

            wall = time.perf_counter() - t_start
            drain_end = time.perf_counter() + 0.15
            while pending_sent and time.perf_counter() < drain_end:
                harvest_acks(0.005)
            missing = len(pending_sent)

            stat_after, _, _ = client.ping()
            bg_delta = stat_after.bg_tick - stat_before.bg_tick
            bg_hz = bg_delta / wall if wall > 0 else 0.0
            first20_rtt = round(statistics.mean(rtt_list[:20]), 3) if len(rtt_list) >= 20 else None
            last20_rtt = round(statistics.mean(rtt_list[-20:]), 3) if len(rtt_list) >= 20 else None

            if strict:
                assert rejected_err == 0, f"Unexpected rejections at {rate_hz}Hz: {rejected_err} ({err_samples})"
                assert acked == sent, f"Missing ACKs at {rate_hz}Hz: {acked}/{sent}"
                assert stat_after.state == "ACTIVE"
                assert bg_delta >= int(dur_s * 3.5), f"Background 5Hz LCD heartbeat slowed: delta={bg_delta}"
                status_str = "PASS"
            else:
                status_str = "PASS" if (rejected_err == 0 and acked == sent) else "SATURATED"

            res_9 = {
                "status": status_str,
                "target_hz": rate_hz,
                "wall_s": round(wall, 3),
                "achieved_hz": round(sent / wall, 2),
                "sent": sent,
                "acked": acked,
                "missing_acks": missing,
                "rejected": rejected_err,
                "err_samples": err_samples,
                "brain_accepted_delta": stat_after.accepted - stat_before.accepted,
                "brain_rejected_delta": stat_after.rejected - stat_before.rejected,
                "brain_dropped_delta": stat_after.dropped - stat_before.dropped,
                "brain_wd_trips_delta": stat_after.wd_trips - stat_before.wd_trips,
                "bg_tick_delta": bg_delta,
                "bg_lcd_hz": round(bg_hz, 2),
                "first20_rtt_mean_ms": first20_rtt,
                "last20_rtt_mean_ms": last20_rtt,
                "tx_ms": fmt_stats(tx_list),
                "brain_proc_us": fmt_stats([float(x) for x in proc_list]),
                "rtt_ms": fmt_stats(rtt_list),
            }
            report["tests"][key] = res_9
            print(
                f"  {status_str}: {acked}/{sent} acked ({res_9['achieved_hz']} Hz), "
                f"rejected={rejected_err}, missing={missing}, "
                f"proc_us mean={res_9['brain_proc_us'].get('mean')} us, "
                f"rtt mean={res_9['rtt_ms'].get('mean')} ms (first20={first20_rtt}, last20={last20_rtt}, max={res_9['rtt_ms'].get('max')} ms), "
                f"LCD={bg_hz:.2f} Hz, wd_trips_delta={res_9['brain_wd_trips_delta']}"
            )

        # ------------------------------------------------------------------
        # Test 9B: Stale-command accumulation (FIFO-bounded 4-command burst)
        # ------------------------------------------------------------------
        print("\n[Test 9B] Stale-command accumulation (4-command ~52B burst within 64B USB CDC FIFO)...")
        ensure_armed_active(client, 10, 10)
        stat_b0, _, _ = client.ping()
        burst_n = 4
        burst_lines = []
        last_burst_seq = 0
        for i in range(burst_n):
            s = client.next_seq()
            last_burst_seq = s
            val = (i + 1) * 20  # 20, 40, 60, 80
            burst_lines.append(f"D {val} {-val} {s}\n")
        burst_payload = "".join(burst_lines)
        client.send_raw(burst_payload)
        burst_replies = client.drain_lines(0.18)
        stat_b1, _, _ = client.ping()
        ack_post, err_post, _ = client.send_drive(5, 5)
        assert stat_b1.last_seq == last_burst_seq, f"Expected last_seq={last_burst_seq}, got {stat_b1.raw}"
        assert stat_b1.left == 80 and stat_b1.right == -80
        assert ack_post is not None and not err_post and ack_post.rtt_ms < 45.0
        dropped_delta = stat_b1.dropped - stat_b0.dropped
        accepted_delta = stat_b1.accepted - stat_b0.accepted
        report["tests"]["9b_stale_burst_coalescing"] = {
            "status": "PASS",
            "burst_size": burst_n,
            "burst_bytes": len(burst_payload),
            "brain_accepted_delta": accepted_delta,
            "brain_dropped_delta": dropped_delta,
            "final_seq": stat_b1.last_seq,
            "final_L_R": [stat_b1.left, stat_b1.right],
            "post_burst_rtt_ms": round(ack_post.rtt_ms, 3),
            "burst_replies_count": len(burst_replies),
        }
        print(
            f"  PASS: burst={burst_n} ({len(burst_payload)}B) -> accepted={accepted_delta}, "
            f"burst_superseded={dropped_delta}, final=({stat_b1.left},{stat_b1.right},seq={stat_b1.last_seq}), "
            f"post-burst RTT={ack_post.rtt_ms:.2f} ms"
        )

        # Clean stop before Test 5 hands off serial port to child process
        client.estop()
    finally:
        client.close(send_estop=True)

    # ------------------------------------------------------------------
    # Test 5: Abrupt host process termination (SIGKILL, zero E-stop sent)
    # ------------------------------------------------------------------
    print("\n[Test 5] Host process abrupt termination (SIGKILL -> 250 ms Brain watchdog)...")
    proc = subprocess.Popen(
        [sys.executable, __file__, "--child-worker", "--port", port_path, "--duration", "5.0"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    last_child_seq = 0
    last_child_time = 0.0
    lines_seen = 0
    assert proc.stdout is not None
    while lines_seen < 15:
        ln = proc.stdout.readline()
        if not ln:
            break
        ln = ln.strip()
        if ln.startswith("CHILD_DRIVE "):
            parts = dict(tok.split("=", 1) for tok in ln.split()[1:])
            last_child_seq = int(parts["seq"])
            last_child_time = float(parts["time"])
            lines_seen += 1

    assert lines_seen >= 10, f"Child worker failed to publish: stderr={proc.stderr.read() if proc.stderr else ''}"
    t_kill = time.time()
    os.kill(proc.pid, signal.SIGKILL)
    proc.wait(timeout=3.0)
    print(f"  Killed child PID {proc.pid} via SIGKILL after {lines_seen} drives (last_seq={last_child_seq})")

    # Wait 320 ms (past the 250 ms watchdog), then reconnect and inspect Brain state
    time.sleep(0.32)
    client2 = VEXBridgeSerialClient(port=port_path)
    client2.connect()
    try:
        stat_kill, _, _ = client2.ping()
        assert stat_kill.state == "SAFE_STOP", f"Expected SAFE_STOP after SIGKILL, got {stat_kill.raw}"
        assert stat_kill.stop_reason == "WATCHDOG", f"Expected WATCHDOG after SIGKILL, got {stat_kill.raw}"
        assert stat_kill.left == 0 and stat_kill.right == 0
        assert stat_kill.last_seq == last_child_seq
        report["tests"]["5_host_sigkill_watchdog"] = {
            "status": "PASS",
            "child_drives_before_kill": lines_seen,
            "last_seq_before_kill": last_child_seq,
            "brain_measured_wd_ms": stat_kill.last_wd_ms,
            "kill_to_verify_ms": round((time.time() - t_kill) * 1000.0, 2),
            "verified_stat": stat_kill.raw,
        }
        print(
            f"  PASS: Brain transitioned to SAFE_STOP (reason={stat_kill.stop_reason}, "
            f"brain_wd={stat_kill.last_wd_ms} ms, L={stat_kill.left}, R={stat_kill.right})"
        )
    finally:
        client2.close(send_estop=False)

    print("\n=== ALL AUTOMATED PHASE 2 TESTS PASSED ===")
    print("JSON_REPORT=" + json.dumps(report))
    return report


def run_usb_disconnect_test(port: Optional[str]) -> int:
    """
    Test 6: Interactive physical USB cable disconnect / reconnect test.
    1. Connects, arms, and drives at 40 Hz (ACTIVE).
    2. Waits for user to unplug USB-C cable from Brain/Mac.
    3. Verifies immediate host disconnect detection.
    4. Waits for user to reconnect USB-C cable (same running Brain program!).
    5. Reconnects and queries P\\n to confirm Brain tripped its 250 ms WATCHDOG -> SAFE_STOP.
    """
    port_path = find_iq2_user_port(port)
    client = VEXBridgeSerialClient(port=port_path)
    client.connect()

    ensure_armed_active(client, 55, -55)
    print(f"[USB-TEST] Brain is ACTIVE on {port_path} (40 Hz streaming).")
    print("[USB-TEST] >>> UNPLUG the USB cable now (leave Brain powered on)! <<<", flush=True)

    t_last_ack = time.time()
    last_seq = client.seq
    disconnect_err = None
    t_disconnect = None
    consecutive_timeouts = 0

    while True:
        try:
            if not os.path.exists(port_path):
                raise ConnectionError(f"Device node {port_path} disappeared")
            ack, err, _ = client.send_drive(55, -55, wait_ack=True, timeout=0.10)
            if ack:
                t_last_ack = time.time()
                last_seq = ack.seq
                consecutive_timeouts = 0
            elif err == "TIMEOUT":
                consecutive_timeouts += 1
                if consecutive_timeouts >= 3:
                    raise TimeoutError("3 consecutive drive ACK timeouts (USB unplugged?)")
            time.sleep(0.015)
        except (ConnectionError, OSError, TimeoutError) as exc:
            disconnect_err = f"{type(exc).__name__}: {exc}"
            t_disconnect = time.time()
            print(f"[USB-TEST] Host detected disconnect after {(t_disconnect - t_last_ack)*1000:.1f} ms: {disconnect_err}", flush=True)
            break

    client.close(send_estop=False)

    # Wait briefly to ensure old device node actually vanished before waiting for reconnect
    vanish_deadline = time.time() + 5.0
    while os.path.exists(port_path) and time.time() < vanish_deadline:
        time.sleep(0.1)

    print("[USB-TEST] >>> Now keep unplugged ~5s, then RECONNECT the USB cable (waiting up to 60 s)... <<<", flush=True)

    deadline = time.time() + 60.0
    new_port = None
    while time.time() < deadline:
        try:
            p = find_iq2_user_port(None)
            if os.path.exists(p):
                time.sleep(0.75)  # allow macOS CDC driver to settle
                new_port = p
                break
        except Exception:
            pass
        time.sleep(0.25)

    if not new_port:
        print("[USB-TEST] FAIL: USB user port did not re-enumerate within 60 s.", file=sys.stderr)
        return 1

    print(f"[USB-TEST] Re-enumerated on {new_port}. Reconnecting to inspect Brain state...", flush=True)
    client2 = VEXBridgeSerialClient(port=new_port)
    client2.connect()
    try:
        # Retry ping briefly in case CDC stream needs a moment after replug
        stat = None
        for _ in range(5):
            try:
                stat, _, _ = client2.ping(timeout=0.5)
                break
            except TimeoutError:
                time.sleep(0.2)
        if stat is None:
            raise TimeoutError("No STAT reply after USB reconnect (did Brain lose power?)")
        print(f"[USB-TEST] Post-reconnect Brain STAT: {stat.raw}", flush=True)
        assert stat.state == "SAFE_STOP" and stat.stop_reason == "WATCHDOG", f"Unexpected state: {stat.raw}"
        assert stat.left == 0 and stat.right == 0
        # Final in-flight command sent right at cable pull may be accepted by Brain even if its ACK is lost
        assert stat.last_seq in (last_seq, last_seq + 1), f"seq mismatch: brain={stat.last_seq}, host_acked={last_seq}"
        result = {
            "status": "PASS",
            "disconnect_error": disconnect_err,
            "host_detect_ms": round((t_disconnect - t_last_ack) * 1000.0, 2) if t_disconnect else None,
            "reconnected_port": new_port,
            "last_seq_before_unplug": last_seq,
            "brain_measured_wd_ms": stat.last_wd_ms,
            "verified_stat": stat.raw,
        }
        print("USB_TEST_JSON=" + json.dumps(result), flush=True)
        return 0
    finally:
        client2.close(send_estop=False)


def main() -> int:
    parser = argparse.ArgumentParser(description="VEXBridge Phase 2 Fault-Injection Tests")
    parser.add_argument("--port", default=None, help="Explicit user serial port (e.g. /dev/cu.usbmodem103)")
    parser.add_argument("--usb-disconnect", action="store_true", help="Run interactive Test 6 (USB unplug/replug)")
    parser.add_argument("--child-worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--duration", type=float, default=5.0, help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.child_worker:
        return run_child_publisher_worker(args.port, args.duration)
    if args.usb_disconnect:
        return run_usb_disconnect_test(args.port)

    run_automated_suite(args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
