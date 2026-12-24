#!/usr/bin/env python3
"""
VEXBridge Phase 3C — Controlled Physical Brain Bench Fault & 10-Minute Endurance Runner

Uses the existing Phase 2 `VEXBridgeSerialClient` and Phase 3B `StadiaVEXBridge`
without modifying any Phase 2 or Phase 3B source files.
NEVER accesses `/dev/cu.usbmodem101` (User Port `/dev/cu.usbmodem103` only).
Strictly non-actuating (placeholder Brain state only; zero motors connected).

Usage:
    python3 phase3c_bench_and_endurance.py --bench-faults
    python3 phase3c_bench_and_endurance.py --endurance --duration 600 --rate 40
    python3 phase3c_bench_and_endurance.py --all --duration 600 --rate 40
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

from stadia_input_mapper import StadiaInputMapper, StadiaMapperConfig
from stadia_safety import SAFETY_SAFE_STOP, SafetyController
from stadia_vexbridge import MAX_RATE_HZ, StadiaVEXBridge
from vexbridge_client import VEXBridgeSerialClient, find_iq2_user_port


def calc_stats(vals: list[float]) -> dict:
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


def child_sigkill_worker(port: str) -> int:
    """Child process streaming at 40 Hz until killed via SIGKILL (zero S sent)."""
    client = VEXBridgeSerialClient(port=port, check_lock=False)
    client.connect()
    stat, _, _ = client.ping()
    if stat.state == "SAFE_STOP":
        resp, _, _ = client.arm()
        assert resp.startswith("OK A "), resp
    period = 1.0 / 40.0
    next_t = time.perf_counter()
    sent = 0
    while sent < 200:
        now = time.perf_counter()
        if now < next_t:
            time.sleep(min(0.002, next_t - now))
            continue
        ack, err, _ = client.send_drive(40, -40, wait_ack=True, timeout=0.15)
        assert ack is not None and err is None, f"Child drive failed: {err}"
        sent += 1
        print(f"CHILD_ACTIVE seq={ack.seq}", flush=True)
        next_t += period
    client.close(send_estop=False)
    return 0


def run_bench_fault_tests(port: Optional[str], save_path: str) -> dict:
    port_path = find_iq2_user_port(port)
    print(f"=== Phase 3C Controlled Brain Bench Fault Tests ({port_path}) ===", flush=True)
    results: dict = {"port": port_path, "tests": {}}

    # 1. Host process termination (SIGKILL) -> Brain watchdog SAFE_STOP
    print("\n[Bench 1] Host process SIGKILL -> Brain watchdog SAFE_STOP...", flush=True)
    proc = subprocess.Popen(
        [sys.executable, __file__, "--child-sigkill", "--port", port_path],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    last_seq = 0
    count = 0
    assert proc.stdout is not None
    while count < 15:
        ln = proc.stdout.readline()
        if not ln:
            break
        ln = ln.strip()
        if ln.startswith("CHILD_ACTIVE "):
            last_seq = int(ln.split("seq=")[1])
            count += 1
    assert count >= 10, f"Child worker failed: {proc.stderr.read() if proc.stderr else ''}"
    os.kill(proc.pid, signal.SIGKILL)
    proc.wait(timeout=3.0)
    time.sleep(0.35)  # Past 250-275 ms watchdog

    client = VEXBridgeSerialClient(port=port_path)
    client.connect()
    try:
        stat_wd, _, _ = client.ping()
        assert stat_wd.state == "SAFE_STOP" and stat_wd.stop_reason == "WATCHDOG", stat_wd.raw
        assert stat_wd.left == 0 and stat_wd.right == 0
        results["tests"]["host_sigkill_watchdog"] = {
            "status": "PASS",
            "child_drives": count,
            "last_seq": last_seq,
            "brain_wd_ms": stat_wd.last_wd_ms,
            "brain_stat": stat_wd.raw,
        }
        print(f"  PASS: Brain SAFE_STOP via WATCHDOG ({stat_wd.last_wd_ms} ms), L=0 R=0", flush=True)
    finally:
        client.close(send_estop=False)

    # 2. Serial reconnect via real StadiaVEXBridge.initialize_session() does NOT auto-rearm
    print("\n[Bench 2] Serial reconnect via StadiaVEXBridge does NOT auto-rearm...", flush=True)
    mapper = StadiaInputMapper(StadiaMapperConfig())
    safety = SafetyController(initial_state=SAFETY_SAFE_STOP)
    client2 = VEXBridgeSerialClient(port=port_path)
    bridge = StadiaVEXBridge(mapper, safety, client2, rate_hz=40.0)
    try:
        bridge.initialize_session()
        assert safety.state == SAFETY_SAFE_STOP, f"Expected host SAFE_STOP, got {safety.state}"
        assert bridge.metrics.brain_state == "SAFE_STOP", bridge.metrics.brain_state
        # Step 5 times without Menu press -> 0 drive frames sent
        for _ in range(5):
            bridge.step()
            time.sleep(0.025)
        assert bridge.metrics.drives_sent == 0
        results["tests"]["serial_reconnect_no_auto_rearm"] = {
            "status": "PASS",
            "host_state": safety.state,
            "brain_state": bridge.metrics.brain_state,
            "drives_sent": bridge.metrics.drives_sent,
        }
        print("  PASS: Reconnected StadiaVEXBridge remained SAFE_STOP with 0 D frames", flush=True)
    finally:
        bridge.shutdown()

    # 3 & 4. Explicit re-arm required after failure + NO stale D accepted after re-arm
    print("\n[Bench 3 & 4] Explicit re-arm required + stale D rejected after re-arm...", flush=True)
    client3 = VEXBridgeSerialClient(port=port_path)
    client3.connect()
    try:
        stat0, _, _ = client3.ping()
        assert stat0.state == "SAFE_STOP"
        old_seq = stat0.last_seq
        # Fresh D while SAFE_STOP must fail with ERR NOT_ARMED
        ack_na, err_na, _ = client3.send_drive(30, 30, seq=old_seq + 1)
        assert ack_na is None and err_na and err_na.startswith("ERR NOT_ARMED"), err_na
        # Stale A must fail
        stale_a, _, _ = client3.arm(seq=old_seq)
        assert stale_a.startswith("ERR DUPLICATE_SEQ") or stale_a.startswith("ERR STALE_SEQ"), stale_a
        # Fresh A succeeds -> READY (0, 0)
        arm_seq = old_seq + 1
        client3.seq = arm_seq
        ok_a, _, arm_rtt = client3.arm(seq=arm_seq)
        assert ok_a.startswith(f"OK A {arm_seq} READY "), ok_a
        # Immediately send STALE D (seq = old_seq < arm_seq) -> MUST BE REJECTED!
        ack_stale, err_stale, _ = client3.send_drive(50, 50, seq=old_seq)
        assert ack_stale is None and err_stale and err_stale.startswith("ERR STALE_SEQ"), err_stale
        stat_after_stale, _, _ = client3.ping()
        assert stat_after_stale.state == "READY" and stat_after_stale.left == 0 and stat_after_stale.right == 0

        results["tests"]["explicit_rearm_and_stale_d_rejected"] = {
            "status": "PASS",
            "drive_while_stopped": err_na,
            "stale_arm_rejected": stale_a,
            "fresh_arm": ok_a,
            "arm_rtt_ms": round(arm_rtt, 3),
            "stale_drive_after_rearm": err_stale,
            "post_stale_stat": stat_after_stale.raw,
        }
        print(f"  PASS: ERR NOT_ARMED -> {ok_a} ({arm_rtt:.2f}ms) -> stale D rejected ({err_stale}), stayed READY (0,0)", flush=True)

        # 5. E-stop effective during ordinary 40 Hz streaming congestion
        print("\n[Bench 5] E-stop during active 40 Hz streaming (no wait for prior D ACK)...", flush=True)
        period = 1.0 / 40.0
        next_t = time.perf_counter()
        sent_40 = 0
        while sent_40 < 40:  # 1.0 s of active 40 Hz streaming
            now = time.perf_counter()
            if now < next_t:
                client3.read_lines(timeout=min(0.002, next_t - now))
                continue
            sq = client3.next_seq()
            client3.send_raw(f"D 45 -45 {sq}\n")
            sent_40 += 1
            next_t += period
        # Immediately fire S\n right after the 40th D without waiting for its ACK!
        ok_s, s_tx, s_rtt = client3.estop(timeout=0.5)
        assert ok_s.startswith("OK S SAFE_STOP 0 0 "), ok_s
        stat_es, _, _ = client3.ping()
        assert stat_es.state == "SAFE_STOP" and stat_es.stop_reason == "ESTOP"
        assert stat_es.left == 0 and stat_es.right == 0
        results["tests"]["estop_during_40hz_streaming"] = {
            "status": "PASS",
            "drives_streamed_before_estop": sent_40,
            "estop_response": ok_s,
            "estop_tx_ms": round(s_tx, 3),
            "estop_rtt_ms": round(s_rtt, 3),
            "verified_stat": stat_es.raw,
        }
        print(f"  PASS: {ok_s} in {s_rtt:.2f} ms immediately after 40 Hz stream", flush=True)
    finally:
        client3.close(send_estop=True)

    with open(save_path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)
    print(f"\nSaved bench fault results to: {save_path}", flush=True)
    return results


def run_endurance_test(port: Optional[str], duration_s: float, rate_hz: float, save_path: str) -> dict:
    if rate_hz <= 0.0 or rate_hz > MAX_RATE_HZ:
        raise ValueError(f"Endurance rate must be <= {MAX_RATE_HZ} Hz (got {rate_hz})")

    port_path = find_iq2_user_port(port)
    print(
        f"=== Phase 3C Endurance Test: {duration_s:.0f} s ({duration_s/60:.1f} min) at {rate_hz:.1f} Hz on {port_path} ===",
        flush=True,
    )
    print("Non-actuating placeholder protocol only; single frame per write; no bursts.", flush=True)

    client = VEXBridgeSerialClient(port=port_path)
    client.connect()
    period = 1.0 / rate_hz

    sent = 0
    acked = 0
    brain_errors = 0
    err_samples: list[str] = []
    watchdog_events: list[str] = []
    seq_gaps = 0
    last_acked_seq: Optional[int] = None

    tx_ms_all: list[float] = []
    rtt_ms_all: list[float] = []
    proc_us_all: list[int] = []
    rtt_by_minute: dict[int, list[float]] = {}
    pending: dict[int, float] = {}
    max_pending_depth = 0
    max_pending_by_minute: dict[int, int] = {}

    try:
        stat_start, _, _ = client.ping()
        if stat_start.state == "SAFE_STOP":
            resp, _, _ = client.arm()
            assert resp.startswith("OK A "), f"Arm failed before endurance: {resp}"
            stat_start, _, _ = client.ping()
        print(f"[ENDURANCE] Initial Brain STAT: {stat_start.raw}", flush=True)

        t_start = time.perf_counter()
        next_tick = t_start
        last_progress_min = 0

        def harvest(poll_s: float) -> None:
            nonlocal acked, brain_errors, seq_gaps, last_acked_seq
            lines = client.read_lines(timeout=poll_s)
            t_rx = time.perf_counter()
            minute_idx = int((t_rx - t_start) // 60)
            for ln in lines:
                if ln.startswith("OK D "):
                    parts = ln.split()
                    if len(parts) >= 8:
                        sq = int(parts[2])
                        pu = int(parts[6])
                        if last_acked_seq is not None and sq != last_acked_seq + 1:
                            seq_gaps += (sq - last_acked_seq - 1)
                        last_acked_seq = sq
                        t0 = pending.pop(sq, None)
                        if t0 is not None:
                            acked += 1
                            rtt = (t_rx - t0) * 1000.0
                            rtt_ms_all.append(rtt)
                            proc_us_all.append(pu)
                            rtt_by_minute.setdefault(minute_idx, []).append(rtt)
                elif ln.startswith("EVT WATCHDOG_STOP "):
                    watchdog_events.append(f"t={t_rx - t_start:.2f}s: {ln}")
                elif ln.startswith("ERR "):
                    brain_errors += 1
                    if len(err_samples) < 10:
                        err_samples.append(f"t={t_rx - t_start:.2f}s: {ln}")

        while (time.perf_counter() - t_start) < duration_s:
            now = time.perf_counter()
            if now < next_tick:
                harvest(min(0.002, next_tick - now))
                continue

            sent += 1
            # Smooth placeholder drive pattern in [-60, 60]
            phase = (sent % 80) - 40
            lv = int((phase if phase <= 0 else -phase) + 20) * 2
            rv = -lv
            lv = max(-60, min(60, lv))
            rv = max(-60, min(60, rv))

            sq = client.next_seq()
            t_send = time.perf_counter()
            tx_ms = client.send_raw(f"D {lv} {rv} {sq}\n")
            pending[sq] = t_send
            tx_ms_all.append(tx_ms)

            cur_depth = len(pending)
            if cur_depth > max_pending_depth:
                max_pending_depth = cur_depth
            m_idx = int((t_send - t_start) // 60)
            if cur_depth > max_pending_by_minute.get(m_idx, 0):
                max_pending_by_minute[m_idx] = cur_depth

            harvest(0.0)

            # Print 1-minute progress updates
            elapsed = time.perf_counter() - t_start
            cur_min = int(elapsed // 60)
            if cur_min > last_progress_min:
                last_progress_min = cur_min
                prev_m = rtt_by_minute.get(cur_min - 1, [])
                m_mean = statistics.mean(prev_m) if prev_m else 0.0
                m_max = max(prev_m) if prev_m else 0.0
                print(
                    f"  [Min {cur_min:2d}/{int(duration_s//60)}] sent={sent} acked={acked} "
                    f"err={brain_errors} gaps={seq_gaps} wd={len(watchdog_events)} "
                    f"min_rtt_mean={m_mean:.2f}ms max={m_max:.2f}ms max_inflight={max_pending_by_minute.get(cur_min - 1, 0)}",
                    flush=True,
                )

            next_tick += period
            if next_tick < time.perf_counter():
                next_tick = time.perf_counter()

        wall_s = time.perf_counter() - t_start
        # Drain final in-flight ACKs cleanly
        drain_end = time.perf_counter() + 0.15
        while pending and time.perf_counter() < drain_end:
            harvest(0.005)
        missing = len(pending)

        stat_end, _, _ = client.ping()
        ok_s, _, s_rtt = client.estop()
        print(f"[ENDURANCE] Final Brain STAT: {stat_end.raw}", flush=True)
        print(f"[ENDURANCE] Shutdown E-stop: {ok_s} ({s_rtt:.2f} ms)", flush=True)

        minute_keys = sorted(rtt_by_minute.keys())
        first_min_stats = calc_stats(rtt_by_minute.get(minute_keys[0], [])) if minute_keys else {}
        final_min_stats = calc_stats(rtt_by_minute.get(minute_keys[-1], [])) if minute_keys else {}
        per_minute_summary = {
            f"min_{k + 1}": {
                **calc_stats(rtt_by_minute[k]),
                "max_inflight": max_pending_by_minute.get(k, 0),
            }
            for k in minute_keys
        }

        drift_ms = (
            round(final_min_stats["mean"] - first_min_stats["mean"], 3)
            if first_min_stats and final_min_stats
            else None
        )

        summary = {
            "status": "PASS" if (missing == 0 and brain_errors == 0 and seq_gaps == 0 and len(watchdog_events) == 0) else "DEGRADED",
            "port": port_path,
            "target_rate_hz": rate_hz,
            "duration_target_s": duration_s,
            "wall_s": round(wall_s, 3),
            "actual_rate_hz": round(sent / wall_s, 3),
            "sent": sent,
            "acked": acked,
            "missing_acks": missing,
            "brain_errors": brain_errors,
            "err_samples": err_samples,
            "seq_gaps": seq_gaps,
            "watchdog_events": watchdog_events,
            "brain_accepted_delta": stat_end.accepted - stat_start.accepted,
            "brain_rejected_delta": stat_end.rejected - stat_start.rejected,
            "brain_dropped_delta": stat_end.dropped - stat_start.dropped,
            "brain_wd_trips_delta": stat_end.wd_trips - stat_start.wd_trips,
            "max_inflight_depth": max_pending_depth,
            "tx_ms": calc_stats(tx_ms_all),
            "brain_proc_us": calc_stats([float(x) for x in proc_us_all]),
            "rtt_ms": calc_stats(rtt_ms_all),
            "first_minute_rtt_ms": first_min_stats,
            "final_minute_rtt_ms": final_min_stats,
            "first_to_final_mean_drift_ms": drift_ms,
            "per_minute": per_minute_summary,
            "shutdown_estop_rtt_ms": round(s_rtt, 3),
        }

        with open(save_path, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)
        print(f"\n=== ENDURANCE SUMMARY ({summary['status']}) ===", flush=True)
        print(
            f"  Rate: {summary['actual_rate_hz']} Hz | Sent/Acked: {sent}/{acked} | "
            f"Missing: {missing} | Errors: {brain_errors} | Seq gaps: {seq_gaps} | WD: {len(watchdog_events)}",
            flush=True,
        )
        print(
            f"  RTT ms: mean={summary['rtt_ms'].get('mean')}, median={summary['rtt_ms'].get('median')}, "
            f"p95={summary['rtt_ms'].get('p95')}, max={summary['rtt_ms'].get('max')} | "
            f"First min mean={first_min_stats.get('mean')} ms vs Final min mean={final_min_stats.get('mean')} ms (drift={drift_ms} ms)",
            flush=True,
        )
        print(f"Saved endurance results to: {save_path}", flush=True)
        return summary
    finally:
        client.close(send_estop=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="VEXBridge Phase 3C Bench Fault & Endurance Suite")
    parser.add_argument("--port", default=None, help="Explicit IQ2 User Port (e.g. /dev/cu.usbmodem103)")
    parser.add_argument("--bench-faults", action="store_true", help="Run automated Brain bench fault tests")
    parser.add_argument("--endurance", action="store_true", help="Run sustained 40 Hz endurance test")
    parser.add_argument("--all", action="store_true", help="Run both bench fault tests and endurance test")
    parser.add_argument("--duration", type=float, default=600.0, help="Endurance duration in seconds (default 600)")
    parser.add_argument("--rate", type=float, default=40.0, help="Endurance rate in Hz (max 40.0)")
    parser.add_argument("--child-sigkill", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.child_sigkill:
        return child_sigkill_worker(args.port)

    if args.bench_faults or args.all:
        run_bench_fault_tests(
            args.port,
            "/Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/phase3c_bench_faults_capture.json",
        )
    if args.endurance or args.all:
        run_endurance_test(
            args.port,
            args.duration,
            args.rate,
            "/Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/phase3c_endurance_capture.json",
        )
    if not (args.bench_faults or args.endurance or args.all):
        parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
